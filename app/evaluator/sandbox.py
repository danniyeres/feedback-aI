from __future__ import annotations

import ast
import os
import socket
import subprocess
import sys
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

import httpx

from .models import ServiceRunResult, SetupResult


@dataclass
class SandboxContext:
    setup: SetupResult
    venv_python: Path | None
    target: str | None


def _run_command(cmd: list[str], cwd: Path | None = None, timeout: int = 300) -> tuple[bool, str]:
    try:
        completed = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, f"Command timed out after {timeout}s: {' '.join(cmd)}"
    output = (completed.stdout or "") + (completed.stderr or "")
    if completed.returncode != 0:
        return False, output.strip() or f"Command failed: {' '.join(cmd)}"
    return True, output.strip()


def _choose_project_root(extract_dir: Path) -> Path:
    entries = [p for p in extract_dir.iterdir() if p.name != "__MACOSX"]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return extract_dir


def _find_file_case_insensitive(root: Path, filename: str) -> Path | None:
    target = filename.lower()
    for path in root.rglob("*"):
        if path.is_file() and path.name.lower() == target:
            return path
    return None


def prepare_sandbox(zip_path: Path, run_dir: Path) -> SandboxContext:
    run_dir = run_dir.resolve()
    sandbox_dir = run_dir / "sandbox"
    extract_dir = sandbox_dir / "submission"
    venv_dir = sandbox_dir / ".venv"
    sandbox_dir.mkdir(parents=True, exist_ok=True)
    extract_dir.mkdir(parents=True, exist_ok=True)

    setup_messages: list[str] = []

    try:
        with zipfile.ZipFile(zip_path, "r") as archive:
            archive.extractall(extract_dir)
        setup_messages.append("Zip extracted successfully.")
    except zipfile.BadZipFile:
        setup = SetupResult(
            sandbox_dir=sandbox_dir,
            project_root=extract_dir,
            requirements_path=None,
            plan_path=None,
            setup_ok=False,
            setup_messages=["Uploaded file is not a valid zip archive."],
        )
        return SandboxContext(setup=setup, venv_python=None, target=None)

    project_root = _choose_project_root(extract_dir)
    requirements = _find_file_case_insensitive(project_root, "requirements.txt")
    plan_path = _find_file_case_insensitive(project_root, "plan.md")

    setup_ok = True
    venv_python: Path | None = None

    if not requirements:
        setup_ok = False
        setup_messages.append("Missing requirements.txt.")
    else:
        setup_messages.append(f"Found requirements.txt at {requirements.relative_to(project_root)}.")
        ok, out = _run_command([sys.executable, "-m", "venv", str(venv_dir)], timeout=120)
        if not ok:
            setup_ok = False
            setup_messages.append(f"Virtualenv creation failed: {out}")
        else:
            venv_python = (venv_dir / "bin" / "python").resolve()
            setup_messages.append("Virtualenv created.")

    if setup_ok and venv_python and requirements:
        ok, out = _run_command([str(venv_python), "-m", "pip", "install", "--upgrade", "pip"], timeout=180)
        if not ok:
            setup_ok = False
            setup_messages.append(f"Pip upgrade failed: {out}")

    if setup_ok and venv_python and requirements:
        ok, out = _run_command([str(venv_python), "-m", "pip", "install", "-r", str(requirements)], cwd=project_root, timeout=480)
        if not ok:
            setup_ok = False
            setup_messages.append(f"Dependency installation failed: {out}")
        else:
            setup_messages.append("Dependencies installed from requirements.txt.")

    target = detect_fastapi_target(project_root)
    if not target:
        setup_ok = False
        setup_messages.append("Could not detect a FastAPI app instance (expected something like app = FastAPI()).")
    else:
        setup_messages.append(f"Detected FastAPI target: {target}")

    if plan_path:
        setup_messages.append(f"Found plan.md at {plan_path.relative_to(project_root)}.")
    else:
        setup_messages.append("plan.md was not found.")

    setup = SetupResult(
        sandbox_dir=sandbox_dir,
        project_root=project_root,
        requirements_path=requirements,
        plan_path=plan_path,
        setup_ok=setup_ok,
        setup_messages=setup_messages,
    )
    return SandboxContext(setup=setup, venv_python=venv_python, target=target)


def detect_fastapi_target(project_root: Path) -> str | None:
    candidates: list[Path] = []
    for file_path in project_root.rglob("*.py"):
        rel = file_path.relative_to(project_root)
        if any(part in {".venv", "venv", "__pycache__", "site-packages"} for part in rel.parts):
            continue
        candidates.append(file_path)

    for file_path in sorted(candidates):
        try:
            tree = ast.parse(file_path.read_text(encoding="utf-8", errors="ignore"))
        except SyntaxError:
            continue
        found_app = False
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            if not any(isinstance(target, ast.Name) and target.id == "app" for target in node.targets):
                continue
            value = node.value
            if isinstance(value, ast.Call):
                callee = value.func
                if isinstance(callee, ast.Name) and callee.id == "FastAPI":
                    found_app = True
                if isinstance(callee, ast.Attribute) and callee.attr == "FastAPI":
                    found_app = True
            if found_app:
                break

        if found_app:
            rel = file_path.relative_to(project_root)
            if rel.name == "__init__.py":
                module_parts = rel.parts[:-1]
            else:
                module_parts = rel.with_suffix("").parts
            if not module_parts:
                module = "main"
            else:
                module = ".".join(module_parts)
            return f"{module}:app"

    return None


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def start_service(context: SandboxContext) -> tuple[ServiceRunResult, subprocess.Popen[str] | None]:
    if not context.setup.setup_ok:
        return ServiceRunResult(started=False, error="Setup failed; service startup skipped."), None

    if not context.venv_python:
        return ServiceRunResult(started=False, error="No Python binary in sandbox virtualenv."), None

    if not context.target:
        return ServiceRunResult(started=False, error="No FastAPI target detected."), None

    try:
        port = _find_free_port()
    except OSError as exc:
        return ServiceRunResult(started=False, error=f"Could not allocate local port for service check: {exc}"), None

    command = [
        str(context.venv_python),
        "-m",
        "uvicorn",
        context.target,
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--log-level",
        "warning",
    ]
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"

    try:
        process = subprocess.Popen(
            command,
            cwd=str(context.setup.project_root),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
        )
    except OSError as exc:
        return ServiceRunResult(started=False, target=context.target, port=port, error=f"Failed to start uvicorn: {exc}"), None

    startup_deadline = time.time() + 25
    url = f"http://127.0.0.1:{port}/openapi.json"
    startup_log = ""

    while time.time() < startup_deadline:
        if process.poll() is not None:
            try:
                startup_log = process.stdout.read() if process.stdout else ""
            except Exception:
                startup_log = ""
            return (
                ServiceRunResult(
                    started=False,
                    target=context.target,
                    port=port,
                    startup_log=startup_log,
                    error="FastAPI process exited before becoming healthy.",
                ),
                None,
            )

        try:
            with httpx.Client(timeout=1.5) as client:
                response = client.get(url)
            if response.status_code == 200:
                return ServiceRunResult(started=True, target=context.target, port=port), process
        except Exception:
            pass

        time.sleep(0.5)

    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()

    try:
        startup_log = process.stdout.read() if process.stdout else ""
    except Exception:
        startup_log = ""

    return (
        ServiceRunResult(
            started=False,
            target=context.target,
            port=port,
            startup_log=startup_log,
            error="FastAPI service did not become healthy in time.",
        ),
        None,
    )


def stop_service(process: subprocess.Popen[str] | None) -> None:
    if not process:
        return
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
