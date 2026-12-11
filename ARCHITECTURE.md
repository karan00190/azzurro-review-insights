# Azzurro Review Insights architecture

## Data flow

Playwright opens the public review interface and yields rendered HTML. The CLI can also read saved HTML. Both sources use the same offline parser, row validator and ingestion pipeline. The pipeline writes reviews and topics to SQLite in page transactions and logs one run per property. FastAPI opens a separate read-only SQLite connection. The static dashboard and API share a local origin.

| Layer | Directory | Responsibility |
| --- | --- | --- |
| Collection | src/scraper | Browser navigation, offline parsing, validation, run orchestration and CLI |
| Storage | src/storage | Property catalogue, SQLite schema, deduplication, writes and reporting queries |
| Insights | src/insights | Topic matching, rating bands and explanation text |
| API | src/api | Read-only JSON endpoints, Sydney date windows and low-sample rules |
| Dashboard | src/web | Property and date filters, charts, review feed and filtered CSV export |

## Collection and identity

- Collect properties sequentially and pace browser interactions. Retry transient initial navigation errors and stop a property on a verification screen. A failed or repeated page cannot overwrite prior good data.
- Prefer cards from the active review list, with legacy selectors and JSON-LD fallback. Detect pagination changes by review IDs, dates and text. Validate individual ratings, published dates and comments. Skip malformed rows and mark their run partial when other rows were saved. A preview without a recognized review list or pager produces a partial run.
- Use the property and Booking review ID as the primary identity. Without an ID, hash the property, publication date, reviewer name and first 200 normalized characters. A matching record can adopt a subsequently discovered source ID. Text edits or mismatched representations can defeat the fallback.
- Use the known-review cutoff only when newest-first sorting is confirmed and parsed dates remain in order. Full runs follow exposed pagination controls. Coverage is the stored count divided by the property’s displayed review count when available.

## Reporting decisions

- Weeks follow the published review date and run Monday to Sunday in Australia/Sydney. The current week is compared with the preceding full week. Custom ranges compare with the preceding equal-length range.
- Overall sentiment uses rating bands. Topic direction uses the liked and disliked fields for neutral terms, with explicit directional terms and common negation taking priority. Topic charts count negative mentions across all scores and link to those reviews. Complaint shares use only reviews whose overall rating is negative. The offline reclassify command rebuilds the derived labels after a rule change.
- A review contributes at most once per topic and polarity. Rating deltas and shares have a five-review minimum for their respective samples. The dashboard exposes raw counts and review text for interpretation.
- Keep collection out of the UI. Run the CLI manually or from a scheduler outside the dashboard. The prototype runs locally without an account system.

## Evidence available for the trial

The source ZIP includes 40 real Booking.com reviews imported from four saved property pages, plus an offline CSV loader and the optional synthetic demo. The [README](README.md) records validated imports, deduplication and topic results against AI-assisted sample labels. Automated live access, full coverage and independent human-labeled accuracy remain unverified.
