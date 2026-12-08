-- 002_add_expires_at_to_api_keys.sql
-- Add missing expires_at column to api_keys table
-- (column existed in SQLAlchemy model but was never migrated to DB)

ALTER TABLE public.api_keys ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ DEFAULT NULL;
