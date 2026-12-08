"""Stripe client configuration singleton.

Gracefully handles missing env vars so tests can import without crashing.
In production, STRIPE_SECRET_KEY must be set.
"""
from __future__ import annotations

import os

import stripe

STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "")
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
STRIPE_PRICE_ID = os.environ.get("STRIPE_PRICE_ID", "")  # Legacy — Pro monthly
STRIPE_PRICES = {
    "pro_monthly": os.environ.get("STRIPE_PRICE_PRO_MONTHLY", os.environ.get("STRIPE_PRICE_ID", "")),
    "pro_annual": os.environ.get("STRIPE_PRICE_PRO_ANNUAL", ""),
    "enterprise_monthly": os.environ.get("STRIPE_PRICE_ENTERPRISE_MONTHLY", ""),
    "enterprise_annual": os.environ.get("STRIPE_PRICE_ENTERPRISE_ANNUAL", ""),
}
APP_URL = os.environ.get("APP_URL", "http://localhost:8001")

# Reverse lookup: price_id → plan name (pro / enterprise)
PRICE_TO_PLAN: dict[str, str] = {}
for key, pid in STRIPE_PRICES.items():
    if pid:
        PRICE_TO_PLAN[pid] = key.rsplit("_", 1)[0]  # "pro_monthly" → "pro"
if STRIPE_PRICE_ID:
    PRICE_TO_PLAN[STRIPE_PRICE_ID] = "pro"  # legacy

stripe_configured = bool(STRIPE_SECRET_KEY)

if stripe_configured:
    stripe.api_key = STRIPE_SECRET_KEY
