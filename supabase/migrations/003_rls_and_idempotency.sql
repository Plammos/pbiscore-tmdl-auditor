-- 003_rls_and_idempotency.sql
-- Security hardening: add RLS to all tables and fix webhook idempotency race condition

-- ─── webhook_events: unique constraint + deny client access ───
ALTER TABLE IF EXISTS public.webhook_events
  ADD CONSTRAINT IF NOT EXISTS webhook_events_pkey PRIMARY KEY (id);

ALTER TABLE public.webhook_events ENABLE ROW LEVEL SECURITY;
CREATE POLICY "Deny all client access to webhook_events"
  ON public.webhook_events FOR ALL USING (false);

-- ─── subscriptions: RLS for user-only read access ───
ALTER TABLE public.subscriptions ENABLE ROW LEVEL SECURITY;
CREATE POLICY "Users read own subscription"
  ON public.subscriptions FOR SELECT USING (auth.uid() = user_id);

-- ─── api_keys: deny direct client access (accessed via SQLAlchemy only) ───
ALTER TABLE public.api_keys ENABLE ROW LEVEL SECURITY;
CREATE POLICY "Deny all client access to api_keys"
  ON public.api_keys FOR ALL USING (false);
