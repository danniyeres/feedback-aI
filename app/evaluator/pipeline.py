from __future__ import annotations

import shutil
import uuid
from pathlib import Path

from .code_quality import run_quality_checks
from .models import EvaluationResult, FunctionalResult
from .plan_checker import parse_plan_requirements, run_functional_checks
from .report import build_feedback_markdown
from .sandbox import prepare_sandbox, start_service, stop_service


def evaluate_homework(uploaded_zip: Path, runs_root: Path) -> EvaluationResult:
    runs_root = runs_root.resolve()
    run_id = uuid.uuid4().hex[:10]
    run_dir = runs_root / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    zip_copy = run_dir / "homework.zip"
    shutil.copy2(uploaded_zip, zip_copy)

    context = prepare_sandbox(zip_copy, run_dir)

    quality = run_quality_checks(context.setup.project_root)

    service, process = start_service(context)
    try:
        if service.started and service.port is not None:
            base_url = f"http://127.0.0.1:{service.port}"
            functional = run_functional_checks(base_url=base_url, plan_path=context.setup.plan_path)
        else:
            requirements, _ = parse_plan_requirements(context.setup.plan_path)
            functional = FunctionalResult(
                extracted_requirements=requirements,
                endpoint_checks=[],
                summary="Functional checks skipped because the student FastAPI service did not start.",
            )
    finally:
        stop_service(process)

    feedback_md = build_feedback_markdown(
        run_id=run_id,
        setup=context.setup,
        service=service,
        functional=functional,
        quality=quality,
    )

    feedback_path = run_dir / "feedback.md"
    feedback_path.write_text(feedback_md, encoding="utf-8")

    return EvaluationResult(
        run_id=run_id,
        setup=context.setup,
        service=service,
        functional=functional,
        quality=quality,
        feedback_markdown=feedback_md,
        feedback_path=feedback_path,
    )
