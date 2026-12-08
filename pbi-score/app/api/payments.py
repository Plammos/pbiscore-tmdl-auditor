"""
Payments API — PBI Score
Stripe checkout, customer portal, and usage endpoints.
"""
from __future__ import annotations

import logging

import stripe
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from app.auth.dependencies import AuthUser, require_auth
from app.core.csrf import validate_csrf_token
from app.core.stripe_client import (
    STRIPE_PRICE_ID,
    STRIPE_PRICES,
    APP_URL,
    stripe_configured,
)
from app.core.supabase_client import supabase_admin

router = APIRouter()
logger = logging.getLogger(__name__)

# ── Plan limits ──────────────────────────────────────────────────────────
PLAN_LIMITS = {
    "free": 3,
    "pro": 50,
    "enterprise": 999999,  # Unlimited
}


def _get_or_create_stripe_customer(user: AuthUser) -> str:
    """Get existing or create new Stripe customer for a Supabase user."""
    if not supabase_admin:
        raise HTTPException(status_code=503, detail="Database not configured")

    # Check if user already has a stripe_customer_id
    profile = (
        supabase_admin.table("profiles")
        .select("stripe_customer_id")
        .eq("id", user.id)
        .single()
        .execute()
    )

    if profile.data and profile.data.get("stripe_customer_id"):
        return profile.data["stripe_customer_id"]

    # Create new Stripe customer
    customer = stripe.Customer.create(
        email=user.email,
        metadata={"supabase_user_id": user.id},
    )

    # Store in profiles
    supabase_admin.table("profiles").update(
        {"stripe_customer_id": customer.id}
    ).eq("id", user.id).execute()

    return customer.id


@router.post("/checkout-session")
async def create_checkout_session(request: Request, user: AuthUser = Depends(require_auth)):
    validate_csrf_token(request)
    """Create a Stripe Checkout session for upgrading."""
    if not stripe_configured:
        raise HTTPException(status_code=503, detail="Stripe is not configured")

    if user.plan == "pro":
        raise HTTPException(status_code=400, detail="Already on Pro plan")

    if user.plan == "enterprise":
        raise HTTPException(status_code=400, detail="Already on Enterprise plan")

    # Parse requested plan from body
    try:
        body = await request.json()
    except Exception:
        body = {}

    price_key = body.get("price_key", "pro_monthly")
    price_id = STRIPE_PRICES.get(price_key, STRIPE_PRICE_ID)

    if not price_id:
        raise HTTPException(status_code=400, detail="Invalid plan selected")

    customer_id = _get_or_create_stripe_customer(user)

    plan = price_key.rsplit("_", 1)[0]  # "pro_monthly" → "pro"

    session = stripe.checkout.Session.create(
        customer=customer_id,
        payment_method_types=["card"],
        line_items=[{"price": price_id, "quantity": 1}],
        mode="subscription",
        success_url=f"{APP_URL}/settings?checkout=success",
        cancel_url=f"{APP_URL}/pricing?checkout=cancel",
        metadata={"supabase_user_id": user.id, "plan": plan},
    )

    return JSONResponse(content={"url": session.url})


@router.post("/customer-portal")
async def create_customer_portal(request: Request, user: AuthUser = Depends(require_auth)):
    validate_csrf_token(request)
    """Create a Stripe Customer Portal session for managing billing."""
    if not stripe_configured:
        raise HTTPException(status_code=503, detail="Stripe is not configured")

    customer_id = _get_or_create_stripe_customer(user)

    session = stripe.billing_portal.Session.create(
        customer=customer_id,
        return_url=f"{APP_URL}/settings",
    )

    return JSONResponse(content={"url": session.url})


@router.get("/usage")
async def get_usage(user: AuthUser = Depends(require_auth)):
    """Return current plan, usage, and remaining audits."""
    if not supabase_admin:
        raise HTTPException(status_code=503, detail="Database not configured")

    plan = user.plan or "free"
    limit = PLAN_LIMITS.get(plan, 3)

    try:
        result = supabase_admin.rpc(
            "get_remaining_audits", {"p_user_id": user.id}
        ).execute()
        remaining = result.data if isinstance(result.data, int) else limit
    except Exception as e:
        logger.warning("Failed to call get_remaining_audits RPC: %s", type(e).__name__)
        remaining = limit

    used = max(limit - remaining, 0)

    return JSONResponse(content={
        "plan": plan,
        "limit": limit,
        "used": used,
        "remaining": remaining,
    })
