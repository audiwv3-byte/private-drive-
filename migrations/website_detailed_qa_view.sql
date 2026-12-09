BEGIN;
DO $guard$
BEGIN
 IF current_database()<>'private_drive_test'
   OR to_regrole('transfer_qa_dispatch_reader') IS NULL
   OR NOT EXISTS(SELECT 1 FROM public.pd_transfer_qa_instance
         WHERE singleton AND instance_id=current_setting('pd_transfer.install_id')::uuid)
 THEN RAISE EXCEPTION 'Not the configured QA instance';
 END IF;
END
$guard$;
CREATE VIEW public.pd_web_qa_routes
WITH (security_barrier=true) AS
 SELECT o.id AS order_id,o.origin,o.destination,o.status,
   d->>'pickup_zone' AS pickup_zone,d->>'pickup_at' AS pickup_at,
   d->>'return_at' AS return_at,d->'outbound_stop_ids' AS outbound_stop_ids,
   d->>'return_route' AS return_route,d->>'price_state' AS price_state
 FROM public.pd_dispatch_orders o
 CROSS JOIN LATERAL (SELECT o.booking_details AS d) details
 JOIN public.pd_transfer_qa_instance m ON m.singleton AND d->>'qa_instance'=m.instance_id::text
 WHERE o.source='web' AND o.origin='QA A' AND o.destination='QA B'
   AND d->>'qa_flow'='website-detailed-fixture'
   AND d->>'payment_mode'='disabled' AND d->>'price_state'='pending_confirmation'
   AND d->>'pickup_zone'='Europe/Vilnius' AND d->>'return_route'='direct'
   AND EXISTS(SELECT 1 FROM public.pd_telegram_order_owners t WHERE t.order_id=o.id);
REVOKE ALL ON public.pd_web_qa_routes FROM PUBLIC;
GRANT SELECT ON public.pd_web_qa_routes TO transfer_qa_dispatch_reader;
COMMIT;
