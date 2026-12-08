"""
Webhooks API — PBI Score
Stripe webhook handler for subscription lifecycle events.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import stripe
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.auth.dependencies import invalidate_plan_cache
from app.core.stripe_client import PRICE_TO_PLAN, STRIPE_WEBHOOK_SECRET, stripe_configured
from app.core.supabase_client import supabase_admin

router = APIRouter()
limiter = Limiter(key_func=get_remote_address)
logger = logging.getLogger(__name__)


def _update_subscription(customer_id: str, plan: str, status: str,
                         subscription_id: str | None = None,
                         period_end: datetime | None = None) -> None:
    """Sync subscription data to both subscriptions and profiles tables."""
    if not supabase_admin:
        logger.error("supabase_admin not configured, cannot update subscription")
        return

    # Find user by stripe_customer_id in profiles
    result = (
        supabase_admin.table("profiles")
        .select("id")
        .eq("stripe_customer_id", customer_id)
        .limit(1)
        .execute()
    )
    if not result.data:
        logger.warning("No profile found for stripe customer %s", customer_id)
        return

    user_id = result.data[0]["id"]

    # Invalidate plan cache so the user sees the change immediately
    invalidate_plan_cache(user_id)

    # Update profiles.plan
    supabase_admin.table("profiles").update(
        {"plan": plan}
    ).eq("id", user_id).execute()

    # Upsert subscriptions record
    sub_data: dict = {
        "user_id": user_id,
        "stripe_customer_id": customer_id,
        "status": status,
        "plan": plan,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if subscription_id:
        sub_data["stripe_subscription_id"] = subscription_id
    if period_end:
        sub_data["current_period_end"] = period_end.isoformat()

    supabase_admin.table("subscriptions").upsert(
        sub_data, on_conflict="user_id"
    ).execute()


@router.post("/webhooks/stripe")
@limiter.limit("300/minute")
async def stripe_webhook(request: Request):
    """Handle Stripe webhook events. No auth required — validated via signature."""
    if not stripe_configured:
        raise HTTPException(status_code=503, detail="Stripe is not configured")

    body = await request.body()
    sig_header = request.headers.get("stripe-signature")

    if not sig_header:
        raise HTTPException(status_code=400, detail="Missing stripe-signature header")

    try:
        event = stripe.Webhook.construct_event(
            body, sig_header, STRIPE_WEBHOOK_SECRET
        )
    except stripe.SignatureVerificationError:
        raise HTTPException(status_code=400, detail="Invalid signature")
    except Exception as e:
        logger.error("Webhook construction failed: %s", e)
        raise HTTPException(status_code=400, detail="Invalid payload")

    event_type = event["type"]
    event_id = event["id"]
    data = event["data"]["object"]

    # Idempotency: atomically insert event; if it already exists, skip processing.
    # Uses ON CONFLICT (requires PK/unique on webhook_events.id) to avoid race conditions.
    if supabase_admin:
        try:
            result = (
                supabase_admin.table("webhook_events")
                .upsert({"id": event_id, "event_type": event_type}, on_conflict="id", ignore_duplicates=True)
                .execute()
            )
            # upsert with ignore_duplicates returns empty data for duplicates
            if not result.data:
                logger.info("Skipping duplicate webhook event: %s", event_id)
                return JSONResponse(content={"status": "duplicate"})
        except Exception as e:
            logger.warning("Failed to record webhook event %s: %s", event_id, e)

    try:
        if event_type == "checkout.session.completed":
            _handle_checkout_completed(data)
        elif event_type in ("customer.subscription.created", "customer.subscription.updated"):
            _handle_subscription_updated(data)
        elif event_type == "customer.subscription.deleted":
            _handle_subscription_deleted(data)
        elif event_type == "invoice.payment_failed":
            _handle_payment_failed(data)
        else:
            logger.info("Unhandled webhook event: %s", event_type)
    except (ConnectionError, TimeoutError, OSError) as e:
        # Transient errors — return 500 so Stripe retries
        logger.error("Transient webhook error for %s (will retry): %s", event_type, type(e).__name__)
        return JSONResponse(content={"error": "temporary"}, status_code=500)
    except Exception as e:
        # Non-transient errors — return 200 to prevent Stripe retry storms
        logger.error("Webhook handler error for %s: %s", event_type, type(e).__name__, exc_info=True)

    return JSONResponse(content={"status": "ok"})


def _resolve_plan_from_subscription(subscription_id: str) -> str:
    """Look up plan name from a Stripe subscription's price ID."""
    try:
        sub = stripe.Subscription.retrieve(subscription_id)
        price_id = sub["items"]["data"][0]["price"]["id"]
        return PRICE_TO_PLAN.get(price_id, "pro")
    except Exception as e:
        logger.warning("Failed to resolve plan from subscription %s: %s", subscription_id, e)
        return "pro"


def _handle_checkout_completed(session: dict) -> None:
    """Upgrade user after successful checkout (Pro or Enterprise)."""
    customer_id = session.get("customer")
    subscription_id = session.get("subscription")
    if not customer_id:
        logger.warning("checkout.session.completed missing customer")
        return

    # Determine plan: metadata (set at checkout) → subscription price lookup → fallback
    metadata = session.get("metadata") or {}
    plan = metadata.get("plan")
    if not plan and subscription_id:
        plan = _resolve_plan_from_subscription(subscription_id)
    plan = plan or "pro"

    _update_subscription(
        customer_id=customer_id,
        plan=plan,
        status="active",
        subscription_id=subscription_id,
    )
    logger.info("User upgraded to %s via checkout: customer=%s", plan, customer_id)


def _handle_subscription_updated(subscription: dict) -> None:
    """Sync subscription status changes."""
    customer_id = subscription.get("customer")
    sub_status = subscription.get("status", "active")
    sub_id = subscription.get("id")
    period_end_ts = subscription.get("current_period_end")

    if not customer_id:
        return

    period_end = None
    if period_end_ts:
        period_end = datetime.fromtimestamp(period_end_ts, tz=timezone.utc)

    # Determine plan from subscription price, fallback to "free" if not active
    if sub_status == "active":
        items = subscription.get("items", {}).get("data", [])
        price_id = items[0]["price"]["id"] if items else None
        plan = PRICE_TO_PLAN.get(price_id, "pro") if price_id else "pro"
    else:
        plan = "free"

    _update_subscription(
        customer_id=customer_id,
        plan=plan,
        status=sub_status,
        subscription_id=sub_id,
        period_end=period_end,
    )
    logger.info("Subscription updated: customer=%s status=%s plan=%s", customer_id, sub_status, plan)


def _handle_subscription_deleted(subscription: dict) -> None:
    """Downgrade user to free when subscription is cancelled."""
    customer_id = subscription.get("customer")
    if not customer_id:
        return

    _update_subscription(
        customer_id=customer_id,
        plan="free",
        status="cancelled",
        subscription_id=subscription.get("id"),
    )
    logger.info("Subscription cancelled, downgraded to free: customer=%s", customer_id)


def _handle_payment_failed(invoice: dict) -> None:
    """Log payment failure for monitoring."""
    customer_id = invoice.get("customer")
    logger.warning(
        "Payment failed for customer %s, invoice %s",
        customer_id, invoice.get("id"),
    )
