BEGIN;
CREATE TABLE IF NOT EXISTS public.pd_native_pilot_availability(
 pilot_user_id text PRIMARY KEY REFERENCES public.native_auth_users(id),
 online boolean NOT NULL DEFAULT false,
 changed_at bigint NOT NULL
);
REVOKE ALL ON public.pd_native_pilot_availability FROM PUBLIC;
CREATE OR REPLACE FUNCTION public.pd_native_pilot_availability_state(
 supplied_digest text, observed_at bigint, desired_online boolean DEFAULT NULL)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE principal record; current_online boolean; last_seen bigint;
BEGIN
 SELECT * INTO principal FROM public.pd_validate_native_session(supplied_digest,observed_at);
 IF NOT FOUND THEN RETURN jsonb_build_object('error','invalid_session'); END IF;
 IF principal.server_role NOT IN ('pilot','pilot_dispatcher') THEN
  RETURN jsonb_build_object('error','pilot_required');
 END IF;
 IF NOT public.pd_pilot_assignment_is_eligible(principal.user_id,observed_at) THEN
  RETURN jsonb_build_object('error','identity_approval_required');
 END IF;
 IF desired_online IS NOT NULL THEN
  INSERT INTO public.pd_native_pilot_availability(pilot_user_id,online,changed_at)
  VALUES(principal.user_id,desired_online,observed_at)
  ON CONFLICT(pilot_user_id) DO UPDATE SET online=EXCLUDED.online,changed_at=EXCLUDED.changed_at;
 END IF;
 SELECT a.online,a.changed_at INTO current_online,last_seen
  FROM public.pd_native_pilot_availability a WHERE a.pilot_user_id=principal.user_id;
 RETURN jsonb_build_object('online',coalesce(current_online,false)
  AND coalesce(last_seen>=observed_at-120 AND last_seen<=observed_at+10,false),'payment_mode','disabled');
END
$$;
REVOKE ALL ON FUNCTION public.pd_native_pilot_availability_state(text,bigint,boolean) FROM PUBLIC;
COMMIT;
