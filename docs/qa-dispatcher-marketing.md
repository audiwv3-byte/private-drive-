# Dispatcher marketing (isolated QA)

The private dispatcher route `/dispatch/marketing` shows aggregate consented visits and intent events from the existing site funnel. One visit is attributed to the first recorded source in the report window; opening a form or Telegram is not a registration or order.

The follower section reads an optional QA-only daily snapshot table. The migration is not applied on web requests. Do not copy real data or connector secrets into this repository. A trusted collector may write only verified aggregate daily channel counts into an isolated QA datastore after separate configuration; no collector is installed by this change. A missing baseline shows no data, not zero. Historical follower counts, confirmed registrations, first orders and ad reports are not inferred.

QA accepts only the disposable PostgreSQL service on the workflow runner and uses fictional events. The branch does not deploy to Render or modify the production dispatcher.
