"""Zero-dependency HTTP & REST API server for the Credit Card Fraud Detection System.

Uses Python 3 standard library ThreadingHTTPServer to serve static assets from
``static/`` and expose JSON/CSV REST endpoints backed by ``ml_engine`` and ``db``.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import mimetypes
import re
import socket
import sys
import threading
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

BASE_DIR: Path = Path(__file__).resolve().parent
STATIC_DIR: Path = BASE_DIR / "static"

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import db  # noqa: E402
import ml_engine  # noqa: E402

MAX_BODY_BYTES = 1024 * 1024  # 1 MiB
VALID_HISTORY_LEVELS = frozenset({"ALL", "HIGH", "MEDIUM", "LOW", "FROZEN"})
VALID_RESOLVE_STATUSES = frozenset({"CLEARED", "CONFIRMED_FRAUD", "FROZEN"})
VALID_EXPORT_FORMATS = frozenset({"csv", "json"})
VALID_GEO_CHAIN_MODES = frozenset({"auto", "manual"})
VALID_DUPLICATE_ACTIONS = frozenset({"REVOKE_CLONES", "AUTHORIZE_JOINT", "FREEZE_ALL"})

_STATIC_ALIASES: dict[str, str] = {
    "/": "index.html",
    "/index.html": "index.html",
    "/styles.css": "styles.css",
    "/card.js": "card.js",
    "/app.js": "app.js",
}

_CONTENT_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}

_CSV_EXPORT_FIELDS: tuple[str, ...] = (
    "id",
    "created_at",
    "masked_pan",
    "card_token_short",
    "card_holder_masked",
    "network",
    "amount",
    "currency",
    "amount_usd",
    "merchant_category",
    "merchant_label",
    "tx_city",
    "home_city",
    "previous_city",
    "tx_time",
    "is_online",
    "hours_since_last",
    "velocity_10m",
    "velocity_1h",
    "geo_distance_km",
    "implied_speed_kmh",
    "is_cross_border",
    "risk_score",
    "risk_level",
    "decision",
    "status",
)

_SCAN_STOP_WORD_SET = frozenset(
    {
        "VISA",
        "MASTERCARD",
        "RUPAY",
        "AMEX",
        "AMERICAN",
        "EXPRESS",
        "VALID",
        "THRU",
        "EXPIRES",
        "CREDIT",
        "DEBIT",
        "CARDHOLDER",
        "AUTHORIZED",
        "SIGNATURE",
        "AEGIS",
        "BANK",
        "PLATINUM",
        "CARD",
        "GOLD",
        "TITANIUM",
    }
)

_ENGINE_LOCK = threading.Lock()
_ENGINE_INSTANCE: ml_engine.FraudMLEngine | None = None


class BadRequestError(ValueError):
    """Raised when client input fails validation."""


class NotFoundError(LookupError):
    """Raised when a requested resource or record does not exist."""


def _get_engine() -> ml_engine.FraudMLEngine:
    global _ENGINE_INSTANCE
    if _ENGINE_INSTANCE is None:
        with _ENGINE_LOCK:
            if _ENGINE_INSTANCE is None:
                _ENGINE_INSTANCE = ml_engine.FraudMLEngine(use_cache=True)
    return _ENGINE_INSTANCE


def _clean_card_digits(raw_card_number: Any, *, check_luhn: bool = True) -> str:
    if raw_card_number is None or isinstance(raw_card_number, bool):
        raise BadRequestError("card_number is required.")
    compact = re.sub(r"[\s-]+", "", str(raw_card_number).strip())
    if not compact or not compact.isdigit():
        raise BadRequestError("card_number must contain only numeric digits.")
    if len(compact) not in (15, 16):
        raise BadRequestError("card_number must be 15 or 16 digits long.")
    if check_luhn and not ml_engine.luhn_check(compact):
        raise BadRequestError("card_number failed Luhn mod-10 checksum validation.")
    return compact


def _validate_expiry(raw_expiry: Any) -> str:
    if raw_expiry is None or isinstance(raw_expiry, bool):
        raise BadRequestError("expiry is required in MM/YY format.")
    text = str(raw_expiry).strip()
    match = re.fullmatch(r"(\d{2})/?(\d{2})", text)
    if not match:
        raise BadRequestError("expiry must be formatted as MM/YY.")
    month = int(match.group(1))
    year_short = int(match.group(2))
    if month < 1 or month > 12:
        raise BadRequestError("expiry month must be between 01 and 12.")

    now = datetime.now()
    full_year = 2000 + year_short
    if full_year < now.year or (full_year == now.year and month < now.month):
        raise BadRequestError("card expiry date is expired.")
    return f"{month:02d}/{year_short:02d}"


def _coerce_bool(value: Any, field: str, default: bool | None = None) -> bool:
    if value is None:
        if default is not None:
            return default
        raise BadRequestError(f"{field} is required.")
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("true", "1", "yes", "on"):
            return True
        if lowered in ("false", "0", "no", "off"):
            return False
    raise BadRequestError(f"{field} must be a boolean value.")


def _coerce_float(
    value: Any,
    field: str,
    default: float,
    *,
    min_val: float | None = None,
    max_val: float | None = None,
) -> float:
    if value is None or value == "":
        num = float(default)
    elif isinstance(value, bool):
        raise BadRequestError(f"{field} must be a number.")
    else:
        try:
            num = float(value)
        except (TypeError, ValueError) as exc:
            raise BadRequestError(f"{field} must be a valid number.") from exc
    if not math.isfinite(num):
        raise BadRequestError(f"{field} must be finite.")
    if min_val is not None and num < min_val:
        raise BadRequestError(f"{field} must be >= {min_val}.")
    if max_val is not None and num > max_val:
        raise BadRequestError(f"{field} must be <= {max_val}.")
    return num


def _coerce_int(
    value: Any,
    field: str,
    default: int,
    *,
    min_val: int | None = None,
    max_val: int | None = None,
) -> int:
    if value is None or value == "":
        num = int(default)
    elif isinstance(value, bool):
        raise BadRequestError(f"{field} must be an integer.")
    else:
        try:
            if isinstance(value, str):
                num = int(value.strip())
            elif isinstance(value, int):
                num = value
            elif isinstance(value, float) and value.is_integer():
                num = int(value)
            else:
                raise ValueError("not an integer")
        except (TypeError, ValueError) as exc:
            raise BadRequestError(f"{field} must be a valid integer.") from exc
    if min_val is not None and num < min_val:
        raise BadRequestError(f"{field} must be >= {min_val}.")
    if max_val is not None and num > max_val:
        raise BadRequestError(f"{field} must be <= {max_val}.")
    return num


def _normalize_city(raw_city: Any, default: str = "mumbai") -> str:
    if raw_city is None or str(raw_city).strip() == "":
        return default
    raw = str(raw_city).strip().lower()
    key = "delhi" if raw.replace(" ", "_") == "new_delhi" else raw.replace(" ", "_")
    if key in ml_engine.CITIES:
        return key
    for c_key, info in ml_engine.CITIES.items():
        label_lower = str(info["label"]).lower()
        if label_lower == raw or label_lower.split(",", 1)[0].strip() == raw:
            return c_key
    return default


def _normalize_category(raw_category: Any, default: str = "online_retail") -> str:
    if raw_category is None or str(raw_category).strip() == "":
        return default
    cat = str(raw_category).strip().lower()
    if cat in ml_engine.MERCHANT_CATEGORIES:
        return cat
    return default


def _normalize_currency_code(raw_currency: Any) -> str:
    if raw_currency is None or str(raw_currency).strip() == "":
        return "USD"
    code = str(raw_currency).strip().upper()
    if code in ml_engine.CURRENCIES:
        return code
    return "USD"


def _parse_tx_time(raw_time: Any) -> str:
    if raw_time is None or str(raw_time).strip() == "":
        return datetime.now().strftime("%H:%M")
    text = str(raw_time).strip()
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", text)
    if not match:
        raise BadRequestError("tx_time must be in HH:MM 24-hour format.")
    hour = int(match.group(1))
    minute = int(match.group(2))
    if hour > 23 or minute > 59:
        raise BadRequestError("tx_time must be a valid 24-hour clock value (00:00-23:59).")
    return f"{hour:02d}:{minute:02d}"


def _hours_since_iso(iso_timestamp: str | None) -> float | None:
    if not iso_timestamp:
        return None
    text = iso_timestamp.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        prev_dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if prev_dt.tzinfo is None:
        return None
    now_dt = datetime.now(prev_dt.tzinfo)
    diff_hours = max(0.01, (now_dt - prev_dt).total_seconds() / 3600.0)
    return round(diff_hours, 2)


def _parse_raw_scan_text(raw_text: str) -> dict[str, str]:
    """Extract PAN (15/16 digits), MM/YY expiry, CVV, and holder name from OCR/text."""
    text = str(raw_text or "")
    pan_candidates: list[tuple[str, str]] = []
    for match in re.finditer(r"(?:\d[ \t-]?){13,18}\d", text):
        raw_span = match.group(0)
        digits = re.sub(r"\D", "", raw_span)
        if 13 <= len(digits) <= 19:
            pan_candidates.append((raw_span, digits))

    chosen = (
        next(((r, d) for r, d in pan_candidates if len(d) in (15, 16) and ml_engine.luhn_check(d)), None)
        or next(((r, d) for r, d in pan_candidates if len(d) in (15, 16)), None)
        or (pan_candidates[0] if pan_candidates else None)
    )
    chosen_raw = chosen[0] if chosen else ""
    digits = chosen[1] if chosen else ""
    network = ml_engine.detect_network(digits)

    expiry_match = re.search(r"(?:^|[^\d])(0[1-9]|1[0-2])\s*[\/\-]\s*(?:20)?(\d{2})(?:[^\d]|$)", text)
    expiry = f"{expiry_match.group(1)}/{expiry_match.group(2)}" if expiry_match else ""

    expected_cvv_len = 4 if network == "Amex" else 3
    cvv = ""
    labeled_cvv = re.search(r"(?:CVV|CVC|CID|SECURITY\s*CODE)\s*[:#=\-]?\s*(\d{3,4})\b", text, re.IGNORECASE)
    if labeled_cvv:
        cvv = labeled_cvv.group(1)[:4]
    else:
        stripped = text
        if chosen_raw:
            stripped = stripped.replace(chosen_raw, " ", 1)
        if expiry_match:
            stripped = stripped.replace(expiry_match.group(0), " ", 1)
        cvv_tokens = re.findall(r"\b\d{3,4}\b", stripped)
        cvv = next((tok for tok in cvv_tokens if len(tok) == expected_cvv_len), cvv_tokens[0] if cvv_tokens else "")

    holder = ""
    labeled_holder = re.search(
        r"(?:CARDHOLDER|HOLDER|NAME)[ \t]*[:=\-][ \t]*([A-Za-z][A-Za-z \t'.-]{2,31})",
        text,
        re.IGNORECASE,
    )
    if labeled_holder:
        cleaned_h = re.sub(r"\b(?:VALID|THRU|EXP|CVV|CVC|CID)\b.*$", "", labeled_holder.group(1), flags=re.IGNORECASE)
        holder = re.sub(r"\s+", " ", cleaned_h).strip().upper()
    else:
        for line in text.splitlines():
            cleaned = re.sub(r"(?:\d[\s-]?){13,19}", " ", line)
            cleaned = re.sub(r"\b(?:0[1-9]|1[0-2])\s*[\/\-]\s*(?:20)?\d{2}\b", " ", cleaned)
            cleaned = re.sub(r"\b(?:CVV|CVC|CID|VALID|THRU|EXP|EXPIRY)\b[:#=\-]?\s*\d*", " ", cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r"[^A-Za-z\s'.-]", " ", cleaned)
            cleaned = re.sub(r"\s+", " ", cleaned).strip().upper()
            if (
                4 <= len(cleaned) <= 32
                and re.search(r"[A-Z]{2,}\s+[A-Z]{2,}", cleaned)
                and not all(tok in _SCAN_STOP_WORD_SET for tok in cleaned.split())
            ):
                holder = cleaned
                break

    return {
        "card_number": digits,
        "expiry": expiry,
        "cvv": cvv,
        "card_holder": holder,
    }


def _summarize_card_instances(
    instances: list[dict[str, Any]],
    *,
    action: str | None = None,
    primary_instance_id: int | None = None,
) -> dict[str, Any]:
    total_instances = len(instances)
    duplicate_detected = total_instances > 1
    authorized_joint = (
        duplicate_detected
        and all(inst.get("trust_state") == "AUTHORIZED_JOINT" for inst in instances)
    )
    revoked_clone_blocked = any(
        inst.get("trust_state") == "REVOKED_CLONE" for inst in instances
    )

    if not duplicate_detected or authorized_joint:
        identity_mismatch = False
    elif any(inst.get("trust_state") == "TRUSTED_PRIMARY" for inst in instances):
        identity_mismatch = any(inst.get("trust_state") == "ACTIVE" for inst in instances)
    else:
        identity_mismatch = True

    summary: dict[str, Any] = {
        "total_instances": total_instances,
        "all_instances": instances,
        "duplicate_detected": duplicate_detected,
        "identity_mismatch": identity_mismatch,
        "authorized_joint": authorized_joint,
        "revoked_clone_blocked": revoked_clone_blocked,
    }
    if action is not None:
        summary["action"] = action
    if primary_instance_id is not None:
        summary["primary_instance_id"] = primary_instance_id
    return summary


class FraudThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer carrying optional db_path for clean test isolation."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        RequestHandlerClass: type[BaseHTTPRequestHandler],
        db_path: str | Path | None = None,
    ) -> None:
        self.db_path = db_path
        super().__init__(server_address, RequestHandlerClass)


class FraudRequestHandler(BaseHTTPRequestHandler):
    """REST JSON/CSV API and static asset handler."""

    server_version = "AegisCardServer/3.0"

    def _get_db_path(self) -> str | Path | None:
        return getattr(self.server, "db_path", None)

    def _send_common_headers(self, *, is_api: bool = False) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Accept")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "no-referrer")
        if is_api:
            self.send_header("Cache-Control", "no-store")
        else:
            self.send_header("Cache-Control", "no-cache")

    def _send_bytes(
        self,
        status: int,
        content_type: str,
        body: bytes,
        *,
        is_api: bool = True,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self._send_common_headers(is_api=is_api)
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_json(
        self,
        status: int,
        payload: dict[str, Any],
        *,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(
            status,
            "application/json; charset=utf-8",
            body,
            is_api=True,
            extra_headers=extra_headers,
        )

    def _send_error_json(self, status: int, message: str, code: str) -> None:
        self._send_json(status, {"error": message, "code": code})

    def _read_json_body(self) -> dict[str, Any]:
        raw_len = self.headers.get("Content-Length")
        if raw_len is None:
            raise BadRequestError("Request body is required.")
        try:
            content_length = int(raw_len)
        except ValueError as exc:
            raise BadRequestError("Invalid Content-Length header.") from exc
        if content_length <= 0:
            raise BadRequestError("Request JSON body cannot be empty.")
        if content_length > MAX_BODY_BYTES:
            raise BadRequestError("Request body exceeds maximum allowed size.")

        raw_bytes = self.rfile.read(content_length)
        try:
            decoded = raw_bytes.decode("utf-8")
            parsed = json.loads(decoded)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BadRequestError("Malformed JSON request body.") from exc

        if not isinstance(parsed, dict):
            raise BadRequestError("JSON body must be an object.")
        return parsed

    def _resolve_static_file(self, path: str) -> Path | None:
        rel_name: str | None = _STATIC_ALIASES.get(path)
        if rel_name is None and path.startswith("/static/"):
            rel_name = path[len("/static/"):]
        if not rel_name or "\x00" in rel_name:
            return None

        clean_rel = unquote(rel_name).lstrip("/")
        static_root = STATIC_DIR.resolve()
        candidate = (static_root / clean_rel).resolve()
        try:
            candidate.relative_to(static_root)
        except ValueError:
            return None
        if not candidate.is_file():
            return None
        return candidate

    def _serve_static(self, file_path: Path) -> None:
        suffix = file_path.suffix.lower()
        content_type = _CONTENT_TYPES.get(suffix)
        if content_type is None:
            guessed, _ = mimetypes.guess_type(str(file_path))
            content_type = guessed or "application/octet-stream"

        data = file_path.read_bytes()
        self._send_bytes(HTTPStatus.OK, content_type, data, is_api=False)

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Content-Length", "0")
        self._send_common_headers(is_api=True)
        self.end_headers()

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        try:
            parsed = urlsplit(self.path)
            path = parsed.path
            query = parse_qs(parsed.query, keep_blank_values=True)

            if path == "/favicon.ico":
                self.send_response(HTTPStatus.NO_CONTENT)
                self.send_header("Content-Length", "0")
                self._send_common_headers(is_api=False)
                self.end_headers()
                return

            if path == "/api/health":
                self._handle_health()
                return

            if path == "/api/meta":
                self._handle_meta()
                return

            if path == "/api/history":
                self._handle_get_history(query)
                return

            if path == "/api/history/export":
                self._handle_export_history(query)
                return

            if path.startswith("/api/"):
                self._send_error_json(
                    HTTPStatus.NOT_FOUND,
                    f"Unknown API endpoint: {path}",
                    "NOT_FOUND",
                )
                return

            static_file = self._resolve_static_file(path)
            if static_file is None:
                self._send_error_json(
                    HTTPStatus.NOT_FOUND,
                    f"Resource not found: {path}",
                    "NOT_FOUND",
                )
                return
            self._serve_static(static_file)
        except BadRequestError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc), "BAD_REQUEST")
        except NotFoundError as exc:
            self._send_error_json(HTTPStatus.NOT_FOUND, str(exc), "NOT_FOUND")
        except Exception as exc:
            self._send_error_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                f"Internal server error: {type(exc).__name__}",
                "INTERNAL_ERROR",
            )

    def do_POST(self) -> None:
        try:
            path = urlsplit(self.path).path
            if path == "/api/evaluate":
                self._handle_evaluate()
                return
            if path == "/api/scan":
                self._handle_scan()
                return
            if path == "/api/freeze":
                self._handle_freeze()
                return
            if path == "/api/card-status":
                self._handle_card_status()
                return
            if path == "/api/history/resolve":
                self._handle_history_resolve()
                return
            if path == "/api/duplicates/resolve":
                self._handle_duplicates_resolve()
                return

            self._send_error_json(
                HTTPStatus.NOT_FOUND,
                f"Unknown API endpoint: {path}",
                "NOT_FOUND",
            )
        except BadRequestError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc), "BAD_REQUEST")
        except NotFoundError as exc:
            self._send_error_json(HTTPStatus.NOT_FOUND, str(exc), "NOT_FOUND")
        except Exception as exc:
            self._send_error_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                f"Internal server error: {type(exc).__name__}",
                "INTERNAL_ERROR",
            )

    def do_DELETE(self) -> None:
        try:
            parsed = urlsplit(self.path)
            path = parsed.path
            query = parse_qs(parsed.query, keep_blank_values=True)

            if path == "/api/history":
                self._handle_delete_history(query)
                return

            self._send_error_json(
                HTTPStatus.NOT_FOUND,
                f"Unknown API endpoint: {path}",
                "NOT_FOUND",
            )
        except BadRequestError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc), "BAD_REQUEST")
        except NotFoundError as exc:
            self._send_error_json(HTTPStatus.NOT_FOUND, str(exc), "NOT_FOUND")
        except Exception as exc:
            self._send_error_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                f"Internal server error: {type(exc).__name__}",
                "INTERNAL_ERROR",
            )

    def _handle_health(self) -> None:
        db_path = self._get_db_path()
        db.init_db(db_path=db_path)
        _get_engine()
        self._send_json(
            HTTPStatus.OK,
            {
                "status": "ok",
                "engine": "pure-python-ml",
                "sqlite": "ready",
            },
        )

    def _handle_meta(self) -> None:
        engine = _get_engine()
        self._send_json(
            HTTPStatus.OK,
            {
                "cities": ml_engine.CITIES,
                "categories": ml_engine.MERCHANT_CATEGORIES,
                "scenarios": ml_engine.SAMPLE_SCENARIOS,
                "currencies": ml_engine.CURRENCIES,
                "test_cards": ml_engine.TEST_CARDS,
                "demo_card": ml_engine.DEMO_CARD,
                "duplicate_demo_pair": ml_engine.DUPLICATE_DEMO_PAIR,
                "model_info": engine.get_model_info(),
            },
        )

    def _handle_scan(self) -> None:
        body = self._read_json_body()
        db_path = self._get_db_path()

        raw_scan_text = str(body.get("raw_scan_text") or "")
        parsed_scan = _parse_raw_scan_text(raw_scan_text) if raw_scan_text.strip() else {}

        raw_card_number = body.get("card_number")
        if raw_card_number is None or str(raw_card_number).strip() == "":
            raw_card_number = parsed_scan.get("card_number")

        raw_expiry = body.get("expiry")
        if raw_expiry is None or str(raw_expiry).strip() == "":
            raw_expiry = parsed_scan.get("expiry")

        raw_holder = str(body.get("card_holder") or "").strip()
        if not raw_holder:
            raw_holder = str(parsed_scan.get("card_holder") or "").strip()
        resolved_holder = (raw_holder or "CARDHOLDER").upper()

        raw_cvv = str(body.get("cvv") or "").strip()
        if not raw_cvv:
            raw_cvv = str(parsed_scan.get("cvv") or "").strip()

        digits = _clean_card_digits(raw_card_number, check_luhn=True)
        validated_expiry = _validate_expiry(raw_expiry)

        detected_network = ml_engine.detect_network(digits)
        req_network = str(body.get("network") or "").strip()
        network = detected_network if detected_network != "Unknown" else (req_network or "Unknown")

        card_token = db.hash_card_token(digits, db_path=db_path)
        card_token_short = card_token[:12]
        masked_pan = db.mask_pan(digits)
        card_holder_masked = db.mask_card_holder(resolved_holder)
        expiry_masked = db.mask_expiry(validated_expiry)
        identity_fp = db.hash_identity_fingerprint(
            card_token, resolved_holder, validated_expiry, db_path=db_path
        )

        tx_city = _normalize_city(body.get("tx_city"), default="mumbai")
        device_label = str(body.get("device_label") or "Optical Card Scanner").strip() or "Optical Card Scanner"

        dup_info = db.register_and_check_card_instance(
            card_token=card_token,
            identity_fingerprint=identity_fp,
            masked_pan=masked_pan,
            network=network,
            card_holder_masked=card_holder_masked,
            expiry_masked=expiry_masked,
            tx_city=tx_city,
            device_label=device_label,
            db_path=db_path,
        )
        card_profile = db.get_card_profile(card_token, db_path=db_path)
        freeze_state = card_profile["freeze_state"]

        self._send_json(
            HTTPStatus.OK,
            {
                "masked_pan": masked_pan,
                "network": network,
                "card_token_short": card_token_short,
                "card_holder_masked": card_holder_masked,
                "expiry_masked": expiry_masked,
                "parsed": {
                    "card_number": digits,
                    "card_holder": resolved_holder,
                    "expiry": validated_expiry,
                    "cvv": raw_cvv,
                    "network": network,
                },
                "freeze_state": freeze_state,
                "duplicate_info": dup_info,
                "card_profile": card_profile,
            },
        )

    def _handle_card_status(self) -> None:
        body = self._read_json_body()
        db_path = self._get_db_path()

        digits = _clean_card_digits(body.get("card_number"), check_luhn=False)
        detected_network = ml_engine.detect_network(digits)
        req_network = str(body.get("network") or "").strip()
        network = detected_network if detected_network != "Unknown" else (req_network or "Unknown")

        card_token = db.hash_card_token(digits, db_path=db_path)
        card_token_short = card_token[:12]
        masked_pan = db.mask_pan(digits)
        card_profile = db.get_card_profile(card_token, db_path=db_path)
        all_instances = db.get_card_instances(card_token, db_path=db_path)
        duplicate_info = _summarize_card_instances(all_instances)

        self._send_json(
            HTTPStatus.OK,
            {
                "masked_pan": masked_pan,
                "network": network,
                "card_token_short": card_token_short,
                "freeze_state": card_profile["freeze_state"],
                "card_profile": card_profile,
                "duplicate_info": duplicate_info,
            },
        )

    def _handle_evaluate(self) -> None:
        body = self._read_json_body()
        db_path = self._get_db_path()

        digits = _clean_card_digits(body.get("card_number"), check_luhn=True)
        validated_expiry = _validate_expiry(body.get("expiry"))

        detected_network = ml_engine.detect_network(digits)
        req_network = str(body.get("network") or "").strip()
        network = detected_network if detected_network != "Unknown" else (req_network or "Unknown")

        card_token = db.hash_card_token(digits, db_path=db_path)
        card_token_short = card_token[:12]
        masked_pan = db.mask_pan(digits)
        resolved_holder = (str(body.get("card_holder") or "").strip() or "CARDHOLDER").upper()
        card_holder_masked = db.mask_card_holder(resolved_holder)
        expiry_masked = db.mask_expiry(validated_expiry)

        card_profile = db.get_card_profile(card_token, db_path=db_path)
        freeze_state = card_profile["freeze_state"]
        if freeze_state.get("is_frozen"):
            stats = db.get_summary_stats(db_path=db_path)
            all_instances = db.get_card_instances(card_token, db_path=db_path)
            self._send_json(
                HTTPStatus.OK,
                {
                    "blocked_frozen": True,
                    "blocked_clone": False,
                    "freeze_state": freeze_state,
                    "masked_pan": masked_pan,
                    "card_token_short": card_token_short,
                    "network": network,
                    "card_profile": card_profile,
                    "duplicate_info": _summarize_card_instances(all_instances),
                    "stats": stats,
                },
            )
            return

        tx_city = _normalize_city(
            body.get("tx_city") if "tx_city" in body else body.get("city"),
            default="mumbai",
        )
        device_label = str(body.get("device_label") or "Web Workbench").strip() or "Web Workbench"
        identity_fp = db.hash_identity_fingerprint(
            card_token, resolved_holder, validated_expiry, db_path=db_path
        )
        dup_info = db.register_and_check_card_instance(
            card_token=card_token,
            identity_fingerprint=identity_fp,
            masked_pan=masked_pan,
            network=network,
            card_holder_masked=card_holder_masked,
            expiry_masked=expiry_masked,
            tx_city=tx_city,
            device_label=device_label,
            db_path=db_path,
        )
        if dup_info.get("revoked_clone_blocked"):
            stats = db.get_summary_stats(db_path=db_path)
            self._send_json(
                HTTPStatus.OK,
                {
                    "blocked_clone": True,
                    "blocked_frozen": False,
                    "duplicate_info": dup_info,
                    "freeze_state": freeze_state,
                    "masked_pan": masked_pan,
                    "card_token_short": card_token_short,
                    "network": network,
                    "stats": stats,
                },
            )
            return

        amount = _coerce_float(body.get("amount"), "amount", 50.0, min_val=0.0, max_val=100_000_000.0)
        currency = _normalize_currency_code(body.get("currency"))
        tx_time = _parse_tx_time(body.get("tx_time") if "tx_time" in body else body.get("time"))
        merchant_category = _normalize_category(
            body.get("merchant_category") if "merchant_category" in body else body.get("category"),
            default="online_retail",
        )
        merchant_label = str(ml_engine.MERCHANT_CATEGORIES[merchant_category]["label"])

        home_city = _normalize_city(body.get("home_city"), default=tx_city)
        is_online = _coerce_bool(body.get("is_online"), "is_online", default=False)

        geo_chain_mode = str(body.get("geo_chain_mode") or "auto").strip().lower()
        if geo_chain_mode not in VALID_GEO_CHAIN_MODES:
            raise BadRequestError("geo_chain_mode must be 'auto' or 'manual'.")

        server_recent_10m = db.count_recent_transactions(card_token, 10, db_path=db_path)
        server_recent_1h = db.count_recent_transactions(card_token, 60, db_path=db_path)
        last_tx = card_profile.get("last_tx")

        user_v10 = _coerce_int(body.get("velocity_10m"), "velocity_10m", 1, min_val=1, max_val=500)
        user_v1h = _coerce_int(body.get("velocity_1h"), "velocity_1h", user_v10, min_val=1, max_val=2000)

        effective_v10 = max(user_v10, server_recent_10m + 1)
        effective_v1h = max(user_v1h, server_recent_1h + 1, effective_v10)

        raw_prev_city = body.get("previous_city")
        has_explicit_prev = raw_prev_city is not None and str(raw_prev_city).strip() != ""

        if has_explicit_prev:
            effective_previous_city = _normalize_city(raw_prev_city, default=home_city)
            previous_city_source = "manual"
        elif geo_chain_mode == "auto" and last_tx is not None and last_tx.get("tx_city"):
            effective_previous_city = _normalize_city(last_tx["tx_city"], default=home_city)
            previous_city_source = "sqlite_last_tx"
        else:
            effective_previous_city = home_city
            previous_city_source = "home_city"

        raw_hours = body.get("hours_since_last")
        if raw_hours is not None and raw_hours != "":
            hours_since_last = _coerce_float(raw_hours, "hours_since_last", 24.0, min_val=0.0, max_val=8760.0)
        elif last_tx is not None:
            computed_hours = _hours_since_iso(last_tx.get("created_at"))
            hours_since_last = computed_hours if computed_hours is not None else 24.0
        else:
            hours_since_last = 24.0

        engine = _get_engine()
        prediction = engine.predict(
            {
                "amount": amount,
                "currency": currency,
                "tx_time": tx_time,
                "merchant_category": merchant_category,
                "tx_city": tx_city,
                "home_city": home_city,
                "previous_city": effective_previous_city,
                "is_online": is_online,
                "hours_since_last": hours_since_last,
                "velocity_10m": effective_v10,
                "velocity_1h": effective_v1h,
                "card_tx_count": card_profile["tx_count"],
                "card_avg_amount_usd": card_profile["avg_amount_usd"],
                "confirmed_fraud_count": card_profile["confirmed_fraud_count"],
                "cleared_count": card_profile["cleared_count"],
                "duplicate_pan_count": dup_info["total_instances"],
                "identity_mismatch": dup_info["identity_mismatch"],
                "authorized_joint": dup_info["authorized_joint"],
            }
        )

        tx_id = db.log_transaction(
            {
                "card_token": card_token,
                "card_token_short": card_token_short,
                "masked_pan": masked_pan,
                "network": network,
                "amount": amount,
                "currency": prediction["currency"],
                "amount_usd": prediction["amount_usd"],
                "card_holder_masked": card_holder_masked,
                "tx_time": tx_time,
                "merchant_category": merchant_category,
                "merchant_label": merchant_label,
                "tx_city": tx_city,
                "home_city": home_city,
                "previous_city": effective_previous_city,
                "is_online": is_online,
                "hours_since_last": hours_since_last,
                "velocity_10m": effective_v10,
                "velocity_1h": effective_v1h,
                "geo_distance_km": prediction["geo_distance_km"],
                "implied_speed_kmh": prediction["implied_speed_kmh"],
                "is_cross_border": prediction["is_cross_border"],
                "risk_score": prediction["risk_score"],
                "risk_level": prediction["risk_level"],
                "decision": prediction["decision"],
                "reason_tags": prediction["reason_tags"],
                "feature_contributions": prediction["feature_contributions"],
            },
            db_path=db_path,
        )

        history_entry = db.get_transaction_by_id(tx_id, db_path=db_path)
        if history_entry is None:
            history_entry = db.get_last_transaction(card_token, db_path=db_path)

        stats = db.get_summary_stats(db_path=db_path)
        telemetry = {
            "geo_distance_km": prediction["geo_distance_km"],
            "implied_speed_kmh": prediction["implied_speed_kmh"],
            "is_cross_border": prediction["is_cross_border"],
            "velocity_10m": effective_v10,
            "velocity_1h": effective_v1h,
            "server_recent_10m": server_recent_10m,
            "server_recent_1h": server_recent_1h,
            "previous_city": effective_previous_city,
            "previous_city_source": previous_city_source,
            "geo_chain_mode": geo_chain_mode,
            "tx_city": tx_city,
            "home_city": home_city,
            "hours_since_last": hours_since_last,
            "currency": prediction["currency"],
            "amount_usd": prediction["amount_usd"],
        }

        self._send_json(
            HTTPStatus.OK,
            {
                "blocked_frozen": False,
                "blocked_clone": False,
                "transaction_id": tx_id,
                "masked_pan": masked_pan,
                "card_token_short": card_token_short,
                "network": network,
                "freeze_state": freeze_state,
                "duplicate_info": dup_info,
                "prediction": prediction,
                "telemetry": telemetry,
                "stats": stats,
                "history_entry": history_entry,
            },
        )

    def _handle_duplicates_resolve(self) -> None:
        body = self._read_json_body()
        db_path = self._get_db_path()

        digits = _clean_card_digits(body.get("card_number"), check_luhn=False)
        raw_action = body.get("action")
        if raw_action is None or isinstance(raw_action, bool):
            raise BadRequestError("action is required.")
        action = str(raw_action).strip().upper()
        if action not in VALID_DUPLICATE_ACTIONS:
            raise BadRequestError(
                f"action must be one of {sorted(VALID_DUPLICATE_ACTIONS)}."
            )

        raw_primary_id = body.get("primary_instance_id")
        primary_instance_id: int | None = None
        if raw_primary_id is not None and raw_primary_id != "":
            primary_instance_id = _coerce_int(
                raw_primary_id, "primary_instance_id", 1, min_val=1
            )

        card_token = db.hash_card_token(digits, db_path=db_path)
        res = db.resolve_duplicate_instances(
            card_token=card_token,
            primary_instance_id=primary_instance_id,
            action=action,
            db_path=db_path,
        )
        if not res.get("ok"):
            raise NotFoundError("No registered card instances found for this card.")

        duplicate_info = _summarize_card_instances(
            res.get("instances", []),
            action=res.get("action"),
            primary_instance_id=res.get("primary_instance_id"),
        )
        stats = db.get_summary_stats(db_path=db_path)

        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "duplicate_info": duplicate_info,
                "freeze_state": res["freeze_state"],
                "stats": stats,
            },
        )

    def _handle_freeze(self) -> None:
        body = self._read_json_body()
        db_path = self._get_db_path()

        digits = _clean_card_digits(body.get("card_number"), check_luhn=False)
        raw_frozen = body.get("frozen") if "frozen" in body else body.get("is_frozen")
        is_frozen = _coerce_bool(raw_frozen, "frozen", default=True)

        detected_network = ml_engine.detect_network(digits)
        req_network = str(body.get("network") or "").strip()
        network = detected_network if detected_network != "Unknown" else (req_network or "Unknown")

        reason = str(body.get("reason") or "").strip()
        if is_frozen and not reason:
            reason = "Manual security freeze"

        card_token = db.hash_card_token(digits, db_path=db_path)
        masked_pan = db.mask_pan(digits)

        freeze_state = db.set_card_freeze(
            card_token=card_token,
            masked_pan=masked_pan,
            network=network,
            is_frozen=is_frozen,
            reason=reason,
            db_path=db_path,
        )
        stats = db.get_summary_stats(db_path=db_path)

        self._send_json(
            HTTPStatus.OK,
            {
                "freeze_state": freeze_state,
                "masked_pan": masked_pan,
                "network": network,
                "stats": stats,
            },
        )

    def _parse_history_filter(
        self, query: dict[str, list[str]], *, default_limit: int = 50
    ) -> tuple[str, int]:
        raw_level = (query.get("level", ["ALL"])[0] or "ALL").strip().upper()
        if raw_level not in VALID_HISTORY_LEVELS:
            raise BadRequestError(
                f"level must be one of {sorted(VALID_HISTORY_LEVELS)}."
            )

        raw_limit = query.get("limit", [str(default_limit)])[0]
        limit = _coerce_int(raw_limit, "limit", default_limit, min_val=1, max_val=500)
        return raw_level, limit

    def _handle_get_history(self, query: dict[str, list[str]]) -> None:
        db_path = self._get_db_path()
        raw_level, limit = self._parse_history_filter(query, default_limit=50)

        items = db.get_history(limit=limit, level=raw_level, db_path=db_path)
        stats = db.get_summary_stats(db_path=db_path)
        self._send_json(
            HTTPStatus.OK,
            {
                "items": items,
                "stats": stats,
            },
        )

    def _handle_export_history(self, query: dict[str, list[str]]) -> None:
        db_path = self._get_db_path()
        raw_format = (query.get("format", ["csv"])[0] or "csv").strip().lower()
        if raw_format not in VALID_EXPORT_FORMATS:
            raise BadRequestError(
                f"format must be one of {sorted(VALID_EXPORT_FORMATS)}."
            )

        raw_level, limit = self._parse_history_filter(query, default_limit=500)
        items = db.get_history(limit=limit, level=raw_level, db_path=db_path)

        if raw_format == "json":
            self._send_json(
                HTTPStatus.OK,
                {
                    "items": items,
                    "count": len(items),
                    "level": raw_level,
                },
                extra_headers={
                    "Content-Disposition": 'attachment; filename="aegiscard_audit_log.json"'
                },
            )
            return

        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(_CSV_EXPORT_FIELDS)
        for item in items:
            writer.writerow([item.get(field, "") for field in _CSV_EXPORT_FIELDS])

        csv_bytes = buf.getvalue().encode("utf-8")
        self._send_bytes(
            HTTPStatus.OK,
            "text/csv; charset=utf-8",
            csv_bytes,
            is_api=True,
            extra_headers={
                "Content-Disposition": 'attachment; filename="aegiscard_audit_log.csv"'
            },
        )

    def _handle_history_resolve(self) -> None:
        body = self._read_json_body()
        db_path = self._get_db_path()

        if "id" not in body or body["id"] is None:
            raise BadRequestError("id is required.")
        tx_id = _coerce_int(body.get("id"), "id", 0, min_val=1)

        raw_status = body.get("status")
        if raw_status is None or isinstance(raw_status, bool):
            raise BadRequestError("status is required.")
        status = str(raw_status).strip().upper()
        if status not in VALID_RESOLVE_STATUSES:
            raise BadRequestError(
                f"status must be one of {sorted(VALID_RESOLVE_STATUSES)}."
            )

        updated = db.update_transaction_status(tx_id, status, db_path=db_path)
        if not updated:
            raise NotFoundError(f"Transaction {tx_id} was not found.")

        stats = db.get_summary_stats(db_path=db_path)
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "id": tx_id,
                "status": status,
                "stats": stats,
            },
        )

    def _handle_delete_history(self, query: dict[str, list[str]]) -> None:
        db_path = self._get_db_path()

        raw_reset = query.get("reset_freezes", ["false"])[0]
        if raw_reset == "":
            reset_freezes = False
        else:
            reset_freezes = _coerce_bool(raw_reset, "reset_freezes")

        db.clear_history(reset_freezes=reset_freezes, db_path=db_path)
        stats = db.get_summary_stats(db_path=db_path)
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "reset_freezes": reset_freezes,
                "stats": stats,
            },
        )


class FraudThreadingHTTPServerV6(FraudThreadingHTTPServer):
    """IPv6 companion ThreadingHTTPServer so localhost (::1) works alongside 127.0.0.1."""

    address_family = socket.AF_INET6


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    db_path: str | Path | None = None,
) -> FraudThreadingHTTPServer:
    """Initialize DB + ML engine and return a configured ThreadingHTTPServer."""
    db.init_db(db_path=db_path)
    _get_engine()
    return FraudThreadingHTTPServer((host, port), FraudRequestHandler, db_path=db_path)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="AegisCard Pure-Python ML Credit Card Fraud Detection Server"
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host interface to bind (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="TCP port to listen on (default: 8000)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    bind_host = "127.0.0.1" if args.host == "localhost" else args.host
    server = create_server(host=bind_host, port=args.port)
    bound_host, bound_port = server.server_address[:2]

    ipv6_server: FraudThreadingHTTPServerV6 | None = None
    if bind_host == "127.0.0.1":
        try:
            ipv6_server = FraudThreadingHTTPServerV6(
                ("::1", bound_port), FraudRequestHandler, db_path=server.db_path
            )
            t6 = threading.Thread(target=ipv6_server.serve_forever, daemon=True)
            t6.start()
        except OSError:
            ipv6_server = None

    print(
        f"AegisCard Fraud Detection server listening on http://{bound_host}:{bound_port}"
        + (f" and http://[::1]:{bound_port}" if ipv6_server else ""),
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...", flush=True)
    finally:
        server.server_close()
        if ipv6_server is not None:
            ipv6_server.shutdown()
            ipv6_server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
