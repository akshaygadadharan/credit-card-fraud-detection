"""Zero-dependency pure-Python ML fraud scoring engine (v2).

Combines:
1. Standardized L2-regularized Logistic Regression trained via mini-batch
   gradient descent with momentum on 4,500 deterministic synthetic labeled
   transactions (seeded with ``random.Random(42)``) and evaluated on a
   1,000-sample deterministic holdout validation set (``random.Random(1337)``).
2. A calibrated non-linear interaction risk scorer capturing multiplicative
   fraud patterns (impossible travel, velocity bursts, cross-border CNP,
   late-night spend spikes) with multi-currency USD normalization and
   per-cardholder behavioral / analyst-feedback adjustments.

Final score blend: ``0.70 * lr_probability + 0.30 * interaction_probability``.
"""

from __future__ import annotations

import json
import math
import random
import time
from pathlib import Path
from typing import Any

MODEL_CACHE_PATH: Path = Path(__file__).parent / "data" / "model_cache.json"
_MODEL_VERSION = "1.1.0-logreg-4500-v2"
_IN_MEMORY_STATE: dict[str, Any] | None = None

CURRENCIES: dict[str, dict[str, Any]] = {
    "USD": {"symbol": "$", "label": "USD ($)", "rate_to_usd": 1.0},
    "INR": {"symbol": "₹", "label": "INR (₹)", "rate_to_usd": 0.0119},
    "EUR": {"symbol": "€", "label": "EUR (€)", "rate_to_usd": 1.08},
    "GBP": {"symbol": "£", "label": "GBP (£)", "rate_to_usd": 1.27},
}

CITIES: dict[str, dict[str, Any]] = {
    # India
    "mumbai": {"lat": 19.0760, "lon": 72.8777, "country": "IN", "label": "Mumbai, India"},
    "delhi": {"lat": 28.6139, "lon": 77.2090, "country": "IN", "label": "New Delhi, India"},
    "bengaluru": {"lat": 12.9716, "lon": 77.5946, "country": "IN", "label": "Bengaluru, India"},
    "hyderabad": {"lat": 17.3850, "lon": 78.4867, "country": "IN", "label": "Hyderabad, India"},
    "chennai": {"lat": 13.0827, "lon": 80.2707, "country": "IN", "label": "Chennai, India"},
    "pune": {"lat": 18.5204, "lon": 73.8567, "country": "IN", "label": "Pune, India"},
    "kolkata": {"lat": 22.5726, "lon": 88.3639, "country": "IN", "label": "Kolkata, India"},
    "ahmedabad": {"lat": 23.0225, "lon": 72.5714, "country": "IN", "label": "Ahmedabad, India"},
    # North & South America
    "new_york": {"lat": 40.7128, "lon": -74.0060, "country": "US", "label": "New York, USA"},
    "san_francisco": {"lat": 37.7749, "lon": -122.4194, "country": "US", "label": "San Francisco, USA"},
    "chicago": {"lat": 41.8781, "lon": -87.6298, "country": "US", "label": "Chicago, USA"},
    "miami": {"lat": 25.7617, "lon": -80.1918, "country": "US", "label": "Miami, USA"},
    "seattle": {"lat": 47.6062, "lon": -122.3321, "country": "US", "label": "Seattle, USA"},
    "austin": {"lat": 30.2672, "lon": -97.7431, "country": "US", "label": "Austin, USA"},
    "toronto": {"lat": 43.6532, "lon": -79.3832, "country": "CA", "label": "Toronto, Canada"},
    "mexico_city": {"lat": 19.4326, "lon": -99.1332, "country": "MX", "label": "Mexico City, Mexico"},
    "sao_paulo": {"lat": -23.5505, "lon": -46.6333, "country": "BR", "label": "São Paulo, Brazil"},
    # Europe
    "london": {"lat": 51.5074, "lon": -0.1278, "country": "GB", "label": "London, UK"},
    "paris": {"lat": 48.8566, "lon": 2.3522, "country": "FR", "label": "Paris, France"},
    "frankfurt": {"lat": 50.1109, "lon": 8.6821, "country": "DE", "label": "Frankfurt, Germany"},
    "amsterdam": {"lat": 52.3676, "lon": 4.9041, "country": "NL", "label": "Amsterdam, Netherlands"},
    "zurich": {"lat": 47.3769, "lon": 8.5417, "country": "CH", "label": "Zurich, Switzerland"},
    "madrid": {"lat": 40.4168, "lon": -3.7038, "country": "ES", "label": "Madrid, Spain"},
    "milan": {"lat": 45.4642, "lon": 9.1900, "country": "IT", "label": "Milan, Italy"},
    "stockholm": {"lat": 59.3293, "lon": 18.0686, "country": "SE", "label": "Stockholm, Sweden"},
    # APAC & Middle East
    "singapore": {"lat": 1.3521, "lon": 103.8198, "country": "SG", "label": "Singapore"},
    "tokyo": {"lat": 35.6762, "lon": 139.6503, "country": "JP", "label": "Tokyo, Japan"},
    "seoul": {"lat": 37.5665, "lon": 126.9780, "country": "KR", "label": "Seoul, South Korea"},
    "hong_kong": {"lat": 22.3193, "lon": 114.1694, "country": "HK", "label": "Hong Kong"},
    "sydney": {"lat": -33.8688, "lon": 151.2093, "country": "AU", "label": "Sydney, Australia"},
    "dubai": {"lat": 25.2048, "lon": 55.2708, "country": "AE", "label": "Dubai, UAE"},
    "bangkok": {"lat": 13.7563, "lon": 100.5018, "country": "TH", "label": "Bangkok, Thailand"},
    "lagos": {"lat": 6.5244, "lon": 3.3792, "country": "NG", "label": "Lagos, Nigeria"},
}

MERCHANT_CATEGORIES: dict[str, dict[str, Any]] = {
    "grocery": {"label": "Grocery & Supermarket", "prior_risk": 0.08, "typical_amount": 55.0},
    "fuel": {"label": "Fuel & EV Charging", "prior_risk": 0.15, "typical_amount": 65.0},
    "dining": {"label": "Dining & Cafes", "prior_risk": 0.12, "typical_amount": 75.0},
    "online_retail": {"label": "Online Retail", "prior_risk": 0.28, "typical_amount": 140.0},
    "travel": {"label": "Airlines & Travel", "prior_risk": 0.32, "typical_amount": 420.0},
    "electronics": {"label": "Consumer Electronics", "prior_risk": 0.44, "typical_amount": 380.0},
    "luxury_jewelry": {"label": "Luxury & Jewelry", "prior_risk": 0.64, "typical_amount": 950.0},
    "crypto_digital": {"label": "Crypto & Digital Goods", "prior_risk": 0.74, "typical_amount": 500.0},
    "atm_cash": {"label": "ATM Cash Advance", "prior_risk": 0.52, "typical_amount": 220.0},
}

TEST_CARDS: dict[str, dict[str, str]] = {
    "Visa": {
        "card_number": "4532015112830366",
        "card_holder": "AARAV MEHTA",
        "expiry": "08/29",
        "cvv": "412",
        "network": "Visa",
    },
    "Mastercard": {
        "card_number": "5425233430109903",
        "card_holder": "CLAIRE DUBOIS",
        "expiry": "09/29",
        "cvv": "618",
        "network": "Mastercard",
    },
    "RuPay": {
        "card_number": "6521501234567893",
        "card_holder": "PRIYA SHARMA",
        "expiry": "11/28",
        "cvv": "739",
        "network": "RuPay",
    },
    "Amex": {
        "card_number": "378282246310005",
        "card_holder": "ALEXANDER VANCE",
        "expiry": "04/30",
        "cvv": "8421",
        "network": "Amex",
    },
}

DEMO_CARD: dict[str, str] = {
    "card_number": "4532015112830366",
    "card_holder": "AARAV MEHTA",
    "expiry": "08/29",
    "cvv": "412",
    "network": "Visa",
}

DUPLICATE_DEMO_PAIR: dict[str, dict[str, Any]] = {
    "original": {
        "card_number": "4532015112830366",
        "card_holder": "AARAV MEHTA",
        "expiry": "08/29",
        "cvv": "412",
        "network": "Visa",
        "tx_city": "mumbai",
        "home_city": "mumbai",
        "amount": 48.50,
        "currency": "USD",
        "merchant_category": "grocery",
        "tx_time": "14:20",
        "is_online": False,
        "hours_since_last": 24.0,
        "velocity_10m": 1,
        "velocity_1h": 1,
        "device_label": "Primary POS Terminal (Mumbai)",
    },
    "clone": {
        "card_number": "4532015112830366",
        "card_holder": "MARCUS VANCE",
        "expiry": "11/30",
        "cvv": "412",
        "network": "Visa",
        "tx_city": "london",
        "home_city": "london",
        "amount": 1850.00,
        "currency": "USD",
        "merchant_category": "electronics",
        "tx_time": "02:30",
        "is_online": True,
        "hours_since_last": 0.15,
        "velocity_10m": 4,
        "velocity_1h": 5,
        "device_label": "Cloned Optical Scan (London)",
    },
}

# Every card number below passes Luhn mod-10 and matches Visa / Mastercard / RuPay / Amex BIN rules.
SAMPLE_SCENARIOS: dict[str, dict[str, Any]] = {
    "safe": {
        "id": "safe",
        "label": "Safe · Domestic Grocery",
        "description": "Routine daytime chip swipe in home city with normal spend and velocity.",
        "card_number": "4532015112830366",
        "card_holder": "AARAV MEHTA",
        "expiry": "08/29",
        "cvv": "412",
        "network": "Visa",
        "amount": 48.50,
        "currency": "USD",
        "tx_time": "14:20",
        "merchant_category": "grocery",
        "tx_city": "mumbai",
        "home_city": "mumbai",
        "hours_since_last": 36.0,
        "velocity_10m": 1,
        "velocity_1h": 1,
        "is_online": False,
    },
    "borderline": {
        "id": "borderline",
        "label": "Borderline · Late-Night Electronics",
        "description": "Elevated INR online electronics spend away from home city with repeat swipes.",
        "card_number": "6521501234567893",
        "card_holder": "PRIYA SHARMA",
        "expiry": "11/28",
        "cvv": "739",
        "network": "RuPay",
        "amount": 47000.00,
        "currency": "INR",
        "tx_time": "23:15",
        "merchant_category": "electronics",
        "tx_city": "bengaluru",
        "home_city": "mumbai",
        "hours_since_last": 3.5,
        "velocity_10m": 2,
        "velocity_1h": 3,
        "is_online": True,
    },
    "suspicious": {
        "id": "suspicious",
        "label": "Suspicious · Impossible-Travel Crypto",
        "description": "High-value 02:15 AM cross-border CNP crypto purchase with burst velocity.",
        "card_number": "378282246310005",
        "card_holder": "ALEXANDER VANCE",
        "expiry": "04/30",
        "cvv": "8421",
        "network": "Amex",
        "amount": 3400.00,
        "currency": "USD",
        "tx_time": "02:15",
        "merchant_category": "crypto_digital",
        "tx_city": "london",
        "home_city": "mumbai",
        "hours_since_last": 0.2,
        "velocity_10m": 5,
        "velocity_1h": 7,
        "is_online": True,
    },
    "mastercard_travel": {
        "id": "mastercard_travel",
        "label": "Mastercard · Eurostar Travel",
        "description": "Cross-border EUR airline/rail booking from London to Paris during daytime hours.",
        "card_number": "5425233430109903",
        "card_holder": "CLAIRE DUBOIS",
        "expiry": "09/29",
        "cvv": "618",
        "network": "Mastercard",
        "amount": 620.00,
        "currency": "EUR",
        "tx_time": "16:40",
        "merchant_category": "travel",
        "tx_city": "paris",
        "home_city": "london",
        "hours_since_last": 5.5,
        "velocity_10m": 1,
        "velocity_1h": 2,
        "is_online": True,
    },
}

_FEATURE_SPECS: list[tuple[str, str]] = [
    ("log_amount", "Transaction Amount (USD Log)"),
    ("amount_ratio", "Spend vs Baseline Typical"),
    ("category_prior", "Merchant Category Risk"),
    ("late_night", "Late-Night Window (23:00-04:59)"),
    ("is_online", "Card-Not-Present (Online)"),
    ("is_cross_border", "Cross-Border Origin"),
    ("log_geo_distance", "Geo Distance (Log km)"),
    ("travel_speed_risk", "Implied Travel Speed"),
    ("velocity_10m", "10-Min Swipe Velocity"),
    ("velocity_1h", "1-Hour Swipe Velocity"),
    ("recency_risk", "Short Gap Since Last Tx"),
    ("online_category_risk", "Online × Merchant Risk"),
]


def luhn_check(digits: str) -> bool:
    """Validate card number digits using the Luhn mod-10 checksum."""
    clean = "".join(ch for ch in str(digits) if ch.isdigit())
    if len(clean) < 13 or len(clean) > 19:
        return False
    total = 0
    alt = False
    for ch in reversed(clean):
        val = ord(ch) - 48
        if alt:
            val *= 2
            if val > 9:
                val -= 9
        total += val
        alt = not alt
    return total % 10 == 0


def detect_network(digits: str) -> str:
    """Detect card network from BIN prefix (Visa, Mastercard, RuPay, Amex)."""
    clean = "".join(ch for ch in str(digits) if ch.isdigit())
    if not clean:
        return "Unknown"
    if clean.startswith(("34", "37")):
        return "Amex"
    if (
        clean.startswith(("60", "81", "82", "508"))
        or clean.startswith(("6521", "6522"))
    ):
        return "RuPay"
    if clean.startswith("4"):
        return "Visa"
    if len(clean) >= 2 and 51 <= int(clean[:2]) <= 55:
        return "Mastercard"
    if len(clean) >= 4 and 2221 <= int(clean[:4]) <= 2720:
        return "Mastercard"
    return "Unknown"


def normalize_currency(currency: Any) -> tuple[str, dict[str, Any]]:
    code = str(currency or "USD").strip().upper()
    if code not in CURRENCIES:
        code = "USD"
    return code, CURRENCIES[code]


def _resolve_city_coords(city: Any) -> tuple[float, float, str] | None:
    if city is None:
        return None
    if isinstance(city, str):
        raw = city.strip().lower()
        key = raw.replace(" ", "_")
        if key == "new_delhi":
            key = "delhi"
        if key in CITIES:
            info = CITIES[key]
            return float(info["lat"]), float(info["lon"]), str(info["country"])
        for info in CITIES.values():
            label_lower = info["label"].lower()
            if label_lower == raw or label_lower.split(",", 1)[0].strip() == raw:
                return float(info["lat"]), float(info["lon"]), str(info["country"])
        return None
    if isinstance(city, dict) and "lat" in city and "lon" in city:
        return float(city["lat"]), float(city["lon"]), str(city.get("country", ""))
    if isinstance(city, (tuple, list)) and len(city) >= 2:
        return float(city[0]), float(city[1]), ""
    return None


def _normalize_city_key(city: Any, default: str = "mumbai") -> str:
    if isinstance(city, str):
        raw = city.strip().lower()
        candidate = "delhi" if raw.replace(" ", "_") == "new_delhi" else raw.replace(" ", "_")
        if candidate in CITIES:
            return candidate
        for c_key, info in CITIES.items():
            label_lower = info["label"].lower()
            if label_lower == raw or label_lower.split(",", 1)[0].strip() == raw:
                return c_key
    return default


def haversine_km(city_a: Any, city_b: Any) -> float:
    """Compute great-circle Haversine distance in kilometers between two cities or coordinates."""
    coords_a = _resolve_city_coords(city_a)
    coords_b = _resolve_city_coords(city_b)
    if coords_a is None or coords_b is None:
        return 0.0
    lat1, lon1, _ = coords_a
    lat2, lon2, _ = coords_b
    if abs(lat1 - lat2) < 1e-9 and abs(lon1 - lon2) < 1e-9:
        return 0.0

    radius_km = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return round(radius_km * c, 1)


def _sigmoid(z: float) -> float:
    if z >= 0.0:
        return 1.0 / (1.0 + math.exp(-min(z, 60.0)))
    e = math.exp(max(z, -60.0))
    return e / (1.0 + e)


def _parse_hour(tx_time: Any, tx_hour: Any = None) -> int:
    if tx_hour is not None:
        try:
            return max(0, min(23, int(tx_hour)))
        except (TypeError, ValueError):
            pass
    if isinstance(tx_time, str) and ":" in tx_time:
        part = tx_time.strip().split(":", 1)[0]
        try:
            return max(0, min(23, int(part)))
        except ValueError:
            pass
    return 12


def _extract_feature_vector(
    amount_usd: float,
    typical_amount: float,
    prior_risk: float,
    hour: int,
    is_online: bool,
    is_cross_border: bool,
    geo_distance_km: float,
    implied_speed_kmh: float,
    velocity_10m: int,
    velocity_1h: int,
    hours_since_last: float,
) -> list[float]:
    safe_amount = max(0.0, float(amount_usd))
    amt_ratio = min(10.0, safe_amount / max(float(typical_amount), 1.0))
    log_amt = math.log1p(safe_amount)
    late_night = 1.0 if (hour >= 23 or hour < 5) else 0.0
    online_f = 1.0 if is_online else 0.0
    cross_f = 1.0 if is_cross_border else 0.0
    log_dist = math.log1p(max(0.0, geo_distance_km))
    speed_risk = 0.0 if geo_distance_km < 50.0 else min(3.0, implied_speed_kmh / 900.0)
    vel10 = float(min(10, max(0, int(velocity_10m))))
    vel1h = float(min(25, max(int(vel10), int(velocity_1h))))
    recency_risk = 1.0 / (1.0 + max(0.0, float(hours_since_last)))
    return [
        log_amt,
        amt_ratio,
        float(prior_risk),
        late_night,
        online_f,
        cross_f,
        log_dist,
        speed_risk,
        vel10,
        vel1h,
        recency_risk,
        online_f * float(prior_risk),
    ]


def _interaction_risk_score(
    amount_usd: float,
    typical_amount: float,
    prior_risk: float,
    hour: int,
    is_online: bool,
    is_cross_border: bool,
    geo_distance_km: float,
    implied_speed_kmh: float,
    velocity_10m: int,
) -> float:
    amt_ratio = min(10.0, max(0.0, float(amount_usd)) / max(float(typical_amount), 1.0))
    late_night = hour >= 23 or hour < 5
    score = 0.05 + 0.18 * float(prior_risk)

    if geo_distance_km > 80.0 and implied_speed_kmh > 900.0:
        score += min(0.45, 0.28 + 0.10 * math.log1p((implied_speed_kmh - 900.0) / 500.0))
    elif geo_distance_km > 150.0 and implied_speed_kmh > 350.0:
        score += 0.14
    elif geo_distance_km > 200.0:
        score += 0.07

    if velocity_10m >= 4:
        score += 0.28
    elif velocity_10m == 3:
        score += 0.18
    elif velocity_10m == 2:
        score += 0.08

    if is_cross_border and is_online:
        score += 0.18
    elif is_cross_border:
        score += 0.09

    if late_night and amt_ratio >= 2.0:
        score += 0.13
    elif late_night:
        score += 0.05

    if amt_ratio >= 4.0:
        score += 0.18
    elif amt_ratio >= 2.2:
        score += 0.09

    if is_online and prior_risk >= 0.40:
        score += 0.09

    if (
        geo_distance_km < 25.0
        and not is_cross_border
        and velocity_10m <= 1
        and amt_ratio <= 1.5
        and not late_night
    ):
        score *= 0.50

    return max(0.01, min(0.99, score))


def _generate_synthetic_dataset(
    n_samples: int = 4500, seed: int = 42
) -> tuple[list[list[float]], list[int]]:
    rng = random.Random(seed)
    cat_list = list(MERCHANT_CATEGORIES.items())
    features: list[list[float]] = []
    labels: list[int] = []

    for _ in range(n_samples):
        cat_name, cat_meta = cat_list[int(rng.random() * len(cat_list))]
        prior = float(cat_meta["prior_risk"])
        typical = float(cat_meta["typical_amount"])
        regime = rng.random()

        if regime < 0.62:
            amount = typical * math.exp(rng.gauss(0.0, 0.45))
            hour = rng.randint(7, 21) if rng.random() < 0.90 else rng.randint(0, 4)
            online_prob = 0.70 if cat_name in ("online_retail", "crypto_digital") else 0.25
            is_online = rng.random() < online_prob
            is_cross_border = rng.random() < 0.04
            geo_dist = 0.0 if rng.random() < 0.78 else rng.random() * 250.0
            hours_since = 4.0 + rng.random() * 96.0
            vel10 = 1 if rng.random() < 0.92 else 2
            vel1h = vel10 + (0 if rng.random() < 0.80 else 1)
        elif regime < 0.82:
            amount = typical * (1.2 + rng.random() * 2.2)
            hour = rng.randint(0, 3) if rng.random() < 0.35 else rng.randint(8, 22)
            is_online = rng.random() < 0.60
            is_cross_border = rng.random() < 0.25
            geo_dist = 0.0 if rng.random() < 0.45 else (150.0 + rng.random() * 1000.0)
            hours_since = 1.5 + rng.random() * 10.0
            vel10 = 1 if rng.random() < 0.55 else 2
            vel1h = vel10 + rng.randint(0, 2)
        else:
            amount = typical * (2.8 + rng.random() * 7.5)
            if rng.random() < 0.68:
                hour = rng.randint(0, 3) if rng.random() < 0.80 else 23
            else:
                hour = rng.randint(0, 23)
            is_online = rng.random() < 0.85
            is_cross_border = rng.random() < 0.75
            geo_dist = (800.0 + rng.random() * 10000.0) if rng.random() < 0.82 else rng.random() * 40.0
            hours_since = 0.06 + rng.random() * 1.2
            vel10 = rng.randint(3, 7)
            vel1h = vel10 + rng.randint(1, 5)

        amount = max(2.0, amount)
        speed = geo_dist / max(hours_since, 0.05) if geo_dist > 0.0 else 0.0
        amt_ratio = min(10.0, amount / max(typical, 1.0))
        late_night = 1.0 if (hour >= 23 or hour < 5) else 0.0
        speed_risk = 0.0 if geo_dist < 50.0 else min(3.0, speed / 900.0)

        true_logit = (
            -4.15
            + 0.14 * math.log1p(amount)
            + 0.26 * max(0.0, amt_ratio - 1.0)
            + 1.65 * prior
            + 0.65 * late_night
            + 0.55 * (1.0 if is_online else 0.0)
            + 0.95 * (1.0 if is_cross_border else 0.0)
            + 0.08 * math.log1p(geo_dist)
            + 1.30 * speed_risk
            + 0.62 * max(0, vel10 - 1)
            + 0.12 * max(0, vel1h - 1)
            + 0.55 * (1.0 / (1.0 + hours_since))
            + rng.gauss(0.0, 0.45)
        )
        label = 1 if rng.random() < _sigmoid(true_logit) else 0
        features.append(
            _extract_feature_vector(
                amount_usd=amount,
                typical_amount=typical,
                prior_risk=prior,
                hour=hour,
                is_online=is_online,
                is_cross_border=is_cross_border,
                geo_distance_km=geo_dist,
                implied_speed_kmh=speed,
                velocity_10m=vel10,
                velocity_1h=vel1h,
                hours_since_last=hours_since,
            )
        )
        labels.append(label)

    return features, labels


def _compute_roc_auc(probs: list[float], labels: list[int]) -> float:
    """Compute ROC-AUC in pure Python via average-rank Mann-Whitney U."""
    n = len(labels)
    pos = sum(labels)
    neg = n - pos
    if pos == 0 or neg == 0:
        return 0.5

    paired = sorted(zip(probs, labels), key=lambda item: item[0])
    rank_sum_pos = 0.0
    idx = 0
    while idx < n:
        end = idx + 1
        while end < n and paired[end][0] == paired[idx][0]:
            end += 1
        avg_rank = 0.5 * ((idx + 1) + end)
        for k in range(idx, end):
            if paired[k][1] == 1:
                rank_sum_pos += avg_rank
        idx = end

    auc = (rank_sum_pos - pos * (pos + 1) / 2.0) / (pos * neg)
    return round(max(0.0, min(1.0, auc)), 4)


def _evaluate_holdout(
    weights: list[float],
    bias: float,
    means: list[float],
    stds: list[float],
    n_val: int = 1000,
    val_seed: int = 1337,
) -> dict[str, float]:
    val_x, val_y = _generate_synthetic_dataset(n_samples=n_val, seed=val_seed)
    d = len(weights)
    inv_stds = [1.0 / s for s in stds]

    probs: list[float] = []
    tp = fp = tn = fn = 0
    for idx, row in enumerate(val_x):
        z = bias
        for j in range(d):
            z += weights[j] * (row[j] - means[j]) * inv_stds[j]
        p = _sigmoid(z)
        probs.append(p)
        pred = 1 if p >= 0.5 else 0
        actual = val_y[idx]
        if pred == 1 and actual == 1:
            tp += 1
        elif pred == 1 and actual == 0:
            fp += 1
        elif pred == 0 and actual == 0:
            tn += 1
        else:
            fn += 1

    accuracy = (tp + tn) / max(1, len(val_y))
    precision = tp / max(1, tp + fp)
    recall = tp / max(1, tp + fn)
    f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    roc_auc = _compute_roc_auc(probs, val_y)

    return {
        "validation_size": n_val,
        "validation_accuracy": round(accuracy, 4),
        "validation_precision": round(precision, 4),
        "validation_recall": round(recall, 4),
        "validation_f1": round(f1, 4),
        "validation_roc_auc": roc_auc,
    }


def _train_logistic_regression(
    n_samples: int = 4500,
    seed: int = 42,
    epochs: int = 9,
    batch_size: int = 128,
    learning_rate: float = 0.32,
    momentum: float = 0.85,
    l2_lambda: float = 0.002,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    raw_x, labels = _generate_synthetic_dataset(n_samples=n_samples, seed=seed)
    n = len(raw_x)
    d = len(raw_x[0])

    means = [0.0] * d
    for row in raw_x:
        for j in range(d):
            means[j] += row[j]
    inv_n = 1.0 / n
    means = [m * inv_n for m in means]

    vars_ = [0.0] * d
    for row in raw_x:
        for j in range(d):
            diff = row[j] - means[j]
            vars_[j] += diff * diff
    stds = [max(1e-6, math.sqrt(v * inv_n)) for v in vars_]
    inv_stds = [1.0 / s for s in stds]

    x_std = [
        [(row[j] - means[j]) * inv_stds[j] for j in range(d)]
        for row in raw_x
    ]

    weights = [0.0] * d
    bias = 0.0
    v_w = [0.0] * d
    v_b = 0.0

    for _ in range(epochs):
        for start in range(0, n, batch_size):
            end = min(n, start + batch_size)
            m = end - start
            inv_m = 1.0 / m
            grad_w = [0.0] * d
            grad_b = 0.0

            for idx in range(start, end):
                row = x_std[idx]
                z = bias
                for j in range(d):
                    z += weights[j] * row[j]
                err = _sigmoid(z) - labels[idx]
                grad_b += err
                for j in range(d):
                    grad_w[j] += err * row[j]

            v_b = momentum * v_b + learning_rate * (grad_b * inv_m)
            bias -= v_b
            for j in range(d):
                v_w[j] = momentum * v_w[j] + learning_rate * (
                    grad_w[j] * inv_m + l2_lambda * weights[j]
                )
                weights[j] -= v_w[j]

    correct = 0
    for idx in range(n):
        row = x_std[idx]
        z = bias
        for j in range(d):
            z += weights[j] * row[j]
        pred = 1 if _sigmoid(z) >= 0.5 else 0
        if pred == labels[idx]:
            correct += 1

    holdout = _evaluate_holdout(
        weights=weights,
        bias=bias,
        means=means,
        stds=stds,
        n_val=1000,
        val_seed=1337,
    )

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "version": _MODEL_VERSION,
        "algorithm": "Standardized L2 Logistic Regression + Non-Linear Interaction Blend",
        "dataset_size": n,
        "seed": seed,
        "epochs": epochs,
        "batch_size": batch_size,
        "l2_lambda": l2_lambda,
        "blend_weights": {"logistic_regression": 0.70, "nonlinear_interaction": 0.30},
        "train_accuracy": round(correct / n, 4),
        "positive_rate": round(sum(labels) / n, 4),
        **holdout,
        "training_time_ms": elapsed_ms,
        "means": means,
        "stds": stds,
        "weights": weights,
        "bias": bias,
    }


def _load_or_train_state(use_cache: bool = True) -> dict[str, Any]:
    global _IN_MEMORY_STATE
    if use_cache and _IN_MEMORY_STATE is not None:
        return _IN_MEMORY_STATE

    if use_cache and MODEL_CACHE_PATH.exists():
        try:
            cached = json.loads(MODEL_CACHE_PATH.read_text(encoding="utf-8"))
            if (
                isinstance(cached, dict)
                and cached.get("version") == _MODEL_VERSION
                and len(cached.get("weights", [])) == len(_FEATURE_SPECS)
                and "validation_roc_auc" in cached
            ):
                _IN_MEMORY_STATE = cached
                return cached
        except (OSError, json.JSONDecodeError):
            pass

    state = _train_logistic_regression()
    if use_cache:
        _IN_MEMORY_STATE = state
        try:
            MODEL_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            MODEL_CACHE_PATH.write_text(json.dumps(state), encoding="utf-8")
        except OSError:
            pass
    return state


class FraudMLEngine:
    """Zero-dependency credit card fraud risk scoring engine."""

    def __init__(self, use_cache: bool = True) -> None:
        self.state = _load_or_train_state(use_cache=use_cache)
        self.weights: list[float] = [float(w) for w in self.state["weights"]]
        self.bias: float = float(self.state["bias"])
        self.means: list[float] = [float(m) for m in self.state["means"]]
        self.stds: list[float] = [float(s) for s in self.state["stds"]]

    def get_model_info(self) -> dict[str, Any]:
        return {
            "version": self.state["version"],
            "algorithm": self.state["algorithm"],
            "dataset_size": self.state["dataset_size"],
            "epochs": self.state["epochs"],
            "l2_lambda": self.state["l2_lambda"],
            "blend_weights": self.state["blend_weights"],
            "train_accuracy": self.state["train_accuracy"],
            "positive_rate": self.state["positive_rate"],
            "validation_size": self.state["validation_size"],
            "validation_accuracy": self.state["validation_accuracy"],
            "validation_precision": self.state["validation_precision"],
            "validation_recall": self.state["validation_recall"],
            "validation_f1": self.state["validation_f1"],
            "validation_roc_auc": self.state["validation_roc_auc"],
            "training_time_ms": self.state["training_time_ms"],
        }

    def predict(self, features_input: dict[str, Any]) -> dict[str, Any]:
        """Score a transaction and return calibrated risk, telemetry, and explanations."""
        raw_amount = max(0.0, float(features_input.get("amount", 50.0)))
        currency_code, currency_meta = normalize_currency(features_input.get("currency", "USD"))
        rate_to_usd = float(currency_meta["rate_to_usd"])
        currency_symbol = str(currency_meta["symbol"])
        amount_usd = round(raw_amount * rate_to_usd, 2)

        tx_time = str(features_input.get("tx_time") or features_input.get("time") or "12:00")
        hour = _parse_hour(tx_time, features_input.get("tx_hour"))

        cat_raw = str(
            features_input.get("merchant_category")
            or features_input.get("category")
            or "online_retail"
        ).strip().lower()
        if cat_raw not in MERCHANT_CATEGORIES:
            cat_raw = "online_retail"
        cat_meta = MERCHANT_CATEGORIES[cat_raw]
        prior_risk = float(cat_meta["prior_risk"])
        category_typical_usd = float(cat_meta["typical_amount"])

        card_tx_count = int(features_input.get("card_tx_count") or 0)
        card_avg_raw = features_input.get("card_avg_amount_usd")
        card_avg_amount_usd = float(card_avg_raw) if card_avg_raw is not None else 0.0
        confirmed_fraud_count = int(features_input.get("confirmed_fraud_count") or 0)
        cleared_count = int(features_input.get("cleared_count") or 0)

        duplicate_pan_count = max(1, int(features_input.get("duplicate_pan_count") or 1))
        identity_mismatch = bool(features_input.get("identity_mismatch", False))
        authorized_joint = bool(features_input.get("authorized_joint", False))

        if card_tx_count >= 2 and card_avg_amount_usd > 0.0:
            effective_typical_usd = 0.50 * category_typical_usd + 0.50 * card_avg_amount_usd
        else:
            effective_typical_usd = category_typical_usd

        tx_city = _normalize_city_key(
            features_input.get("tx_city") or features_input.get("city"),
            default="mumbai",
        )
        home_city = _normalize_city_key(
            features_input.get("home_city"),
            default=tx_city,
        )
        previous_city_raw = features_input.get("previous_city")
        ref_city = (
            _normalize_city_key(previous_city_raw, default=home_city)
            if previous_city_raw
            else home_city
        )

        is_online = bool(features_input.get("is_online", False))
        hours_since_last = max(0.0, float(features_input.get("hours_since_last", 24.0)))
        velocity_10m = max(1, int(features_input.get("velocity_10m", 1)))
        velocity_1h = max(velocity_10m, int(features_input.get("velocity_1h", velocity_10m)))

        geo_distance_km = haversine_km(ref_city, tx_city)
        implied_speed_kmh = (
            round(geo_distance_km / max(hours_since_last, 0.05), 1)
            if geo_distance_km > 0.0
            else 0.0
        )

        tx_country = CITIES[tx_city]["country"]
        home_country = CITIES[home_city]["country"]
        ref_country = CITIES[ref_city]["country"]
        is_cross_border = (tx_country != home_country) or (tx_country != ref_country)

        vec = _extract_feature_vector(
            amount_usd=amount_usd,
            typical_amount=effective_typical_usd,
            prior_risk=prior_risk,
            hour=hour,
            is_online=is_online,
            is_cross_border=is_cross_border,
            geo_distance_km=geo_distance_km,
            implied_speed_kmh=implied_speed_kmh,
            velocity_10m=velocity_10m,
            velocity_1h=velocity_1h,
            hours_since_last=hours_since_last,
        )

        z = self.bias
        contributions: list[dict[str, Any]] = []
        for idx, (feat_key, feat_label) in enumerate(_FEATURE_SPECS):
            standardized = (vec[idx] - self.means[idx]) / self.stds[idx]
            contrib = self.weights[idx] * standardized
            z += contrib
            contributions.append(
                {
                    "feature": feat_key,
                    "label": feat_label,
                    "contribution": round(contrib, 3),
                }
            )
        contributions.sort(key=lambda item: abs(item["contribution"]), reverse=True)

        lr_prob = _sigmoid(z)
        inter_prob = _interaction_risk_score(
            amount_usd=amount_usd,
            typical_amount=effective_typical_usd,
            prior_risk=prior_risk,
            hour=hour,
            is_online=is_online,
            is_cross_border=is_cross_border,
            geo_distance_km=geo_distance_km,
            implied_speed_kmh=implied_speed_kmh,
            velocity_10m=velocity_10m,
        )

        blended_prob = 0.70 * lr_prob + 0.30 * inter_prob
        if confirmed_fraud_count >= 1:
            blended_prob = min(
                0.999,
                blended_prob + min(0.24, 0.14 + 0.05 * (confirmed_fraud_count - 1)),
            )
        elif cleared_count >= 1:
            blended_prob = max(0.01, blended_prob - min(0.05, 0.025 * cleared_count))

        if identity_mismatch and not authorized_joint:
            blended_prob = min(0.999, blended_prob + 0.36)

        risk_score = round(max(0.0, min(99.9, blended_prob * 100.0)), 1)

        if risk_score >= 70.0:
            risk_level = "HIGH"
            decision = "BLOCK_AND_FREEZE"
        elif risk_score >= 35.0:
            risk_level = "MEDIUM"
            decision = "CHALLENGE"
        else:
            risk_level = "LOW"
            decision = "APPROVE"

        amt_ratio = amount_usd / max(effective_typical_usd, 1.0)
        late_night = hour >= 23 or hour < 5
        reason_tags = _build_reason_tags(
            raw_amount=raw_amount,
            amount_usd=amount_usd,
            currency_code=currency_code,
            currency_symbol=currency_symbol,
            amt_ratio=amt_ratio,
            cat_label=str(cat_meta["label"]),
            prior_risk=prior_risk,
            late_night=late_night,
            tx_time=tx_time,
            is_online=is_online,
            is_cross_border=is_cross_border,
            tx_city_label=str(CITIES[tx_city]["label"]),
            ref_city_label=str(CITIES[ref_city]["label"]),
            geo_distance_km=geo_distance_km,
            implied_speed_kmh=implied_speed_kmh,
            hours_since_last=hours_since_last,
            velocity_10m=velocity_10m,
            velocity_1h=velocity_1h,
            confirmed_fraud_count=confirmed_fraud_count,
            cleared_count=cleared_count,
            card_tx_count=card_tx_count,
            card_avg_amount_usd=card_avg_amount_usd,
        )

        if identity_mismatch and not authorized_joint:
            reason_tags.insert(
                0,
                {
                    "code": "DUPLICATE_PAN_CLONE",
                    "label": "Duplicate / Cloned PAN Detected",
                    "polarity": "risk",
                    "impact": "high",
                    "detail": (
                        f"Same card number observed across {duplicate_pan_count} distinct "
                        "cardholder/expiry identities. Potential card cloning or skimmed PAN."
                    ),
                },
            )
        elif authorized_joint and duplicate_pan_count > 1:
            reason_tags.append(
                {
                    "code": "AUTHORIZED_JOINT_CARD",
                    "label": "Authorized Joint Cardholders",
                    "polarity": "trust",
                    "impact": "medium",
                    "detail": (
                        f"{duplicate_pan_count} cardholder identities are analyst-authorized "
                        "to share this PAN."
                    ),
                }
            )

        model_info = self.get_model_info()
        model_info["lr_score"] = round(lr_prob * 100.0, 1)
        model_info["interaction_score"] = round(inter_prob * 100.0, 1)

        return {
            "risk_score": risk_score,
            "risk_level": risk_level,
            "decision": decision,
            "amount_usd": amount_usd,
            "currency": currency_code,
            "geo_distance_km": geo_distance_km,
            "implied_speed_kmh": implied_speed_kmh,
            "is_cross_border": is_cross_border,
            "reason_tags": reason_tags,
            "feature_contributions": contributions,
            "model_info": model_info,
        }


def _format_display_amount(raw_amount: float, amount_usd: float, currency_code: str, currency_symbol: str) -> str:
    formatted = f"{currency_symbol}{raw_amount:,.2f}"
    if currency_code != "USD":
        return f"{formatted} (${amount_usd:,.2f} USD)"
    return formatted


def _build_reason_tags(
    *,
    raw_amount: float,
    amount_usd: float,
    currency_code: str,
    currency_symbol: str,
    amt_ratio: float,
    cat_label: str,
    prior_risk: float,
    late_night: bool,
    tx_time: str,
    is_online: bool,
    is_cross_border: bool,
    tx_city_label: str,
    ref_city_label: str,
    geo_distance_km: float,
    implied_speed_kmh: float,
    hours_since_last: float,
    velocity_10m: int,
    velocity_1h: int,
    confirmed_fraud_count: int = 0,
    cleared_count: int = 0,
    card_tx_count: int = 0,
    card_avg_amount_usd: float = 0.0,
) -> list[dict[str, Any]]:
    tags: list[dict[str, Any]] = []
    amt_display = _format_display_amount(raw_amount, amount_usd, currency_code, currency_symbol)

    if confirmed_fraud_count >= 1:
        tags.append(
            {
                "code": "PRIOR_CONFIRMED_FRAUD",
                "label": "Prior Confirmed Fraud on Token",
                "polarity": "risk",
                "impact": "high",
                "detail": f"Card token has {confirmed_fraud_count} prior analyst-confirmed fraud event(s).",
            }
        )
    elif cleared_count >= 1:
        tags.append(
            {
                "code": "ANALYST_TRUST_HISTORY",
                "label": "Analyst-Cleared Card History",
                "polarity": "trust",
                "impact": "medium",
                "detail": f"Card token has {cleared_count} previously analyst-cleared transaction(s).",
            }
        )

    if geo_distance_km > 80.0 and implied_speed_kmh > 900.0:
        tags.append(
            {
                "code": "IMPOSSIBLE_TRAVEL",
                "label": "Impossible Travel Velocity",
                "polarity": "risk",
                "impact": "high",
                "detail": (
                    f"{geo_distance_km:,.1f} km from {ref_city_label} to {tx_city_label} "
                    f"in {hours_since_last:.2f}h ({implied_speed_kmh:,.0f} km/h)."
                ),
            }
        )
    elif geo_distance_km > 150.0:
        tags.append(
            {
                "code": "GEO_ANOMALY",
                "label": "Unusual Location Shift",
                "polarity": "risk",
                "impact": "medium",
                "detail": f"Transaction occurred {geo_distance_km:,.1f} km from {ref_city_label}.",
            }
        )
    elif geo_distance_km < 25.0 and not is_cross_border:
        tags.append(
            {
                "code": "HOME_CITY_MATCH",
                "label": "Home Location Consistent",
                "polarity": "trust",
                "impact": "high",
                "detail": f"Matches cardholder region ({tx_city_label}).",
            }
        )

    if is_cross_border:
        tags.append(
            {
                "code": "CROSS_BORDER",
                "label": "Cross-Border Origin",
                "polarity": "risk",
                "impact": "high",
                "detail": f"Cross-border spend detected between {ref_city_label} and {tx_city_label}.",
            }
        )

    if velocity_10m >= 3 or velocity_1h >= 5:
        tags.append(
            {
                "code": "HIGH_VELOCITY",
                "label": "Burst Swipe Velocity",
                "polarity": "risk",
                "impact": "high",
                "detail": f"{velocity_10m} swipes in 10m ({velocity_1h} in 1h) indicates card testing or rapid drain.",
            }
        )
    elif velocity_10m == 2:
        tags.append(
            {
                "code": "ELEVATED_VELOCITY",
                "label": "Repeat 10m Activity",
                "polarity": "risk",
                "impact": "medium",
                "detail": f"{velocity_10m} transactions within 10 minutes.",
            }
        )
    else:
        tags.append(
            {
                "code": "NORMAL_VELOCITY",
                "label": "Normal Swipe Cadence",
                "polarity": "trust",
                "impact": "medium",
                "detail": "Single transaction in recent 10-minute window.",
            }
        )

    baseline_note = (
        f" (cardholder avg ${card_avg_amount_usd:,.2f} USD)"
        if card_tx_count >= 2 and card_avg_amount_usd > 0.0
        else ""
    )

    if amt_ratio >= 3.0 or amount_usd >= 1500.0:
        tags.append(
            {
                "code": "AMOUNT_SPIKE",
                "label": "Abnormal Spend Spike",
                "polarity": "risk",
                "impact": "high",
                "detail": f"{amt_display} is {amt_ratio:.1f}x baseline {cat_label} spend{baseline_note}.",
            }
        )
    elif amt_ratio >= 1.8:
        tags.append(
            {
                "code": "ELEVATED_AMOUNT",
                "label": "Elevated Ticket Size",
                "polarity": "risk",
                "impact": "medium",
                "detail": f"{amt_display} is {amt_ratio:.1f}x baseline {cat_label} ticket{baseline_note}.",
            }
        )
    else:
        tags.append(
            {
                "code": "TYPICAL_SPEND",
                "label": "Within Typical Spend",
                "polarity": "trust",
                "impact": "medium",
                "detail": f"{amt_display} aligns with normal {cat_label} activity{baseline_note}.",
            }
        )

    if prior_risk >= 0.45:
        tags.append(
            {
                "code": "HIGH_RISK_MERCHANT",
                "label": "High-Risk Merchant MCC",
                "polarity": "risk",
                "impact": "high",
                "detail": f"{cat_label} carries elevated fraud exposure (prior {prior_risk:.0%}).",
            }
        )
    elif prior_risk <= 0.16:
        tags.append(
            {
                "code": "LOW_RISK_MERCHANT",
                "label": "Routine Everyday Merchant",
                "polarity": "trust",
                "impact": "medium",
                "detail": f"{cat_label} has low historical chargeback rate.",
            }
        )

    if late_night:
        tags.append(
            {
                "code": "LATE_NIGHT_WINDOW",
                "label": "Late-Night Window",
                "polarity": "risk",
                "impact": "medium",
                "detail": f"Transaction at {tx_time} falls in high-risk nocturnal hours.",
            }
        )
    else:
        tags.append(
            {
                "code": "DAYTIME_ACTIVITY",
                "label": "Normal Business Hours",
                "polarity": "trust",
                "impact": "low",
                "detail": f"Transaction timestamp {tx_time} matches daytime behavior.",
            }
        )

    if is_online:
        tags.append(
            {
                "code": "CARD_NOT_PRESENT",
                "label": "Card-Not-Present (Online)",
                "polarity": "risk",
                "impact": "medium",
                "detail": "Remote checkout without physical EMV chip authentication.",
            }
        )
    else:
        tags.append(
            {
                "code": "CARD_PRESENT_EMV",
                "label": "Card-Present EMV Swipe",
                "polarity": "trust",
                "impact": "medium",
                "detail": "In-person terminal transaction with physical card verification.",
            }
        )

    return tags
