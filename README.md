# Credit Card Fraud Detection Workbench (AegisCard v3)

A zero-dependency Python 3 + SQLite3 + Vanilla JS real-time credit card fraud detection workbench featuring an interactive matte-black 3D virtual card UI, an Optical Card Scanner, Duplicate/Cloned PAN detection & resolution, explainable pure-Python machine learning scoring with holdout validation metrics, multi-currency spend normalization, geo-velocity chaining, and persistent audit logging.

---

## Architecture

```text
credit-card-fraud-detection/
├── ml_engine.py         # Pure-Python stdlib ML engine (L2 Logistic Regression + Interaction Scorer + Holdout ROC-AUC)
├── db.py                # SQLite3 persistence layer (HMAC-SHA256 card_token + masked PAN + cardholder profiles)
├── server.py            # ThreadingHTTPServer REST API + static file server (port 8000 default)
├── static/
│   ├── index.html       # Security workbench, SVG Geo-Jump map, & 3D card UI
│   ├── styles.css       # Matte black / brushed-silver responsive styling & pointer tilt sheen
│   ├── card.js          # 3D flip card, pointer-reactive glare, Luhn/BIN detection, expiry validation, freeze overlay
│   └── app.js           # API wiring, animated SVG risk gauge, SVG flight-arc map, telemetry, CSV export, audit history
├── tests/
│   └── test_backend.py  # Unit & live HTTP integration tests (unittest)
└── data/
    ├── .hmac_key        # Auto-generated 32-byte hex secret for HMAC-SHA256 tokenization
    ├── fraud_history.db # Auto-created SQLite3 database (WAL mode + safe ALTER TABLE migrations)
    └── model_cache.json # Cached deterministic model weights & holdout validation metrics
```

---

## Key Features (v2)

### 1. Pure-Python Machine Learning (`ml_engine.py`)
- **Zero External Dependencies**: Uses only Python 3 standard library (`math`, `random`, `json`, `time`, `pathlib`).
- **Standardized L2-Regularized Logistic Regression**: Trained via mini-batch gradient descent with momentum on 4,500 deterministic synthetic labeled transactions (`random.Random(42)`).
- **1,000-Sample Holdout Validation (`seed=1337`)**: Computes and exposes `validation_accuracy`, `validation_precision`, `validation_recall`, `validation_f1`, and pure-Python Mann-Whitney U `validation_roc_auc` in `model_cache.json` and `GET /api/meta`.
- **Multi-Currency USD Normalization**: Supports **USD (`$`)**, **INR (`₹`)**, **EUR (`€`)**, and **GBP (`£`)**, converting transaction amounts to USD for consistent ML scoring while formatting reason tags in the active currency.
- **Calibrated Non-Linear Interaction Scorer + Cardholder Feedback**: Blended `0.70 * LR + 0.30 * Interaction` capturing:
  - **Impossible Travel & Geo-Chaining**: Haversine great-circle distance (`haversine_km`) divided by hours since last transaction (`implied_speed_kmh > 900 km/h`), optionally auto-chained from the card's last logged swipe city.
  - **Velocity Bursts**: 10-minute and 1-hour swipe frequency merged with server-side SQLite history.
  - **Cardholder Baseline & Analyst Feedback**: Blends historical cardholder average USD spend (`card_tx_count >= 2`) and applies `PRIOR_CONFIRMED_FRAUD` risk escalation or `ANALYST_TRUST_HISTORY` trust signals.
- **Explainable Output**: Returns `risk_score` (`0.0–99.9`), `risk_level` (`LOW` `<35`, `MEDIUM` `35–69.9`, `HIGH` `>=70`), `decision` (`APPROVE` | `CHALLENGE` | `BLOCK_AND_FREEZE`), `reason_tags`, and standardized `feature_contributions`.

### 2. Privacy-First SQLite3 Persistence & Duplicate PAN Detection (`db.py`)
- **HMAC-SHA256 Tokenization**: Card digits are tokenized using `hmac.new(secret, digits, sha256)` backed by an auto-generated 32-byte hex key in `data/.hmac_key` (with ephemeral in-process fallback for `:memory:` databases).
- **Zero-PAN/CVV Invariant**: Raw card numbers, CVVs, and full expiries/names are stripped and never stored; only the HMAC token, masked PAN (`•••• •••• •••• 4242` or Amex `•••• •••••• •1000`), masked expiry (`••/29`), and masked cardholder initials are persisted.
- **Duplicate / Cloned PAN Detection (`card_instances`)**: Tracks HMAC-keyed `identity_fingerprint` (`card_token + holder + expiry`) per PAN token (`register_and_check_card_instance`). Flags `DUPLICATE_PAN_CLONE` when the same PAN appears under a conflicting cardholder identity or expiry, and supports analyst resolution (`REVOKE_CLONES`, `AUTHORIZE_JOINT`, `FREEZE_ALL`).
- **Safe Schema Migrations & Card Profiles**: Automatic `ALTER TABLE` upgrades add `currency`, `amount_usd`, and `card_holder_masked`; `get_card_profile` aggregates spend baseline and analyst resolution counts per token.

### 3. Interactive 3D Card, Optical Card Scanner & Demo Flows (`server.py` + `static/`)
- **Demo Card & Instant Checks**: Pre-loaded Luhn-valid Visa demo card (`DEMO_CARD`) plus one-click `Load Demo Card` and `Test Duplicate PAN` (`DUPLICATE_DEMO_PAIR`) workflows.
- **Optical Card Scanner**: Laser scan animation on the 3D card, preset optical scan cards, drag-and-drop image preview, webcam capture, and raw OCR text parsing (`parseCardText`) extracting PAN, expiry, CVV, and cardholder name.
- **Multi-Network Support**: Supports **Visa**, **Mastercard**, **RuPay** (`60`, `6521–6522`, `81`, `82`, `508`), and **American Express** (`34`, `37`, 15-digit `4-6-5` formatting, 4-digit CVV).
- Pointer-reactive 3D tilt & metallic glare (respecting `prefers-reduced-motion`).
- Quick Luhn test card pills (`TEST_CARDS`) + 4 sample scenarios (`safe`, `borderline`, `suspicious`, `mastercard_travel`).
- Pure-SVG Geo-Jump Arc Map visualizing origin-to-destination jumps, clickable history row inspection, and one-click **Export CSV** audit log download.

---

## REST API Endpoints

| Method | Path | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Service, ML engine, and SQLite readiness check |
| `GET` | `/api/meta` | Cities (`33`), merchant categories (`9`), currencies (`4`), test cards, scenarios (`4`), and model validation metrics |
| `POST` | `/api/evaluate` | Validate card, check freeze state, auto-chain geo/card profile, score transaction, and persist masked audit entry |
| `POST` | `/api/freeze` | Freeze or unfreeze a card token (`card_controls`) |
| `GET` | `/api/history` | Fetch audit log (`?level=ALL\|HIGH\|MEDIUM\|LOW\|FROZEN&limit=50`) and KPI stats |
| `POST` | `/api/history/resolve` | Mark a transaction `CLEARED`, `CONFIRMED_FRAUD`, or `FROZEN` |
| `DELETE` | `/api/history` | Clear audit history (`?reset_freezes=true\|false`) |

---

## Running the Server

From the `credit-card-fraud-detection` directory:

```bash
python server.py
```

Optional host/port flags:

```bash
python server.py --host 127.0.0.1 --port 8000
```

Then open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser.

---

## Running Tests

Run the full unit and live HTTP integration test suite:

```bash
python -m unittest discover -s tests -v
```
