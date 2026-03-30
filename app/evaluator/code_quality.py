from __future__ import annotations

import ast
from pathlib import Path

from .models import FileQuality, QualityResult


class _ComplexityVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.complexity = 1

    def visit_If(self, node: ast.If) -> None:
        self.complexity += 1
        self.generic_visit(node)

    def visit_For(self, node: ast.For) -> None:
        self.complexity += 1
        self.generic_visit(node)

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        self.complexity += 1
        self.generic_visit(node)

    def visit_While(self, node: ast.While) -> None:
        self.complexity += 1
        self.generic_visit(node)

    def visit_Try(self, node: ast.Try) -> None:
        self.complexity += max(1, len(node.handlers))
        self.generic_visit(node)

    def visit_BoolOp(self, node: ast.BoolOp) -> None:
        self.complexity += max(0, len(node.values) - 1)
        self.generic_visit(node)


class _NestingVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.max_depth = 0
        self._depth = 0

    def generic_visit(self, node: ast.AST) -> None:
        entering = isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With, ast.AsyncWith))
        if entering:
            self._depth += 1
            self.max_depth = max(self.max_depth, self._depth)
        super().generic_visit(node)
        if entering:
            self._depth -= 1


def _iter_python_files(project_root: Path) -> list[Path]:
    files: list[Path] = []
    for file_path in project_root.rglob("*.py"):
        rel = file_path.relative_to(project_root)
        if any(part in {".venv", "venv", "__pycache__", "site-packages"} for part in rel.parts):
            continue
        files.append(file_path)
    return sorted(files)


def _analyze_file(project_root: Path, file_path: Path) -> FileQuality:
    rel_path = str(file_path.relative_to(project_root))
    text = file_path.read_text(encoding="utf-8", errors="ignore")
    lines = text.splitlines()

    findings: list[str] = []
    score = 100

    line_count = len(lines)
    long_lines = sum(1 for line in lines if len(line) > 100)
    max_line = max((len(line) for line in lines), default=0)
    avg_line = sum(len(line) for line in lines) / line_count if line_count else 0.0

    if line_count > 350:
        findings.append(f"Large file size ({line_count} lines). Consider splitting into smaller modules.")
        score -= 10
    elif line_count > 220:
        findings.append(f"Moderately large file ({line_count} lines).")
        score -= 5

    if long_lines > 0:
        findings.append(f"Contains {long_lines} lines over 100 characters.")
        score -= min(10, long_lines)

    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return FileQuality(
            path=rel_path,
            score=0,
            findings=[f"Syntax error: {exc}"],
            stats={"line_count": line_count, "max_line_length": max_line, "avg_line_length": round(avg_line, 2)},
        )

    functions = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    imports = [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]

    missing_docstrings = 0
    for fn in functions:
        if ast.get_docstring(fn) is None:
            missing_docstrings += 1

    if functions and missing_docstrings / max(1, len(functions)) > 0.6:
        findings.append("Most functions are missing docstrings.")
        score -= 8

    long_functions = 0
    high_complexity_functions = 0
    worst_complexity = 1

    for fn in functions:
        fn_length = (fn.end_lineno or fn.lineno) - fn.lineno + 1
        if fn_length > 80:
            long_functions += 1

        visitor = _ComplexityVisitor()
        visitor.visit(fn)
        worst_complexity = max(worst_complexity, visitor.complexity)
        if visitor.complexity >= 12:
            high_complexity_functions += 1

    if long_functions:
        findings.append(f"{long_functions} function(s) exceed 80 lines.")
        score -= min(12, long_functions * 3)

    if high_complexity_functions:
        findings.append(f"{high_complexity_functions} function(s) have high estimated cyclomatic complexity.")
        score -= min(18, high_complexity_functions * 4)

    nesting = _NestingVisitor()
    nesting.visit(tree)
    if nesting.max_depth >= 5:
        findings.append(f"Deep nesting detected (max depth {nesting.max_depth}).")
        score -= 8

    globals_count = sum(1 for node in ast.walk(tree) if isinstance(node, ast.Global))
    if globals_count > 0:
        findings.append(f"Uses `global` statements ({globals_count}); this may hurt maintainability.")
        score -= min(10, globals_count * 2)

    score = max(0, min(100, score))
    if not findings:
        findings.append("No major maintainability or efficiency issues detected by static heuristics.")

    return FileQuality(
        path=rel_path,
        score=score,
        findings=findings,
        stats={
            "line_count": line_count,
            "avg_line_length": round(avg_line, 2),
            "max_line_length": max_line,
            "functions": len(functions),
            "classes": len(classes),
            "imports": len(imports),
            "missing_docstrings": missing_docstrings,
            "max_nesting_depth": nesting.max_depth,
            "worst_estimated_complexity": worst_complexity,
        },
    )


def run_quality_checks(project_root: Path) -> QualityResult:
    files = _iter_python_files(project_root)
    analyses = [_analyze_file(project_root, path) for path in files]

    if not analyses:
        return QualityResult(files=[], average_score=0.0, summary="No Python files found to evaluate.")

    avg_score = sum(item.score for item in analyses) / len(analyses)
    if avg_score >= 85:
        summary = f"Overall quality is strong (average score: {avg_score:.1f}/100)."
    elif avg_score >= 70:
        summary = f"Overall quality is fair with room to improve (average score: {avg_score:.1f}/100)."
    else:
        summary = f"Overall quality needs improvement (average score: {avg_score:.1f}/100)."

    return QualityResult(files=analyses, average_score=round(avg_score, 1), summary=summary)
