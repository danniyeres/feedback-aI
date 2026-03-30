from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from evaluator import evaluate_homework

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
RUNS_ROOT = Path(os.getenv("RUNS_ROOT", str(BASE_DIR.parent / "runs"))).resolve()
RUNS_ROOT.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Feedback AI", version="1.0.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
def home() -> HTMLResponse:
    index_path = STATIC_DIR / "index.html"
    return HTMLResponse(index_path.read_text(encoding="utf-8"))


@app.post("/api/evaluate")
async def evaluate(file: UploadFile = File(...)) -> JSONResponse:
    if not file.filename:
        raise HTTPException(status_code=400, detail="File must have a name.")
    if not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="Only .zip files are supported.")

    with tempfile.TemporaryDirectory(prefix="feedback-upload-") as temp_dir:
        temp_zip = Path(temp_dir) / "submission.zip"
        with temp_zip.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        result = await run_in_threadpool(evaluate_homework, temp_zip, RUNS_ROOT)

    return JSONResponse(
        {
            "run_id": result.run_id,
            "feedback_markdown": result.feedback_markdown,
            "feedback_path": str(result.feedback_path),
            "setup_ok": result.setup.setup_ok,
            "service_started": result.service.started,
            "quality_score": result.quality.average_score,
            "functional_summary": result.functional.summary,
        }
    )


@app.get("/api/runs/{run_id}/feedback")
def get_feedback(run_id: str) -> JSONResponse:
    feedback_path = RUNS_ROOT / run_id / "feedback.md"
    if not feedback_path.exists():
        raise HTTPException(status_code=404, detail="feedback.md not found for this run.")

    markdown = feedback_path.read_text(encoding="utf-8")
    return JSONResponse({"run_id": run_id, "feedback_markdown": markdown})


@app.get("/api/runs/{run_id}/feedback.md")
def download_feedback(run_id: str) -> FileResponse:
    feedback_path = RUNS_ROOT / run_id / "feedback.md"
    if not feedback_path.exists():
        raise HTTPException(status_code=404, detail="feedback.md not found for this run.")
    return FileResponse(str(feedback_path), media_type="text/markdown", filename=f"feedback-{run_id}.md")


@app.get("/api/health")
def health() -> JSONResponse:
    return JSONResponse({"status": "ok", "runs_root": str(RUNS_ROOT)})
