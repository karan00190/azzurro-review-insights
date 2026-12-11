CREATE TABLE IF NOT EXISTS properties (
    id INTEGER PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE CHECK (length(trim(slug)) > 0),
    name TEXT NOT NULL,
    url TEXT NOT NULL UNIQUE,
    displayed_total_reviews INTEGER CHECK (displayed_total_reviews >= 0),
    displayed_score REAL CHECK (displayed_score BETWEEN 1 AND 10)
) STRICT;

CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY,
    source_review_id TEXT,
    dedupe_key TEXT NOT NULL UNIQUE CHECK (length(trim(dedupe_key)) > 0),
    property_id INTEGER NOT NULL REFERENCES properties(id),
    rating REAL NOT NULL CHECK (rating BETWEEN 1 AND 10),
    reviewed_on TEXT NOT NULL CHECK (
        reviewed_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
        AND date(reviewed_on, '+0 days') IS reviewed_on
    ),
    title TEXT NOT NULL DEFAULT '',
    liked_text TEXT NOT NULL DEFAULT '',
    disliked_text TEXT NOT NULL DEFAULT '',
    full_text TEXT NOT NULL DEFAULT '',
    reviewer_name TEXT,
    reviewer_country TEXT,
    traveller_type TEXT,
    room_type TEXT,
    nights INTEGER CHECK (nights > 0),
    owner_reply TEXT,
    sentiment_label TEXT NOT NULL CHECK (sentiment_label IN ('positive','neutral','negative')),
    first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    scraped_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    parser_version TEXT NOT NULL,
    CHECK (length(trim(title || liked_text || disliked_text || full_text)) > 0),
    UNIQUE (property_id, source_review_id)
) STRICT;
CREATE INDEX IF NOT EXISTS reviews_property_date ON reviews(property_id, reviewed_on);
CREATE INDEX IF NOT EXISTS reviews_date ON reviews(reviewed_on);

CREATE TABLE IF NOT EXISTS review_topics (
    review_id INTEGER NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
    topic TEXT NOT NULL CHECK (length(trim(topic)) > 0 AND topic = trim(topic)),
    polarity TEXT NOT NULL CHECK (polarity IN ('pos', 'neg')),
    matched_terms TEXT NOT NULL CHECK (
        CASE WHEN json_valid(matched_terms)
             THEN json_type(matched_terms) = 'array' AND json_array_length(matched_terms) > 0
             ELSE 0 END
    ),
    PRIMARY KEY (review_id, topic, polarity)
) STRICT, WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS topics_filter ON review_topics(topic, polarity, review_id);

CREATE TABLE IF NOT EXISTS scrape_runs (
    id INTEGER PRIMARY KEY,
    property_id INTEGER NOT NULL REFERENCES properties(id),
    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT,
    status TEXT CHECK (status IN ('ok','partial','failed')),
    pages_fetched INTEGER NOT NULL DEFAULT 0 CHECK (pages_fetched >= 0),
    reviews_seen INTEGER NOT NULL DEFAULT 0 CHECK (reviews_seen >= 0),
    reviews_new INTEGER NOT NULL DEFAULT 0 CHECK (reviews_new BETWEEN 0 AND reviews_seen),
    error_summary TEXT,
    CHECK ((finished_at IS NULL) = (status IS NULL))
) STRICT;
