-- Additive migration in the already marker-checked, dedicated payment QA database.
DO $$ BEGIN
 IF current_database()<>'pd_mini_payment_qa_20261211' THEN RAISE EXCEPTION 'wrong integrated QA database'; END IF;
END $$;
CREATE TABLE IF NOT EXISTS pd_integrated_marker (
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton), version integer NOT NULL CHECK(version=1)
);
INSERT INTO pd_integrated_marker VALUES(true,1) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS pd_integrated_webhook_config (
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
 account_id text NOT NULL, endpoint_id text NOT NULL UNIQUE,
 endpoint_url text NOT NULL, key_fingerprint text NOT NULL,
 signing_secret_fingerprint text NOT NULL CHECK(signing_secret_fingerprint ~ '^[0-9a-f]{64}$')
);
CREATE TABLE IF NOT EXISTS pd_integrated_orders (
 ui_id bigserial UNIQUE NOT NULL, id uuid PRIMARY KEY, owner bigint NOT NULL,
 request_key text NOT NULL CHECK(request_key ~ '^[A-Za-z0-9_-]{16,80}$'),
 body_hash text NOT NULL CHECK(length(body_hash)=64), payload jsonb NOT NULL,
 status text NOT NULL DEFAULT 'requested' CHECK(status IN ('requested','assigned','approaching','arrived','underway','finished')),
 pilot text CHECK(pilot='qa-integrated-pilot'), confirmed boolean NOT NULL DEFAULT false,
 paid boolean NOT NULL DEFAULT false, cents integer NOT NULL DEFAULT 11000 CHECK(cents=11000),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(), updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(owner,request_key), CHECK((status='requested')=(pilot IS NULL)),
 CHECK(NOT confirmed OR pilot IS NOT NULL), CHECK(NOT paid OR confirmed),
 CHECK(status NOT IN ('approaching','arrived','underway','finished') OR paid)
);
CREATE UNIQUE INDEX IF NOT EXISTS pd_integrated_one_active ON pd_integrated_orders(owner) WHERE status<>'finished';
CREATE TABLE IF NOT EXISTS pd_integrated_attempts (
 order_id uuid PRIMARY KEY REFERENCES pd_integrated_orders(id),
 idempotency_key text UNIQUE NOT NULL, session_id text UNIQUE CHECK(session_id ~ '^cs_test_[A-Za-z0-9_]+$'),
 checkout_url text, intent_id text UNIQUE CHECK(intent_id ~ '^pi_[A-Za-z0-9]+$'),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS pd_integrated_events (
 event_id text PRIMARY KEY CHECK(event_id ~ '^evt_[A-Za-z0-9]+$'),
 order_id uuid NOT NULL REFERENCES pd_integrated_orders(id), session_id text NOT NULL,
 body_hash text NOT NULL, kind text NOT NULL, accepted_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS pd_integrated_receipts (
 seq bigserial PRIMARY KEY, event_id text NOT NULL REFERENCES pd_integrated_events(event_id),
 replay boolean NOT NULL, received_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS pd_integrated_audit (
 seq bigserial PRIMARY KEY, order_id uuid REFERENCES pd_integrated_orders(id),
 actor text NOT NULL, action text NOT NULL, details jsonb NOT NULL DEFAULT '{}',
 happened_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
GRANT SELECT ON pd_integrated_marker TO pd_mini_payment_qa_runtime;
GRANT SELECT ON pd_integrated_webhook_config TO pd_mini_payment_qa_runtime;
GRANT SELECT,INSERT,UPDATE ON pd_integrated_orders,pd_integrated_attempts TO pd_mini_payment_qa_runtime;
GRANT SELECT,INSERT ON pd_integrated_events,pd_integrated_receipts,pd_integrated_audit TO pd_mini_payment_qa_runtime;
GRANT USAGE,SELECT ON SEQUENCE pd_integrated_orders_ui_id_seq,pd_integrated_receipts_seq_seq,pd_integrated_audit_seq_seq TO pd_mini_payment_qa_runtime;
