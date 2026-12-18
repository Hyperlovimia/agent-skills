"""Run all enabled read-only repository guards in one unified entrypoint.

Usage:
    python tools/check.py
    python tools/check.py --staged
    python tools/check.py --worktree
    python tools/check.py --strict --base <ref>
    python tools/check.py --json
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import importlib.metadata
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
CHECK_PLAN_PATH = Path(".agents/check-plan.json")
CHECK_PLAN_SCHEMA = "repo-bootstrap-check-plan/1"
TEMPLATE_META_RE = re.compile(r"^<!-- template-meta: (.*?) -->[ \t]*$", re.MULTILINE)
UV_SCRIPT_ARGS = ["run", "--quiet", "--script"]


def _ensure_utf8_stdio() -> None:
    """Guarantee UTF-8 stdout/stderr even under Windows GBK pipes (PYTHONUTF8=0)."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def _has_compatible_markdown_it() -> bool:
    try:
        version = importlib.metadata.version("markdown-it-py")
        if version.split(".", 1)[0] != "3":
            return False
        from markdown_it import MarkdownIt  # noqa: F401
    except (importlib.metadata.PackageNotFoundError, ImportError):
        return False
    return True


def _tracked_set(root: Path) -> set[str]:
    res = subprocess.run(
        ["git", "-c", "core.quotepath=false", "ls-files", "-z", "--cached"],
        cwd=root,
        capture_output=True,
    )
    if res.returncode != 0:
        return set()
    return {
        PurePosixPath(p.replace("\\", "/")).as_posix()
        for p in res.stdout.decode("utf-8", errors="replace").split("\0")
        if p
    }


def _optional_guard_state(root: Path, rel: str, *, staged: bool, tracked: set[str]) -> str:
    """Return 'run', 'missing_on_disk', or 'absent'."""
    disk_exists = (root / rel).is_file()
    if staged:
        if rel in tracked:
            return "run" if disk_exists else "missing_on_disk"
        return "absent"
    return "run" if disk_exists else "absent"


def _md_script_prefix() -> list[str]:
    """Use the compatible host parser first, then PEP 723 isolation if available."""
    if os.environ.get("REPO_MD_FORCE_FALLBACK") != "1" and not _has_compatible_markdown_it():
        if os.environ.get("REPO_CHECK_NO_UV") != "1" and (uv_bin := shutil.which("uv")):
            return [uv_bin, *UV_SCRIPT_ARGS]
    return [sys.executable]


def _uv_offline_error(res: subprocess.CompletedProcess[str]) -> str | None:
    """Recognize uv setup diagnostics emitted before the Python guard starts."""
    if res.returncode == 0 or res.stdout.strip() or not res.stderr.strip():
        return None
    stderr = res.stderr.strip()
    first_line = stderr.splitlines()[0]
    if (
        "No solution found when resolving script dependencies:" in first_line
        and "network was disabled" in stderr.lower()
    ) or (
        first_line.startswith(("error: Failed to fetch:", "error: Failed to download"))
        and "error sending request for url" in stderr.lower()
    ):
        return first_line
    return None


def _has_full_marker(content: str) -> bool:
    markers = TEMPLATE_META_RE.findall(content)
    if len(markers) != 1:
        return False

    fields: dict[str, str] = {}
    for part in markers[0].split(";"):
        key, delimiter, value = part.strip().partition("=")
        if not delimiter or not key or not value or key in fields:
            return False
        fields[key] = unquote(value)
    return (
        {"profiles", "stacks"}.issubset(fields)
        and fields.get("mode", "full") == "full"
        and fields.get("ci") in {"none", "manual", "auto"}
        and fields.get("changelog") in {"yes", "no"}
        and ("version" not in fields or re.fullmatch(r"sha256:[0-9a-f]{64}", fields["version"]) is not None)
    )


def _snapshot_text(root: Path, rel: Path, tracked: set[str] | None) -> str | None:
    if tracked is None:
        try:
            return (root / rel).read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
    name = rel.as_posix()
    if name not in tracked:
        return None
    result = subprocess.run(["git", "show", f":{name}"], cwd=root, capture_output=True)
    if result.returncode:
        raise ValueError(f"cannot read staged {name}")
    return result.stdout.decode("utf-8").replace("\r\n", "\n")


def _read_feature_steps(root: Path, allowed_steps: set[str], tracked: set[str] | None) -> list[str] | None:
    content = _snapshot_text(root, CHECK_PLAN_PATH, tracked)
    # Full adoption can leave the previous feature plan on disk.
    if content is None or _has_full_marker(_snapshot_text(root, Path("AGENTS.md"), tracked) or ""):
        return None
    plan = json.loads(content)
    if not isinstance(plan, dict) or plan.get("schema") != CHECK_PLAN_SCHEMA:
        raise ValueError(f"expected schema {CHECK_PLAN_SCHEMA}")
    steps = plan.get("steps")
    if (
        not isinstance(steps, list) or not steps
        or any(not isinstance(name, str) or name not in allowed_steps for name in steps)
        or len(set(steps)) != len(steps)
    ):
        raise ValueError("steps must list distinct lightweight guard names")
    return steps


def build_steps(
    root: Path,
    *,
    staged: bool,
    worktree: bool,
    strict: bool = False,
    base: str | None = None,
) -> tuple[list[tuple[str, list[str]]], list[tuple[str, str]]]:
    if staged and worktree:
        raise ValueError("--staged and --worktree are mutually exclusive snapshot modes")

    py = sys.executable
    common_view = [*(["--staged"] if staged else []), *(["--worktree"] if worktree else [])]
    strict_args = ["--strict"] if strict else []
    base_args = ["--base", base] if base else []
    docs_diff_args = [*base_args, "--head", "HEAD"] if base and not (staged or worktree) else base_args

    required_guards = {
        "repo_contents": ("tools/ci/check_repository_contents.py", common_view, False),
        "source_layout": ("tools/ci/check_source_structure.py", [*common_view, "--json"], False),
        "docs_links": ("tools/diagnostics/validate_docs_links.py", [*common_view, *strict_args], True),
        "docs_hygiene": (
            "tools/diagnostics/validate_docs_hygiene.py", [*common_view, *strict_args, *docs_diff_args], True,
        ),
        "agent_notes": ("tools/diagnostics/validate_agent_notes.py", [*common_view, *base_args], False),
    }
    tracked = _tracked_set(root) if staged else None
    try:
        feature_steps = _read_feature_steps(root, required_guards.keys() - {"source_layout"}, tracked)
    except (OSError, ValueError) as exc:
        return [], [("check_plan", f"Cannot use {CHECK_PLAN_PATH.as_posix()}: {exc}")]

    step_names = required_guards if feature_steps is None else feature_steps
    md_prefix = _md_script_prefix() if any(required_guards[name][2] for name in step_names) else []
    steps: list[tuple[str, list[str]]] = []
    missing_errors: list[tuple[str, str]] = []
    for name in step_names:
        rel, extra_args, uses_md_parser = required_guards[name]
        if feature_steps is not None and not (root / rel).is_file():
            missing_errors.append((name, f"{rel} is required by {CHECK_PLAN_PATH.as_posix()} and missing on disk"))
            continue
        if feature_steps is not None and staged and rel not in tracked:
            missing_errors.append((name, f"{rel} is required by the staged check plan but missing from the index"))
            continue
        prefix = md_prefix if uses_md_parser else [py]
        steps.append((name, [*prefix, str(root / rel), "--root", str(root), *extra_args]))

    if feature_steps is not None:
        return steps, missing_errors

    optional_guards = [
        (
            "research_records",
            "tools/diagnostics/validate_research_records.py",
            [*common_view, *base_args, *strict_args],
            True,  # uses md_parse / PEP 723
        ),
        (
            "node_toolchain",
            "tools/ci/check_node_toolchain.py",
            [*common_view, "--json"],
            False,
        ),
        (
            "static_assets",
            "tools/diagnostics/check_static_assets.py",
            ["verify", "--hashes", *(["--staged"] if staged else [])],
            False,
        ),
        (
            "latex_sources",
            "tools/diagnostics/validate_latex.py",
            common_view,
            False,
        ),
        (
            "test_plan",
            "tools/ci/test_plan.py",
            ["check", *(["--staged"] if staged else [])],
            False,
        ),
    ]
    for name, rel, extra_args, uses_md_parser in optional_guards:
        state = _optional_guard_state(root, rel, staged=staged, tracked=tracked)
        if state == "run":
            prefix = md_prefix if uses_md_parser else [py]
            steps.append((name, [*prefix, str(root / rel), "--root", str(root), *extra_args]))
        elif state == "missing_on_disk":
            missing_errors.append(
                (name, f"{rel} is enabled in Git index but missing from working tree; restore it before committing")
            )

    return steps, missing_errors


def _invoke(cmd: list[str], root: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            cmd, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
        )
    except OSError as exc:
        return subprocess.CompletedProcess(cmd, 1, "", f"ERROR: Could not execute {cmd[0]}: {exc}")


def _step_result(
    name: str,
    status: str,
    returncode: int | None,
    summary: str,
    output: list[str] | None = None,
) -> dict:
    return {
        "name": name,
        "status": status,
        "ok": status != "failed",
        "returncode": returncode,
        "summary": summary,
        "output": output or [],
    }


def _source_results(res: subprocess.CompletedProcess[str]) -> list[dict]:
    try:
        report = json.loads(res.stdout)
    except json.JSONDecodeError:
        report = None
    stderr = [line for line in res.stderr.splitlines() if line.strip()]
    not_started = "Built-in layer_rules and protected_apis could not start. See source_layout"
    if (
        not isinstance(report, dict)
        or any(
            not isinstance(report.get(key), list) or not all(isinstance(line, str) for line in report[key])
            for key in ("structure_errors", "architecture_errors", "architecture_warnings")
        )
        or type(report.get("architecture_executed")) is not bool
        or (report.get("delegated_to") is not None and not isinstance(report["delegated_to"], str))
        or (report.get("delegated_to") is not None and report["architecture_executed"])
        or res.returncode != int(bool(report["structure_errors"] or report["architecture_errors"]))
    ):
        summary = "Source checker did not report a consistent structured outcome"
        output = [line for line in res.stdout.splitlines() if line.strip()]
        return [
            _step_result("source_layout", "failed", res.returncode, summary, [*output, *stderr]),
            _step_result("source_architecture", "skipped", None, not_started),
        ]

    structure_errors = report["structure_errors"]
    architecture_errors = report["architecture_errors"]
    layout = _step_result(
        "source_layout", "failed" if structure_errors else "passed", int(bool(structure_errors)),
        f"Source structure policy: {len(structure_errors)} errors",
        [f"ERROR: {error}" for error in structure_errors],
    )
    target = report.get("delegated_to")
    ran = report["architecture_executed"]
    if architecture_errors or ran:
        architecture = _step_result(
            "source_architecture", "failed" if architecture_errors else "passed", int(bool(architecture_errors)),
            f"Source architecture policy (layer_rules, protected_apis): {len(architecture_errors)} errors",
            [f"ERROR: {error}" for error in architecture_errors],
        )
    else:
        summary = not_started
        if target is not None:
            summary = f"Delegated to {target}. Built-in layer_rules and protected_apis did not run"
        architecture = _step_result("source_architecture", "skipped", None, summary)
    architecture["details"] = {"executed": ran}
    if target is not None:
        architecture["details"]["delegated_to"] = target
    if report["architecture_warnings"]:
        architecture["warnings"] = report["architecture_warnings"]
    if res.returncode:
        failed_step = layout if structure_errors else architecture
        failed_step["output"].extend(stderr)
    return [layout, architecture]


def _command_result(name: str, res: subprocess.CompletedProcess[str]) -> dict:
    stdout_lines = [line for line in res.stdout.splitlines() if line.strip()]
    stderr_lines = [line for line in res.stderr.splitlines() if line.strip()]
    if name == "node_toolchain":
        try:
            node = json.loads(res.stdout)
        except json.JSONDecodeError:
            node = None
        if (
            isinstance(node, dict)
            and node.get("status") in ("passed", "skipped", "failed")
            and isinstance(node.get("summary"), str)
            and all(isinstance(node.get(key), list) for key in ("ran", "skipped", "errors"))
        ):
            status = "failed" if res.returncode else node["status"]
            output = [*(f"ERROR: {err}" for err in node["errors"]), *stderr_lines] if status == "failed" else []
            result = _step_result(name, status, res.returncode, node["summary"], output)
            result["details"] = {"ran": node["ran"], "skipped": node["skipped"]}
            return result
        if res.returncode == 0:
            summary = "Node toolchain did not report a structured outcome"
            return _step_result(name, "failed", res.returncode, summary, [*stdout_lines, *stderr_lines, summary])

    failed = res.returncode != 0
    lines = [*stdout_lines, *stderr_lines] if failed else stdout_lines or stderr_lines
    summary = lines[-1] if lines else f"exit={res.returncode}"
    result = _step_result(name, "failed" if failed else "passed", res.returncode, summary, lines if failed else [])
    if not failed and name == "docs_hygiene":
        warnings = [line.removeprefix("WARNING: ") for line in [*stdout_lines, *stderr_lines] if line.startswith("WARNING: ")]
        if warnings:
            result["warnings"] = warnings
    return result


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--staged", action="store_true", help="Check staged Git index (pre-commit mode).")
    parser.add_argument("--worktree", action="store_true", help="Also inspect untracked non-ignored files.")
    parser.add_argument("--strict", action="store_true", help="Require full CommonMark parser (fail on fallback).")
    parser.add_argument("--base", help="Trusted Git ref baseline for seals and documentation diffs (e.g. PR base SHA).")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Output JSON summary.")
    args = parser.parse_args(argv)

    if args.staged and args.worktree:
        parser.error("--staged and --worktree are mutually exclusive")

    root = args.root.resolve()
    steps, missing_errors = build_steps(
        root,
        staged=args.staged,
        worktree=args.worktree,
        strict=args.strict,
        base=args.base,
    )
    results: list[dict] = []

    sub_env = os.environ.copy()
    sub_env["PYTHONDONTWRITEBYTECODE"] = "1"
    sub_env["PYTHONUTF8"] = "1"
    sub_env["PYTHONIOENCODING"] = "utf-8"
    strict = args.strict or sub_env.get("CI", "").strip().lower() in {"1", "true", "yes"}
    uv_prefix_len = 1 + len(UV_SCRIPT_ARGS)

    def run_step(step: tuple[str, list[str]]) -> list[dict]:
        name, cmd = step
        res = _invoke(cmd, root, sub_env)
        if name == "source_layout":
            return _source_results(res)
        can_retry = not strict and cmd[1:uv_prefix_len] == UV_SCRIPT_ARGS
        offline_error = _uv_offline_error(res) if can_retry else None
        if offline_error:
            res = _invoke([sys.executable, *cmd[uv_prefix_len:]], root, sub_env)
        result = _command_result(name, res)
        if offline_error:
            result.setdefault("warnings", []).append(
                f"uv could not prepare the Markdown environment offline. Used host Python ({offline_error})"
            )
        return [result]

    with ThreadPoolExecutor(max_workers=8) as executor:
        for step_results in executor.map(run_step, steps):
            results.extend(step_results)
    for name, err_msg in missing_errors:
        results.append(_step_result(name, "failed", 1, err_msg, [err_msg]))

    if any(result["name"] == "test_plan" for result in results):
        tests = _step_result(
            "python_tests", "skipped", None,
            "0 cases executed. Run tools/ci/test_plan.py run --profile <profile> to execute Python cases",
        )
        tests["details"] = {"tests_executed": 0}
        results.append(tests)

    badges = {"passed": "[ OK ]", "skipped": "[SKIP]", "failed": "[FAIL]"}
    counts = dict.fromkeys(badges, 0)
    for result in results:
        status = result["status"]
        counts[status] += 1
        if not args.as_json:
            print(f"{badges[status]} {result['name']:16s} {result['summary']}")
            for line in result["output"]:
                if line != result["summary"]:
                    print(f"       {line}")
            for warning in result.get("warnings", []):
                print(f"       WARNING: {warning}")
    ok = counts["failed"] == 0
    if args.as_json:
        print(json.dumps({"ok": ok, "steps": results, "summary": counts}, indent=2, ensure_ascii=False))
    else:
        print(f"{counts['passed']} passed, {counts['skipped']} skipped, {counts['failed']} failed")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
