"""Supabase Python client singleton.

Gracefully handles missing env vars so tests can import without crashing.
In production, SUPABASE_URL / SUPABASE_ANON_KEY / SUPABASE_SERVICE_KEY must be set.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

from httpx import Timeout
from supabase import create_client, Client
from supabase.lib.client_options import SyncClientOptions

logger = logging.getLogger(__name__)

SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
SUPABASE_ANON_KEY = os.environ.get("SUPABASE_ANON_KEY", "")
SUPABASE_SERVICE_KEY = os.environ.get("SUPABASE_SERVICE_KEY", "")

# Timeout: 10s connect, 30s read/write (prevents hanging on network issues)
_timeout = Timeout(connect=10.0, read=30.0, write=30.0, pool=10.0)
_options = SyncClientOptions(postgrest_client_timeout=_timeout)

supabase: Optional[Client] = None
supabase_admin: Optional[Client] = None

if SUPABASE_URL and SUPABASE_ANON_KEY:
    supabase = create_client(SUPABASE_URL, SUPABASE_ANON_KEY, options=_options)
if SUPABASE_URL and SUPABASE_SERVICE_KEY:
    supabase_admin = create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY, options=_options)
