-- Apply only after the existing TLS/role/instance checks, in the QA database.
DO $$ BEGIN
 IF current_database()<>'pd_mini_payment_qa_20261211' THEN RAISE EXCEPTION 'wrong QA database'; END IF;
END $$;
CREATE TABLE IF NOT EXISTS pd_integrated_quotes (
 id uuid PRIMARY KEY, owner bigint NOT NULL, route_hash text NOT NULL,
 route_input jsonb NOT NULL, snapshot jsonb NOT NULL,
 cents integer NOT NULL CHECK(cents>0 AND cents<=100000000),
 currency text NOT NULL CHECK(currency='eur'),
 expires_at timestamptz NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE pd_integrated_orders DROP CONSTRAINT IF EXISTS pd_integrated_orders_cents_check;
ALTER TABLE pd_integrated_orders ALTER COLUMN cents DROP DEFAULT;
ALTER TABLE pd_integrated_orders ADD CONSTRAINT pd_integrated_orders_cents_check CHECK(cents>0 AND cents<=100000000);
ALTER TABLE pd_integrated_orders ADD COLUMN IF NOT EXISTS quote_id uuid REFERENCES pd_integrated_quotes(id);
ALTER TABLE pd_integrated_orders ADD COLUMN IF NOT EXISTS quote_snapshot jsonb;
ALTER TABLE pd_integrated_attempts ADD COLUMN IF NOT EXISTS amount_cents integer;
ALTER TABLE pd_integrated_attempts ADD COLUMN IF NOT EXISTS currency text;
UPDATE pd_integrated_attempts a SET amount_cents=o.cents,currency='eur'
 FROM pd_integrated_orders o WHERE o.id=a.order_id AND a.amount_cents IS NULL;
CREATE TABLE IF NOT EXISTS pd_integrated_returns (
 token_hash text PRIMARY KEY, order_id uuid UNIQUE NOT NULL REFERENCES pd_integrated_orders(id),
 owner bigint NOT NULL, expires_at timestamptz NOT NULL
);
GRANT SELECT,INSERT ON pd_integrated_quotes TO pd_mini_payment_qa_runtime;
GRANT SELECT,INSERT,UPDATE ON pd_integrated_returns TO pd_mini_payment_qa_runtime;
