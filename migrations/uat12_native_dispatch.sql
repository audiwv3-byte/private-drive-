BEGIN;
ALTER TABLE public.pd_native_order_assignments DROP CONSTRAINT IF EXISTS pd_native_order_assignments_assigned_by_check;
ALTER TABLE public.pd_native_order_assignments ADD CONSTRAINT pd_native_order_assignments_assigned_by_check
 CHECK(assigned_by ~ '^[1-9][0-9]{0,17}$' OR assigned_by ~ '^native:[A-Za-z0-9_-]{1,160}$');
CREATE OR REPLACE FUNCTION public.pd_uat12_assign_owner(
 supplied_digest text, target_order uuid, target_pilot text, observed_at bigint)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE principal record; current_status text; assigned_pilot text;
BEGIN
 SELECT * INTO principal FROM public.pd_validate_native_session(supplied_digest,observed_at);
 IF NOT FOUND THEN RETURN jsonb_build_object('error','invalid_session'); END IF;
 IF principal.server_role<>'admin' THEN RETURN jsonb_build_object('error','owner_required'); END IF;
 SELECT o.status INTO current_status FROM public.pd_dispatch_orders o
 WHERE o.id=target_order AND (o.source='dispatcher' OR EXISTS(
  SELECT 1 FROM public.pd_native_order_owners n WHERE n.order_id=o.id)) FOR UPDATE OF o;
 IF NOT FOUND THEN RETURN jsonb_build_object('error','order_not_found'); END IF;
 IF NOT public.pd_pilot_assignment_is_eligible(target_pilot,observed_at)
 OR NOT EXISTS(SELECT 1 FROM public.pd_native_pilot_availability a
  WHERE a.pilot_user_id=target_pilot AND a.online
   AND a.changed_at>=observed_at-120 AND a.changed_at<=observed_at+10) THEN
  RETURN jsonb_build_object('error','pilot_not_eligible');
 END IF;
 SELECT a.pilot_user_id INTO assigned_pilot FROM public.pd_native_order_assignments a WHERE a.order_id=target_order;
 IF FOUND AND assigned_pilot=target_pilot THEN
  RETURN jsonb_build_object('outcome','already_assigned','status',current_status,'order_id',target_order);
 END IF;
 IF assigned_pilot IS NOT NULL OR current_status<>'requested' THEN
  RETURN jsonb_build_object('error','assignment_conflict');
 END IF;
 INSERT INTO public.pd_native_order_assignments(order_id,pilot_user_id,assigned_by)
 VALUES(target_order,target_pilot,'native:'||principal.user_id);
 UPDATE public.pd_dispatch_orders SET status='assigned' WHERE id=target_order;
 RETURN jsonb_build_object('outcome','assigned','status','assigned','order_id',target_order);
END
$$;
REVOKE ALL ON FUNCTION public.pd_uat12_assign_owner(text,uuid,text,bigint) FROM PUBLIC;
COMMIT;
