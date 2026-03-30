from __future__ import annotations

import re
from pathlib import Path

import httpx

from .models import EndpointCheck, FunctionalResult

HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD")
ENDPOINT_PATTERN = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\s+(/[-\w{}./:]*)", re.IGNORECASE)
ALT_ENDPOINT_PATTERN = re.compile(r"(/[-\w{}./:]*)\s*\((GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\)", re.IGNORECASE)


def parse_plan_requirements(plan_path: Path | None) -> tuple[list[str], list[tuple[str, str]]]:
    if not plan_path or not plan_path.exists():
        return [], []

    text = plan_path.read_text(encoding="utf-8", errors="ignore")
    lines = [line.strip() for line in text.splitlines() if line.strip()]

    requirements: list[str] = []
    seen_requirements: set[str] = set()
    for line in lines:
        if line.startswith(("-", "*")):
            clean = line[1:].strip()
            if clean and clean not in seen_requirements:
                requirements.append(clean)
                seen_requirements.add(clean)

    discovered: list[tuple[str, str]] = []
    seen_endpoint: set[tuple[str, str]] = set()

    for match in ENDPOINT_PATTERN.finditer(text):
        method = match.group(1).upper()
        path = match.group(2)
        item = (method, path)
        if item not in seen_endpoint:
            discovered.append(item)
            seen_endpoint.add(item)

    for match in ALT_ENDPOINT_PATTERN.finditer(text):
        path = match.group(1)
        method = match.group(2).upper()
        item = (method, path)
        if item not in seen_endpoint:
            discovered.append(item)
            seen_endpoint.add(item)

    return requirements, discovered


def _normalize_path(path: str) -> str:
    replaced = re.sub(r"{[^{}]+}", "1", path)
    if not replaced.startswith("/"):
        replaced = f"/{replaced}"
    return replaced


def _payload_candidates() -> list[dict]:
    return [
        {},
        {"id": 1, "name": "demo"},
        {"title": "demo", "description": "demo"},
        {"username": "demo", "email": "demo@example.com", "password": "secret"},
    ]


def _evaluate_status(method: str, status_code: int) -> tuple[bool, str]:
    if status_code in {404, 405, 500}:
        return False, f"Returned {status_code}; endpoint likely missing or incorrect."
    if status_code == 422 and method in {"POST", "PUT", "PATCH"}:
        return True, "Endpoint exists but payload validation failed (422)."
    if 200 <= status_code < 400:
        return True, f"Returned {status_code}."
    if 400 <= status_code < 500:
        return True, f"Returned {status_code}; endpoint reachable with client-side issue."
    if status_code >= 500:
        return False, f"Returned {status_code}; server-side error."
    return False, f"Unexpected status code {status_code}."


def _check_endpoint(base_url: str, method: str, path: str, timeout: float = 5.0) -> EndpointCheck:
    normalized_path = _normalize_path(path)
    url = f"{base_url}{normalized_path}"

    try:
        with httpx.Client(timeout=timeout) as client:
            if method in {"POST", "PUT", "PATCH"}:
                best_response = None
                for payload in _payload_candidates():
                    response = client.request(method, url, json=payload)
                    best_response = response
                    if response.status_code != 422:
                        break
                if best_response is None:
                    return EndpointCheck(method=method, path=path, url=url, status_code=None, ok=False, detail="No response.")
                ok, detail = _evaluate_status(method, best_response.status_code)
                return EndpointCheck(
                    method=method,
                    path=path,
                    url=url,
                    status_code=best_response.status_code,
                    ok=ok,
                    detail=detail,
                )

            response = client.request(method, url)
            ok, detail = _evaluate_status(method, response.status_code)
            return EndpointCheck(
                method=method,
                path=path,
                url=url,
                status_code=response.status_code,
                ok=ok,
                detail=detail,
            )
    except Exception as exc:  # pragma: no cover - defensive for external app errors
        return EndpointCheck(
            method=method,
            path=path,
            url=url,
            status_code=None,
            ok=False,
            detail=f"Request failed: {exc}",
        )


def run_functional_checks(base_url: str, plan_path: Path | None) -> FunctionalResult:
    requirements, endpoints = parse_plan_requirements(plan_path)

    checks: list[EndpointCheck] = []
    for method, path in endpoints:
        checks.append(_check_endpoint(base_url=base_url, method=method, path=path))

    if not endpoints:
        summary = "No explicit endpoints were parsed from plan.md."
    else:
        passed = sum(1 for check in checks if check.ok)
        total = len(checks)
        summary = f"Functional endpoint checks passed: {passed}/{total}."

    return FunctionalResult(
        extracted_requirements=requirements,
        endpoint_checks=checks,
        summary=summary,
    )
