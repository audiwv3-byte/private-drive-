# Closed genuine-Telegram entry acceptance

This separate service renders the approved passenger template with its pinned public assets. It does not import the local synthetic HMAC adapter, inject fake Telegram data, redesign screens, create bookings, initiate payments, or send messages.

The source candidate hash is `626d458bfdef513a8dca2eabe2d46bc25b5bd8e4d7ce6e0ce3fa49aecc83a43c`. Its embedded public Mapbox token triggered GitHub push protection. The hosted copy replaces only `window.PD_MAPBOX_PUBLIC_TOKEN` with `null`, so its actual SHA is deliberately different and is pinned in `config.CANDIDATE` and the manifest. The original source SHA is exposed separately, not misreported as the hosted hash. No design or other template code changes. No push-protection exception or encoded workaround is used. The payload manifest pins all 12 referenced local assets, language data and the existing About partial. Rendering performs the original Jinja and localization steps.

The Blueprint defines one NEW free web service with auto-deploy disabled. It references the existing test Postgres instance and the existing QA service's tester ID and verified external database hostname. It does not define, adopt, update or redeploy those existing resources. Render resolves these references; no credential values or tester IDs are committed.

At startup the bootstrap checks the known test instance, account and TLS certificate with `verify-full`, then creates only `pd_mini_entry_qa_20261211`, its new non-login owner and restricted runtime role. An existing database must have the exact expected marker before any change. Existing tables are never read or changed. Runtime has SELECT in its own new database and INSERT only for hashed launch evidence; it cannot write orders. The primary bootstrap credential is removed from the HTTP child environment before `exec`.

Authentication uses Telegram's Ed25519 signature for bot ID 9147496156 on the normal Telegram network, max age 900 seconds, and the explicit tester allowlist in the new QA database. It requires no bot token. Raw initData, user contact details, SQL credentials and secrets are never logged. `/api/me` uses a synthetic QA profile after genuine identity verification. Order/card/photo reads enforce ownership in the new empty database and expose no private phone column. All mutations are denied.

`/qa/readiness` verifies actual database identity, TLS, restricted role, marker and allowlist. It does not claim that a real Telegram launch has happened. Anonymous API routes must return 401. Final acceptance must inspect the real Telegram WebView and the server's hashed launch record; a notebook request or locally signed fixture does not qualify.

Do not treat this stage as order, payment, driver assignment, maps or production acceptance. The newest user scope is ENTRY ONLY with no orders or payments. The old Transfer route and main bot entry remain separate.

Before approval, inspect the Render plan: one new FREE web service, no existing-resource modifications, no paid resources, auto-sync/auto-deploy off. Also verify the workspace's included build/bandwidth availability or a zero-spend limit before triggering a deployment. Platform free-plan selection alone does not guarantee no usage overages.
