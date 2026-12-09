BEGIN;
DO $guard$
BEGIN
 IF current_database()<>'private_drive_test'
   OR NOT EXISTS(SELECT 1 FROM public.pd_transfer_qa_instance
         WHERE singleton AND instance_id=current_setting('pd_transfer.install_id')::uuid)
 THEN RAISE EXCEPTION 'Not the configured QA instance';
 END IF;
END
$guard$;
DROP VIEW public.pd_web_qa_routes;
COMMIT;
