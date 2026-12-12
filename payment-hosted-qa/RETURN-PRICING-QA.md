# Checkout return and server route pricing — local QA candidate

Prepared on 12 December 2026 from `115bde08f7df600642617e43112be9b2f6a056c6`,
branch `qa/mini-return-pricing-20261212`. Not deployed or pushed. The previously
accepted hosted trip `a30c45a9` was not replayed or modified.

## Passenger return

New Checkout sessions use `/payment-qa/return?state=trip_…` for success and cancel.
This public page contains no order data or Telegram credentials. It attempts to
open the existing named `@Privatdraivbot/paymentqa` Mini App and retains the
visible **Вернуться к поездке** link when automatic app activation is blocked.
Automatic activation uses Telegram's registered `tg://resolve` handler; the
fallback button uses HTTPS. Both use the same named Mini App and locator, as
specified in https://core.telegram.org/api/links#direct-mini-app-links.
The locator is opaque, bound to the owner/order, stored as a hash, and expires
after 24 hours. An expired locator does not prevent access through normal Trips.

The new WebView must provide fresh, server-verified Telegram initData with the
same signed `start_param`. The server also checks tester allowlist and order
ownership. No browser return or locator can log a passenger in or mark paid.
The original WebView can also resume its stored UUID on activation; this path
uses the existing authenticated owner check. Only a locator/UUID is kept in
sessionStorage, never initData or keys; denied storage does not block Checkout.

Already-created Stripe sessions keep their original success/cancel URLs. This
patch does not alter historical sessions or the accepted payment. Phone checks
must use a newly created QA session after an authorized deployment.

## Existing calculator and immutable order price

`route_pricing.py` reuses the checked-in `miniapp_server.route`, `pd_stops`,
`pd_map_points`, `pd_fixed_prices`, and core quote/rounding functions. It compiles
an explicit allowlist of pure functions without executing their module imports,
decorators, working bot initialization, DB setup, or production configuration.
Existing tariff source files are unchanged. The checked-in defaults are used
in this isolated QA; optional overrides are restricted to
`PD_QA_PRICING_TARIFFS_JSON`. No production tariff configuration is read.

Actual road routing requires a dedicated, no-cost QA
`PD_STAGING_ORS_API_KEY`. TLS verification and fixed provider hosts/paths are
enforced. No demo routing endpoint, working routing credential, or fixed-price
fallback is used on failure. A source tariff for a supported route may still
apply when a genuine road result exists; the old outage fallback is rejected.

On 12 December a read-only Render environment-name lookup for
`srv-dce7c9uk1f9s73985im0` showed **no PD_STAGING_ORS_API_KEY**. No values were
read or settings changed. Hosted road calculation therefore remains blocked
until a separate QA routing credential/quota is configured after authorization.

Each calculation stores an owner-scoped quote and complete server snapshot,
valid for 10 minutes. A new order must reference that quote and match the route,
coordinates, service, stop, round trip and extras. The order freezes cents and
snapshot. Client-provided prices are rejected. Retries reuse the existing order
and amount even if routing is subsequently unavailable or the quote expires.

Stripe receives the stored cents/EUR amount, with amount-aware idempotency.
The Checkout response and signed webhook are both checked against this amount,
the bound session/intent, flow, owner-linked order, test mode, and currency.
Only the existing signed webhook path sets paid; repeated events and the two
allowed event types produce one paid transition. Assignment/confirmation gates
are preserved.

## Verification actually performed

10 Python contracts passed through Flask HTTP application endpoints against an
owned disposable local PostgreSQL 18 cluster on port 55449. They cover city and
transfer prices, outage without fallback, owned/matching/unexpired quotes,
rejected client price, order/Checkout retries, saved amount, provider mismatch,
signed webhook amount/currency/signature checks, duplicate events, return without
payment mutation, fresh/expired/foreign/malformed resume, and repeated migration
with a preserved legacy 110 EUR row and Checkout binding.

Road-provider responses and Telegram identity verification in these tests are
fixtures. Stripe signatures are locally generated fixtures verified by the SDK;
no Stripe API payment or genuine Telegram launch was performed.

Fixture route examples run through the existing pricing algorithm:

| Route | Fixture road response | Calculated amount |
|---|---|---|
| City: Vilnius station → Antakalnis | 6.4 km / 15 min | EUR 25.00 |
| Transfer: Vilnius airport → Trakai | 42.1 km / 38 min | EUR 45.89 |

These are deterministic test inputs, not verified live road distances or a
change to working fares. Seven Node VM contracts also passed: named-app return,
fallback after blocked activation, invalid locator, same-order resume once,
original WebView activation, denied owner access, and quote forwarding/reset.
They use DOM/fetch fixtures and do not claim phone/browser acceptance.

The original `candidate.html` and 21 protected integrated files including the
home/photo/avatar remain byte-for-byte unchanged. Five owning calculator/tariff
source files have no Git changes from the base (normal checkout line endings apply).
Only the integration bridge, its manifest, and an additional handoff script/page
change the passenger flow. The previous full trip/browser acceptance was not rerun.

## Conditions for a later QA deployment — not executed

1. Obtain separate deployment authorization. Verify the existing Free service,
   named Mini App, dedicated DB marker/roles/TLS and Sandbox binding are unchanged.
   Configure only a separate free/quota-limited QA routing key; no working keys.
   Confirm the isolated QA tariff defaults/overrides before accepting prices.
2. Snapshot the dedicated QA DB. Apply `integrated_pricing_schema.sql` through the
   existing guarded bootstrap. It adds quotes/return locators and saved attempt
   amounts, removes the fixed cents default/check, and preserves existing rows.
   No webhook/key/API-version change or new cloud resource is needed.
3. Check one actual city route and one transfer against live QA routing. In a
   newly created phone Telegram order, confirm displayed/saved/Checkout amounts,
   success and cancel return, automatic activation and fallback button, same UUID,
   and denied access for invalid/expired/foreign identity. Verify paid only after
   a valid Sandbox webhook, including when not returning from Checkout.
4. Do not replay `a30c45a9` or treat the local fixtures as these phone checks.

Rollback: stop new QA orders/Checkout creation, preserve payment/webhook evidence
and finish or reconcile pending Sandbox sessions before reverting. Do not run
115bde0's fixed-110 webhook against pending orders with other saved amounts.
Use the existing `PD_PAYMENT_INTEGRATED_QA=0` payment-lab rollback if needed;
retain additive tables, snapshots and rows. No production switch is authorized.

### 12 December local follow-up: address vs map pin

Base f099eb7. QA adapter derives tariff localities from the server-resolved road
endpoints, not passenger labels. Locality outage does not issue a cheaper fallback
quote. Route with an intermediate stop keeps distance pricing. Nine Python unit
checks and seven browser contracts passed, with fixture transport only. No deploy,
Telegram sign-in, Stripe calls, SMS, or genuine route run in this follow-up.
The QA fixture still uses the existing 110/200 EUR constants; this is not approval
to replace the customer tariff. Verify provider locality and city boundaries on
the actual QA service and reconcile the customer base price and promotion before
enabling production payment. Run one fresh end-to-end QA order after that.
