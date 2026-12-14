"""Comprehensive backend unit, persistence, API integration, and UI contract tests."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import db  # noqa: E402
import ml_engine  # noqa: E402
import server  # noqa: E402


class TestMLModelAndCalibration(unittest.TestCase):
    """Verify pure-Python ML training, holdout metrics, calibration, currency, and BIN/Luhn."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = ml_engine.FraudMLEngine(use_cache=False)

    def test_model_training_and_holdout_metadata(self) -> None:
        info = self.engine.get_model_info()
        self.assertEqual(info["dataset_size"], 4500)
        self.assertGreaterEqual(info["train_accuracy"], 0.80)
        self.assertGreaterEqual(info["validation_roc_auc"], 0.85)
        self.assertGreaterEqual(info["validation_accuracy"], 0.85)
        self.assertIn("validation_precision", info)
        self.assertIn("validation_recall", info)
        self.assertIn("validation_f1", info)
        self.assertEqual(info["blend_weights"]["logistic_regression"], 0.70)
        self.assertEqual(info["blend_weights"]["nonlinear_interaction"], 0.30)
        self.assertEqual(len(self.engine.weights), 12)

    def test_sample_scenarios_calibration_and_luhn(self) -> None:
        expected_bands = {
            "safe": (0.0, 35.0, "LOW", "APPROVE"),
            "borderline": (35.0, 70.0, "MEDIUM", "CHALLENGE"),
            "mastercard_travel": (35.0, 70.0, "MEDIUM", "CHALLENGE"),
            "suspicious": (70.0, 100.0, "HIGH", "BLOCK_AND_FREEZE"),
        }
        for key, (low, high, level, decision) in expected_bands.items():
            scenario = ml_engine.SAMPLE_SCENARIOS[key]
            self.assertTrue(
                ml_engine.luhn_check(scenario["card_number"]),
                f"Scenario {key} card failed Luhn",
            )
            self.assertEqual(
                ml_engine.detect_network(scenario["card_number"]),
                scenario["network"],
                f"Scenario {key} network mismatch",
            )
            result = self.engine.predict(scenario)
            self.assertGreaterEqual(result["risk_score"], low, f"{key} score too low")
            self.assertLess(result["risk_score"], high, f"{key} score too high")
            self.assertEqual(result["risk_level"], level)
            self.assertEqual(result["decision"], decision)
            self.assertEqual(result["currency"], scenario.get("currency", "USD"))
            self.assertGreater(result["amount_usd"], 0.0)
            self.assertTrue(result["reason_tags"])
            self.assertEqual(len(result["feature_contributions"]), 12)

    def test_test_cards_and_bin_detection_all_networks(self) -> None:
        for net, card in ml_engine.TEST_CARDS.items():
            self.assertTrue(ml_engine.luhn_check(card["card_number"]))
            self.assertEqual(ml_engine.detect_network(card["card_number"]), net)

        valid_cards = {
            "4532015112830366": "Visa",
            "5425233430109903": "Mastercard",
            "2221000000000009": "Mastercard",
            "6521501234567893": "RuPay",
            "6070931234567897": "RuPay",
            "8100000000000002": "RuPay",
            "378282246310005": "Amex",
            "340000000000009": "Amex",
        }
        for pan, expected_net in valid_cards.items():
            self.assertTrue(ml_engine.luhn_check(pan), f"Expected valid Luhn for {pan}")
            self.assertEqual(ml_engine.detect_network(pan), expected_net)

        for bad in ("4532015112830367", "123456", "4111111111111112", ""):
            self.assertFalse(ml_engine.luhn_check(bad), f"Expected invalid Luhn for {bad}")

    def test_currency_normalization_and_cardholder_feedback(self) -> None:
        inr_res = self.engine.predict(
            {
                "amount": 47000.0,
                "currency": "INR",
                "tx_time": "14:00",
                "merchant_category": "electronics",
                "tx_city": "mumbai",
                "home_city": "mumbai",
            }
        )
        self.assertEqual(inr_res["currency"], "INR")
        self.assertAlmostEqual(inr_res["amount_usd"], round(47000.0 * 0.0119, 2), places=2)
        tag_details = " ".join(t["detail"] for t in inr_res["reason_tags"])
        self.assertIn("₹", tag_details)

        baseline_input = {
            "amount": 320.0,
            "currency": "EUR",
            "tx_time": "15:00",
            "merchant_category": "travel",
            "tx_city": "paris",
            "home_city": "london",
            "is_online": True,
        }
        prior_fraud = self.engine.predict(
            dict(baseline_input, card_tx_count=3, card_avg_amount_usd=100.0, confirmed_fraud_count=1)
        )
        trusted = self.engine.predict(
            dict(baseline_input, card_tx_count=4, card_avg_amount_usd=350.0, cleared_count=3)
        )
        self.assertGreater(prior_fraud["risk_score"], trusted["risk_score"])
        self.assertIn("PRIOR_CONFIRMED_FRAUD", {t["code"] for t in prior_fraud["reason_tags"]})
        self.assertIn("ANALYST_TRUST_HISTORY", {t["code"] for t in trusted["reason_tags"]})

    def test_demo_card_and_duplicate_clone_scoring(self) -> None:
        self.assertTrue(ml_engine.luhn_check(ml_engine.DEMO_CARD["card_number"]))
        orig = ml_engine.DUPLICATE_DEMO_PAIR["original"]
        clone = ml_engine.DUPLICATE_DEMO_PAIR["clone"]
        self.assertEqual(orig["card_number"], clone["card_number"])
        self.assertNotEqual(orig["card_holder"], clone["card_holder"])
        self.assertNotEqual(orig["tx_city"], clone["tx_city"])

        base = {
            "amount": 120.0,
            "currency": "USD",
            "tx_time": "14:00",
            "merchant_category": "online_retail",
            "tx_city": "london",
            "home_city": "london",
            "is_online": True,
        }
        clean_res = self.engine.predict(base)
        clone_res = self.engine.predict(
            dict(base, duplicate_pan_count=2, identity_mismatch=True, authorized_joint=False)
        )
        joint_res = self.engine.predict(
            dict(base, duplicate_pan_count=2, identity_mismatch=False, authorized_joint=True)
        )
        self.assertGreater(clone_res["risk_score"], clean_res["risk_score"] + 25.0)
        self.assertEqual(clone_res["reason_tags"][0]["code"], "DUPLICATE_PAN_CLONE")
        self.assertIn("AUTHORIZED_JOINT_CARD", {t["code"] for t in joint_res["reason_tags"]})
        self.assertLess(joint_res["risk_score"], clone_res["risk_score"])

    def test_explainability_payload_contract(self) -> None:
        result = self.engine.predict(ml_engine.SAMPLE_SCENARIOS["suspicious"])
        for tag in result["reason_tags"]:
            self.assertIn("code", tag)
            self.assertIn("label", tag)
            self.assertIn(tag["polarity"], ("risk", "trust"))
            self.assertIn(tag["impact"], ("low", "medium", "high"))
            self.assertTrue(tag["detail"])

        contribs = result["feature_contributions"]
        abs_vals = [abs(item["contribution"]) for item in contribs]
        self.assertEqual(abs_vals, sorted(abs_vals, reverse=True))


class TestGeoAndVelocity(unittest.TestCase):
    """Verify Haversine distance, impossible travel, and velocity impacts."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = ml_engine.FraudMLEngine(use_cache=True)

    def test_haversine_distances_and_city_aliases(self) -> None:
        self.assertEqual(ml_engine.haversine_km("mumbai", "mumbai"), 0.0)
        mumbai_london = ml_engine.haversine_km("mumbai", "london")
        self.assertTrue(7100.0 <= mumbai_london <= 7300.0, f"Unexpected distance {mumbai_london}")
        ny_london = ml_engine.haversine_km("New York", "London")
        self.assertTrue(5500.0 <= ny_london <= 5650.0, f"Unexpected distance {ny_london}")
        self.assertEqual(
            ml_engine.haversine_km("New Delhi", "mumbai"),
            ml_engine.haversine_km("delhi", "mumbai"),
        )

    def test_impossible_travel_increases_risk(self) -> None:
        base = {
            "amount": 250.0,
            "tx_time": "14:00",
            "merchant_category": "online_retail",
            "tx_city": "mumbai",
            "home_city": "mumbai",
            "hours_since_last": 0.2,
            "velocity_10m": 1,
            "velocity_1h": 1,
            "is_online": True,
        }
        local_res = self.engine.predict(base)
        far_res = self.engine.predict(dict(base, tx_city="london"))

        self.assertTrue(far_res["is_cross_border"])
        self.assertGreater(far_res["geo_distance_km"], 7000.0)
        self.assertGreater(far_res["implied_speed_kmh"], 900.0)
        self.assertGreater(far_res["risk_score"], local_res["risk_score"] + 20.0)
        self.assertIn("IMPOSSIBLE_TRAVEL", {t["code"] for t in far_res["reason_tags"]})

    def test_velocity_burst_increases_risk(self) -> None:
        calm = {
            "amount": 180.0,
            "tx_time": "15:00",
            "merchant_category": "electronics",
            "tx_city": "mumbai",
            "home_city": "mumbai",
            "hours_since_last": 12.0,
            "velocity_10m": 1,
            "velocity_1h": 1,
            "is_online": True,
        }
        burst = dict(calm, velocity_10m=5, velocity_1h=8, hours_since_last=0.1)
        calm_res = self.engine.predict(calm)
        burst_res = self.engine.predict(burst)

        self.assertGreater(burst_res["risk_score"], calm_res["risk_score"] + 25.0)
        self.assertIn("HIGH_VELOCITY", {t["code"] for t in burst_res["reason_tags"]})


class TestSQLitePersistence(unittest.TestCase):
    """Verify SQLite3 schema, HMAC tokenization, migrations, zero-PAN/CVV invariant, and profiles."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_fraud.db"
        db.init_db(self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_masking_and_hmac_token_hashing(self) -> None:
        visa_digits = "4532015112830366"
        amex_digits = "378282246310005"
        self.assertEqual(db.mask_pan(visa_digits), "•••• •••• •••• 0366")
        self.assertEqual(db.mask_pan(amex_digits), "•••• •••••• •0005")
        self.assertEqual(db.mask_card_holder("AARAV MEHTA"), "A*** M***")

        tok1 = db.hash_card_token("4532-0151-1283-0366", db_path=self.db_path)
        tok2 = db.hash_card_token(visa_digits, db_path=self.db_path)
        self.assertEqual(tok1, tok2)
        self.assertEqual(len(tok1), 64)

        hmac_key_file = self.db_path.parent / ".hmac_key"
        self.assertTrue(hmac_key_file.exists())
        self.assertEqual(len(hmac_key_file.read_text(encoding="utf-8").strip()), 64)

        plain_sha256 = hashlib.sha256(visa_digits.encode("utf-8")).hexdigest()
        self.assertNotEqual(tok1, plain_sha256)

        with tempfile.TemporaryDirectory() as other_dir:
            other_db = Path(other_dir) / "other.db"
            other_tok = db.hash_card_token(visa_digits, db_path=other_db)
            self.assertNotEqual(tok1, other_tok)

    def test_safe_alter_table_migration(self) -> None:
        with tempfile.TemporaryDirectory() as mig_dir:
            legacy_db = Path(mig_dir) / "legacy_v1.db"
            conn = sqlite3.connect(str(legacy_db))
            conn.execute(
                """
                CREATE TABLE transactions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    card_token TEXT NOT NULL,
                    card_token_short TEXT NOT NULL,
                    masked_pan TEXT NOT NULL,
                    network TEXT NOT NULL,
                    amount REAL NOT NULL,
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
                )
                """
            )
            conn.commit()
            conn.close()

            db.init_db(legacy_db)
            conn2 = sqlite3.connect(str(legacy_db))
            cols = {row[1] for row in conn2.execute("PRAGMA table_info(transactions)").fetchall()}
            conn2.close()
            self.assertTrue({"currency", "amount_usd", "card_holder_masked"}.issubset(cols))

    def test_zero_pan_cvv_and_holder_persistence_invariant(self) -> None:
        raw_pan = "4532015112830366"
        raw_cvv = "947"
        raw_holder = "AARAV MEHTA"
        token = db.hash_card_token(raw_pan, db_path=self.db_path)
        masked = db.mask_pan(raw_pan)
        masked_holder = db.mask_card_holder(raw_holder)

        tx_id = db.log_transaction(
            {
                "card_token": token,
                "masked_pan": masked,
                "card_holder_masked": masked_holder,
                "network": "Visa",
                "card_number": raw_pan,
                "pan": raw_pan,
                "cvv": raw_cvv,
                "card_holder": raw_holder,
                "amount": 47000.0,
                "currency": "INR",
                "amount_usd": 559.30,
                "tx_time": "14:20",
                "merchant_category": "grocery",
                "tx_city": "mumbai",
                "home_city": "mumbai",
                "risk_score": 12.4,
                "risk_level": "LOW",
                "decision": "APPROVE",
            },
            db_path=self.db_path,
        )
        self.assertGreater(tx_id, 0)

        conn = sqlite3.connect(str(self.db_path))
        try:
            cols = [row[1] for row in conn.execute("PRAGMA table_info(transactions)").fetchall()]
            for forbidden in ("card_number", "pan", "raw_pan", "cvv", "cvc", "security_code", "card_holder"):
                self.assertNotIn(forbidden, cols)
            rows_json = json.dumps([list(r) for r in conn.execute("SELECT * FROM transactions").fetchall()])
            self.assertNotIn(raw_pan, rows_json)
            self.assertNotIn("45320151", rows_json)
            self.assertNotIn(raw_holder, rows_json)
        finally:
            conn.close()

        raw_bytes = self.db_path.read_bytes()
        self.assertNotIn(raw_pan.encode("utf-8"), raw_bytes)
        self.assertNotIn(b"45320151", raw_bytes)
        self.assertNotIn(raw_cvv.encode("utf-8"), raw_bytes)
        self.assertNotIn(raw_holder.encode("utf-8"), raw_bytes)

        fetched = db.get_transaction_by_id(tx_id, db_path=self.db_path)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched["masked_pan"], "•••• •••• •••• 0366")
        self.assertEqual(fetched["card_holder_masked"], "A*** M***")
        self.assertEqual(fetched["currency"], "INR")
        self.assertAlmostEqual(fetched["amount_usd"], 559.30, places=2)

    def test_freeze_persistence_velocity_window_profile_and_resolution(self) -> None:
        token = db.hash_card_token("6521501234567893", db_path=self.db_path)
        masked = db.mask_pan("6521501234567893")

        initial = db.get_card_freeze_state(token, db_path=self.db_path)
        self.assertFalse(initial["is_frozen"])

        db.set_card_freeze(token, masked, "RuPay", True, reason="Suspicious burst", db_path=self.db_path)
        frozen_state = db.get_card_freeze_state(token, db_path=self.db_path)
        self.assertTrue(frozen_state["is_frozen"])
        self.assertEqual(frozen_state["reason"], "Suspicious burst")

        now = datetime.now(timezone.utc)
        old_iso = (now - timedelta(minutes=90)).strftime("%Y-%m-%dT%H:%M:%SZ")
        recent_iso = (now - timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M:%SZ")

        db.log_transaction(
            {
                "created_at": old_iso,
                "card_token": token,
                "masked_pan": masked,
                "network": "RuPay",
                "amount": 50.0,
                "currency": "USD",
                "amount_usd": 50.0,
                "risk_score": 15.0,
                "risk_level": "LOW",
                "decision": "APPROVE",
            },
            db_path=self.db_path,
        )
        tx_recent_id = db.log_transaction(
            {
                "created_at": recent_iso,
                "card_token": token,
                "masked_pan": masked,
                "network": "RuPay",
                "amount": 950.0,
                "currency": "USD",
                "amount_usd": 950.0,
                "tx_city": "london",
                "home_city": "mumbai",
                "risk_score": 84.5,
                "risk_level": "HIGH",
                "decision": "BLOCK_AND_FREEZE",
            },
            db_path=self.db_path,
        )

        self.assertEqual(db.count_recent_transactions(token, 10, db_path=self.db_path), 1)
        self.assertEqual(db.count_recent_transactions(token, 120, db_path=self.db_path), 2)

        profile = db.get_card_profile(token, db_path=self.db_path)
        self.assertEqual(profile["tx_count"], 2)
        self.assertAlmostEqual(profile["avg_amount_usd"], 500.0, places=2)
        self.assertTrue(profile["freeze_state"]["is_frozen"])
        self.assertEqual(profile["last_tx"]["id"], tx_recent_id)

        self.assertEqual(len(db.get_history(level="HIGH", db_path=self.db_path)), 1)
        self.assertEqual(len(db.get_history(level="FROZEN", db_path=self.db_path)), 2)

        self.assertTrue(db.update_transaction_status(tx_recent_id, "CLEARED", db_path=self.db_path))
        stats = db.get_summary_stats(db_path=self.db_path)
        self.assertEqual(stats["total_transactions"], 2)
        self.assertEqual(stats["flagged_count"], 0)
        self.assertEqual(stats["frozen_cards"], 1)

        db.set_card_freeze(token, masked, "RuPay", False, db_path=self.db_path)
        self.assertFalse(db.get_card_freeze_state(token, db_path=self.db_path)["is_frozen"])

        db.clear_history(reset_freezes=True, db_path=self.db_path)
        self.assertEqual(db.get_history(db_path=self.db_path), [])
        self.assertEqual(db.get_summary_stats(db_path=self.db_path)["total_transactions"], 0)
        self.assertEqual(db.get_card_instances(token, db_path=self.db_path), [])

    def test_card_instances_duplicate_detection_and_resolution(self) -> None:
        pan = ml_engine.DEMO_CARD["card_number"]
        token = db.hash_card_token(pan, db_path=self.db_path)
        masked = db.mask_pan(pan)
        self.assertEqual(db.mask_expiry("08/29"), "••/29")

        fp1 = db.hash_identity_fingerprint(token, "AARAV MEHTA", "08/29", db_path=self.db_path)
        fp2 = db.hash_identity_fingerprint(token, "MARCUS VANCE", "11/30", db_path=self.db_path)
        self.assertNotEqual(fp1, fp2)

        r1 = db.register_and_check_card_instance(
            token, fp1, masked, "Visa", db.mask_card_holder("AARAV MEHTA"),
            db.mask_expiry("08/29"), "mumbai", "Optical Card Scanner", db_path=self.db_path,
        )
        self.assertEqual(r1["total_instances"], 1)
        self.assertFalse(r1["duplicate_detected"])
        self.assertFalse(r1["identity_mismatch"])

        r2 = db.register_and_check_card_instance(
            token, fp2, masked, "Visa", db.mask_card_holder("MARCUS VANCE"),
            db.mask_expiry("11/30"), "london", "Web Workbench", db_path=self.db_path,
        )
        self.assertEqual(r2["total_instances"], 2)
        self.assertTrue(r2["duplicate_detected"])
        self.assertTrue(r2["identity_mismatch"])
        self.assertFalse(r2["revoked_clone_blocked"])

        # Revoke clones keeping original as primary
        res_rev = db.resolve_duplicate_instances(
            token, r1["current_instance_id"], "REVOKE_CLONES", db_path=self.db_path
        )
        self.assertTrue(res_rev["ok"])
        states = {inst["id"]: inst["trust_state"] for inst in res_rev["instances"]}
        self.assertEqual(states[r1["current_instance_id"]], "TRUSTED_PRIMARY")
        self.assertEqual(states[r2["current_instance_id"]], "REVOKED_CLONE")

        r2_after_revoke = db.register_and_check_card_instance(
            token, fp2, masked, "Visa", db.mask_card_holder("MARCUS VANCE"),
            db.mask_expiry("11/30"), "london", "Web Workbench", db_path=self.db_path,
        )
        self.assertTrue(r2_after_revoke["revoked_clone_blocked"])

        # Authorize joint
        res_joint = db.resolve_duplicate_instances(
            token, r1["current_instance_id"], "AUTHORIZE_JOINT", db_path=self.db_path
        )
        self.assertTrue(all(inst["trust_state"] == "AUTHORIZED_JOINT" for inst in res_joint["instances"]))
        r2_joint = db.register_and_check_card_instance(
            token, fp2, masked, "Visa", db.mask_card_holder("MARCUS VANCE"),
            db.mask_expiry("11/30"), "london", "Web Workbench", db_path=self.db_path,
        )
        self.assertTrue(r2_joint["authorized_joint"])
        self.assertFalse(r2_joint["identity_mismatch"])
        self.assertFalse(r2_joint["revoked_clone_blocked"])

        # Freeze all
        res_freeze = db.resolve_duplicate_instances(
            token, r1["current_instance_id"], "FREEZE_ALL", db_path=self.db_path
        )
        self.assertTrue(res_freeze["freeze_state"]["is_frozen"])
        raw_bytes = self.db_path.read_bytes()
        self.assertNotIn(pan.encode("utf-8"), raw_bytes)
        self.assertNotIn(b"MARCUS VANCE", raw_bytes)


class TestHTTPAPIIntegration(unittest.TestCase):
    """Live HTTP integration tests against ThreadingHTTPServer on an ephemeral port."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "api_test.db"
        self.httpd = server.create_server(host="127.0.0.1", port=0, db_path=self.db_path)
        host, port = self.httpd.server_address[:2]
        self.base_url = f"http://{host}:{port}"
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self._thread.join(timeout=3.0)
        self._tmp.cleanup()

    def _request(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
    ) -> tuple[int, dict | str, dict[str, str]]:
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = Request(f"{self.base_url}{path}", data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=5.0) as resp:
                raw = resp.read().decode("utf-8")
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                ctype = resp_headers.get("content-type", "")
                if "application/json" in ctype:
                    return resp.status, json.loads(raw), resp_headers
                return resp.status, raw, resp_headers
        except HTTPError as err:
            raw = err.read().decode("utf-8")
            resp_headers = {k.lower(): v for k, v in err.headers.items()}
            return err.code, json.loads(raw), resp_headers

    def test_static_health_and_meta_endpoints(self) -> None:
        status_html, html_body, _ = self._request("GET", "/")
        self.assertEqual(status_html, 200)
        self.assertIn("AEGIS", html_body)

        status_css, _, _ = self._request("GET", "/styles.css")
        self.assertEqual(status_css, 200)

        status_card, card_js, _ = self._request("GET", "/card.js")
        self.assertEqual(status_card, 200)
        self.assertIn("CardWorkbench", card_js)

        status_app, app_js, _ = self._request("GET", "/app.js")
        self.assertEqual(status_app, 200)
        self.assertIn("evaluateTransaction", app_js)

        status_health, health, _ = self._request("GET", "/api/health")
        self.assertEqual(status_health, 200)
        self.assertEqual(health["status"], "ok")
        self.assertEqual(health["engine"], "pure-python-ml")
        self.assertEqual(health["sqlite"], "ready")

        status_meta, meta, _ = self._request("GET", "/api/meta")
        self.assertEqual(status_meta, 200)
        self.assertGreaterEqual(len(meta["cities"]), 30)
        self.assertIn("crypto_digital", meta["categories"])
        self.assertIn("INR", meta["currencies"])
        self.assertIn("Mastercard", meta["test_cards"])
        self.assertIn("demo_card", meta)
        self.assertIn("duplicate_demo_pair", meta)
        self.assertGreaterEqual(meta["model_info"]["validation_roc_auc"], 0.85)
        for key in ("safe", "borderline", "suspicious", "mastercard_travel"):
            sc = meta["scenarios"][key]
            self.assertTrue(ml_engine.luhn_check(sc["card_number"]))

    def test_invalid_luhn_and_expired_card_rejected(self) -> None:
        bad_luhn = {
            "card_number": "4532015112830367",
            "expiry": "08/29",
            "amount": 50.0,
            "tx_time": "14:00",
            "merchant_category": "grocery",
            "tx_city": "mumbai",
            "home_city": "mumbai",
        }
        code, body, _ = self._request("POST", "/api/evaluate", bad_luhn)
        self.assertEqual(code, 400)
        self.assertEqual(body["code"], "BAD_REQUEST")
        self.assertIn("Luhn", body["error"])

        expired = dict(bad_luhn, card_number="4532015112830366", expiry="01/20")
        code_exp, body_exp, _ = self._request("POST", "/api/evaluate", expired)
        self.assertEqual(code_exp, 400)
        self.assertIn("expired", body_exp["error"].lower())

    def test_card_status_geo_chaining_and_export_flow(self) -> None:
        mc_card = ml_engine.TEST_CARDS["Mastercard"]
        code_cs, cs_res, _ = self._request(
            "POST",
            "/api/card-status",
            {"card_number": mc_card["card_number"]},
        )
        self.assertEqual(code_cs, 200)
        self.assertEqual(cs_res["network"], "Mastercard")
        self.assertFalse(cs_res["freeze_state"]["is_frozen"])
        self.assertEqual(cs_res["card_profile"]["tx_count"], 0)

        # Evaluate Mastercard in Paris (home London, manual mode -> prev=london)
        mc_sc = dict(ml_engine.SAMPLE_SCENARIOS["mastercard_travel"])
        mc_sc["geo_chain_mode"] = "auto"
        code_mc, mc_res, _ = self._request("POST", "/api/evaluate", mc_sc)
        self.assertEqual(code_mc, 200)
        self.assertEqual(mc_res["network"], "Mastercard")
        self.assertEqual(mc_res["prediction"]["currency"], "EUR")
        self.assertGreater(mc_res["prediction"]["amount_usd"], 620.0)
        self.assertEqual(mc_res["telemetry"]["previous_city_source"], "home_city")
        self.assertEqual(mc_res["history_entry"]["card_holder_masked"], "C*** D***")
        self.assertNotIn(mc_sc["card_holder"], json.dumps(mc_res))

        # Second swipe on same Mastercard in Tokyo with previous_city omitted -> chains from Paris!
        mc_chain = {
            "card_number": mc_sc["card_number"],
            "expiry": mc_sc["expiry"],
            "card_holder": mc_sc["card_holder"],
            "amount": 1100.0,
            "currency": "USD",
            "tx_time": "17:10",
            "merchant_category": "electronics",
            "tx_city": "tokyo",
            "home_city": "london",
            "hours_since_last": 0.4,
            "geo_chain_mode": "auto",
            "is_online": False,
        }
        code_ch, ch_res, _ = self._request("POST", "/api/evaluate", mc_chain)
        self.assertEqual(code_ch, 200)
        self.assertEqual(ch_res["telemetry"]["previous_city"], "paris")
        self.assertEqual(ch_res["telemetry"]["previous_city_source"], "sqlite_last_tx")
        self.assertGreater(ch_res["telemetry"]["geo_distance_km"], 9000.0)

        # CSV export
        code_csv, csv_body, csv_headers = self._request(
            "GET", "/api/history/export?format=csv&level=ALL"
        )
        self.assertEqual(code_csv, 200)
        self.assertIn("text/csv", csv_headers.get("content-type", ""))
        self.assertIn("aegiscard_audit_log.csv", csv_headers.get("content-disposition", ""))
        rows = list(csv.reader(io.StringIO(csv_body)))
        self.assertEqual(len(rows), 3)  # header + 2 transactions
        self.assertNotIn(mc_sc["card_number"], csv_body)

        # JSON export
        code_json, json_body, json_headers = self._request(
            "GET", "/api/history/export?format=json&level=ALL"
        )
        self.assertEqual(code_json, 200)
        self.assertIn("aegiscard_audit_log.json", json_headers.get("content-disposition", ""))
        self.assertEqual(json_body["count"], 2)

    def test_full_evaluate_freeze_history_resolve_and_delete_flow(self) -> None:
        # 1. Safe evaluation
        safe_sc = dict(ml_engine.SAMPLE_SCENARIOS["safe"])
        code, safe_res, _ = self._request("POST", "/api/evaluate", safe_sc)
        self.assertEqual(code, 200)
        self.assertFalse(safe_res["blocked_frozen"])
        self.assertEqual(safe_res["network"], "Visa")
        self.assertEqual(safe_res["masked_pan"], "•••• •••• •••• 0366")
        self.assertEqual(safe_res["prediction"]["risk_level"], "LOW")
        self.assertLess(safe_res["prediction"]["risk_score"], 35.0)
        self.assertNotIn(safe_sc["card_number"], json.dumps(safe_res))

        # 2. Borderline INR evaluation
        border_sc = dict(ml_engine.SAMPLE_SCENARIOS["borderline"])
        code_b, border_res, _ = self._request("POST", "/api/evaluate", border_sc)
        self.assertEqual(code_b, 200)
        self.assertEqual(border_res["network"], "RuPay")
        self.assertEqual(border_res["prediction"]["currency"], "INR")
        self.assertEqual(border_res["prediction"]["risk_level"], "MEDIUM")
        self.assertGreaterEqual(border_res["prediction"]["risk_score"], 35.0)
        self.assertLess(border_res["prediction"]["risk_score"], 70.0)

        # 3. Suspicious evaluation
        susp_sc = dict(ml_engine.SAMPLE_SCENARIOS["suspicious"])
        code_s, susp_res, _ = self._request("POST", "/api/evaluate", susp_sc)
        self.assertEqual(code_s, 200)
        self.assertEqual(susp_res["network"], "Amex")
        self.assertEqual(susp_res["masked_pan"], "•••• •••••• •0005")
        self.assertEqual(susp_res["prediction"]["risk_level"], "HIGH")
        self.assertGreaterEqual(susp_res["prediction"]["risk_score"], 70.0)
        susp_tx_id = susp_res["transaction_id"]

        # 4. Freeze Amex card -> evaluate returns blocked_frozen: true
        code_f, freeze_res, _ = self._request(
            "POST",
            "/api/freeze",
            {
                "card_number": susp_sc["card_number"],
                "network": "Amex",
                "frozen": True,
                "reason": "Impossible travel block",
            },
        )
        self.assertEqual(code_f, 200)
        self.assertTrue(freeze_res["freeze_state"]["is_frozen"])
        self.assertEqual(freeze_res["stats"]["frozen_cards"], 1)

        code_blk, blk_res, _ = self._request("POST", "/api/evaluate", susp_sc)
        self.assertEqual(code_blk, 200)
        self.assertTrue(blk_res["blocked_frozen"])
        self.assertEqual(blk_res["stats"]["total_transactions"], 3)

        # 5. Unfreeze card
        code_uf, unfreeze_res, _ = self._request(
            "POST",
            "/api/freeze",
            {"card_number": susp_sc["card_number"], "frozen": False},
        )
        self.assertEqual(code_uf, 200)
        self.assertFalse(unfreeze_res["freeze_state"]["is_frozen"])
        self.assertEqual(unfreeze_res["stats"]["frozen_cards"], 0)

        # 6. History filtering
        code_h_all, h_all, _ = self._request("GET", "/api/history?level=ALL&limit=50")
        self.assertEqual(code_h_all, 200)
        self.assertEqual(len(h_all["items"]), 3)

        code_h_high, h_high, _ = self._request("GET", "/api/history?level=HIGH")
        self.assertEqual(code_h_high, 200)
        self.assertEqual(len(h_high["items"]), 1)
        self.assertEqual(h_high["items"][0]["id"], susp_tx_id)

        # 7. Resolve transaction status
        code_r, res_body, _ = self._request(
            "POST",
            "/api/history/resolve",
            {"id": susp_tx_id, "status": "CONFIRMED_FRAUD"},
        )
        self.assertEqual(code_r, 200)
        self.assertTrue(res_body["ok"])
        self.assertEqual(res_body["status"], "CONFIRMED_FRAUD")

        code_r_missing, _, _ = self._request(
            "POST",
            "/api/history/resolve",
            {"id": 999999, "status": "CLEARED"},
        )
        self.assertEqual(code_r_missing, 404)

        # 8. Delete history + reset freezes
        code_del, del_body, _ = self._request("DELETE", "/api/history?reset_freezes=true")
        self.assertEqual(code_del, 200)
        self.assertTrue(del_body["ok"])
        self.assertEqual(del_body["stats"]["total_transactions"], 0)

    def test_scan_duplicate_detection_and_resolution_api_flow(self) -> None:
        orig = ml_engine.DUPLICATE_DEMO_PAIR["original"]
        clone = ml_engine.DUPLICATE_DEMO_PAIR["clone"]

        # 1. Optical raw text scan for original card (must NOT log a transaction)
        raw_ocr = (
            f"VISA PLATINUM\n"
            f"4532 0151 1283 0366\n"
            f"VALID THRU {orig['expiry']}  CVV {orig['cvv']}\n"
            f"{orig['card_holder']}"
        )
        code_scan, scan_res, _ = self._request(
            "POST",
            "/api/scan",
            {"raw_scan_text": raw_ocr, "tx_city": "mumbai"},
        )
        self.assertEqual(code_scan, 200)
        self.assertEqual(scan_res["network"], "Visa")
        self.assertEqual(scan_res["parsed"]["card_number"], orig["card_number"])
        self.assertEqual(scan_res["parsed"]["expiry"], orig["expiry"])
        self.assertEqual(scan_res["parsed"]["cvv"], orig["cvv"])
        self.assertFalse(scan_res["duplicate_info"]["duplicate_detected"])
        primary_id = scan_res["duplicate_info"]["current_instance_id"]

        _, hist_after_scan, _ = self._request("GET", "/api/history")
        self.assertEqual(hist_after_scan["stats"]["total_transactions"], 0)

        # 2. Evaluate cloned identity with exact same PAN -> duplicate detected & score escalated
        code_ev, ev_res, _ = self._request(
            "POST",
            "/api/evaluate",
            {
                "card_number": clone["card_number"],
                "card_holder": clone["card_holder"],
                "expiry": clone["expiry"],
                "amount": clone["amount"],
                "currency": clone["currency"],
                "tx_time": clone["tx_time"],
                "merchant_category": clone["merchant_category"],
                "tx_city": clone["tx_city"],
                "home_city": clone["home_city"],
                "hours_since_last": clone["hours_since_last"],
                "velocity_10m": clone["velocity_10m"],
                "velocity_1h": clone["velocity_1h"],
                "is_online": clone["is_online"],
                "device_label": clone["device_label"],
            },
        )
        self.assertEqual(code_ev, 200)
        self.assertTrue(ev_res["duplicate_info"]["duplicate_detected"])
        self.assertTrue(ev_res["duplicate_info"]["identity_mismatch"])
        self.assertEqual(ev_res["duplicate_info"]["total_instances"], 2)
        self.assertEqual(ev_res["prediction"]["risk_level"], "HIGH")
        self.assertEqual(ev_res["prediction"]["reason_tags"][0]["code"], "DUPLICATE_PAN_CLONE")

        # 3. Card status includes duplicate_info
        code_cs, cs_res, _ = self._request(
            "POST", "/api/card-status", {"card_number": orig["card_number"]}
        )
        self.assertEqual(code_cs, 200)
        self.assertEqual(cs_res["duplicate_info"]["total_instances"], 2)

        # 4. Revoke clones -> clone identity is blocked on evaluate
        code_rev, rev_res, _ = self._request(
            "POST",
            "/api/duplicates/resolve",
            {
                "card_number": orig["card_number"],
                "primary_instance_id": primary_id,
                "action": "REVOKE_CLONES",
            },
        )
        self.assertEqual(code_rev, 200)
        self.assertTrue(rev_res["ok"])

        code_blk, blk_res, _ = self._request(
            "POST",
            "/api/evaluate",
            {
                "card_number": clone["card_number"],
                "card_holder": clone["card_holder"],
                "expiry": clone["expiry"],
                "amount": 100.0,
                "tx_city": clone["tx_city"],
            },
        )
        self.assertEqual(code_blk, 200)
        self.assertTrue(blk_res["blocked_clone"])
        self.assertFalse(blk_res["blocked_frozen"])

        # 5. Authorize joint -> clone identity succeeds with AUTHORIZED_JOINT_CARD tag
        code_jnt, jnt_res, _ = self._request(
            "POST",
            "/api/duplicates/resolve",
            {
                "card_number": orig["card_number"],
                "primary_instance_id": primary_id,
                "action": "AUTHORIZE_JOINT",
            },
        )
        self.assertEqual(code_jnt, 200)
        self.assertTrue(jnt_res["duplicate_info"]["authorized_joint"])

        code_ev2, ev2_res, _ = self._request(
            "POST",
            "/api/evaluate",
            {
                "card_number": clone["card_number"],
                "card_holder": clone["card_holder"],
                "expiry": clone["expiry"],
                "amount": 120.0,
                "tx_city": clone["tx_city"],
                "home_city": clone["tx_city"],
            },
        )
        self.assertEqual(code_ev2, 200)
        self.assertFalse(ev2_res.get("blocked_clone", False))
        self.assertIn(
            "AUTHORIZED_JOINT_CARD",
            {t["code"] for t in ev2_res["prediction"]["reason_tags"]},
        )

        # 6. Freeze all -> blocked_frozen: true
        code_fa, fa_res, _ = self._request(
            "POST",
            "/api/duplicates/resolve",
            {
                "card_number": orig["card_number"],
                "primary_instance_id": primary_id,
                "action": "FREEZE_ALL",
            },
        )
        self.assertEqual(code_fa, 200)
        self.assertTrue(fa_res["freeze_state"]["is_frozen"])

        code_ev3, ev3_res, _ = self._request(
            "POST",
            "/api/evaluate",
            {
                "card_number": orig["card_number"],
                "card_holder": orig["card_holder"],
                "expiry": orig["expiry"],
                "amount": 48.50,
                "tx_city": "mumbai",
            },
        )
        self.assertEqual(code_ev3, 200)
        self.assertTrue(ev3_res["blocked_frozen"])


class TestUIContract(unittest.TestCase):
    """Verify static HTML/JS DOM IDs, CardWorkbench API contract, and JS syntax."""

    def test_dom_ids_and_cardworkbench_contract(self) -> None:
        static_dir = PROJECT_ROOT / "static"
        html = (static_dir / "index.html").read_text(encoding="utf-8")
        card_js = (static_dir / "card.js").read_text(encoding="utf-8")
        app_js = (static_dir / "app.js").read_text(encoding="utf-8")
        css = (static_dir / "styles.css").read_text(encoding="utf-8")

        self.assertTrue(len(css) > 100)
        html_ids = set(re.findall(r'id="([^"]+)"', html))

        for fname, js in (("card.js", card_js), ("app.js", app_js)):
            used_ids = set(re.findall(r'getElementById\("([^"]+)"\)', js))
            missing = sorted(used_ids - html_ids)
            self.assertEqual(missing, [], f"{fname} references missing HTML IDs: {missing}")

        called_methods = set(re.findall(r"CardWorkbench\.([A-Za-z0-9_]+)\s*\(", app_js))
        for method in sorted(called_methods):
            self.assertIn(method, card_js, f"CardWorkbench.{method} missing in card.js")

    def test_js_syntax_and_luhn_bin_parity_with_node(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not installed")

        static_dir = PROJECT_ROOT / "static"
        for js_name in ("card.js", "app.js"):
            proc = subprocess.run(
                [node_bin, "--check", str(static_dir / js_name)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"{js_name} syntax error: {proc.stderr}")

        card_js_path = str(static_dir / "card.js").replace("\\", "\\\\")
        script = f"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync('{card_js_path}', 'utf8');
const sandbox = {{
  window: {{}},
  document: {{
    readyState: 'loading',
    addEventListener: () => {{}},
    getElementById: () => null,
  }},
}};
vm.runInNewContext(code, sandbox);
const wb = sandbox.window.CardWorkbench;
const cases = [
  ['4532015112830366', 'Visa', true],
  ['5425233430109903', 'Mastercard', true],
  ['2221000000000009', 'Mastercard', true],
  ['6521501234567893', 'RuPay', true],
  ['6070931234567897', 'RuPay', true],
  ['378282246310005', 'Amex', true],
  ['4532015112830367', 'Visa', false],
];
for (const [pan, net, ok] of cases) {{
  if (wb.detectNetwork(pan) !== net) throw new Error('Network mismatch for ' + pan);
  if (wb.luhnCheck(pan) !== ok) throw new Error('Luhn mismatch for ' + pan);
}}
const parsed = wb.parseCardText('VISA 4532 0151 1283 0366\\nVALID THRU 08/29 CVV 412\\nAARAV MEHTA');
if (parsed.digits !== '4532015112830366' || parsed.expiry !== '08/29' || parsed.cvv !== '412') {{
  throw new Error('parseCardText mismatch: ' + JSON.stringify(parsed));
}}
console.log('CARD_JS_OK');
"""
        proc = subprocess.run(
            [node_bin, "-e", script],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("CARD_JS_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
