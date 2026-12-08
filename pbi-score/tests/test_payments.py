"""
Tests for Stripe payment integration (Phase 3).
Tests checkout, webhook handling, usage limits, and profile limits.
"""
import json
from unittest.mock import patch, MagicMock

import pytest


# ═══════════════════════════════════════════════════════════════════════
# Checkout Session Tests
# ═══════════════════════════════════════════════════════════════════════

class TestCheckoutSession:
    """POST /api/checkout-session endpoint tests."""

    def test_checkout_requires_auth(self, client):
        """Unauthenticated request redirects."""
        response = client.post("/api/checkout-session", follow_redirects=False)
        assert response.status_code in (307, 401, 403)

    def test_checkout_returns_503_when_stripe_not_configured(self, auth_client):
        """When Stripe env vars are missing, returns 503."""
        with patch("app.api.payments.stripe_configured", False):
            response = auth_client.post("/api/checkout-session")
            assert response.status_code == 503

    def test_checkout_rejects_pro_user(self, auth_client_pro):
        """Pro user cannot create another checkout session."""
        with patch("app.api.payments.stripe_configured", True):
            response = auth_client_pro.post("/api/checkout-session")
            assert response.status_code == 400
            assert "Already on Pro" in response.json()["detail"]

    def test_checkout_creates_session_with_correct_metadata(self, auth_client):
        """Checkout session includes plan in metadata."""
        with patch("app.api.payments.stripe_configured", True), \
             patch("app.api.payments.STRIPE_PRICES", {"pro_monthly": "price_pro_m"}), \
             patch("app.api.payments.STRIPE_PRICE_ID", "price_pro_m"), \
             patch("app.api.payments._get_or_create_stripe_customer", return_value="cus_test"), \
             patch("app.api.payments.stripe.checkout.Session.create") as mock_create:
            mock_create.return_value = MagicMock(url="https://checkout.stripe.com/test")

            response = auth_client.post(
                "/api/checkout-session",
                content=json.dumps({"price_key": "pro_monthly"}),
                headers={"content-type": "application/json"},
            )
            assert response.status_code == 200
            call_kwargs = mock_create.call_args[1]
            assert call_kwargs["metadata"]["plan"] == "pro"
            assert "supabase_user_id" in call_kwargs["metadata"]

    def test_checkout_defaults_to_pro_monthly(self, auth_client):
        """Empty body defaults to pro_monthly."""
        with patch("app.api.payments.stripe_configured", True), \
             patch("app.api.payments.STRIPE_PRICES", {"pro_monthly": "price_pro_m"}), \
             patch("app.api.payments.STRIPE_PRICE_ID", "price_pro_m"), \
             patch("app.api.payments._get_or_create_stripe_customer", return_value="cus_test"), \
             patch("app.api.payments.stripe.checkout.Session.create") as mock_create:
            mock_create.return_value = MagicMock(url="https://checkout.stripe.com/test")

            response = auth_client.post("/api/checkout-session")
            assert response.status_code == 200
            call_kwargs = mock_create.call_args[1]
            assert call_kwargs["metadata"]["plan"] == "pro"


# ═══════════════════════════════════════════════════════════════════════
# Customer Portal Tests
# ═══════════════════════════════════════════════════════════════════════

class TestCustomerPortal:
    """POST /api/customer-portal endpoint tests."""

    def test_portal_requires_auth(self, client):
        """Unauthenticated request redirects."""
        response = client.post("/api/customer-portal", follow_redirects=False)
        assert response.status_code in (307, 401, 403)

    def test_portal_returns_503_when_stripe_not_configured(self, auth_client):
        """When Stripe env vars are missing, returns 503."""
        with patch("app.api.payments.stripe_configured", False):
            response = auth_client.post("/api/customer-portal")
            assert response.status_code == 503

    def test_portal_returns_url(self, auth_client):
        """Portal session returns a valid URL."""
        with patch("app.api.payments.stripe_configured", True), \
             patch("app.api.payments._get_or_create_stripe_customer", return_value="cus_test"), \
             patch("app.api.payments.stripe.billing_portal.Session.create") as mock_portal:
            mock_portal.return_value = MagicMock(url="https://billing.stripe.com/test")

            response = auth_client.post("/api/customer-portal")
            assert response.status_code == 200
            assert response.json()["url"] == "https://billing.stripe.com/test"


# ═══════════════════════════════════════════════════════════════════════
# Usage API Tests
# ═══════════════════════════════════════════════════════════════════════

class TestUsageAPI:
    """GET /api/usage endpoint tests."""

    def test_usage_requires_auth(self, client):
        """Unauthenticated request redirects."""
        response = client.get("/api/usage", follow_redirects=False)
        assert response.status_code in (307, 401, 403)

    def test_plan_limits_match_pricing(self):
        """Plan limits match the published pricing page values."""
        from app.api.payments import PLAN_LIMITS
        assert PLAN_LIMITS["free"] == 3
        assert PLAN_LIMITS["pro"] == 50
        assert PLAN_LIMITS["enterprise"] == 999999  # unlimited

    def test_usage_returns_plan_info_free(self, auth_client):
        """Free user gets plan info with correct limits."""
        with patch("app.api.payments.supabase_admin") as mock_sb:
            mock_rpc = MagicMock()
            mock_rpc.execute.return_value = MagicMock(data=3)
            mock_sb.rpc.return_value = mock_rpc

            response = auth_client.get("/api/usage")
            assert response.status_code == 200
            data = response.json()
            assert data["plan"] == "free"
            assert data["limit"] == 3
            assert data["remaining"] == 3

    def test_usage_returns_plan_info_pro(self, auth_client_pro):
        """Pro user gets plan info with correct limits."""
        with patch("app.api.payments.supabase_admin") as mock_sb:
            mock_rpc = MagicMock()
            mock_rpc.execute.return_value = MagicMock(data=45)
            mock_sb.rpc.return_value = mock_rpc

            response = auth_client_pro.get("/api/usage")
            assert response.status_code == 200
            data = response.json()
            assert data["plan"] == "pro"
            assert data["limit"] == 50
            assert data["remaining"] == 45
            assert data["used"] == 5


# ═══════════════════════════════════════════════════════════════════════
# Webhook Tests
# ═══════════════════════════════════════════════════════════════════════

class TestWebhook:
    """POST /api/webhooks/stripe endpoint tests."""

    def test_webhook_rejects_missing_signature(self, client):
        """Missing stripe-signature header returns 400."""
        with patch("app.api.webhooks.stripe_configured", True):
            response = client.post(
                "/api/webhooks/stripe",
                content=b'{}',
                headers={"content-type": "application/json"},
            )
            assert response.status_code == 400

    def test_webhook_rejects_invalid_signature(self, client):
        """Invalid stripe-signature returns 400."""
        with patch("app.api.webhooks.stripe_configured", True):
            response = client.post(
                "/api/webhooks/stripe",
                content=b'{"type":"test"}',
                headers={
                    "content-type": "application/json",
                    "stripe-signature": "invalid_sig",
                },
            )
            assert response.status_code == 400

    def test_webhook_returns_503_when_not_configured(self, client):
        """Webhook returns 503 when Stripe is not configured."""
        with patch("app.api.webhooks.stripe_configured", False):
            response = client.post(
                "/api/webhooks/stripe",
                content=b'{}',
                headers={"content-type": "application/json"},
            )
            assert response.status_code == 503

    def test_webhook_does_not_require_auth(self, client):
        """Webhook endpoint should NOT redirect to login."""
        with patch("app.api.webhooks.stripe_configured", True):
            response = client.post(
                "/api/webhooks/stripe",
                content=b'{}',
                headers={"content-type": "application/json"},
                follow_redirects=False,
            )
            # Should get 400 (missing signature), NOT 307 (auth redirect)
            assert response.status_code == 400

    def test_webhook_returns_500_on_transient_error(self, client):
        """Transient errors should return 500 for Stripe retry."""
        mock_event = {
            "id": "evt_test_123",
            "type": "checkout.session.completed",
            "data": {"object": {"customer": "cus_test", "subscription": "sub_test"}},
        }
        with patch("app.api.webhooks.stripe_configured", True), \
             patch("app.api.webhooks.stripe.Webhook.construct_event", return_value=mock_event), \
             patch("app.api.webhooks.supabase_admin") as mock_sb:
            # First call: idempotency check returns nothing
            mock_sb.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = []
            # _handle_checkout_completed will call _update_subscription which hits supabase
            # Make the table call raise ConnectionError on second call
            call_count = [0]
            original_table = mock_sb.table

            def side_effect(name):
                call_count[0] += 1
                if call_count[0] == 1:
                    # First call is idempotency check — return empty
                    return original_table(name)
                raise ConnectionError("DB temporarily unavailable")

            mock_sb.table = MagicMock(side_effect=side_effect)
            # Re-configure first call to return empty data
            mock_sb.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = []

            response = client.post(
                "/api/webhooks/stripe",
                content=b'{}',
                headers={
                    "content-type": "application/json",
                    "stripe-signature": "test",
                },
            )
            assert response.status_code == 500

    def test_webhook_handles_checkout_completed(self, client):
        """checkout.session.completed event upgrades user to pro."""
        event = {
            "id": "evt_test_checkout_001",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "customer": "cus_test123",
                    "subscription": "sub_test123",
                    "metadata": {"supabase_user_id": "user-123"},
                }
            },
        }
        with patch("app.api.webhooks.stripe_configured", True), \
             patch("app.api.webhooks.stripe.Webhook.construct_event", return_value=event), \
             patch("app.api.webhooks.supabase_admin", None), \
             patch("app.api.webhooks._update_subscription") as mock_update:
            response = client.post(
                "/api/webhooks/stripe",
                content=json.dumps(event).encode(),
                headers={
                    "content-type": "application/json",
                    "stripe-signature": "valid_test_sig",
                },
            )
            assert response.status_code == 200
            mock_update.assert_called_once_with(
                customer_id="cus_test123",
                plan="pro",
                status="active",
                subscription_id="sub_test123",
            )

    def test_webhook_handles_subscription_deleted(self, client):
        """customer.subscription.deleted event downgrades to free."""
        event = {
            "id": "evt_test_sub_deleted_001",
            "type": "customer.subscription.deleted",
            "data": {
                "object": {
                    "id": "sub_test123",
                    "customer": "cus_test123",
                }
            },
        }
        with patch("app.api.webhooks.stripe_configured", True), \
             patch("app.api.webhooks.stripe.Webhook.construct_event", return_value=event), \
             patch("app.api.webhooks.supabase_admin", None), \
             patch("app.api.webhooks._update_subscription") as mock_update:
            response = client.post(
                "/api/webhooks/stripe",
                content=json.dumps(event).encode(),
                headers={
                    "content-type": "application/json",
                    "stripe-signature": "valid_test_sig",
                },
            )
            assert response.status_code == 200
            mock_update.assert_called_once_with(
                customer_id="cus_test123",
                plan="free",
                status="cancelled",
                subscription_id="sub_test123",
            )

    def test_checkout_completed_enterprise(self, client):
        """checkout.session.completed with enterprise metadata upgrades to enterprise."""
        event = {
            "id": "evt_test_checkout_ent_001",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "customer": "cus_test_ent",
                    "subscription": "sub_test_ent",
                    "metadata": {"supabase_user_id": "user-ent", "plan": "enterprise"},
                }
            },
        }
        with patch("app.api.webhooks.stripe_configured", True), \
             patch("app.api.webhooks.stripe.Webhook.construct_event", return_value=event), \
             patch("app.api.webhooks.supabase_admin", None), \
             patch("app.api.webhooks._update_subscription") as mock_update:
            response = client.post(
                "/api/webhooks/stripe",
                content=json.dumps(event).encode(),
                headers={"content-type": "application/json", "stripe-signature": "valid"},
            )
            assert response.status_code == 200
            mock_update.assert_called_once_with(
                customer_id="cus_test_ent",
                plan="enterprise",
                status="active",
                subscription_id="sub_test_ent",
            )

    def test_checkout_completed_fallback_to_subscription_price(self, client):
        """Without metadata.plan, resolves plan from Stripe subscription."""
        event = {
            "id": "evt_test_checkout_fallback",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "customer": "cus_test_fb",
                    "subscription": "sub_test_fb",
                    "metadata": {"supabase_user_id": "user-fb"},
                }
            },
        }
        mock_sub = {"items": {"data": [{"price": {"id": "price_enterprise_test"}}]}}
        with patch("app.api.webhooks.stripe_configured", True), \
             patch("app.api.webhooks.stripe.Webhook.construct_event", return_value=event), \
             patch("app.api.webhooks.supabase_admin", None), \
             patch("app.api.webhooks.stripe.Subscription.retrieve", return_value=mock_sub), \
             patch("app.api.webhooks.PRICE_TO_PLAN", {"price_enterprise_test": "enterprise"}), \
             patch("app.api.webhooks._update_subscription") as mock_update:
            response = client.post(
                "/api/webhooks/stripe",
                content=json.dumps(event).encode(),
                headers={"content-type": "application/json", "stripe-signature": "valid"},
            )
            assert response.status_code == 200
            mock_update.assert_called_once_with(
                customer_id="cus_test_fb",
                plan="enterprise",
                status="active",
                subscription_id="sub_test_fb",
            )

    def test_checkout_completed_missing_customer(self, client):
        """checkout.session.completed without customer does not crash."""
        event = {
            "id": "evt_test_no_customer",
            "type": "checkout.session.completed",
            "data": {"object": {"subscription": "sub_test"}},
        }
        with patch("app.api.webhooks.stripe_configured", True), \
             patch("app.api.webhooks.stripe.Webhook.construct_event", return_value=event), \
             patch("app.api.webhooks.supabase_admin", None), \
             patch("app.api.webhooks._update_subscription") as mock_update:
            response = client.post(
                "/api/webhooks/stripe",
                content=json.dumps(event).encode(),
                headers={"content-type": "application/json", "stripe-signature": "valid"},
            )
            assert response.status_code == 200
            mock_update.assert_not_called()


# ═══════════════════════════════════════════════════════════════════════
# Webhook Subscription Created/Updated Tests
# ═══════════════════════════════════════════════════════════════════════

class TestWebhookSubscription:
    """Webhook tests for subscription.created and subscription.updated events."""

    def _post_webhook(self, client, event):
        """Helper: post a webhook event with mocked signature validation."""
        with patch("app.api.webhooks.stripe_configured", True), \
             patch("app.api.webhooks.stripe.Webhook.construct_event", return_value=event), \
             patch("app.api.webhooks.supabase_admin", None), \
             patch("app.api.webhooks._update_subscription") as mock_update:
            response = client.post(
                "/api/webhooks/stripe",
                content=json.dumps(event).encode(),
                headers={"content-type": "application/json", "stripe-signature": "valid"},
            )
            return response, mock_update

    def test_subscription_created_pro(self, client):
        """customer.subscription.created with pro price upgrades to pro."""
        event = {
            "id": "evt_sub_created_pro",
            "type": "customer.subscription.created",
            "data": {
                "object": {
                    "id": "sub_pro_123",
                    "customer": "cus_pro_123",
                    "status": "active",
                    "items": {"data": [{"price": {"id": "price_pro_monthly"}}]},
                }
            },
        }
        with patch("app.api.webhooks.PRICE_TO_PLAN", {"price_pro_monthly": "pro"}):
            response, mock_update = self._post_webhook(client, event)
        assert response.status_code == 200
        mock_update.assert_called_once()
        call_kwargs = mock_update.call_args[1]
        assert call_kwargs["plan"] == "pro"
        assert call_kwargs["status"] == "active"

    def test_subscription_created_enterprise(self, client):
        """customer.subscription.created with enterprise price upgrades to enterprise."""
        event = {
            "id": "evt_sub_created_ent",
            "type": "customer.subscription.created",
            "data": {
                "object": {
                    "id": "sub_ent_123",
                    "customer": "cus_ent_123",
                    "status": "active",
                    "items": {"data": [{"price": {"id": "price_ent_monthly"}}]},
                }
            },
        }
        with patch("app.api.webhooks.PRICE_TO_PLAN", {"price_ent_monthly": "enterprise"}):
            response, mock_update = self._post_webhook(client, event)
        assert response.status_code == 200
        call_kwargs = mock_update.call_args[1]
        assert call_kwargs["plan"] == "enterprise"

    def test_subscription_created_unknown_price_falls_back_to_pro(self, client):
        """Unknown price ID in subscription defaults to pro."""
        event = {
            "id": "evt_sub_created_unknown",
            "type": "customer.subscription.created",
            "data": {
                "object": {
                    "id": "sub_unk",
                    "customer": "cus_unk",
                    "status": "active",
                    "items": {"data": [{"price": {"id": "price_unknown_xyz"}}]},
                }
            },
        }
        with patch("app.api.webhooks.PRICE_TO_PLAN", {}):
            response, mock_update = self._post_webhook(client, event)
        assert response.status_code == 200
        call_kwargs = mock_update.call_args[1]
        assert call_kwargs["plan"] == "pro"

    def test_subscription_updated_active_enterprise(self, client):
        """subscription.updated with active status and enterprise price."""
        event = {
            "id": "evt_sub_updated_ent",
            "type": "customer.subscription.updated",
            "data": {
                "object": {
                    "id": "sub_ent_upd",
                    "customer": "cus_ent_upd",
                    "status": "active",
                    "current_period_end": 1735689600,
                    "items": {"data": [{"price": {"id": "price_ent_annual"}}]},
                }
            },
        }
        with patch("app.api.webhooks.PRICE_TO_PLAN", {"price_ent_annual": "enterprise"}):
            response, mock_update = self._post_webhook(client, event)
        assert response.status_code == 200
        call_kwargs = mock_update.call_args[1]
        assert call_kwargs["plan"] == "enterprise"
        assert call_kwargs["status"] == "active"
        assert call_kwargs["period_end"] is not None

    def test_subscription_updated_past_due(self, client):
        """subscription.updated with past_due status downgrades to free."""
        event = {
            "id": "evt_sub_past_due",
            "type": "customer.subscription.updated",
            "data": {
                "object": {
                    "id": "sub_past_due",
                    "customer": "cus_past_due",
                    "status": "past_due",
                    "items": {"data": [{"price": {"id": "price_pro_m"}}]},
                }
            },
        }
        response, mock_update = self._post_webhook(client, event)
        assert response.status_code == 200
        call_kwargs = mock_update.call_args[1]
        assert call_kwargs["plan"] == "free"
        assert call_kwargs["status"] == "past_due"

    def test_subscription_updated_cancelled_status(self, client):
        """subscription.updated with canceled status downgrades to free."""
        event = {
            "id": "evt_sub_cancelled",
            "type": "customer.subscription.updated",
            "data": {
                "object": {
                    "id": "sub_cancelled",
                    "customer": "cus_cancelled",
                    "status": "canceled",
                    "items": {"data": [{"price": {"id": "price_pro_m"}}]},
                }
            },
        }
        response, mock_update = self._post_webhook(client, event)
        assert response.status_code == 200
        call_kwargs = mock_update.call_args[1]
        assert call_kwargs["plan"] == "free"

    def test_subscription_updated_missing_customer(self, client):
        """subscription.updated without customer does not call _update_subscription."""
        event = {
            "id": "evt_sub_no_cust",
            "type": "customer.subscription.updated",
            "data": {
                "object": {
                    "id": "sub_no_cust",
                    "status": "active",
                    "items": {"data": [{"price": {"id": "price_pro"}}]},
                }
            },
        }
        response, mock_update = self._post_webhook(client, event)
        assert response.status_code == 200
        mock_update.assert_not_called()


# ═══════════════════════════════════════════════════════════════════════
# Webhook Payment Failed Tests
# ═══════════════════════════════════════════════════════════════════════

class TestWebhookPaymentFailed:
    """Webhook tests for invoice.payment_failed event."""

    def test_payment_failed_logs_warning(self, client):
        """payment_failed event logs warning but returns 200."""
        event = {
            "id": "evt_payment_failed_001",
            "type": "invoice.payment_failed",
            "data": {
                "object": {
                    "id": "inv_failed_123",
                    "customer": "cus_failed_123",
                }
            },
        }
        with patch("app.api.webhooks.stripe_configured", True), \
             patch("app.api.webhooks.stripe.Webhook.construct_event", return_value=event), \
             patch("app.api.webhooks.supabase_admin", None), \
             patch("app.api.webhooks.logger") as mock_logger:
            response = client.post(
                "/api/webhooks/stripe",
                content=json.dumps(event).encode(),
                headers={"content-type": "application/json", "stripe-signature": "valid"},
            )
            assert response.status_code == 200
            mock_logger.warning.assert_called()


# ═══════════════════════════════════════════════════════════════════════
# Webhook Idempotency Tests
# ═══════════════════════════════════════════════════════════════════════

class TestWebhookIdempotency:
    """Webhook idempotency via webhook_events table."""

    def test_duplicate_event_returns_duplicate(self, client):
        """Second delivery of the same event returns 'duplicate' status."""
        event = {
            "id": "evt_dup_test_001",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "customer": "cus_dup",
                    "subscription": "sub_dup",
                    "metadata": {"plan": "pro"},
                }
            },
        }
        mock_upsert = MagicMock()
        mock_upsert.execute.return_value = MagicMock(data=[])  # empty = duplicate

        mock_table = MagicMock()
        mock_table.upsert.return_value = mock_upsert

        with patch("app.api.webhooks.stripe_configured", True), \
             patch("app.api.webhooks.stripe.Webhook.construct_event", return_value=event), \
             patch("app.api.webhooks.supabase_admin") as mock_sb:
            mock_sb.table.return_value = mock_table

            response = client.post(
                "/api/webhooks/stripe",
                content=json.dumps(event).encode(),
                headers={"content-type": "application/json", "stripe-signature": "valid"},
            )
            assert response.status_code == 200
            assert response.json()["status"] == "duplicate"

    def test_idempotency_db_failure_still_processes(self, client):
        """If webhook_events insert fails, event is still processed."""
        event = {
            "id": "evt_db_fail_001",
            "type": "customer.subscription.deleted",
            "data": {
                "object": {"id": "sub_test", "customer": "cus_test"},
            },
        }
        with patch("app.api.webhooks.stripe_configured", True), \
             patch("app.api.webhooks.stripe.Webhook.construct_event", return_value=event), \
             patch("app.api.webhooks.supabase_admin") as mock_sb, \
             patch("app.api.webhooks._update_subscription") as mock_update:
            mock_sb.table.return_value.upsert.side_effect = Exception("DB error")

            response = client.post(
                "/api/webhooks/stripe",
                content=json.dumps(event).encode(),
                headers={"content-type": "application/json", "stripe-signature": "valid"},
            )
            assert response.status_code == 200
            mock_update.assert_called_once()


# ═══════════════════════════════════════════════════════════════════════
# Webhook Error Handling Tests
# ═══════════════════════════════════════════════════════════════════════

class TestWebhookErrorHandling:
    """Edge cases and error handling for webhooks."""

    def test_non_transient_error_returns_200(self, client):
        """Non-transient handler error returns 200 to prevent Stripe retry storm."""
        event = {
            "id": "evt_non_transient",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "customer": "cus_err",
                    "subscription": "sub_err",
                    "metadata": {"plan": "pro"},
                }
            },
        }
        with patch("app.api.webhooks.stripe_configured", True), \
             patch("app.api.webhooks.stripe.Webhook.construct_event", return_value=event), \
             patch("app.api.webhooks.supabase_admin", None), \
             patch("app.api.webhooks._update_subscription", side_effect=ValueError("bad data")):
            response = client.post(
                "/api/webhooks/stripe",
                content=json.dumps(event).encode(),
                headers={"content-type": "application/json", "stripe-signature": "valid"},
            )
            assert response.status_code == 200

    def test_unknown_event_type_returns_ok(self, client):
        """Unknown event type is logged and returns 200."""
        event = {
            "id": "evt_unknown_type",
            "type": "some.unknown.event",
            "data": {"object": {}},
        }
        with patch("app.api.webhooks.stripe_configured", True), \
             patch("app.api.webhooks.stripe.Webhook.construct_event", return_value=event), \
             patch("app.api.webhooks.supabase_admin", None):
            response = client.post(
                "/api/webhooks/stripe",
                content=json.dumps(event).encode(),
                headers={"content-type": "application/json", "stripe-signature": "valid"},
            )
            assert response.status_code == 200
            assert response.json()["status"] == "ok"

    def test_subscription_deleted_missing_customer(self, client):
        """subscription.deleted without customer does not crash."""
        event = {
            "id": "evt_del_no_cust",
            "type": "customer.subscription.deleted",
            "data": {"object": {"id": "sub_no_cust"}},
        }
        with patch("app.api.webhooks.stripe_configured", True), \
             patch("app.api.webhooks.stripe.Webhook.construct_event", return_value=event), \
             patch("app.api.webhooks.supabase_admin", None), \
             patch("app.api.webhooks._update_subscription") as mock_update:
            response = client.post(
                "/api/webhooks/stripe",
                content=json.dumps(event).encode(),
                headers={"content-type": "application/json", "stripe-signature": "valid"},
            )
            assert response.status_code == 200
            mock_update.assert_not_called()


# ═══════════════════════════════════════════════════════════════════════
# Audit Usage Limit Tests
# ═══════════════════════════════════════════════════════════════════════

class TestAuditLimits:
    """Audit endpoint respects usage limits."""

    @pytest.mark.skip(reason="Audit limits disabled during BETA — _check_usage_limit returns early")
    def test_free_user_blocked_at_zero_remaining(self, auth_client, tmdl_files):
        """Free user with 0 remaining audits gets 402."""
        with patch("app.api.audit.supabase_admin") as mock_sb:
            mock_rpc = MagicMock()
            mock_rpc.execute.return_value = MagicMock(data=0)
            mock_sb.rpc.return_value = mock_rpc

            response = auth_client.post("/api/audit", files=tmdl_files)
            assert response.status_code == 402
            assert "limit" in response.json()["detail"].lower()

    def test_audit_succeeds_with_remaining(self, auth_client, tmdl_files):
        """User with remaining audits can proceed."""
        with patch("app.api.audit.supabase_admin") as mock_sb:
            mock_rpc = MagicMock()
            # First call: check limit (remaining=2), second call: increment
            mock_rpc.execute.return_value = MagicMock(data=2)
            mock_sb.rpc.return_value = mock_rpc

            response = auth_client.post("/api/audit", files=tmdl_files)
            assert response.status_code == 200


# ═══════════════════════════════════════════════════════════════════════
# Profile Limit Tests (Plan-Aware)
# ═══════════════════════════════════════════════════════════════════════

class TestPlanConstants:
    """Verify plan constants match published pricing."""

    def test_profile_limits_match_pricing(self):
        """Profile limits match the published pricing page values."""
        from app.api.settings import _PLAN_MAX_PROFILES
        assert _PLAN_MAX_PROFILES["free"] == 1
        assert _PLAN_MAX_PROFILES["pro"] == 10
        assert _PLAN_MAX_PROFILES["enterprise"] == 50


class TestProfileLimitsByPlan:
    """Profile creation limits depend on user plan."""

    def test_free_user_max_1_profile(self, auth_client):
        """Free user can create up to 1 profile."""
        resp = auth_client.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "Profile 1"}),
            headers={"content-type": "application/json"},
        )
        assert resp.status_code == 201

        # 2nd should fail
        resp = auth_client.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "Profile 2"}),
            headers={"content-type": "application/json"},
        )
        assert resp.status_code == 400
        assert "Maximum" in resp.json()["detail"]

    def test_pro_user_max_10_profiles(self, auth_client_pro):
        """Pro user can create up to 10 profiles."""
        from app.api.settings import limiter as settings_limiter
        for i in range(10):
            resp = auth_client_pro.post(
                "/api/settings/profiles",
                content=json.dumps({"name": f"Profile {i+1}"}),
                headers={"content-type": "application/json"},
            )
            assert resp.status_code == 201, f"Profile {i+1} failed: {resp.status_code}"
            # Reset rate limiter mid-test to avoid 429
            if i == 8:
                settings_limiter.reset()

        # 11th should fail with plan limit
        resp = auth_client_pro.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "Profile 11"}),
            headers={"content-type": "application/json"},
        )
        assert resp.status_code == 400
        assert "Maximum" in resp.json()["detail"]

    def test_free_import_respects_limit(self, auth_client):
        """Free user cannot import if already at max profiles (1)."""
        # Fill up to 1 profile
        auth_client.post(
            "/api/settings/profiles",
            content=json.dumps({"name": "Existing 1"}),
            headers={"content-type": "application/json"},
        )

        # Try to import — should fail
        profile_json = json.dumps({
            "pbi_score_profile": True,
            "version": "1.0",
            "name": "Imported",
            "config": {},
        })
        response = auth_client.post(
            "/api/settings/profiles/import",
            files=[("file", ("profile.json", profile_json.encode(), "application/json"))],
        )
        assert response.status_code == 400
        assert "Maximum" in response.json()["detail"]


# ═══════════════════════════════════════════════════════════════════════
# Pricing Page Tests
# ═══════════════════════════════════════════════════════════════════════

class TestPricingPage:
    """Pricing page is accessible."""

    def test_pricing_page_unauthenticated(self, client):
        """Pricing page returns 200 for unauthenticated users."""
        response = client.get("/pricing")
        assert response.status_code == 200

    def test_pricing_page_authenticated(self, auth_client):
        """Pricing page returns 200 for authenticated users."""
        response = auth_client.get("/pricing")
        assert response.status_code == 200


# ═══════════════════════════════════════════════════════════════════════
# Enterprise Plan Tests
# ═══════════════════════════════════════════════════════════════════════

class TestEnterprisePlan:
    """Enterprise plan-specific tests."""

    def test_checkout_rejects_enterprise_user(self, auth_client_enterprise):
        """Enterprise user cannot create checkout session."""
        with patch("app.api.payments.stripe_configured", True):
            response = auth_client_enterprise.post("/api/checkout-session")
            assert response.status_code == 400
            assert "Already on Enterprise" in response.json()["detail"]

    def test_enterprise_unlimited_audits(self, auth_client_enterprise):
        """Enterprise user gets unlimited audit limit."""
        with patch("app.api.payments.supabase_admin") as mock_sb:
            mock_rpc = MagicMock()
            mock_rpc.execute.return_value = MagicMock(data=999999)
            mock_sb.rpc.return_value = mock_rpc

            response = auth_client_enterprise.get("/api/usage")
            assert response.status_code == 200
            data = response.json()
            assert data["plan"] == "enterprise"
            assert data["limit"] == 999999

    def test_enterprise_max_50_profiles(self, auth_client_enterprise):
        """Enterprise user can create up to 50 profiles."""
        from app.api.settings import _PLAN_MAX_PROFILES
        assert _PLAN_MAX_PROFILES["enterprise"] == 50

    def test_enterprise_checkout_monthly(self, auth_client):
        """Free user can checkout enterprise monthly."""
        with patch("app.api.payments.stripe_configured", True), \
             patch("app.api.payments.STRIPE_PRICES", {"enterprise_monthly": "price_ent_m"}), \
             patch("app.api.payments.STRIPE_PRICE_ID", "price_ent_m"), \
             patch("app.api.payments._get_or_create_stripe_customer", return_value="cus_new"), \
             patch("app.api.payments.stripe.checkout.Session.create") as mock_session:
            mock_session.return_value = MagicMock(url="https://checkout.stripe.com/test")

            response = auth_client.post(
                "/api/checkout-session",
                content=json.dumps({"price_key": "enterprise_monthly"}),
                headers={"content-type": "application/json"},
            )
            assert response.status_code == 200
            call_kwargs = mock_session.call_args[1]
            assert call_kwargs["metadata"]["plan"] == "enterprise"

    def test_enterprise_checkout_annual(self, auth_client):
        """Free user can checkout enterprise annual."""
        with patch("app.api.payments.stripe_configured", True), \
             patch("app.api.payments.STRIPE_PRICES", {"enterprise_annual": "price_ent_a"}), \
             patch("app.api.payments.STRIPE_PRICE_ID", "price_ent_a"), \
             patch("app.api.payments._get_or_create_stripe_customer", return_value="cus_new"), \
             patch("app.api.payments.stripe.checkout.Session.create") as mock_session:
            mock_session.return_value = MagicMock(url="https://checkout.stripe.com/test")

            response = auth_client.post(
                "/api/checkout-session",
                content=json.dumps({"price_key": "enterprise_annual"}),
                headers={"content-type": "application/json"},
            )
            assert response.status_code == 200
            call_kwargs = mock_session.call_args[1]
            assert call_kwargs["metadata"]["plan"] == "enterprise"


# ═══════════════════════════════════════════════════════════════════════
# Plan Detection Tests
# ═══════════════════════════════════════════════════════════════════════

class TestPlanDetection:
    """PRICE_TO_PLAN mapping and _resolve_plan_from_subscription tests."""

    def test_price_to_plan_maps_all_prices(self):
        """All STRIPE_PRICES keys have corresponding PRICE_TO_PLAN entries."""
        from app.core.stripe_client import STRIPE_PRICES, PRICE_TO_PLAN
        for key, price_id in STRIPE_PRICES.items():
            if price_id:
                assert price_id in PRICE_TO_PLAN, f"{key} ({price_id}) not in PRICE_TO_PLAN"

    def test_price_to_plan_correct_mapping(self):
        """PRICE_TO_PLAN maps pro prices to 'pro' and enterprise to 'enterprise'."""
        from app.core.stripe_client import STRIPE_PRICES, PRICE_TO_PLAN
        for key, price_id in STRIPE_PRICES.items():
            if not price_id:
                continue
            expected = key.rsplit("_", 1)[0]  # "pro_monthly" -> "pro"
            assert PRICE_TO_PLAN[price_id] == expected, f"{key}: expected {expected}, got {PRICE_TO_PLAN[price_id]}"

    def test_resolve_plan_from_subscription_success(self):
        """_resolve_plan_from_subscription returns correct plan from Stripe API."""
        from app.api.webhooks import _resolve_plan_from_subscription
        mock_sub = {"items": {"data": [{"price": {"id": "price_ent_test"}}]}}
        with patch("app.api.webhooks.stripe.Subscription.retrieve", return_value=mock_sub), \
             patch("app.api.webhooks.PRICE_TO_PLAN", {"price_ent_test": "enterprise"}):
            result = _resolve_plan_from_subscription("sub_test")
            assert result == "enterprise"

    def test_resolve_plan_from_subscription_api_failure(self):
        """_resolve_plan_from_subscription returns 'pro' on API failure."""
        from app.api.webhooks import _resolve_plan_from_subscription
        with patch("app.api.webhooks.stripe.Subscription.retrieve", side_effect=Exception("API down")):
            result = _resolve_plan_from_subscription("sub_bad")
            assert result == "pro"

    def test_resolve_plan_unknown_price(self):
        """_resolve_plan_from_subscription returns 'pro' for unknown price."""
        from app.api.webhooks import _resolve_plan_from_subscription
        mock_sub = {"items": {"data": [{"price": {"id": "price_unknown"}}]}}
        with patch("app.api.webhooks.stripe.Subscription.retrieve", return_value=mock_sub), \
             patch("app.api.webhooks.PRICE_TO_PLAN", {}):
            result = _resolve_plan_from_subscription("sub_test")
            assert result == "pro"


# ═══════════════════════════════════════════════════════════════════════
# Plan Cache Tests
# ═══════════════════════════════════════════════════════════════════════

class TestPlanCache:
    """Plan cache invalidation tests."""

    def test_invalidate_clears_cached_entry(self):
        """invalidate_plan_cache removes entry from cache."""
        from app.auth.dependencies import _plan_cache, invalidate_plan_cache
        import time
        _plan_cache["user-test-123"] = ("pro", time.monotonic())
        invalidate_plan_cache("user-test-123")
        assert "user-test-123" not in _plan_cache

    def test_invalidate_nonexistent_user_no_error(self):
        """invalidate_plan_cache on unknown user_id does not raise."""
        from app.auth.dependencies import invalidate_plan_cache
        invalidate_plan_cache("nonexistent-user-id")  # Should not raise


# ═══════════════════════════════════════════════════════════════════════
# Usage Edge Cases
# ═══════════════════════════════════════════════════════════════════════

class TestUsageEdgeCases:
    """Edge cases for the /api/usage endpoint."""

    def test_usage_rpc_failure_returns_full_limit(self, auth_client):
        """When RPC fails, remaining equals the plan limit."""
        with patch("app.api.payments.supabase_admin") as mock_sb:
            mock_sb.rpc.side_effect = Exception("RPC timeout")

            response = auth_client.get("/api/usage")
            assert response.status_code == 200
            data = response.json()
            assert data["plan"] == "free"
            assert data["remaining"] == data["limit"]

    def test_usage_enterprise_unlimited(self, auth_client_enterprise):
        """Enterprise user sees unlimited audits."""
        with patch("app.api.payments.supabase_admin") as mock_sb:
            mock_rpc = MagicMock()
            mock_rpc.execute.return_value = MagicMock(data=999999)
            mock_sb.rpc.return_value = mock_rpc

            response = auth_client_enterprise.get("/api/usage")
            data = response.json()
            assert data["limit"] == 999999
            assert data["used"] == 0

    def test_usage_remaining_zero_shows_correct_used(self, auth_client):
        """When remaining is 0, used equals limit."""
        with patch("app.api.payments.supabase_admin") as mock_sb:
            mock_rpc = MagicMock()
            mock_rpc.execute.return_value = MagicMock(data=0)
            mock_sb.rpc.return_value = mock_rpc

            response = auth_client.get("/api/usage")
            data = response.json()
            assert data["remaining"] == 0
            assert data["used"] == 3  # free limit
            assert data["limit"] == 3


# ═══════════════════════════════════════════════════════════════════════
# Subscription Lifecycle Tests
# ═══════════════════════════════════════════════════════════════════════

class TestSubscriptionLifecycle:
    """End-to-end plan transition tests via webhooks."""

    def _fire_webhook(self, client, event):
        with patch("app.api.webhooks.stripe_configured", True), \
             patch("app.api.webhooks.stripe.Webhook.construct_event", return_value=event), \
             patch("app.api.webhooks.supabase_admin", None), \
             patch("app.api.webhooks._update_subscription") as mock_update:
            client.post(
                "/api/webhooks/stripe",
                content=json.dumps(event).encode(),
                headers={"content-type": "application/json", "stripe-signature": "valid"},
            )
            return mock_update

    def test_free_to_pro_via_checkout(self, client):
        """Free user upgrades to pro via checkout.session.completed."""
        event = {
            "id": "evt_lifecycle_1",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "customer": "cus_lifecycle",
                    "subscription": "sub_lifecycle",
                    "metadata": {"plan": "pro"},
                }
            },
        }
        mock = self._fire_webhook(client, event)
        mock.assert_called_once()
        assert mock.call_args[1]["plan"] == "pro"
        assert mock.call_args[1]["status"] == "active"

    def test_free_to_enterprise_via_checkout(self, client):
        """Free user upgrades to enterprise via checkout.session.completed."""
        event = {
            "id": "evt_lifecycle_2",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "customer": "cus_lifecycle",
                    "subscription": "sub_lifecycle",
                    "metadata": {"plan": "enterprise"},
                }
            },
        }
        mock = self._fire_webhook(client, event)
        assert mock.call_args[1]["plan"] == "enterprise"

    def test_pro_to_free_via_subscription_deleted(self, client):
        """Pro user downgrades to free when subscription is deleted."""
        event = {
            "id": "evt_lifecycle_3",
            "type": "customer.subscription.deleted",
            "data": {
                "object": {"id": "sub_lifecycle", "customer": "cus_lifecycle"},
            },
        }
        mock = self._fire_webhook(client, event)
        assert mock.call_args[1]["plan"] == "free"
        assert mock.call_args[1]["status"] == "cancelled"

    def test_enterprise_to_free_via_subscription_deleted(self, client):
        """Enterprise user downgrades to free when subscription is deleted."""
        event = {
            "id": "evt_lifecycle_4",
            "type": "customer.subscription.deleted",
            "data": {
                "object": {"id": "sub_ent_lifecycle", "customer": "cus_ent_lifecycle"},
            },
        }
        mock = self._fire_webhook(client, event)
        assert mock.call_args[1]["plan"] == "free"
        assert mock.call_args[1]["status"] == "cancelled"

    def test_subscription_updated_cancelled_to_free(self, client):
        """subscription.updated with canceled status triggers downgrade."""
        event = {
            "id": "evt_lifecycle_5",
            "type": "customer.subscription.updated",
            "data": {
                "object": {
                    "id": "sub_cancel",
                    "customer": "cus_cancel",
                    "status": "canceled",
                    "items": {"data": [{"price": {"id": "price_pro"}}]},
                }
            },
        }
        mock = self._fire_webhook(client, event)
        assert mock.call_args[1]["plan"] == "free"
