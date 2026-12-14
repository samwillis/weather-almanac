# Testing

## Local tests

Install the locked dependencies, collect the static assets, and use the isolated
test settings. No database, service credentials, or external API calls are needed.

```sh
uv sync --locked
uv run python manage.py collectstatic --noinput
uv run python manage.py test weather --settings=weather.test_settings
node --test scripts/briefing-stream.test.cjs
```

The Python tests cover numerical answers, reproducible bootstrap intervals, calendar
week/month lengths, leap dates, cross-year weeks, invalid or unavailable periods,
zero rainfall, missing data, constant-data JSON serialization, real PNG rendering,
and Django's CSRF protection. SDK tests use a mocked HTTP transport to exercise
real OpenAI model discovery and chunk decoding. Streaming checks cover incremental
delivery before persistence, cached responses, disconnections, upstream errors,
truncation, and empty completions. Node tests exercise the browser parser with
arbitrary UTF-8/chunk boundaries, CRLF, cached text, errors, and premature EOF.
The GitHub Actions workflow runs these checks on
pushes and pull requests.

## Live deployment checks

Deploy the app and apply migrations first. Supply your own function URL:

```sh
uv run python scripts/smoke.py --url https://YOUR_FUNCTION_HOST
uv run python scripts/check_periods.py --url https://YOUR_FUNCTION_HOST
```

The smoke script checks Django, Python, Postgres, live location search, real-data
analysis, the forecast, all six stored report artifacts, report cache reuse,
browser-session isolation, saved reports, CSRF, and invalid coordinates.

The period script checks February 2024 and the ISO week spanning December 2025
and January 2026. It verifies their exact dates and lengths, separate cached
reports, stored chart and CSV downloads, save/reopen, input validation, and the
default 30-day report.

Both scripts create reports, objects, and browser sessions in the deployment you
provide. Use a development branch for disposable testing. They write local
results to the ignored `artifacts/` directory.

To exercise a real model call and its cache as well:

```sh
uv run python scripts/smoke.py --url https://YOUR_FUNCTION_HOST --ai
```

The AI check also verifies the deployed OpenAI SDK, multiple incoming text deltas,
and replay of the cached briefing without another model call. It records first-text
and last-text timings in `artifacts/validation.json`.

The `--ai` check makes a billable AI Gateway request when its session has no cached
briefing. It is deliberately excluded from the service-free CI workflow.

## Browser checks

Open the app, change city, select a calendar month and a calendar week, and click
**Update report**. Confirm the displayed period and charts match the selection.
Save a report, reopen it from **Saved reports**, and check that the picker restores
the saved dates. Download the CSV and compare its number of rows with the period's
length. The forecast should retain its own current dates.

After redeploying, reopen a report generated before the deployment. Its result and
stored files should be unchanged. For rollout checks, verify actual HTTP behaviour
in addition to the deployment status reported by the management API.
