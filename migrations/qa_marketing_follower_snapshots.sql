-- Apply only to an approved isolated QA database; no personal identifiers.
CREATE TABLE IF NOT EXISTS pd_marketing_follower_snapshots (
    channel text NOT NULL CHECK (channel IN ('Instagram','Facebook','TikTok','Google','Telegram')),
    observed_on date NOT NULL,
    followers bigint NOT NULL CHECK (followers >= 0),
    PRIMARY KEY (channel, observed_on)
);
