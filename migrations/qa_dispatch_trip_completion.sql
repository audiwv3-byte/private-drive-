BEGIN;

DO $$
BEGIN
    IF current_database() NOT IN ('private_drive_test', 'pd_schema_ci') THEN
        RAISE EXCEPTION 'This migration requires the isolated QA database';
    END IF;
END
$$;

ALTER TABLE public.pd_dispatch_orders ADD COLUMN IF NOT EXISTS finished_at timestamptz;

CREATE OR REPLACE FUNCTION public.pd_qa_record_trip_completion()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    NEW.finished_at := clock_timestamp();
    RETURN NEW;
END
$$;

DROP TRIGGER IF EXISTS pd_qa_record_trip_completion ON public.pd_dispatch_orders;
CREATE TRIGGER pd_qa_record_trip_completion
    BEFORE UPDATE OF status ON public.pd_dispatch_orders
    FOR EACH ROW
    WHEN (OLD.status IS DISTINCT FROM NEW.status AND NEW.status = 'finished')
    EXECUTE FUNCTION public.pd_qa_record_trip_completion();

CREATE INDEX IF NOT EXISTS pd_qa_dispatch_created_at ON public.pd_dispatch_orders (created_at);
CREATE INDEX IF NOT EXISTS pd_qa_dispatch_finished_at ON public.pd_dispatch_orders (finished_at)
    WHERE finished_at IS NOT NULL;

COMMIT;
