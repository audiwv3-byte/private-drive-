-- Run only as the owner of the NEW logical payment QA database.
DO $$ BEGIN
 IF current_database() <> 'pd_mini_payment_qa_20261211' THEN
  RAISE EXCEPTION 'wrong database; no changes made';
 END IF;
END $$;
CREATE TABLE public.pd_payment_lab_marker (
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
 instance text NOT NULL,bot_id bigint NOT NULL CHECK(bot_id=9147496156),tester bigint NOT NULL CHECK(tester>0)
);
CREATE TABLE public.pd_payment_lab_order (
 slot integer PRIMARY KEY CHECK(slot=1), oid uuid UNIQUE NOT NULL,
 confirmed boolean NOT NULL DEFAULT false, session text UNIQUE,
 paid boolean NOT NULL DEFAULT false,
 CHECK(session IS NULL OR (confirmed AND session ~ '^cs_test_[a-zA-Z0-9_]{8,190}$')),
 CHECK(NOT paid OR session IS NOT NULL)
);
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO pd_mini_payment_qa_runtime;
GRANT SELECT ON public.pd_payment_lab_marker TO pd_mini_payment_qa_runtime;
GRANT SELECT, INSERT, UPDATE ON public.pd_payment_lab_order TO pd_mini_payment_qa_runtime;
