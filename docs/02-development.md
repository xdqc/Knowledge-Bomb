# Development guide

## Architecture

Knowledge Bomb serves a Vue 2 browser application from a Flask backend. The
backend selects questions from a PostgreSQL database populated from Wikipedia
and Wikidata. The browser also queries external services, including
Wikidata, for some game modes and visual features.

| Path | Purpose |
| --- | --- |
| [`startup.py`](../startup.py) | Flask application entry point. |
| [`src/serve.py`](../src/serve.py) | HTTP routes and rate limits. |
| [`src/quiz.py`](../src/quiz.py) | Quiz selection, progression, and scoring. |
| [`src/query_postgres.py`](../src/query_postgres.py) | PostgreSQL queries. |
| [`src/app.js`](../src/app.js) | Readable Vue application code. |
| [`www/`](../www/) | HTML, styles, assets, and JavaScript served to browsers. |
| [`data/`](../data/) | Data collection and maintenance tools. |
| [`sql/`](../sql/) | Database procedures and analysis scripts. |

For database tables, relationships, and inspection queries, see the
[data model](03-data-model.md). For design trade-offs and the database
snapshot, see the [architecture analysis](01-architecture-analysis.md).

## Prerequisites

- Python 3.8: the deployment workflow uses this version. Other versions have
  not been established by the workflow.
- A reachable PostgreSQL database.
- A database populated with the required `wiki` schema and data. The SQL files
  in this repository do not by themselves provide a complete database setup.
- Network access to the CDN-hosted browser libraries and, for features that
  need them, Wikidata and other external services.

The application connects to PostgreSQL when a database-backed request is made.

## Python environment

The following Windows PowerShell example creates a virtual environment outside
the repository and installs the runtime dependencies:

```powershell
py -3.8 -m venv "$env:USERPROFILE\.virtualenvs\knowledge-bomb"
$venvPython = Join-Path $env:USERPROFILE '.virtualenvs\knowledge-bomb\Scripts\python.exe'
& $venvPython -m pip install -r requirements.txt
```

Run commands in this guide from the repository root. If using another terminal,
use that platform's virtual-environment Python path instead. A virtual
environment created inside the repository is not currently covered by
`.gitignore`.

## Database configuration

Set `POSTGRES_DSN` in the process environment or `.env`. For example, on macOS:

```sh
export POSTGRES_DSN='host=localhost port=5432 dbname=wiki user=wiki_rw'
```

Configure authentication separately, for example with `~/.pgpass` (permissions
`0600`), and use a read-only application role where possible. See the
[migration guide](04-migration-readiness.md) for importing a BACPAC. The
PostgreSQL adapter is a best-effort port and has not been proven equivalent to
SQL Server for collation, Soundex, or random selection.

The `.env` file is Git-ignored. Do not commit credentials or paste them into
documentation, issues, or logs. Use a development database or an explicitly
authorized read-only connection; the repository does not include the full
dataset.

[`data/popwiki.py`](../data/popwiki.py) is separate from the web application. It
reads the `CW` value from `config.ini` and opens a write connection. That file
is also Git-ignored. **Do not import or run the maintenance script without
reviewing it:** it currently executes deletion logic at module scope. It also
uses SQL Server and maintenance dependencies, including pyodbc, Beautiful Soup,
html5lib, and python-slugify, that are not listed in the runtime requirements.
It is not compatible with the PostgreSQL application database.

## Run locally

For a local-only development server on port 5000:

```powershell
$env:FLASK_APP = 'startup:app'
& $venvPython -m flask run --host 127.0.0.1 --port 5000
```

Then open `http://127.0.0.1:5000/`. If starting a new PowerShell session,
redefine `$venvPython` and `$env:FLASK_APP` first.

Running `python startup.py` directly instead binds to `0.0.0.0` on port 80,
which may require additional permissions and exposes the server beyond
localhost. The Flask development server is not intended for production.

## Application routes

| Route | Method | Purpose |
| --- | --- | --- |
| `/` | GET | Serve the browser application. |
| `/language` | GET | Return language options; `lang` requests translated names. |
| `/hypernym` | GET | Return category data for question (`ql`) and answer (`al`) languages. |
| `/next` | POST | Start, advance, or end a quiz using the supplied game state. |
| `/save-languages` | POST | Save language and mode preferences in a cookie. |
| `/save-difficulty-level` | POST | Save the difficulty preference in a cookie. |
| `/heartbeat` | GET | Return a simple healthy response. |

The heartbeat does not perform a database query. PostgreSQL is checked when a
database-backed route is called.

Requests with missing fields, wrong types, out-of-range values, or unknown
language codes receive a `400` response.

## Frontend changes

[`www/index.html`](../www/index.html) loads
[`www/app.js`](../www/app.js), not [`src/app.js`](../src/app.js). The latter
is the readable version, while the served file is minified. There is no
documented build command in the repository; when changing the frontend,
ensure both the readable source and served behavior are updated consistently.
The page also loads Vue 2, Bootstrap-Vue, and other libraries from CDNs.

## Validation

With the local server running, basic read-only checks are:

```powershell
Invoke-RestMethod http://127.0.0.1:5000/heartbeat
(Invoke-RestMethod http://127.0.0.1:5000/language).Count
```

The first checks the HTTP response only; the second exercises a database-backed
route. For a relevant change, also open the application and verify the
affected language selection, category controls, or quiz mode. Live Wikidata
availability can affect description and fuzzy modes.

### End-to-end tests

The browser suite exercises all three quiz modes through the running Flask
application and its configured database. It requires Node.js 20 or newer and
Playwright's Chromium browser. From the repository root:

```powershell
npm install
npx playwright install chromium
npm run test:e2e
```

If Node is installed locally in `.tools\node` rather than on the system PATH,
prepend it for each PowerShell session before running these commands:

```powershell
$env:Path = "$(Join-Path (Get-Location) '.tools\node');$env:Path"
node --version
```

Start the application separately as described above, using a development
database or explicitly authorized read-only connection. The suite defaults to
`http://127.0.0.1:5000`; set `E2E_BASE_URL` to use another local test server.
Each test uses a separate browser context. The tests do not invoke data
maintenance or write to the database, but do exercise preference cookies and
make live requests to Wikidata. The data must include English and Spanish quiz
items and the Food category (`Q2095`). Description and related-concept modes
require Wikidata to be reachable and responsive.

To use an existing compatible Chromium-based browser instead of a
Playwright-installed browser, set `E2E_BROWSER_PATH` to its executable before
running the suite. Browser versions outside Playwright's supported pairing
may behave differently.

For the PostgreSQL importer and routine tests, set `POSTGRES_TEST_DSN` to an
authorized test database and run:

```sh
python -m unittest discover -s tests -p 'test_*.py' -v
```

The routine tests create isolated schemas inside transactions and roll them
back. The role needs permission to create schemas. Without
`POSTGRES_TEST_DSN`, those tests are skipped.

The deployment workflow does not currently run the suite. Do not run data
maintenance or SQL procedures as a smoke test: some modify database contents.

## Deployment

The [GitHub Actions workflow](../.github/workflows/master_wikb.yml) sets up
Python 3.8, installs runtime dependencies, and deploys to Azure App Service on
pushes to `master` or manual dispatch. The deployment must provide
`POSTGRES_DSN` and PostgreSQL connectivity; SQL Server is no longer an
application backend. The workflow currently has no test step.
