# Azzurro Review Insights

A local, read-only operations dashboard for four Azzurro Hotels properties. Compare guest ratings, see recurring complaints, and read or export the reviews behind the numbers.

![Review Insights](image.png)
## Run the dashboard with real reviews

Use Python 3.11 or newer with SQLite 3.37+ and its JSON functions. From the extracted source directory, run these PowerShell commands. The bundled sample loads offline after dependencies are installed.

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m scripts.load_review_sample
$env:AZZURRO_DB_PATH = 'data/review-sample.sqlite3'
.\.venv\Scripts\python.exe -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000
~~~

Open [the dashboard](http://127.0.0.1:8000) or [interactive API docs](http://127.0.0.1:8000/docs). The dashboard opens on **Saved sample dates** and shows all 40 real reviews. Select **This week** to see current weekly metrics. The sample is small, so some weekly changes appear as too few to compare. Re-running the loader adds zero duplicates. On macOS or Linux, use python3 for the first command and .venv/bin/python for subsequent commands. Set the database path with export AZZURRO_DB_PATH=data/review-sample.sqlite3. A Makefile provides setup, scrape, serve and test targets for Unix-style shells.

The optional synthetic demo is useful for checking charts with denser coverage across eight weeks. Create it with the scripts.seed_dashboard_demo module and point AZZURRO_DB_PATH at data/dashboard-demo.sqlite3.

## Collect Booking.com reviews

Open a new shell without the demo database override. Install Chromium once for Playwright, or pass --channel msedge to use installed Edge.

~~~powershell
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m src.scraper.cli scrape --full
.\.venv\Scripts\python.exe -m src.scraper.cli scrape
~~~

The first collection initializes data/reviews.sqlite3 and follows the exposed review pagination. Normal updates stop after ten consecutive known reviews when newest-first ordering is verified. Add --property olympic-paddington to collect just one property, or --page-limit 1 for a bounded check. The CLI prints one JSON result per property and exits with status 1 for failed or partial runs. Start Uvicorn without AZZURRO_DB_PATH to read the collected dataset. The app opens that database read-only and returns 503 if it is unavailable.

To import a saved UTF-8 review page, use the same parser and validation.

~~~powershell
.\.venv\Scripts\python.exe -m src.scraper.cli import-html --property olympic-paddington 'C:\path\to\saved-reviews.html'
~~~

Pass multiple saved pages in page order if available. A .txt file containing the rendered HTML works as well. Property slugs and their exact URLs are in [config/properties.yaml](config/properties.yaml).

When topic keywords or rating bands change, rebuild the derived labels without contacting Booking.com. Use the database path you want to update. The command preserves review text and collection history.

~~~powershell
.\.venv\Scripts\python.exe -m src.scraper.cli --db data/reviews.sqlite3 reclassify
~~~

## Collection results

The trial sample was imported from one saved Booking.com review page per property. All 40 rows passed validation. Reimporting the four pages added zero duplicates.

| Property | Real reviews | Published dates |
| --- | ---: | --- |
| Olympic Hotel Paddington | 10 | Oct 23–Dec 7, 2026 |
| Potts Point | 10 | Mar 13–Nov 27, 2026 |
| Central Sydney | 10 | Jun 17–Nov 30, 2026 |
| Darling Harbour | 10 | Oct 31–Dec 10, 2026 |

The [real sample CSV](data/sample_reviews.csv) includes the property URL, published date, rating and guest comments. It excludes reviewer profiles and the captured HTML. The saved sections lack property-wide review totals, so coverage is unavailable. Headless Edge previously received verification screens for all four properties. Live pagination was exercised on synthetic HTML and still needs verification against accessible live pages.

## Architecture and methodology

Playwright fetches public pages and hands HTML to an offline parser. The validator normalizes individual scores and dates. The ingestion pipeline writes pages to SQLite, records run status, and classifies liked and disliked text. FastAPI queries the database and serves the HTML, vanilla JavaScript and bundled Chart.js frontend from the same origin. View the [architecture and design decisions](ARCHITECTURE.md).

- **Identity and recovery** · Deduplication uses Booking's review ID when available, otherwise a hash of normalized review fields. The fallback can miss a match after an edit or when the same review appears in a different format. Pages are committed atomically. A failed parse can save debug HTML locally while preserving good data from previous pages. The parser reads the open review list when available so hotel page previews do not distort pagination. A preview without a recognized review list or pagination is marked partial. Coverage uses Booking's displayed count when available.
- **Ratings and dates** · Sydney weeks are Monday through Sunday, using the published date. The current week compares with the previous full week. Custom dates compare with the preceding interval of equal length. Deltas require five reviews in each period. The weekly trend chart shows eight weeks for weekly presets and honors the selected dates for custom ranges.
- **Topics and sentiment** · Positive ratings start at 8, neutral at 6, and lower ratings count as negative. The eight editable topics use phrase rules with common negation handling. Clear praise or criticism keeps its direction in mixed comments. Topic rows open the reviews with that negative mention. Insight percentages use the subset of reviews rated below 6 and appear only when that subset has five or more reviews. Rules can miss sarcasm, unusual phrasing and other languages.
- **Freshness and storage** · The dashboard reports last successful collection or import and its latest run status separately. Local SQLite, browser profiles and debug HTML stay outside the ZIP. The health response distinguishes an unset coverage denominator from zero stored reviews.

## Verification

~~~powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m scripts.check_dashboard --channel msedge
.\.venv\Scripts\python.exe -m scripts.check_dashboard --channel msedge --saved-sample
.\.venv\Scripts\python.exe -m scripts.check_collector --channel msedge
.\.venv\Scripts\python.exe -m scripts.evaluate_topics data/sample_reviews.csv
~~~

The tests cover the offline parser, duplicate prevention, rollback, reclassification, all seven read-only endpoints, and Sydney's daylight-saving week boundary. The dashboard checks exercise filters, topic drill-down, CSV export, mobile layout and the real sample view. The collector replay exercises a transient HTTP failure, delayed review controls, pagination, the preview fallback and a verification screen in synthetic HTML.

### Topic checks on the saved real sample

The 40 real reviews have AI-assisted reference labels for the eight topics in the CSV's expected column. A match must have the correct topic and direction. Labels were assigned before evaluating the rules. The results below are after tuning on this same small sample and describe this sample only. An independently human-labeled set is still needed to estimate performance on future reviews.

| Topic | Expected mentions | Precision | Recall |
| --- | ---: | ---: | ---: |
| Check-in experience | 7 | 100% | 100% |
| Cleanliness | 8 | 88% | 88% |
| Facilities | 8 | 73% | 100% |
| Location | 27 | 100% | 100% |
| Noise | 10 | 100% | 90% |
| Room condition | 13 | 100% | 85% |
| Staff behaviour | 14 | 100% | 93% |
| Value for money | 11 | 100% | 100% |

Some facility keywords also match comments about bathroom cleanliness, which explains the extra facility tags. The 50 synthetic fixtures remain available as a separate regression check by running the evaluator without a path. To evaluate a new labeled CSV, use columns liked_text, disliked_text, full_text and expected. The expected column takes labels such as Noise:neg or Cleanliness:pos, with a pipe between multiple labels. Leave it empty when no topic applies.


### Screenshots

![Review Insights](image.png)
![Review trends and common complaints](image-1.png)
![Review feed](image-2.png)
![Review data status](image-3.png)