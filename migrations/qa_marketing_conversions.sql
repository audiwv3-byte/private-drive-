-- Optional QA-only table. Only trusted application code writes these events.
CREATE TABLE IF NOT EXISTS pd_marketing_conversions (
  kind text NOT NULL CHECK (kind IN ('passenger_registration', 'driver_registration', 'first_order')),
  subject_key text NOT NULL CHECK (subject_key ~ '^[0-9a-f]{64}$'),
  source text NOT NULL CHECK (char_length(source) BETWEEN 1 AND 48),
  confirmed_at timestamptz NOT NULL,
  PRIMARY KEY (kind, subject_key)
);
CREATE INDEX IF NOT EXISTS pd_marketing_conversions_confirmed
  ON pd_marketing_conversions (confirmed_at);
