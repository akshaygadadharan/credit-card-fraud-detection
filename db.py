"""Zero-dependency SQLite3 persistence layer for the Credit Card Fraud Detection System.

Security invariant:
    Raw PAN (card number) and CVV/CVC are NEVER persisted to disk or SQLite.
    Only an HMAC-SHA256 card_token (keyed by a local 32-byte secret) and a
    masked PAN (e.g. '•••• •••• •••• 4242' or Amex '•••• •••••• •1000') are stored.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DB_PATH: Path = Path(__file__).parent / "data" / "fraud_history.db"

_FORBIDDEN_RAW_KEYS = frozenset(
    {"card_number", "pan", "raw_pan", "cvv", "cvc", "security_code"}
)

_HMAC_LOCK = threading.Lock()
_HMAC_KEY_CACHE: dict[str, bytes] = {}
_MEMORY_HMAC_KEY: bytes = secrets.token_bytes(32)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    card_token TEXT NOT NULL,
    card_token_short TEXT NOT NULL,
    masked_pan TEXT NOT NULL,
    network TEXT NOT NULL,
    amount REAL NOT NULL,
    currency TEXT NOT NULL DEFAULT 'USD',
    amount_usd REAL NOT NULL DEFAULT 0.0,
    card_holder_masked TEXT NOT NULL DEFAULT '',
    tx_time TEXT NOT NULL,
    merchant_category TEXT NOT NULL,
    merchant_label TEXT NOT NULL DEFAULT '',
    tx_city TEXT NOT NULL,
    home_city TEXT NOT NULL,
    previous_city TEXT NOT NULL DEFAULT '',
    is_online INTEGER NOT NULL DEFAULT 0,
    hours_since_last REAL NOT NULL DEFAULT 24.0,
    velocity_10m INTEGER NOT NULL DEFAULT 1,
    velocity_1h INTEGER NOT NULL DEFAULT 1,
    geo_distance_km REAL NOT NULL DEFAULT 0.0,
    implied_speed_kmh REAL NOT NULL DEFAULT 0.0,
    is_cross_border INTEGER NOT NULL DEFAULT 0,
    risk_score REAL NOT NULL,
    risk_level TEXT NOT NULL,
    decision TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'APPROVED',
    reason_tags_json TEXT NOT NULL DEFAULT '[]',
    feature_contributions_json TEXT NOT NULL DEFAULT '[]'
);

CREATE INDEX IF NOT EXISTS idx_transactions_token_time
    ON transactions (card_token, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_transactions_risk_level
    ON transactions (risk_level, id DESC);

CREATE TABLE IF NOT EXISTS card_controls (
    card_token TEXT PRIMARY KEY,
    masked_pan TEXT NOT NULL,
    network TEXT NOT NULL DEFAULT 'Unknown',
    is_frozen INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS card_instances (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    card_token TEXT NOT NULL,
    identity_fingerprint TEXT NOT NULL,
    masked_pan TEXT NOT NULL,
    network TEXT NOT NULL DEFAULT 'Unknown',
    card_holder_masked TEXT NOT NULL DEFAULT '',
    expiry_masked TEXT NOT NULL DEFAULT '',
    last_city TEXT NOT NULL DEFAULT '',
    device_label TEXT NOT NULL DEFAULT 'Web Workbench',
    scan_count INTEGER NOT NULL DEFAULT 1,
    trust_state TEXT NOT NULL DEFAULT 'ACTIVE',
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    UNIQUE(card_token, identity_fingerprint)
);

CREATE INDEX IF NOT EXISTS idx_card_instances_token
    ON card_instances (card_token, last_seen DESC);
"""

_MIGRATION_COLUMNS: tuple[tuple[str, str], ...] = (
    ("currency", "TEXT NOT NULL DEFAULT 'USD'"),
    ("amount_usd", "REAL NOT NULL DEFAULT 0.0"),
    ("card_holder_masked", "TEXT NOT NULL DEFAULT ''"),
)


def _resolve_db_path(db_path: str | Path | None = None) -> Path:
    if db_path is None:
        return DB_PATH
    return Path(db_path)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso_utc(value: str) -> datetime | None:
    if not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _clean_digits(digits: str) -> str:
    return "".join(ch for ch in str(digits) if ch.isdigit())


def _get_hmac_secret(db_path: str | Path | None = None) -> bytes:
    if db_path is not None and str(db_path) == ":memory:":
        return _MEMORY_HMAC_KEY

    resolved = _resolve_db_path(db_path)
    key_path = resolved.parent / ".hmac_key"
    cache_key = str(key_path.resolve())

    with _HMAC_LOCK:
        if cache_key in _HMAC_KEY_CACHE:
            return _HMAC_KEY_CACHE[cache_key]

        key_path.parent.mkdir(parents=True, exist_ok=True)
        if key_path.exists():
            raw_hex = key_path.read_text(encoding="utf-8").strip()
            try:
                secret = bytes.fromhex(raw_hex)
                if len(secret) == 32:
                    _HMAC_KEY_CACHE[cache_key] = secret
                    return secret
            except ValueError:
                pass

        new_hex = secrets.token_hex(32)
        key_path.write_text(new_hex, encoding="utf-8")
        secret = bytes.fromhex(new_hex)
        _HMAC_KEY_CACHE[cache_key] = secret
        return secret


def hash_card_token(digits: str, db_path: str | Path | None = None) -> str:
    """Return the HMAC-SHA256 hex digest of normalized numeric PAN digits."""
    clean = _clean_digits(digits)
    if not clean:
        raise ValueError("Card digits cannot be empty when hashing token.")
    secret = _get_hmac_secret(db_path)
    return hmac.new(secret, clean.encode("utf-8"), hashlib.sha256).hexdigest()


def hash_identity_fingerprint(
    card_token: str,
    card_holder: str,
    expiry: str,
    db_path: str | Path | None = None,
) -> str:
    """Return an HMAC-SHA256 fingerprint binding a card_token to holder name + expiry."""
    norm_holder = " ".join(str(card_holder or "").upper().split())
    norm_expiry = str(expiry or "").strip()
    payload = f"{card_token}|{norm_holder}|{norm_expiry}".encode("utf-8")
    secret = _get_hmac_secret(db_path)
    return hmac.new(secret, payload, hashlib.sha256).hexdigest()


def mask_expiry(expiry: str) -> str:
    """Mask expiry month while retaining year suffix (e.g. '08/29' -> '••/29')."""
    text = str(expiry or "").strip()
    if not text:
        return "••/••"
    if "/" in text:
        _, yy = text.split("/", 1)
        yy_clean = "".join(ch for ch in yy if ch.isdigit())
        if len(yy_clean) >= 2:
            return f"••/{yy_clean[-2:]}"
        return "••/••"
    digits = _clean_digits(text)
    if len(digits) >= 4:
        return f"••/{digits[2:4]}"
    return "••/••"


def mask_pan(digits: str) -> str:
    """Return a masked PAN string preserving only the last 4 digits.

    - 15-digit Amex: '•••• •••••• •1000'
    - 16-digit Visa/Mastercard/RuPay: '•••• •••• •••• 4242'
    """
    clean = _clean_digits(digits)
    if len(clean) < 4:
        return "••••"
    last4 = clean[-4:]
    if len(clean) == 15:
        return f"•••• •••••• •{last4}"
    if len(clean) == 16:
        return f"•••• •••• •••• {last4}"
    prefix_len = len(clean) - 4
    return f"{'•' * prefix_len} {last4}"


def mask_card_holder(name: str) -> str:
    """Return a privacy-masked cardholder name preserving only initials."""
    parts = [part.strip() for part in str(name or "").split() if part.strip()]
    if not parts:
        return ""
    masked_parts = []
    for part in parts:
        if len(part) <= 1:
            masked_parts.append(part + "***")
        else:
            masked_parts.append(part[0] + "***")
    return " ".join(masked_parts)


def _ensure_migrations(conn: sqlite3.Connection) -> None:
    existing_cols = {
        row[1] for row in conn.execute("PRAGMA table_info(transactions)").fetchall()
    }
    for col_name, col_def in _MIGRATION_COLUMNS:
        if col_name not in existing_cols:
            conn.execute(f"ALTER TABLE transactions ADD COLUMN {col_name} {col_def}")


def _connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    resolved = _resolve_db_path(db_path)
    is_memory = str(resolved) == ":memory:"
    if not is_memory:
        resolved.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(resolved), timeout=10.0)
    conn.row_factory = sqlite3.Row
    if not is_memory:
        conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.executescript(_SCHEMA_SQL)
    _ensure_migrations(conn)
    return conn


def init_db(db_path: str | Path | None = None) -> Path:
    """Initialize SQLite3 tables, indexes, and schema migrations."""
    resolved = _resolve_db_path(db_path)
    conn = _connect(resolved)
    try:
        conn.commit()
    finally:
        conn.close()
    return resolved


def get_card_freeze_state(
    card_token: str, db_path: str | Path | None = None
) -> dict[str, Any]:
    """Return current freeze state for an HMAC-SHA256 card_token."""
    conn = _connect(db_path)
    try:
        row = conn.execute(
            """
            SELECT card_token, masked_pan, network, is_frozen, reason, updated_at
            FROM card_controls
            WHERE card_token = ?
            """,
            (card_token,),
        ).fetchone()
    finally:
        conn.close()

    if row is None:
        return {
            "card_token": card_token,
            "card_token_short": card_token[:12],
            "masked_pan": "",
            "network": "",
            "is_frozen": False,
            "reason": "",
            "updated_at": None,
        }

    return {
        "card_token": row["card_token"],
        "card_token_short": row["card_token"][:12],
        "masked_pan": row["masked_pan"],
        "network": row["network"],
        "is_frozen": bool(row["is_frozen"]),
        "reason": row["reason"] or "",
        "updated_at": row["updated_at"],
    }


def set_card_freeze(
    card_token: str,
    masked_pan: str,
    network: str,
    is_frozen: bool,
    reason: str = "",
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Persist card freeze/unfreeze state and return the updated freeze state."""
    now = _utc_now_iso()
    frozen_int = 1 if is_frozen else 0
    clean_reason = (reason or "").strip()
    if not is_frozen and not clean_reason:
        clean_reason = "Unfrozen by analyst"

    conn = _connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO card_controls (card_token, masked_pan, network, is_frozen, reason, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(card_token) DO UPDATE SET
                masked_pan = excluded.masked_pan,
                network = excluded.network,
                is_frozen = excluded.is_frozen,
                reason = excluded.reason,
                updated_at = excluded.updated_at
            """,
            (
                card_token,
                masked_pan,
                network or "Unknown",
                frozen_int,
                clean_reason,
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return get_card_freeze_state(card_token, db_path=db_path)


def count_recent_transactions(
    card_token: str, minutes: int, db_path: str | Path | None = None
) -> int:
    """Count logged transactions for card_token within the last `minutes` minutes."""
    if minutes <= 0:
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT created_at
            FROM transactions
            WHERE card_token = ?
            ORDER BY id DESC
            LIMIT 250
            """,
            (card_token,),
        ).fetchall()
    finally:
        conn.close()

    count = 0
    for row in rows:
        dt = _parse_iso_utc(row["created_at"])
        if dt is not None and dt >= cutoff:
            count += 1
    return count


def _row_to_transaction(row: sqlite3.Row) -> dict[str, Any]:
    try:
        reason_tags = json.loads(row["reason_tags_json"] or "[]")
    except json.JSONDecodeError:
        reason_tags = []

    try:
        feature_contributions = json.loads(row["feature_contributions_json"] or "[]")
    except json.JSONDecodeError:
        feature_contributions = []

    row_keys = set(row.keys())
    amount_val = float(row["amount"])
    currency_val = str(row["currency"]) if "currency" in row_keys and row["currency"] else "USD"
    amount_usd_val = (
        float(row["amount_usd"])
        if "amount_usd" in row_keys and float(row["amount_usd"]) > 0.0
        else amount_val
    )
    holder_masked = str(row["card_holder_masked"]) if "card_holder_masked" in row_keys else ""

    item: dict[str, Any] = {
        "id": int(row["id"]),
        "created_at": row["created_at"],
        "card_token": row["card_token"],
        "card_token_short": row["card_token_short"],
        "masked_pan": row["masked_pan"],
        "network": row["network"],
        "amount": amount_val,
        "currency": currency_val,
        "amount_usd": round(amount_usd_val, 2),
        "card_holder_masked": holder_masked,
        "tx_time": row["tx_time"],
        "merchant_category": row["merchant_category"],
        "merchant_label": row["merchant_label"],
        "tx_city": row["tx_city"],
        "home_city": row["home_city"],
        "previous_city": row["previous_city"],
        "is_online": bool(row["is_online"]),
        "hours_since_last": float(row["hours_since_last"]),
        "velocity_10m": int(row["velocity_10m"]),
        "velocity_1h": int(row["velocity_1h"]),
        "geo_distance_km": float(row["geo_distance_km"]),
        "implied_speed_kmh": float(row["implied_speed_kmh"]),
        "is_cross_border": bool(row["is_cross_border"]),
        "risk_score": float(row["risk_score"]),
        "risk_level": row["risk_level"],
        "decision": row["decision"],
        "status": row["status"],
        "reason_tags": reason_tags,
        "feature_contributions": feature_contributions,
    }
    if "card_is_frozen" in row_keys:
        item["is_frozen"] = bool(row["card_is_frozen"])
    return item


def get_transaction_by_id(
    tx_id: int, db_path: str | Path | None = None
) -> dict[str, Any] | None:
    """Return a single transaction by its primary key ID, or None."""
    conn = _connect(db_path)
    try:
        row = conn.execute(
            """
            SELECT t.*, COALESCE(c.is_frozen, 0) AS card_is_frozen
            FROM transactions t
            LEFT JOIN card_controls c ON c.card_token = t.card_token
            WHERE t.id = ?
            """,
            (int(tx_id),),
        ).fetchone()
    finally:
        conn.close()

    if row is None:
        return None
    return _row_to_transaction(row)


def get_last_transaction(
    card_token: str, db_path: str | Path | None = None
) -> dict[str, Any] | None:
    """Return the most recent logged transaction for card_token, or None."""
    conn = _connect(db_path)
    try:
        row = conn.execute(
            """
            SELECT t.*, COALESCE(c.is_frozen, 0) AS card_is_frozen
            FROM transactions t
            LEFT JOIN card_controls c ON c.card_token = t.card_token
            WHERE t.card_token = ?
            ORDER BY t.id DESC
            LIMIT 1
            """,
            (card_token,),
        ).fetchone()
    finally:
        conn.close()

    if row is None:
        return None
    return _row_to_transaction(row)


def get_card_profile(
    card_token: str, db_path: str | Path | None = None
) -> dict[str, Any]:
    """Return behavioral spend and analyst resolution profile for a card_token."""
    conn = _connect(db_path)
    try:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS tx_count,
                COALESCE(AVG(CASE WHEN amount_usd > 0 THEN amount_usd ELSE amount END), 0.0) AS avg_amount_usd,
                COALESCE(SUM(CASE WHEN status = 'CLEARED' THEN 1 ELSE 0 END), 0) AS cleared_count,
                COALESCE(SUM(CASE WHEN status = 'CONFIRMED_FRAUD' THEN 1 ELSE 0 END), 0) AS confirmed_fraud_count
            FROM transactions
            WHERE card_token = ?
            """,
            (card_token,),
        ).fetchone()
    finally:
        conn.close()

    freeze_state = get_card_freeze_state(card_token, db_path=db_path)
    last_tx = get_last_transaction(card_token, db_path=db_path)

    return {
        "card_token": card_token,
        "tx_count": int(row["tx_count"]),
        "avg_amount_usd": round(float(row["avg_amount_usd"]), 2),
        "cleared_count": int(row["cleared_count"]),
        "confirmed_fraud_count": int(row["confirmed_fraud_count"]),
        "freeze_state": freeze_state,
        "last_tx": last_tx,
    }


def _default_status_for_decision(decision: str) -> str:
    mapping = {
        "APPROVE": "APPROVED",
        "CHALLENGE": "CHALLENGED",
        "BLOCK_AND_FREEZE": "FROZEN",
    }
    return mapping.get((decision or "").upper(), "APPROVED")


def log_transaction(
    record: dict[str, Any], db_path: str | Path | None = None
) -> int:
    """Persist an evaluated transaction record (masked PAN + HMAC token only) and return its row id."""
    safe = {k: v for k, v in record.items() if k not in _FORBIDDEN_RAW_KEYS}

    card_token = str(safe.get("card_token", "")).strip()
    if not card_token:
        raise ValueError("record must include a non-empty 'card_token'.")

    card_token_short = str(safe.get("card_token_short") or card_token[:12])
    masked_pan = str(safe.get("masked_pan", "••••"))
    network = str(safe.get("network", "Unknown"))
    created_at = str(safe.get("created_at") or _utc_now_iso())

    amount = float(safe.get("amount", 0.0))
    currency = str(safe.get("currency") or "USD").strip().upper()
    amount_usd = float(safe.get("amount_usd", amount if currency == "USD" else 0.0))
    if amount_usd <= 0.0 and amount > 0.0 and currency == "USD":
        amount_usd = amount

    card_holder_masked = str(safe.get("card_holder_masked") or "").strip()
    if not card_holder_masked and safe.get("card_holder"):
        card_holder_masked = mask_card_holder(str(safe.get("card_holder")))

    tx_time = str(safe.get("tx_time", "12:00"))
    merchant_category = str(safe.get("merchant_category", "online_retail"))
    merchant_label = str(safe.get("merchant_label", merchant_category))
    tx_city = str(safe.get("tx_city", "mumbai"))
    home_city = str(safe.get("home_city", tx_city))
    previous_city = str(safe.get("previous_city", home_city))
    is_online = 1 if safe.get("is_online") else 0
    hours_since_last = float(safe.get("hours_since_last", 24.0))
    velocity_10m = int(safe.get("velocity_10m", 1))
    velocity_1h = int(safe.get("velocity_1h", max(velocity_10m, 1)))
    geo_distance_km = float(safe.get("geo_distance_km", 0.0))
    implied_speed_kmh = float(safe.get("implied_speed_kmh", 0.0))
    is_cross_border = 1 if safe.get("is_cross_border") else 0
    risk_score = float(safe.get("risk_score", 0.0))
    risk_level = str(safe.get("risk_level", "LOW")).upper()
    decision = str(safe.get("decision", "APPROVE")).upper()
    status = str(safe.get("status") or _default_status_for_decision(decision)).upper()

    reason_tags = safe.get("reason_tags")
    if isinstance(reason_tags, str):
        reason_tags_json = reason_tags
    else:
        reason_tags_json = json.dumps(reason_tags or [])

    feature_contributions = safe.get("feature_contributions")
    if isinstance(feature_contributions, str):
        feature_contributions_json = feature_contributions
    else:
        feature_contributions_json = json.dumps(feature_contributions or [])

    conn = _connect(db_path)
    try:
        cursor = conn.execute(
            """
            INSERT INTO transactions (
                created_at, card_token, card_token_short, masked_pan, network,
                amount, currency, amount_usd, card_holder_masked,
                tx_time, merchant_category, merchant_label,
                tx_city, home_city, previous_city, is_online,
                hours_since_last, velocity_10m, velocity_1h,
                geo_distance_km, implied_speed_kmh, is_cross_border,
                risk_score, risk_level, decision, status,
                reason_tags_json, feature_contributions_json
            ) VALUES (
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?
            )
            """,
            (
                created_at,
                card_token,
                card_token_short,
                masked_pan,
                network,
                amount,
                currency,
                round(amount_usd, 2),
                card_holder_masked,
                tx_time,
                merchant_category,
                merchant_label,
                tx_city,
                home_city,
                previous_city,
                is_online,
                hours_since_last,
                velocity_10m,
                velocity_1h,
                geo_distance_km,
                implied_speed_kmh,
                is_cross_border,
                risk_score,
                risk_level,
                decision,
                status,
                reason_tags_json,
                feature_contributions_json,
            ),
        )
        conn.commit()
        return int(cursor.lastrowid)
    finally:
        conn.close()


def get_history(
    limit: int = 50,
    level: str | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Fetch recent audit history items filtered optionally by risk level or FROZEN."""
    safe_limit = max(1, min(int(limit), 500))
    normalized_level = (level or "ALL").strip().upper()

    conn = _connect(db_path)
    try:
        base_select = """
            SELECT t.*, COALESCE(c.is_frozen, 0) AS card_is_frozen
            FROM transactions t
            LEFT JOIN card_controls c ON c.card_token = t.card_token
        """
        if normalized_level in ("", "ALL"):
            rows = conn.execute(
                base_select + " ORDER BY t.id DESC LIMIT ?",
                (safe_limit,),
            ).fetchall()
        elif normalized_level == "FROZEN":
            rows = conn.execute(
                base_select
                + """
                WHERE t.status = 'FROZEN'
                   OR t.decision = 'BLOCK_AND_FREEZE'
                   OR COALESCE(c.is_frozen, 0) = 1
                ORDER BY t.id DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
        else:
            rows = conn.execute(
                base_select
                + """
                WHERE t.risk_level = ?
                ORDER BY t.id DESC
                LIMIT ?
                """,
                (normalized_level, safe_limit),
            ).fetchall()
    finally:
        conn.close()

    return [_row_to_transaction(row) for row in rows]


def update_transaction_status(
    tx_id: int, status: str, db_path: str | Path | None = None
) -> bool:
    """Update resolution status of a logged transaction ('CLEARED', 'CONFIRMED_FRAUD', 'FROZEN', etc.)."""
    clean_status = (status or "").strip().upper()
    if not clean_status:
        raise ValueError("status cannot be empty.")

    conn = _connect(db_path)
    try:
        cursor = conn.execute(
            "UPDATE transactions SET status = ? WHERE id = ?",
            (clean_status, int(tx_id)),
        )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def _row_to_card_instance(
    row: sqlite3.Row, current_fingerprint: str | None = None
) -> dict[str, Any]:
    fp = str(row["identity_fingerprint"])
    return {
        "id": int(row["id"]),
        "card_token": str(row["card_token"]),
        "identity_fingerprint": fp,
        "identity_short": fp[:12],
        "masked_pan": str(row["masked_pan"]),
        "network": str(row["network"]),
        "card_holder_masked": str(row["card_holder_masked"]),
        "expiry_masked": str(row["expiry_masked"]),
        "last_city": str(row["last_city"]),
        "device_label": str(row["device_label"]),
        "scan_count": int(row["scan_count"]),
        "trust_state": str(row["trust_state"]),
        "first_seen": str(row["first_seen"]),
        "last_seen": str(row["last_seen"]),
        "is_current": (fp == current_fingerprint) if current_fingerprint else False,
    }


def get_card_instances(
    card_token: str, db_path: str | Path | None = None
) -> list[dict[str, Any]]:
    """Return all registered card identity instances sharing a card_token."""
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT *
            FROM card_instances
            WHERE card_token = ?
            ORDER BY id ASC
            """,
            (card_token,),
        ).fetchall()
    finally:
        conn.close()
    return [_row_to_card_instance(row) for row in rows]


def register_and_check_card_instance(
    card_token: str,
    identity_fingerprint: str,
    masked_pan: str,
    network: str,
    card_holder_masked: str,
    expiry_masked: str,
    tx_city: str,
    device_label: str = "Web Workbench",
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Upsert a card identity instance and detect duplicate/cloned PAN usage."""
    now = _utc_now_iso()
    clean_city = str(tx_city or "").strip()
    clean_device = str(device_label or "Web Workbench").strip() or "Web Workbench"

    conn = _connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO card_instances (
                card_token, identity_fingerprint, masked_pan, network,
                card_holder_masked, expiry_masked, last_city, device_label,
                scan_count, trust_state, first_seen, last_seen
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 'ACTIVE', ?, ?)
            ON CONFLICT(card_token, identity_fingerprint) DO UPDATE SET
                masked_pan = excluded.masked_pan,
                network = excluded.network,
                card_holder_masked = COALESCE(NULLIF(excluded.card_holder_masked, ''), card_instances.card_holder_masked),
                expiry_masked = COALESCE(NULLIF(excluded.expiry_masked, ''), card_instances.expiry_masked),
                last_city = COALESCE(NULLIF(excluded.last_city, ''), card_instances.last_city),
                device_label = excluded.device_label,
                scan_count = card_instances.scan_count + 1,
                last_seen = excluded.last_seen
            """,
            (
                card_token,
                identity_fingerprint,
                masked_pan,
                network or "Unknown",
                card_holder_masked,
                expiry_masked,
                clean_city,
                clean_device,
                now,
                now,
            ),
        )
        conn.commit()
        rows = conn.execute(
            """
            SELECT *
            FROM card_instances
            WHERE card_token = ?
            ORDER BY id ASC
            """,
            (card_token,),
        ).fetchall()
    finally:
        conn.close()

    all_instances = [
        _row_to_card_instance(row, current_fingerprint=identity_fingerprint)
        for row in rows
    ]
    current = next(
        (inst for inst in all_instances if inst["is_current"]),
        all_instances[0],
    )
    other_instances = [inst for inst in all_instances if inst["id"] != current["id"]]
    total_instances = len(all_instances)
    duplicate_detected = total_instances > 1
    current_trust_state = current["trust_state"]

    authorized_joint = (
        duplicate_detected
        and current_trust_state == "AUTHORIZED_JOINT"
        and all(inst["trust_state"] == "AUTHORIZED_JOINT" for inst in all_instances)
    )
    revoked_clone_blocked = current_trust_state == "REVOKED_CLONE"

    if not duplicate_detected or authorized_joint:
        identity_mismatch = False
    elif revoked_clone_blocked:
        identity_mismatch = True
    elif current_trust_state == "TRUSTED_PRIMARY":
        identity_mismatch = any(
            inst["trust_state"] == "ACTIVE" for inst in other_instances
        )
    else:
        identity_mismatch = True

    return {
        "current_instance_id": current["id"],
        "current_trust_state": current_trust_state,
        "total_instances": total_instances,
        "other_instances": other_instances,
        "all_instances": all_instances,
        "duplicate_detected": duplicate_detected,
        "identity_mismatch": identity_mismatch,
        "authorized_joint": authorized_joint,
        "revoked_clone_blocked": revoked_clone_blocked,
    }


def resolve_duplicate_instances(
    card_token: str,
    primary_instance_id: int | None,
    action: str,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Resolve duplicate card instances ('REVOKE_CLONES' | 'AUTHORIZE_JOINT' | 'FREEZE_ALL')."""
    clean_action = str(action or "").strip().upper()
    if clean_action not in ("REVOKE_CLONES", "AUTHORIZE_JOINT", "FREEZE_ALL"):
        raise ValueError(
            "action must be one of 'REVOKE_CLONES', 'AUTHORIZE_JOINT', 'FREEZE_ALL'."
        )

    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM card_instances WHERE card_token = ? ORDER BY id ASC",
            (card_token,),
        ).fetchall()
        if not rows:
            return {
                "ok": False,
                "action": clean_action,
                "card_token": card_token,
                "primary_instance_id": primary_instance_id,
                "instances": [],
                "freeze_state": get_card_freeze_state(card_token, db_path=db_path),
            }

        target_primary_id = (
            int(primary_instance_id)
            if primary_instance_id is not None
            else int(rows[0]["id"])
        )
        masked_pan = str(rows[0]["masked_pan"])
        network = str(rows[0]["network"])

        if clean_action == "REVOKE_CLONES":
            conn.execute(
                "UPDATE card_instances SET trust_state = 'TRUSTED_PRIMARY' WHERE card_token = ? AND id = ?",
                (card_token, target_primary_id),
            )
            conn.execute(
                "UPDATE card_instances SET trust_state = 'REVOKED_CLONE' WHERE card_token = ? AND id != ?",
                (card_token, target_primary_id),
            )
        elif clean_action == "AUTHORIZE_JOINT":
            conn.execute(
                "UPDATE card_instances SET trust_state = 'AUTHORIZED_JOINT' WHERE card_token = ?",
                (card_token,),
            )
        elif clean_action == "FREEZE_ALL":
            conn.execute(
                "UPDATE card_instances SET trust_state = 'REVOKED_CLONE' WHERE card_token = ?",
                (card_token,),
            )
        conn.commit()
    finally:
        conn.close()

    if clean_action == "FREEZE_ALL":
        freeze_state = set_card_freeze(
            card_token=card_token,
            masked_pan=masked_pan,
            network=network,
            is_frozen=True,
            reason="Duplicate / cloned PAN freeze-all security action",
            db_path=db_path,
        )
    else:
        freeze_state = get_card_freeze_state(card_token, db_path=db_path)

    return {
        "ok": True,
        "action": clean_action,
        "card_token": card_token,
        "primary_instance_id": target_primary_id,
        "instances": get_card_instances(card_token, db_path=db_path),
        "freeze_state": freeze_state,
    }


def clear_history(
    reset_freezes: bool = False,
    db_path: str | Path | None = None,
    reset_instances: bool | None = None,
) -> None:
    """Delete all transaction history rows and optionally clear card freezes and instances."""
    should_clear_instances = reset_freezes if reset_instances is None else bool(reset_instances)
    conn = _connect(db_path)
    try:
        conn.execute("DELETE FROM transactions")
        if reset_freezes:
            conn.execute("DELETE FROM card_controls")
        if should_clear_instances:
            conn.execute("DELETE FROM card_instances")
        conn.commit()
    finally:
        conn.close()


def get_summary_stats(db_path: str | Path | None = None) -> dict[str, Any]:
    """Compute aggregate KPI metrics across transactions and card_controls."""
    conn = _connect(db_path)
    try:
        tx_row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_transactions,
                COALESCE(SUM(CASE WHEN risk_level = 'HIGH' THEN 1 ELSE 0 END), 0) AS high_risk_count,
                COALESCE(SUM(CASE WHEN risk_level = 'MEDIUM' THEN 1 ELSE 0 END), 0) AS medium_risk_count,
                COALESCE(SUM(CASE WHEN risk_level = 'LOW' THEN 1 ELSE 0 END), 0) AS low_risk_count,
                COALESCE(SUM(CASE
                    WHEN (risk_level IN ('HIGH', 'MEDIUM') OR status = 'CONFIRMED_FRAUD')
                         AND status != 'CLEARED'
                    THEN 1 ELSE 0 END), 0) AS flagged_count,
                COALESCE(AVG(risk_score), 0.0) AS avg_risk_score
            FROM transactions
            """
        ).fetchone()
        freeze_row = conn.execute(
            "SELECT COUNT(*) AS frozen_cards FROM card_controls WHERE is_frozen = 1"
        ).fetchone()
    finally:
        conn.close()

    return {
        "total_transactions": int(tx_row["total_transactions"]),
        "high_risk_count": int(tx_row["high_risk_count"]),
        "medium_risk_count": int(tx_row["medium_risk_count"]),
        "low_risk_count": int(tx_row["low_risk_count"]),
        "flagged_count": int(tx_row["flagged_count"]),
        "frozen_cards": int(freeze_row["frozen_cards"]),
        "avg_risk_score": round(float(tx_row["avg_risk_score"]), 1),
    }
