# Integrated Telegram/dispatcher/Stripe acceptance candidate

Current local return/pricing changes from 115bde0 are documented in
[RETURN-PRICING-QA.md](RETURN-PRICING-QA.md). They are not deployed. The fixed
110 EUR route restriction below describes the earlier accepted build only;
the new candidate requires an owned server route quote and uses its stored price.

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
Stripe SDK 17.1 uses the existing configured test key in place. The bootstrap checks
account metadata when permitted and rejects the known working account. Without
account-read scope, it proves continuity by reading this lab's previously paid test
Checkout and verifying its exact ID, order metadata, amount, currency and test mode.
Creating a webhook still requires Stripe authorization. Its signing secret is kept
only in protected Render environment settings; the QA DB stores its fingerprint. Neither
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

## Owner handoff when webhook registration is denied

Observed on 2026-12-12: `PAYMENT_QA_BOOTSTRAP_BLOCKED sandbox_endpoint_create_HTTP_403`.
The API key is left unchanged. Account-read and endpoint-inventory permissions are
not required; the actual endpoint-create denial is not bypassed.

Verified against the actual marker-checked QA database and Stripe Workbench:
PRIVATE DRIVE Mini Payment QA (`acct_1Ulc63CvVfDqN6ba`). QA deployment `190afeb`
logged order `20a8703f-af3d-4381-af73-42ec7254bdf9` and paid Checkout Session
`cs_test_a0j6S3UJBmJiHqtCcJy4OwEhn4oR0pqd5Hva3tCN1yInpmeSDC17DKgsmL`.
Workbench event `evt_1UldE0CvVfDqN6baRzqUm9hU` / thin event
`evt_test_65Vv1BMspfEUaGiNbhw16Vv03PMEJRtChpTpfD4b0ueNg0` names that exact
Session. Inspector verifies matching order metadata, 11000 EUR minor units,
paid status and livemode=false. The older local CLI Sandbox ending VRwO is
not the binding for this deployed QA service and must not be used.

After verification, inspect existing snapshot webhooks for the exact URL before
creating one in the verified Sandbox, with URL
`https://private-drive-mini-payment-qa-21im.onrender.com/payment-qa/stripe-events`
and events `checkout.session.completed` and `checkout.session.async_payment_succeeded`.
In this QA service's Environment page, save `PD_PAYMENT_MANUAL_WEBHOOK_ID` (the `we_`
endpoint ID), `PD_PAYMENT_MANUAL_WEBHOOK_SECRET` (its `whsec_` signing secret), and
`PD_PAYMENT_INTEGRATED_QA=1`, then deploy. Do not copy secrets into chat or replace
`PD_PAYMENT_STRIPE_TEST_KEY`. The secret remains only in protected Render
environment settings and runtime memory. The private QA configuration table
stores only endpoint identity and SHA-256 fingerprints, never the secret value.

This setting only binds the handler. It never marks an order paid. A real valid
Stripe signature, test mode, matching confirmed order/session/amount/currency and
one payment intent remain required. After the owner action, resume one actual
Telegram trip. Keep the integrated flag at 0 until the owner configuration is ready.
