# Dispatcher marketing (isolated QA)

The private dispatcher route `/dispatch/marketing` shows aggregate consented visits and intent events from the existing site funnel. One visit is attributed to the first recorded source in the report window; opening a form or Telegram is not a registration or order.

The follower section reads an optional QA-only daily snapshot table. The migration is not applied on web requests. Do not copy real data or connector secrets into this repository. A trusted collector may write only verified aggregate daily channel counts into an isolated QA datastore after separate configuration; no collector is installed by this change. A missing baseline shows no data, not zero. Historical follower counts, confirmed registrations, first orders and ad reports are not inferred.

QA accepts only the disposable PostgreSQL service on the workflow runner and uses fictional events. The branch does not deploy to Render or modify the production dispatcher.

## Conversion attribution foundation

Optional QA-only migration: `migrations/qa_marketing_conversions.sql`. The report has a separate conversion table and never uses click data as a conversion. The trusted writer in `pd_marketing_conversions.py` stores a purpose-specific HMAC of the canonical internal subject and derives source from the first retained analytics event before confirmation. It has no public route. Without a trusted consented visit association, no conversion is attributed.

This foundation does not install a producer, apply a migration or collect new user data. The next integration step is to carry a consented, server-bound visit through confirmed passenger registration, approved driver registration and the first confirmed order. The writer must then be called only after those authoritative state changes in the isolated QA flow. Do not treat auth attempts, unapproved driver applications, duplicate webhooks, test traffic or repeat orders as conversions.
