-- 000_init.sql — database bootstrap.
-- Every statement uses IF NOT EXISTS so the migration runner is idempotent
-- and safe to re-run on every startup.

CREATE DATABASE IF NOT EXISTS observability;
