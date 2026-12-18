# Weather Almanac

[**Open the live demo ↗**](https://br-gentle-art-boggbkkf-weather.compute.c-11.us-east-2.aws.neon.tech/)

**Is this weather normal?** A Python app that puts a city's weather in context using real historical data, statistical analysis, charts, and an AI explanation.

The whole Django application runs as a **Python function on [Neon Functions](https://neon.com/docs/compute/functions/overview)**. It uses Lakebase Postgres on Neon for report history and sessions, Object Storage for datasets and charts, and the AI Gateway for weather briefings.

London loads automatically. Search for another city, choose a calendar week or month, and compare it with the same dates in the preceding ten years. No uploads or weather API key are needed to try the app.

![Weather Almanac showing a historical weather report](docs/weather-almanac.png)

## What you can do

- Explore a complete calendar month, a Monday–Sunday week, or the latest available 30 days.
- Compare temperature and rainfall with ten years of matching historical periods.
- View temperature ranges, cumulative rainfall, and a year-by-year comparison.
- Read the current seven-day forecast, shown separately from the historical selection.
- Stream an AI briefing from the calculated results as the model generates it.
- Save a report to your browser's session, reopen it, or download its data.

## How it works

```mermaid
flowchart TD
    Browser[Browser: Django templates and JavaScript] --> App[Django ASGI app on Neon Functions]
    App --> Weather[Open-Meteo: geocoding, history, forecast]
    Weather --> Analysis[Pandas + NumPy + SciPy]
    Analysis --> Charts[Matplotlib: PNG charts]
    App <--> Postgres[Postgres: reports, sessions, saved reports]
    Charts --> Storage[Object Storage: charts and original datasets]
    App <--> Storage
    App --> Gateway[AI Gateway: explain the computed results]
    Gateway --> App
```

A report request first checks the Postgres cache. For a new report, the app fetches historical weather and the current forecast, aligns the selected dates with the preceding ten years, computes statistics, and draws three charts. It writes six files to a private bucket and stores the report metadata and results in Postgres.

The cache includes the location, selected period, and current local date. A Postgres advisory lock prevents simultaneous requests from generating the same report twice. Reopening a saved report uses its stored results and files, preserving the original dataset and forecast.

| Component | What it does |
| --- | --- |
| Django | ASGI request handling, templates, static assets, CSRF, database sessions, migrations, and the ORM |
| Pandas | Date alignment, missing-data checks, tabular weather data, and CSV export |
| NumPy | Historical percentile bands, period averages, and cumulative rainfall |
| SciPy | Empirical percentile ranks, bootstrap confidence intervals, and descriptive linear trends |
| Matplotlib | Headless PNG rendering with the Agg backend |
| Postgres | Report and briefing caches, saved reports, and sessions |
| Object Storage | Original API responses, computed results, CSV exports, and charts |
| OpenAI Python SDK + AI Gateway | Model discovery and a streamed briefing grounded in the report's numbers |

## Run your own copy

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), Node.js 22 or later for the Neon CLI, and a Neon account. Choose a project region that supports Functions, Object Storage, and the AI Gateway, and a plan with gateway access. The commands below use `aws-us-east-2`.

### 1. Install the tools and dependencies

```sh
git clone https://github.com/samwillis/weather-almanac.git
cd weather-almanac

npm install --global neon@9.20.0
uv sync --locked
uv run python scripts/init_env.py
```

The [Neon CLI](https://www.npmjs.com/package/neon/v/9.20.0) packages and deploys the app. uv installs Python 3.14 and the dependencies from `uv.lock`, including [`neon-functions` 0.1.0](https://pypi.org/project/neon-functions/0.1.0/). The environment helper creates `.env.local` with a random Django secret and preserves existing values if you run it again. Keep that file private.

Local Postgres connections also need `libpq`: install it with `brew install libpq`
on macOS or `sudo apt-get install libpq5` on Debian/Ubuntu. The deployed Python
runtime provides this library.

### 2. Create and link a Neon project

```sh
neon login
neon link --project-name weather-almanac --region-id aws-us-east-2 --no-env-pull
```

Choose your organization when prompted. To use an existing project instead:

```sh
neon link --project-id YOUR_PROJECT_ID --no-env-pull
```

The project and branch link lives in the ignored `.neon` file. Credentials stay in your CLI profile and local environment file.

### 3. Deploy the function and services

```sh
neon deploy --env .env.local
uv run --env-file .env.local python manage.py migrate --noinput
neon functions get weather
```

`neon deploy` reads `neon.ts`, creates the private report bucket, configures gateway access, builds the function, and pulls the linked branch's service environment into `.env.local`. The migration command creates the Django tables. Open the function's `invocation_url` to use the app.

Run migrations explicitly when deploying schema changes. They do not run during function startup or `collectstatic`.

### 4. Develop locally

```sh
uv run python manage.py collectstatic --noinput
APP_LOCAL=1 uv run --env-file .env.local python manage.py runserver
```

Open <http://127.0.0.1:8000>. Django serves the app locally while using the linked branch's database, storage, and gateway. `APP_LOCAL=1` allows session and CSRF cookies over local HTTP; deployed cookies remain secure.
Run `collectstatic` again after editing CSS or JavaScript.

For isolated development, create a branch and deploy the same configuration to it:

```sh
neon checkout development --create --no-env-pull
neon deploy --env .env.local
uv run --env-file .env.local python manage.py migrate --noinput
```

Redeploy later with `neon deploy --env .env.local`.

## Python on Neon Functions

Start with the [Neon Functions documentation](https://neon.com/docs/compute/functions/overview) for the service overview. The Python configuration used by this demo is explained below.

The function is a uv project with a `pyproject.toml`, a lockfile, and an ASGI application. Its declaration in [`neon.ts`](neon.ts) identifies the Python runtime, source directory, app entrypoint, and build command:

```ts
import { defineConfig } from "@neon/config/v1";

export default defineConfig({
  aiGateway: true,
  buckets: { "weather-reports": { access: "private" } },
  functions: {
    weather: {
      name: "Weather Almanac",
      source: ".",
      runtime: "python314",
      entrypoint: "weather.asgi:application",
      build: "python manage.py collectstatic --noinput",
      env: {
        DJANGO_SECRET_KEY: process.env.DJANGO_SECRET_KEY!,
        MPLCONFIGDIR: "/tmp/weather-matplotlib",
        MPLBACKEND: "Agg",
        OPENBLAS_NUM_THREADS: "1",
        OMP_NUM_THREADS: "1",
      },
    },
  },
});
```

The complete file also passes through optional host and CSRF origin settings. The CLI supplies `@neon/config` when loading this Python project's configuration.

[`weather/asgi.py`](weather/asgi.py) exposes Django's `application` object. The CLI packages the source and locked dependencies for the Python runtime's Linux ARM64 environment, including the native extensions used by the scientific libraries. Node.js is used for deployment tooling; application requests execute Python.

The build runs `collectstatic` so WhiteNoise can serve versioned CSS and JavaScript from the function. Matplotlib renders images without a display and writes its font cache to `/tmp`. Generated reports are stored in Object Storage, so they survive function restarts and deployments. BLAS thread limits keep individual numerical operations from creating excessive worker threads.

### Connecting Python to Neon services

Neon injects the branch's service credentials into the deployed function. Locally, deployment or `neon env pull` writes them to your ignored environment file.

| Environment | Used by |
| --- | --- |
| `DATABASE_URL` | Django's Postgres backend through psycopg |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL_S3`, `AWS_REGION` | boto3, with path-style S3 addressing and SigV4 |
| `NEON_AI_GATEWAY_BASE_URL`, `NEON_AI_GATEWAY_TOKEN` | OpenAI Python SDK calls to the model catalog and streaming chat-completions API |
| `DJANGO_SECRET_KEY` | Django cookie signing and sessions; generated locally and supplied at deployment |
| `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS` | Optional comma-separated host/origin settings, including custom domains |

The database, storage, and gateway credentials stay on the server. The browser calls Django endpoints. Django reads chart and download objects from the private bucket before returning them to the browser.

The gateway client uses the [OpenAI Python SDK](https://github.com/openai/openai-python), configured with the branch's gateway URL and token. It discovers available models through `client.models.list()` and sends the computed statistics using `client.chat.completions.create(..., stream=True)`:

```python
from openai import AsyncOpenAI
import os

async def explain(messages, model):
    async with AsyncOpenAI(
        api_key=os.environ["NEON_AI_GATEWAY_TOKEN"],
        base_url=os.environ["NEON_AI_GATEWAY_BASE_URL"].rstrip("/") + "/v1",
    ) as client:
        stream = await client.chat.completions.create(
            model=model, messages=messages, stream=True,
        )
        async with stream:
            async for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
```

Django forwards each text delta as a server-sent event through an asynchronous `StreamingHttpResponse`. The browser reads the POST response with `fetch` and updates the briefing as chunks arrive. The request keeps Django's CSRF protection; credentials stay server-side.

Only a successfully completed briefing is cached in Postgres. Changing reports cancels the browser request and closes the upstream SDK stream. Cached briefings use the same event format and return without another model call.

If a stream stops early, Django marks the briefing as failed in Postgres so the user can retry it. [`weather/streaming.py`](weather/streaming.py) registers that update with `neon_functions.wait_until()` and awaits it with `asyncio.shield()`. This lets Neon keep the function alive to finish the update even if the browser disconnects during cleanup. See [`weather/ai.py`](weather/ai.py) for the gateway client and [`static/briefing-stream.js`](static/briefing-stream.js) for the browser parser.

## Data and interpretation

Weather comes from [Open-Meteo](https://open-meteo.com/): its geocoding API finds cities, its archive API supplies historical reanalysis, and its forecast API supplies the current outlook. Attribution and source downloads are available in the app. Review [Open-Meteo's terms](https://open-meteo.com/en/terms) before operating a public or commercial deployment.

- Historical periods must be complete and end at least seven days ago, allowing time for archive availability. The default is a 30-day window ending at that cutoff.
- Calendar months use all their days. ISO weeks run Monday–Sunday and may cross calendar years. Periods from 1950 onwards leave ten preceding years for comparison.
- Comparisons align calendar dates. February 29 maps to February 28 in non-leap comparison years. A missing recent reading fails the analysis; an incomplete historical year is excluded. At least eight complete comparison years are required.
- Confidence intervals resample whole years, rather than treating successive daily readings as independent. The historical mean's 95% interval uses 2,000 bootstrap resamples with a fixed random seed.
- Percentile ranks describe the small historical sample; they are not probabilities of future events. The short-sample trend does not establish a long-term climate trend or its cause.

Each saved report preserves `sources.json` with exact API requests and responses, `analysis.json`, `daily.csv`, and three PNGs: temperature, cumulative rainfall, and historical period averages.

## Tests and repository layout

```sh
uv run python manage.py collectstatic --noinput
uv run python manage.py test weather --settings=weather.test_settings
```

These tests run without Neon credentials or external API calls. GitHub Actions runs the same checks. See [TESTING.md](TESTING.md) for live deployment checks, including optional AI calls.

```text
neon.ts                 Function, bucket, gateway, and runtime configuration
weather/asgi.py         Python function entrypoint
weather/views.py        HTTP endpoints, sessions, and saved reports
weather/services.py     Report generation, weather requests, and caching
weather/periods.py      Calendar selection and availability rules
weather/analysis.py     Pandas, NumPy, and SciPy calculations
weather/charts.py       Matplotlib rendering
weather/storage.py      Private S3-compatible object reads and writes
weather/ai.py           OpenAI SDK model discovery and streaming completions
weather/streaming.py    Async SSE responses and completed-briefing persistence
weather/models.py       Django models; migrations live alongside them
templates/              Django page template
static/                 Browser JavaScript and CSS
scripts/                Environment setup and live integration checks
```

## Demo scope

Reports contain public weather data and are accessible through their report links. Saved-report lists and briefings belong to the browser's session. The app includes bounded request counts and reuses cached reports and briefings; those controls are not a substitute for account authentication and infrastructure rate limits on a larger deployment. AI requests and the Neon resources you provision can incur usage charges.

## License

[MIT](LICENSE). Copyright (c) 2026 Databricks, Inc. Weather data remains subject to its source's terms and attribution requirements.

Further reading: [Neon Functions](https://neon.com/docs/compute/functions/overview), [Object Storage](https://neon.com/docs/storage/overview), and [AI Gateway](https://neon.com/docs/ai-gateway/overview).
