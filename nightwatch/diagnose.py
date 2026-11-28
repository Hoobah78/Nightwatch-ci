"""Regression diagnoser: from a failing assertion to a *candidate* fix.

Strategy (deterministic, offline):
1. Map the failing test (``test_add``) to the function under test (``add``)
   by reading the test file's imports.
2. Inspect that function's ``return`` expression with the ``ast`` module.
3. If it is a single binary operation, generate candidate repairs by
   swapping the operator (and, for ``-``/``/``, the operand order).
4. The agent verifies each candidate **inside the sandbox only**; the first
   candidate that turns the whole suite green becomes the proposal.

The diagnoser never edits anything itself — it returns an ``Edit`` that the
agent applies through its allowlisted sandbox tool, and the fix is emitted
as a patch *proposal*. Origin code is never modified.
"""

from __future__ import annotations

import ast
import difflib
import os
from dataclasses import dataclass

from .classifier import FailureInfo

_OPS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/"}
_OP_ORDER = ["+", "-", "*", "/"]


@dataclass
class Edit:
    rel_file: str
    lineno: int  # 1-based
    old_line: str
    new_line: str


@dataclass
class Diagnosis:
    summary: str
    edit: Edit | None = None
    function_name: str | None = None
    rel_file: str | None = None


def _find_test_file(sandbox: str, qualified: str) -> str | None:
    """qualified looks like 'test_calc.TestCalc.test_add' (module.Class.method)."""
    module = qualified.split(".")[0]
    for root, _dirs, files in os.walk(sandbox):
        for name in files:
            if name == f"{module}.py":
                return os.path.join(root, name)
    return None


def _function_under_test(test_path: str, method: str) -> tuple[str, str] | None:
    """Return (module_file_stem, function_name) imported by the test method."""
    try:
        with open(test_path, "r", encoding="utf-8") as fh:
            src = fh.read()
        tree = ast.parse(src)
    except (OSError, SyntaxError):
        return None
    func_name = method[len("test_"):] if method.startswith("test_") else method
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                if alias.name == func_name:
                    return node.module, func_name
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == func_name:
                    return alias.name, func_name
    return None


def _candidate_edits(sandbox: str, rel_file: str, func_name: str) -> list[Edit]:
    path = os.path.join(sandbox, rel_file)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            src = fh.read()
        tree = ast.parse(src)
    except (OSError, SyntaxError):
        return []
    lines = src.splitlines()
    edits: list[Edit] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.FunctionDef) and node.name == func_name):
            continue
        for stmt in ast.walk(node):
            if isinstance(stmt, ast.Return) and isinstance(stmt.value, ast.BinOp):
                binop = stmt.value
                current = _OPS.get(type(binop.op))
                if current is None:
                    continue
                lineno = binop.lineno
                old_line = lines[lineno - 1]
                left_end = binop.left.end_col_offset
                right_start = binop.right.col_offset
                if left_end is None or right_start is None:
                    continue
                prefix = old_line[:left_end]
                suffix = old_line[right_start:]
                for op in _OP_ORDER:
                    if op == current:
                        continue
                    edits.append(
                        Edit(rel_file, lineno, old_line, f"{prefix} {op} {suffix}")
                    )
                # Operand swap (matters for - and /)
                left_txt = old_line[binop.left.col_offset:left_end]
                right_txt = old_line[right_start:binop.right.end_col_offset]
                edits.append(
                    Edit(
                        rel_file,
                        lineno,
                        old_line,
                        f"{prefix[:binop.left.col_offset]}{right_txt} {current} {left_txt}{old_line[binop.right.end_col_offset:]}",
                    )
                )
                return edits
    return edits


def diagnose(sandbox: str, failure: FailureInfo) -> Diagnosis:
    """Produce a diagnosis for one assertion failure inside a sandbox."""
    if failure.exc_type != "AssertionError":
        return Diagnosis(
            summary=f"{failure.qualified}: {failure.exc_type}: {failure.message} "
            "— not an assertion failure; no automatic fix candidate."
        )
    method = failure.qualified.split(".")[-1]
    test_path = _find_test_file(sandbox, failure.qualified)
    if not test_path:
        return Diagnosis(summary=f"{failure.qualified}: test file not found in sandbox.")
    found = _function_under_test(test_path, method)
    if not found:
        return Diagnosis(
            summary=f"{failure.qualified}: could not map the test to an imported "
            "function under test; diagnosis is the assertion itself: "
            f"{failure.message}."
        )
    module, func_name = found
    rel_file = f"{module}.py"
    if not os.path.exists(os.path.join(sandbox, rel_file)):
        return Diagnosis(
            summary=f"{failure.qualified}: module {rel_file} not present at repo root."
        )
    edits = _candidate_edits(sandbox, rel_file, func_name)
    summary = (
        f"{failure.qualified}: assertion failed ({failure.message}). "
        f"Function under test: {func_name}() in {rel_file}. "
    )
    if edits:
        summary += (
            f"Generated {len(edits)} candidate operator/operand repairs; "
            "the agent will verify them in the sandbox and propose the first "
            "one that turns the suite green."
        )
        return Diagnosis(summary=summary, edit=edits[0], function_name=func_name, rel_file=rel_file)
    summary += "No simple operator repair applies; a human should inspect this function."
    return Diagnosis(summary=summary, edit=None, function_name=func_name, rel_file=rel_file)


def candidate_edits_for(sandbox: str, diagnosis: Diagnosis) -> list[Edit]:
    if diagnosis.rel_file and diagnosis.function_name:
        return _candidate_edits(sandbox, diagnosis.rel_file, diagnosis.function_name)
    return []


def render_patch(sandbox: str, edit: Edit) -> str:
    """Render an Edit as a unified diff against the sandbox's current file."""
    path = os.path.join(sandbox, edit.rel_file)
    with open(path, "r", encoding="utf-8") as fh:
        original = fh.read().splitlines(keepends=True)
    modified = list(original)
    modified[edit.lineno - 1] = edit.new_line + "\n"
    diff = difflib.unified_diff(
        original,
        modified,
        fromfile=f"a/{edit.rel_file}",
        tofile=f"b/{edit.rel_file}",
    )
    return "".join(diff)
