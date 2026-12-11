# AITY

> This project is a fork of [UXLAB-OULU/AITY-AI-Agent-for-Text-Analysis](https://github.com/UXLAB-OULU/AITY-AI-Agent-for-Text-Analysis). The original README follows unchanged. What this fork adds starts after the separator.

AITY stands for **AI Agent for Text Analysis**.
It is an R&D Project directed and produced by Dorina Rajanen and Mikko Rajanen at University of Oulu, INTERACT Research Group, UX Lab.

## Contributors:
Sultan Alshehry, Ngbede Linus, Timo Pihlava, Elina Ronkainen, Vilma Santamäki, Jessica Sivonen (2026 Bachelor’s Project course)

## Project Description

AITY – AI Agent for text analysis. AITY is a concept or project of automatic text analysis created by Dorina Rajanen. AITY builds on the ability of an AI agent that analyses a text document (research article or new article) and identifies keywords, themes, topics. AITY then extracts these categories and stores them in a database. AITY also compares different documents and creates different analyses on the documents. Course project assignment includes the following tasks (selection of these can be discussed with the team):
-	Design, prototype and implement an AI agent for text analysis together with the documentation and literature review
-	Choose the AI platform suitable for the task and document the choice made
-	Document the ethical aspects of using research articles or news articles by the AI agent based on literature and available sources of the articles (e.g., news sites or scholarly databases or forums)
-	Document and calculate sustainability indicators such as carbon footprint for each document analysed
-	Design and implement a simple user interface of the agent
-	Document implementation options local versus public agent
-	Experimental results on a given dataset

## How to use

> Written for the upstream layout. In this fork the desktop app moved to `src/aity_desktop/`: see [Running the legacy desktop app](#running-the-legacy-desktop-app).

1. Download the repository:

```
git clone https://github.com/UXLAB-OULU/AITY-AI-Agent-for-Text-Analysis-
```


2. Enter the source directory:

```
cd AITY-AI-Agent-for-text-analysis-
cd src
```


3. Create a python virtual environment

Windows:

```
python -m venv venv
```

MacOs/Linux:

```
python3 -m venv venv

```

4. Activate the virtual environment

Windows: 

```
venv\Scripts\activate.bat

```

MacOs/Linux:

```
source venv/bin/activate
```

5. Download dependencies

```
pip install -r requirements.txt

```

6. Run the program

```
python main.py

```

7. Enjoy!

---

## What this fork adds

The original AITY is a single-user desktop app. This fork turns it into a multi-user web service and keeps the desktop app, frozen, next to it.

- A FastAPI backend (`src/aity_web/`) and a Vue 3 frontend (`frontend/`).
- PostgreSQL storage for accounts, sessions, documents and every analysis, comparison and synthesis, with Alembic migrations.
- One interface for several language models: Gemini, OpenAI, Anthropic and AITY Built-in, a model hosted on the server with Ollama that needs no key.
- Bring your own key: users store their provider keys encrypted; sign-up needs an invite code.
- Analysis, two-document comparison and 2-5-document synthesis as background jobs, with retry, input truncation and CSV export.
- An energy and CO2e estimate for every run (EcoLogits for cloud models, a CPU-time model for AITY Built-in).
- A docker compose stack (Caddy, backend, Ollama, PostgreSQL) for CSC Pouta, with a runbook.

## Repository layout

```
src/
├── aity_desktop/   # the original Tkinter desktop app (Gemini + BERTs modes) — frozen, bug fixes only
└── aity_web/       # the new multi-user web service — in development (FastAPI app in aity_web/api/)
frontend/           # Vue 3 web frontend (Vite, TypeScript, Pinia, PrimeVue) — see docs/frontend-structure.md
tests/              # tests for aity_web, the Ollama shim and live smoke tests
```

`aity_desktop` is kept fully runnable but frozen until a further decision. The web service is built separately in `aity_web` and never imports `aity_desktop`. See `src/aity_desktop/README.md`.

### `src/aity_web/`

Dependencies point one way: `api` → `services` → `repositories` / `llm` → `models`. Services depend on the repository interfaces, never on SQLAlchemy.

```
src/aity_web/
├── api/                    # FastAPI app: settings, startup, middleware, error handlers, /api/v1 routes
├── config/                 # packaged config data: model catalogue (models.json), sustainability constants
├── db/                     # async engine, table definitions, SQLAlchemy unit of work, migration runner
│   └── migrations/
│       └── versions/       # Alembic revisions (0001, 0002, ...)
├── llm/                    # everything that talks to a language model
│   ├── prompts/            # versioned prompt variants, defined in code
│   └── providers/          # Gemini, OpenAI, Anthropic and Ollama adapters behind one interface
├── models/                 # pydantic domain models and the API request/response bodies
├── repositories/           # repository interfaces, the unit-of-work interface, in-memory fakes (tests only)
│   └── sqlalchemy/         # Postgres implementations of the interfaces
└── services/               # business logic: analysis, documents, sessions, API keys, caching, sustainability
```

### `tests/`

```
tests/
├── aity_web/               # tests for src/aity_web and scripts/; no database or network needed
├── db/                     # migrations and repositories on a real Postgres; opt-in (AITY_DB_TESTS=1)
├── ollama_shim/            # tests for the Ollama estimation shim in docker/ollama/shim
└── smoke/                  # live calls to the real providers with real keys; opt-in
```

`pytest` runs `tests/aity_web` and `tests/ollama_shim` by default (see `pytest.ini`).

## Running the legacy desktop app

The desktop app is the original Tkinter program with its Gemini and BERTs modes. Its files moved from `src/` to `src/aity_desktop/`, and `main.py` became `__main__.py`, so it now starts as a package from the `src/` folder.

1. Clone this fork and enter the source folder:

```
git clone https://github.com/becacabe2002/AITY-AI-Agent-for-Text-Analysis.git
cd AITY-AI-Agent-for-Text-Analysis/src
```

2. Create and activate a virtual environment.

Windows:

```
python -m venv venv
venv\Scripts\activate.bat
```

MacOS/Linux:

```
python3 -m venv venv
source venv/bin/activate
```

3. Install the desktop dependencies (the path changed):

```
pip install -r aity_desktop/requirements.txt
```

4. Run it from `src/` (it replaces `python main.py`):

```
python -m aity_desktop
```

Notes:

- Gemini mode needs a Gemini API key, entered in the app. BERTs mode runs locally and downloads its models on first use (about 400-500 MB).
- On Linux, Tkinter comes from the system (`python3-tk` on Debian and Ubuntu).
- Settings are stored in `aity_desktop/user_data.json` and results under `aity_desktop/output/`; both are gitignored.
- The desktop unit tests run from the repository root: `python -m unittest tests/unit_tests.py`.
- The desktop app is frozen (bug fixes only); more in [`src/aity_desktop/README.md`](src/aity_desktop/README.md).

## Running the web service

- Locally with docker compose: [Images and compose stack](docs/deployment.md).
- Backend development with a PostgreSQL container: [Development database](docs/development-database.md). Frontend development: [Frontend structure and how to run it](docs/frontend-structure.md).
- In production on CSC Pouta: [Runbook](docs/runbook.md).

## Documentation

Design notes live in [`docs/`](docs/), one note per aspect. Code docstrings only describe a single class or function; everything else is here.

**Overview**
- [Architecture overview](docs/architecture-overview.md)
- [Python version](docs/python-version.md)
- [Domain models](docs/domain-models.md)
- [API models](docs/api-models.md)

**Analysis**
- [Analysis flow](docs/analysis-flow.md)
- [Analysis results](docs/analysis-results.md)
- [Input limits and truncation](docs/truncation.md)
- [Background jobs](docs/jobs.md)
- [Retrying a failed result](docs/retry.md)
- [Comparisons](docs/comparison.md)
- [Syntheses](docs/synthesis.md)
- [Cache key](docs/cache-key.md)
- [Prompt variants](docs/prompt-variants.md)
- [Sustainability estimation](docs/sustainability-estimation.md)

**Language models**
- [LLM provider adapters](docs/llm-provider-adapters.md)
- [Provider errors](docs/provider-errors.md)
- [Model catalogue](docs/model-catalog.md)
- [Model list fetching](docs/model-list-fetching.md)
- [Ollama estimation shim](docs/ollama-shim.md)
- [Built-in acceptance check](docs/builtin-acceptance-check.md)

**Web API**
- [Web API](docs/web-api.md)
- [API errors](docs/api-errors.md)
- [Cross-site protection](docs/cross-site-protection.md)
- [Readiness check](docs/readiness.md)
- [Logging and request IDs](docs/logging.md)
- [Session export (CSV)](docs/export.md)

**Frontend**
- [Frontend structure and how to run it](docs/frontend-structure.md)
- [Screens and UI rules](docs/frontend-screens.md)
- [Job polling in the browser](docs/job-polling.md)
- [Browser-side security rules](docs/browser-side-rules.md)
- [W7 frontend spikes](docs/frontend-spikes.md)

**Data and storage**
- [Database layer](docs/database-layer.md)
- [Development database](docs/development-database.md)
- [Database schema](docs/database-schema.md)
- [Database migrations](docs/database-migrations.md)
- [Repository contract](docs/repository-contract.md)
- [Unit of work](docs/unit-of-work.md)
- [Document upload](docs/document-upload.md)
- [Upload storage](docs/upload-storage.md)
- [Sessions](docs/sessions.md)

**Security**
- [Accounts and passwords](docs/authentication.md)
- [Login sessions: token, cookie and logout](docs/login-sessions.md)
- [API keys (bring your own key)](docs/api-keys.md)
- [Secrets: master key, JWT secret and invite code](docs/secrets.md)

**Deployment**
- [Images and compose stack](docs/deployment.md)
- [Runbook: operating the server](docs/runbook.md)

## Future work

- CI/CD pipeline with GitHub Actions (deploys are by hand with `scripts/deploy.sh` today).
- A persistent job store, so that several workers can run and jobs survive a restart.
- Rate limiting on login.
- Automated volume snapshots and backups.
- Envelope encryption and master key rotation for stored API keys.
- JSON export (only CSV today).
- Map-reduce summarising for documents longer than a model's input limit (they are cut today).
- Allowlisted custom base URLs for OpenAI-compatible services such as OpenRouter.
- An end-to-end check script that runs a deployment through real providers, and a measurement of API response times while a Built-in job runs.
- To evaluate: compute the shared and different keywords and topics of comparisons in code and let the model write only the summary.
