from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class SetupResult:
    sandbox_dir: Path
    project_root: Path
    requirements_path: Path | None
    plan_path: Path | None
    setup_ok: bool
    setup_messages: list[str] = field(default_factory=list)


@dataclass
class ServiceRunResult:
    started: bool
    target: str | None = None
    port: int | None = None
    startup_log: str = ""
    error: str | None = None


@dataclass
class EndpointCheck:
    method: str
    path: str
    url: str
    status_code: int | None
    ok: bool
    detail: str


@dataclass
class FunctionalResult:
    extracted_requirements: list[str] = field(default_factory=list)
    endpoint_checks: list[EndpointCheck] = field(default_factory=list)
    summary: str = ""


@dataclass
class FileQuality:
    path: str
    score: int
    findings: list[str]
    stats: dict[str, Any]


@dataclass
class QualityResult:
    files: list[FileQuality] = field(default_factory=list)
    average_score: float = 0.0
    summary: str = ""


@dataclass
class EvaluationResult:
    run_id: str
    setup: SetupResult
    service: ServiceRunResult
    functional: FunctionalResult
    quality: QualityResult
    feedback_markdown: str
    feedback_path: Path
