BEGIN;

DO $$
BEGIN
    IF current_database() <> 'private_drive_test' THEN
        RAISE EXCEPTION 'Payment preparation requires the isolated QA database';
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS public.pd_qa_native_payment_attempts (
    order_id uuid PRIMARY KEY REFERENCES public.pd_dispatch_orders(id),
    attempt_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
    provider text NOT NULL CHECK (provider IN ('stripe', 'paypal')),
    amount_cents integer NOT NULL CHECK (amount_cents > 0),
    currency text NOT NULL CHECK (currency = 'EUR'),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE public.pd_qa_native_payment_attempts
    ADD COLUMN IF NOT EXISTS checkout_id text,
    ADD COLUMN IF NOT EXISTS checkout_url text;
CREATE UNIQUE INDEX IF NOT EXISTS pd_qa_checkout_provider_id
    ON public.pd_qa_native_payment_attempts (provider, checkout_id)
    WHERE checkout_id IS NOT NULL;
REVOKE ALL ON TABLE public.pd_qa_native_payment_attempts FROM PUBLIC;

CREATE OR REPLACE FUNCTION public.pd_qa_native_payment_prepare(
    supplied_digest text, target_order uuid, requested_provider text, observed_at bigint
) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    principal record;
    order_status text;
    quote record;
    attempt public.pd_qa_native_payment_attempts%ROWTYPE;
    created boolean := false;
BEGIN
    SELECT * INTO principal FROM public.pd_validate_native_session(supplied_digest, observed_at);
    IF NOT FOUND THEN RETURN jsonb_build_object('error', 'invalid_session'); END IF;
    IF principal.server_role IS DISTINCT FROM 'passenger' THEN
        RETURN jsonb_build_object('error', 'passenger_required');
    END IF;

    -- Serialize preparation with assignment, cancellation and another payment request.
    SELECT o.status INTO order_status
      FROM public.pd_dispatch_orders o
      JOIN public.pd_native_order_owners n ON n.order_id = o.id
     WHERE o.id = target_order AND n.user_id = principal.user_id
     FOR UPDATE OF o;
    IF NOT FOUND THEN RETURN jsonb_build_object('error', 'order_not_found'); END IF;

    SELECT * INTO attempt FROM public.pd_qa_native_payment_attempts p WHERE p.order_id = target_order;
    IF requested_provider IS NOT NULL THEN
        IF requested_provider NOT IN ('stripe', 'paypal') THEN
            RETURN jsonb_build_object('error', 'invalid_provider');
        END IF;
        IF order_status NOT IN ('assigned', 'approaching', 'arrived')
           OR NOT EXISTS (SELECT 1 FROM public.pd_native_order_assignments a WHERE a.order_id = target_order) THEN
            RETURN jsonb_build_object('error', 'assignment_required');
        END IF;
        IF attempt.attempt_id IS NOT NULL AND attempt.provider <> requested_provider THEN
            RETURN jsonb_build_object('error', 'attempt_in_progress');
        END IF;
        IF attempt.attempt_id IS NULL THEN
            SELECT q.quoted_total_cents AS amount_cents, q.currency
              INTO quote
              FROM public.pd_native_order_quotes q
             WHERE q.order_id = target_order AND NOT q.quote_required
               AND q.quoted_total_cents > 0 AND q.details->>'payment_method' IN ('card', 'paypal')
             FOR SHARE OF q;
            IF NOT FOUND THEN RETURN jsonb_build_object('error', 'fixed_online_quote_required'); END IF;
            INSERT INTO public.pd_qa_native_payment_attempts (order_id, provider, amount_cents, currency)
            VALUES (target_order, requested_provider, quote.amount_cents, quote.currency)
            RETURNING * INTO attempt;
            created := true;
        END IF;
    END IF;

    IF attempt.attempt_id IS NULL THEN
        RETURN jsonb_build_object('order_id', target_order, 'order_status', order_status,
                                  'state', 'not_started', 'payment_mode', 'disabled');
    END IF;
    RETURN jsonb_build_object(
        'order_id', target_order, 'order_status', order_status, 'attempt_id', attempt.attempt_id,
        'provider', attempt.provider, 'amount_cents', attempt.amount_cents, 'currency', attempt.currency,
        'state', 'prepared', 'created', created, 'payment_mode', 'disabled',
        'checkout_id', attempt.checkout_id, 'checkout_url', attempt.checkout_url,
        'checkout_window_open', attempt.created_at + interval '15 minutes' > clock_timestamp()
    );
END
$$;
REVOKE ALL ON FUNCTION public.pd_qa_native_payment_prepare(text,uuid,text,bigint) FROM PUBLIC;

-- Bind the provider reference only for the same owner, attempt and still assigned order.
CREATE OR REPLACE FUNCTION public.pd_qa_native_payment_bind_checkout(
    supplied_digest text, target_order uuid, target_attempt uuid,
    provider_checkout_id text, provider_checkout_url text, observed_at bigint
) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    bound record;
BEGIN
    SELECT p.checkout_id, p.checkout_url INTO bound
      FROM public.pd_validate_native_session(
           supplied_digest, GREATEST(observed_at, floor(extract(epoch FROM clock_timestamp()))::bigint)
      ) s
      JOIN public.pd_native_order_owners n ON n.user_id = s.user_id
      JOIN public.pd_dispatch_orders o ON o.id = n.order_id
      JOIN public.pd_qa_native_payment_attempts p ON p.order_id = o.id
     WHERE s.server_role = 'passenger' AND o.id = target_order AND p.attempt_id = target_attempt
       AND o.status IN ('assigned', 'approaching', 'arrived')
       AND EXISTS (SELECT 1 FROM public.pd_native_order_assignments a WHERE a.order_id = o.id)
     FOR UPDATE OF o, p;
    IF NOT FOUND THEN RETURN jsonb_build_object('error', 'checkout_order_unavailable'); END IF;
    IF bound.checkout_id IS NULL THEN
        UPDATE public.pd_qa_native_payment_attempts
           SET checkout_id = provider_checkout_id, checkout_url = provider_checkout_url
         WHERE order_id = target_order;
        RETURN jsonb_build_object('checkout_id', provider_checkout_id, 'checkout_url', provider_checkout_url);
    END IF;
    IF bound.checkout_id <> provider_checkout_id THEN
        RETURN jsonb_build_object('error', 'checkout_provider_mismatch');
    END IF;
    RETURN jsonb_build_object('checkout_id', bound.checkout_id, 'checkout_url', bound.checkout_url);
END
$$;
REVOKE ALL ON FUNCTION public.pd_qa_native_payment_bind_checkout(text,uuid,uuid,text,text,bigint) FROM PUBLIC;

COMMIT;
