# Integrated Telegram/dispatcher/Stripe acceptance candidate

This is an additive adapter on the existing dedicated payment QA service and DB.
It does not replace production, change bot main entry, Android, or any payment key.
The original `pd_payment_lab_order` and its successful payment remain untouched.

With `PD_PAYMENT_INTEGRATED_QA=1`, the existing `/payment-qa/` entry renders the
already prepared passenger candidate (SHA256 a7b057b2dafa51ea2c12ec76c42c63d46542688f8705483f188263c8cbe5a084).
The current homepage and pinned assets are copied without visual redesign.
The same existing `pd_dispatcher_mapbox.html` is used with a persistent data adapter.
Map/routing services are outside this trip test; only the named synthetic route
Vilnius to Kaunas and fixed 110 EUR QA fare are admitted.

One canonical UUID is stored in `pd_integrated_orders`. The passenger's numeric
UI key maps to it, and the UUID is visible in the existing progress dialog and
the dispatcher queue. Assignment requires an explicit dispatcher action and CSRF.
No automatic assignment, SMS, push sender or live payment provider is imported.
The driver page is a closed QA web control for the provisioned synthetic pilot;
Android is not used. All three explicitly labelled QA roles belong to the same
allowlisted tester for this acceptance run. This does not claim separate real
staff accounts or a production role-permission acceptance.

Real Telegram Ed25519 verification, bot identity and 900-second age are required.
A short-lived Secure/HttpOnly/SameSite=Strict cookie retains the verified identity
when this tester switches QA roles. No raw initData is stored in the DB or logs.
Static UI is public; data/action routes require that verified identity. New SQL
is applied only after the existing TLS/database/role/instance marker checks.
All new tables are additive. HTTP runtime cannot change webhook configuration.

Checkout is unavailable until manual assignment and passenger confirmation.
Stripe SDK 17.1 uses the existing configured test key in place. The bootstrap
rejects the known working Stripe account before creating a dedicated test-only
webhook. The endpoint signing secret is kept only in the dedicated QA DB. Neither
the key nor signing secret is printed. No credential rotation or replacement occurs.

Only a signed `checkout.session.completed` or `checkout.session.async_payment_succeeded`
event with matching order, session, mode, amount, EUR currency, flow and intent can
mark a trip paid. GET/polling and the return page cannot settle payments. A unique
attempt/idempotency key binds one session. Event IDs are unique, receipts record
retries, and payment and event acceptance commit atomically. Driver transitions
require a confirmed, paid, assigned order; only the assigned synthetic driver acts.

`test_integrated.py` checks PostgreSQL transactions, eight concurrent order retries,
request conflicts, manual assignment/CSRF, owner-scoped driver cards, confirmation,
one Checkout, signature/amount/live rejection, no-return settlement, webhook replay,
paid-gated completion, and fail-closed webhook provisioning. Its provider and
Telegram verifier are fixtures; these checks do not count as real Telegram/Stripe.

## Proposed QA deployment

Only existing Free service `srv-dce7c9uk1f9s73985im0` is to change to branch
`qa/mini-integrated-trip-20261212`. Auto-deploy and Blueprint auto-sync stay off.
No new paid resource or database instance is requested. One additive migration
uses only `pd_mini_payment_qa_20261211` and its current owner/runtime roles.

Before a real order, the hosted health/auth gates, true Telegram launch, dispatcher
render/queue and provider binding must pass. Then run one UUID through real UI,
leave Checkout without opening the return link, inspect the signed receipt and
same stored order, retry order/Checkout, and finish via the test driver page.

## Rollback

Set `PD_PAYMENT_INTEGRATED_QA=0` and redeploy the previous QA branch/commit
`qa/mini-payment-hosted-20261211` / `cffb776`. The original payment lab table and
previous payment are preserved. Keep integrated rows as evidence; do not drop
them during rollback. Disable only this new sandbox webhook after pending events
are checked. No working bot, production service, main branch or live key is switched.

Any production switch requires a separate reviewed migration, staff authorization
and driver integration, actual phone acceptance, approved fares/policies, dedicated
production webhook/credentials, backup and rollback rehearsal. This QA run alone
does not authorize that switch.
