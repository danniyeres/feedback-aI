# Feedback AI - Agentic Homework (Web Back) Checker

Feedback AI accepts a `homework.zip` upload, creates an isolated sandbox, runs a student FastAPI app, validates `plan.md` requirements via real endpoint calls, analyzes Python code quality, and generates `feedback.md`.

## Features

- Upload `homework.zip` from a web UI.
- Creates per-submission isolated sandbox directory and virtual environment.
- Unzips submission and validates required files:
  - `requirements.txt`
  - `plan.md` (if present, used for functional checks)
- Installs dependencies from `requirements.txt`.
- Auto-detects FastAPI app entrypoint (`app = FastAPI()`) and runs service on a random local port.
- Parses endpoints from `plan.md` and tests them with real HTTP requests.
- Runs static maintainability/efficiency checks for each `.py` file.
- Generates and stores `feedback.md` for every run.
- UI preview + download for generated feedback.

## Project Structure

- `app/main.py` - FastAPI web app + API routes
- `app/static/index.html` - upload UI and feedback preview
- `app/evaluator/sandbox.py` - isolated environment setup + runtime management
- `app/evaluator/plan_checker.py` - plan parsing + endpoint checks
- `app/evaluator/code_quality.py` - Python static quality checks
- `app/evaluator/report.py` - feedback markdown generation
- `app/evaluator/pipeline.py` - end-to-end evaluation pipeline
- `runs/` - generated run artifacts (`homework.zip`, sandbox, `feedback.md`)

## Single Command Run

```bash
docker compose up --build
```

Then open:

- UI: `http://localhost:8000`
- Health: `http://localhost:8000/api/health`

## API Endpoints

- `POST /api/evaluate` - multipart form upload (`file=.zip`)
- `GET /api/runs/{run_id}/feedback` - feedback markdown in JSON
- `GET /api/runs/{run_id}/feedback.md` - download generated markdown

## Notes and Current Heuristics

- Functional checks extract endpoint definitions from `plan.md` patterns such as:
  - `GET /items`
  - `/items (GET)`
- For `POST/PUT/PATCH`, several generic JSON payloads are attempted.
- Endpoint marked as pass when reachable and not clearly missing/broken (`404/405/500` fail).
- Code quality score is heuristic-based (file size, long lines, nesting depth, complexity estimate, long functions, docstrings, global state usage).

## Local Dev (without Docker)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --app-dir app --reload
```

