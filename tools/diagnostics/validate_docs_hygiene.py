# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "markdown-it-py>=3.0,<4.0",
# ]
# ///
"""Validate tiered documentation hygiene and standing-doc visible-character budgets.

Enforces repository documentation boundaries configured in ``tools/ci/repo-policy.json``:
- ``exempt``: ``third_party/``, ``.agents/notes/archived/`` (skipped).
- ``template``: ``docs/templates/`` (allows placeholder wording; blocks personal/temp paths & unit-test tallies).
- ``changelog``: ``CHANGELOG.md`` (optional; checked automatically whenever present).
- ``agent_note``: ``.agents/notes/{proposed,implemented,rejected}/`` (allows decision rationale; blocks personal/temp paths, live status & unit-test tallies).
- ``postmortem``: ``docs/postmortem/`` (allows commit references; retains other governed rules).
- Installed modules can add tiers before the ``governed`` fallback for remaining Markdown files.

Checks syntax in ``python check`` and ``json check`` fences without executing examples.
Supports exact and glob budgets counted by visible non-whitespace characters
excluding Markdown link URL targets via ``md_parse.py``.
"""
from __future__ import annotations

import argparse
import ast
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import warnings

TOOLS_DIR = Path(__file__).resolve().parents[1]
if str(TOOLS_DIR / "ci") not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR / "ci"))
if str(TOOLS_DIR / "diagnostics") not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR / "diagnostics"))

from guard_ratchet import GuardRatchet  # noqa: E402
from md_parse import (  # noqa: E402
    FENCE_RE,
    get_parser_backend,
    is_effective_strict,
    iter_fenced_blocks,
    require_full_parser,
    visible_non_whitespace_count,
)
from profile_extensions import (  # noqa: E402
    DocumentTier,
    ProfileExtensionError,
    iter_hooks,
    legacy_document_tiers,
)
from repo_view import (  # noqa: E402
    REPO_POLICY_REL, RepoView, RepoViewError, diff_changed_lines, diff_changed_paths, make_view,
    require_string_lists,
)

ROOT = Path(__file__).resolve().parents[2]
POLICY_REL = REPO_POLICY_REL
BASELINE_REL = "tools/ci/docs-hygiene.baseline.json"

PERSONAL_HOST_PATTERNS = (
    re.compile(r"(?<![\w./-])/home/(?!<)[A-Za-z0-9._-]+/"),
    re.compile(r"(?<![\w./-])/Users/(?!<)[A-Za-z0-9._-]+/"),
    re.compile(r"(?<![\w.\\-])[A-Za-z]:\\Users\\(?!<)[A-Za-z0-9._-]+(?:\\|(?=\s|$|[`'\"\)\]。，；：]))"),
)

TEMP_REPORT_PATH = re.compile(
    r"(?<![\w./-])(?:\.?tmp|/tmp)/[A-Za-z0-9._-]+/"
    r"(?:acceptance|report|summary|check|audit)[A-Za-z0-9._/-]*\.(?:json|xml|log|md)"
)
EPHEMERAL_TEMP_PATTERNS = (
    re.compile(r"(?<![\w./-])\.tmp/[A-Za-z0-9._/-]+"),
    re.compile(r"(?<![\w./-])/tmp/[A-Za-z0-9._/-]+"),
    TEMP_REPORT_PATH,
)

COMMIT_ID = r"(?=[0-9a-f]*[a-f])([0-9a-f]{7,64})(?![a-z0-9_])"
COMMIT_DIARY_PATTERNS = (
    re.compile(
        rf"(?:提交|基线|修订|(?<![a-z0-9_])(?:commit|revision)\b)\s*`?{COMMIT_ID}`?",
        re.IGNORECASE,
    ),
    re.compile(
        rf"(?:在|于|从|见)\s*`{COMMIT_ID}`\s*(?:上|中|通过|完成|修复|合入|提交)",
        re.IGNORECASE,
    ),
)

# Narrowed to explicit test/case tallies so scientific metrics like "通过 6/6 项机制验证"
# or "10个样本中，8通过，2失败" are never flagged.
TEST_COUNT_PATTERNS = (
    re.compile(r"\b\d+\s+(?:subtests?\s+)?passed\b", re.IGNORECASE),
    re.compile(
        r"(?:通过\s*\*{0,2}\d+\s*项(?:单元|回归|自动)?(?:测试|用例)|\d+\s*项(?:单元|回归|自动)?(?:测试|用例)[^。\n]{0,10}?通过)"
    ),
    re.compile(r"\b\d+\s+passed,\s*\d+\s+(?:failed|skipped)\b", re.IGNORECASE),
    re.compile(r"\d+\s*项?(?:单元|回归|自动)?(?:测试|用例)通过[，,、\s]+\d+\s*项?(?:失败|跳过)"),
    re.compile(r"(?:通过\*{0,2}[，,、\s]*零跳过|（零跳过）|\(零跳过\))"),
)

LIVE_PID_PATTERN = re.compile(r"\bPID\s*([:=])\s*\d{2,}\b")
LIVE_STATUS_PATTERNS = (
    re.compile(r"(?:当前工作区|目前工作树|本机当前)[^。\n]{0,16}(?:未提交|未推送|待推送|脏文件)"),
    LIVE_PID_PATTERN,
    re.compile(r"(?:正在排队|等待队列中|服务仍在运行)"),
)

# High-precision session/chat/CoT leakage patterns (skipped inside fenced code blocks).
SESSION_COT_PATTERNS = (
    re.compile(r"(?:上一轮|这一轮|本轮|刚才)(?:实测|修改后|改完后|排查|验证)"),
    re.compile(r"^\s*(?:User|Assistant|Human|System)\s*:\s*\S"),
    re.compile(r"[（(]\s*(?:decision|audit|plan\s*§)\s*[A-Za-z]?\d+(?:\.\d+)*\s*[）)]", re.IGNORECASE),
    re.compile(r"(?:评审时否掉|本\s*PR\s*新增|后续\s*PR\s*再)"),
)

FENCED_RULE_PATTERNS = {
    "ephemeral_temp_path": (TEMP_REPORT_PATH,),
    "session_cot_leakage": (),
}
FENCED_RUNNER_PATHS = ("/home/runner/work/", "/Users/runner/work/")
FENCE_CHECK_RE = re.compile(r"(python|json)[ \t]+check")

RULE_SETS: dict[str, tuple[tuple[str, tuple[re.Pattern[str], ...]], ...]] = {
    "template": (
        ("personal_host_path", PERSONAL_HOST_PATTERNS),
        ("ephemeral_temp_path", EPHEMERAL_TEMP_PATTERNS),
        ("raw_test_count", TEST_COUNT_PATTERNS),
    ),
    "changelog": (
        ("personal_host_path", PERSONAL_HOST_PATTERNS),
        ("ephemeral_temp_path", EPHEMERAL_TEMP_PATTERNS),
        ("raw_test_count", TEST_COUNT_PATTERNS),
        ("live_worktree_status", LIVE_STATUS_PATTERNS),
    ),
    "agent_note": (
        ("personal_host_path", PERSONAL_HOST_PATTERNS),
        ("ephemeral_temp_path", EPHEMERAL_TEMP_PATTERNS),
        ("raw_test_count", TEST_COUNT_PATTERNS),
        ("live_worktree_status", LIVE_STATUS_PATTERNS),
    ),
    "governed": (
        ("personal_host_path", PERSONAL_HOST_PATTERNS),
        ("ephemeral_temp_path", EPHEMERAL_TEMP_PATTERNS),
        ("commit_diary", COMMIT_DIARY_PATTERNS),
        ("raw_test_count", TEST_COUNT_PATTERNS),
        ("live_worktree_status", LIVE_STATUS_PATTERNS),
        ("session_cot_leakage", SESSION_COT_PATTERNS),
    ),
}
RULE_SETS["postmortem"] = tuple(rule for rule in RULE_SETS["governed"] if rule[0] != "commit_diary")


def _extension_tiers(policy: dict, hygiene_cfg: dict) -> dict[str, DocumentTier]:
    tiers: dict[str, DocumentTier] = {}
    known_rules = {name for name, _ in RULE_SETS["governed"]}
    for owner, supplied in iter_hooks("hygiene_tiers", policy):
        if not isinstance(supplied, (list, tuple)):
            raise ProfileExtensionError(f"Profile hook {owner} must return a list or tuple of DocumentTier")
        for tier in supplied:
            if not isinstance(tier, DocumentTier) or not tier.name:
                raise ProfileExtensionError(f"Profile hook {owner} returned an invalid DocumentTier")
            if tier.name in tiers or tier.name in RULE_SETS or tier.name == "exempt":
                raise ProfileExtensionError(f"Profile hook {owner} duplicated tier '{tier.name}'")
            if unknown := set(tier.omit_rules) - known_rules:
                raise ProfileExtensionError(f"Profile hook {owner} names unknown rules: {', '.join(sorted(unknown))}")
            tiers[tier.name] = tier
    for tier in legacy_document_tiers(hygiene_cfg, policy):
        tiers.setdefault(tier.name, tier)
    return tiers


def _directory_prefixes(paths: list[str]) -> list[str]:
    return [path.strip("/") + "/" for path in paths if path.strip("/")]


def _postmortem_prefixes(hygiene_cfg: dict) -> list[str]:
    return _directory_prefixes(hygiene_cfg.get("postmortem_prefixes", ["docs/postmortem/"]))


def classify_tier(rel: str, hygiene_cfg: dict, *, extensions: tuple[DocumentTier, ...] | None = None) -> str:
    for prefix in hygiene_cfg.get("exempt_prefixes", ["third_party/", ".agents/notes/archived/"]):
        if rel.startswith(prefix):
            return "exempt"
    if rel in set(hygiene_cfg.get("changelog_paths", ["CHANGELOG.md"])):
        return "changelog"
    for prefix in hygiene_cfg.get("template_prefixes", ["docs/templates/"]):
        if rel.startswith(prefix):
            return "template"
    for prefix in hygiene_cfg.get(
        "agent_note_prefixes",
        [".agents/notes/proposed/", ".agents/notes/implemented/", ".agents/notes/rejected/"],
    ):
        if rel.startswith(prefix):
            return "agent_note"
    if rel.startswith(tuple(_postmortem_prefixes(hygiene_cfg))):
        return "postmortem"
    tiers = legacy_document_tiers(hygiene_cfg) if extensions is None else extensions
    for tier in tiers:
        for prefix in tier.prefixes:
            if rel.startswith(prefix):
                return "governed" if rel[len(prefix):] in tier.governed_filenames else tier.name
    return "governed"


def _is_strict(rel: str, strict_prefixes: list[str]) -> bool:
    for prefix in strict_prefixes:
        if prefix == "*" or rel == prefix or rel.startswith(prefix):
            return True
    return False


def _confirmed_commits(root: Path, candidates: set[str]) -> set[str]:
    if not candidates:
        return set()
    queries = sorted(candidate.encode("ascii") for candidate in candidates)
    try:
        result = subprocess.run(
            ["git", "--no-replace-objects", "cat-file", "--batch-check=%(objectname) %(objecttype)"],
            cwd=root,
            input=b"\n".join(queries) + b"\n",
            capture_output=True,
            env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
        )
    except OSError as exc:
        raise RepoViewError(f"failed to invoke git cat-file --batch-check: {exc}") from exc
    if result.returncode != 0:
        err = result.stderr.decode("utf-8", errors="replace").strip()
        raise RepoViewError(f"git cat-file --batch-check failed: {err}")
    records = result.stdout.splitlines()
    if len(records) != len(queries):
        raise RepoViewError("git cat-file --batch-check returned an incomplete response")
    confirmed: set[str] = set()
    for query, record in zip(queries, records):
        oid, _, kind = record.partition(b" ")
        # A hex-shaped branch or tag name can also resolve through cat-file.
        if kind == b"commit" and len(oid) in {40, 64} and oid.startswith(query):
            confirmed.add(query.decode("ascii"))
    return confirmed


def _first_rule_match(
    rule: str, patterns: tuple[re.Pattern[str], ...], line: str, *, in_fence: bool
) -> re.Match[str] | None:
    if in_fence:
        patterns = FENCED_RULE_PATTERNS.get(rule, patterns)
    for pattern in patterns:
        for match in pattern.finditer(line):
            if in_fence and rule == "personal_host_path" and line.startswith(FENCED_RUNNER_PATHS, match.start()):
                continue
            if in_fence and pattern is LIVE_PID_PATTERN and match.group(1) == "=":
                continue  # PID assignment in command examples
            return match
    return None


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-JSON constant {value}")


def _check_fence_syntax(rel: str, tier: str, text: str) -> list[str]:
    errors: list[str] = []
    if not FENCE_CHECK_RE.search(text):
        return errors
    for lineno, info, body in iter_fenced_blocks(text):
        marker = FENCE_CHECK_RE.fullmatch(info.strip(" \t"))
        if not marker:
            continue
        language = marker[1]
        try:
            if language == "python":
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", SyntaxWarning)
                    ast.parse(body, filename=rel)
            else:
                json.loads(body, parse_int=str, parse_float=str, parse_constant=_reject_json_constant)
        except (SyntaxError, ValueError, RecursionError) as exc:
            if isinstance(exc, (SyntaxError, json.JSONDecodeError)):
                message = exc.msg
                lineno += exc.lineno or 0
            else:
                message = str(exc)
            errors.append(f"{rel}:{lineno} [{tier}/fence_syntax]: invalid {language} check example: {message}")
    return errors


def _matches_budget_pattern(rel: str, pattern: str) -> bool:
    parts = rel.split("/")
    offsets = {0}
    for component in pattern.split("/"):
        if not offsets:
            return False
        if component == "**":
            offsets = set(range(min(offsets), len(parts) + 1))
        else:
            offsets = {
                offset + 1 for offset in offsets
                if offset < len(parts) and fnmatchcase(parts[offset], component)
            }
    return len(parts) in offsets


def _resolve_doc_budgets(
    hygiene_cfg: dict, md_files: list[str], tiers: tuple[DocumentTier, ...], errors: list[str]
) -> dict[str, int]:
    exact = hygiene_cfg.get("doc_budgets", {})
    patterns = hygiene_cfg.get("doc_budget_patterns", {})
    if not isinstance(exact, dict):
        errors.append("doc_budgets: expected an object mapping paths to ceilings")
        exact = {}
    if not isinstance(patterns, dict):
        errors.append("doc_budget_patterns: expected an object mapping globs to ceilings")
        patterns = {}

    # Explicit paths retain their required-file semantics, including older policies.
    budgets: dict[str, int] = {}
    for rel, ceiling in sorted(exact.items()):
        if type(ceiling) is not int or ceiling <= 0:
            errors.append(f"doc_budgets[{rel}]: ceiling must be a positive integer, got {ceiling!r}")
        else:
            budgets[rel] = ceiling
    extra_prefixes = hygiene_cfg.get("doc_budget_exclude_prefixes", [])
    if not isinstance(extra_prefixes, list) or not all(
        isinstance(path, str) and "\\" not in path
        and all(part not in {"", ".", ".."} for part in path.removesuffix("/").split("/"))
        for path in extra_prefixes
    ):
        errors.append("doc_budget_exclude_prefixes: expected a list of repository-relative directories")
        extra_prefixes = []
    excluded = (
        *_directory_prefixes(extra_prefixes),
        *(prefix for tier in tiers if tier.exclude_from_pattern_budget for prefix in tier.prefixes),
        *_postmortem_prefixes(hygiene_cfg),
        *hygiene_cfg.get("exempt_prefixes", ["third_party/", ".agents/notes/archived/"]),
    )
    candidates = [rel for rel in md_files if rel not in exact and not rel.startswith(excluded)]
    for pattern, ceiling in sorted(patterns.items()):
        if type(ceiling) is not int or ceiling <= 0:
            errors.append(f"doc_budget_patterns[{pattern}]: ceiling must be a positive integer, got {ceiling!r}")
            continue
        if "\\" in pattern or any(part in {"", ".", ".."} for part in pattern.split("/")):
            errors.append(f"doc_budget_patterns[{pattern}]: expected a repository-relative POSIX glob")
            continue
        for rel in candidates:
            if _matches_budget_pattern(rel, pattern):
                budgets[rel] = min(ceiling, budgets.get(rel, ceiling))
    return budgets


def _record_hygiene_finding(
    ratchet: GuardRatchet | None,
    errors: list[str],
    rel: str,
    rule: str,
    line: str,
    in_fence: bool,
    message: str,
) -> None:
    if ratchet is None:
        errors.append(message)
    else:
        ratchet.record(rel, rule, [" ".join(line.split()), in_fence], message, errors)


def _hygiene_config(policy: dict, policy_path: str = POLICY_REL) -> dict:
    hygiene_cfg = policy.get("docs_hygiene", {})
    context = f"{policy_path}.docs_hygiene"
    if not isinstance(hygiene_cfg, dict):
        raise RepoViewError(f"{context} must be an object")
    require_string_lists(hygiene_cfg, (
        "strict_prefixes", "exempt_prefixes", "changelog_paths", "template_prefixes", "agent_note_prefixes",
        "postmortem_prefixes", "doc_budget_exclude_prefixes",
    ), context)
    if not isinstance(hygiene_cfg.get("doc_budgets", {}), dict):
        raise RepoViewError(f"{context}.doc_budgets must be an object")

    return hygiene_cfg


def check(
    root: Path = ROOT,
    *,
    staged: bool = False,
    worktree: bool = False,
    base: str | None = None,
    head: str | None = None,
    strict: bool = False,
    strict_baseline: bool = False,
    prune: bool = False,
    warnings: list[str] | None = None,
) -> tuple[int, list[str], list[dict], str]:
    root = Path(root).resolve()
    backend = get_parser_backend()
    if prune and (staged or base is not None or head is not None):
        return 0, ["--prune requires a complete worktree scan; omit --staged, --base and --head"], [], backend
    if is_effective_strict(strict):
        try:
            require_full_parser("validate_docs_hygiene")
        except RuntimeError as exc:
            return 0, [str(exc)], [], backend

    try:
        # When diffing base..head, inspect exact blobs at `head` so line numbers align with the diff.
        if base and head and not staged and not worktree:
            view = make_view(root, ref=head)
        else:
            view = make_view(root, staged=staged, worktree=worktree or prune)
        with view:
            return _check_snapshot(
                view, base=base, head=head, backend=backend,
                strict_baseline=strict_baseline, prune=prune, warnings=warnings,
            )
    except (RepoViewError, ProfileExtensionError, OSError) as exc:
        return 0, [str(exc)], [], backend


def _check_snapshot(
    view: RepoView, *, base: str | None, head: str | None, backend: str,
    strict_baseline: bool, prune: bool, warnings: list[str] | None,
) -> tuple[int, list[str], list[dict], str]:
    policy_path = view.repo_policy_path()
    policy = view.load_json(policy_path, required=True)
    hygiene_cfg = _hygiene_config(policy, policy_path)
    all_paths = view.list_paths()
    ratchet = GuardRatchet.load(view, BASELINE_REL, all_paths)
    staged = view.mode == "staged"
    incremental = staged or bool(base and head)
    touched: dict[str, set[int]] = {}
    added: set[str] = set()
    changed_paths: set[str] = set()
    if incremental:
        if ratchet is None:
            touched, added = diff_changed_lines(view.root, staged=staged, base=base, head=head, pathspec="*.md")
        else:
            changed_paths = diff_changed_paths(view, base=base, head=head)
    extension_tiers = _extension_tiers(policy, hygiene_cfg)
    ordered_tiers = tuple(extension_tiers.values())
    rules_by_tier = {
        **RULE_SETS,
        **{
            tier.name: tuple(rule for rule in RULE_SETS["governed"] if rule[0] not in tier.omit_rules)
            for tier in ordered_tiers
        },
    }
    strict_prefixes = list(hygiene_cfg.get("strict_prefixes", ["*"]))
    md_files = sorted(rel for rel in all_paths if rel.endswith(".md"))

    errors: list[str] = []
    commit_mentions: list[tuple[str, int, str, str, bool, list[re.Match[str]]]] = []
    budget_rows: list[dict] = []
    unscanned: set[str] = set()
    checked = 0

    for rel in md_files:
        tier = classify_tier(rel, hygiene_cfg, extensions=ordered_tiers)
        if tier == "exempt":
            continue

        strict_file = _is_strict(rel, strict_prefixes)
        is_new_file = rel in added
        limit_lines = None
        if incremental and ratchet is not None:
            # Count the whole document so unchecked lines cannot hide an extra occurrence.
            if (tier == "changelog" or not strict_file) and rel not in changed_paths:
                unscanned.add(rel)
                continue
        elif incremental:
            if tier == "changelog":
                if rel not in touched and not is_new_file:
                    continue
                limit_lines = None if is_new_file else touched.get(rel)
            elif strict_file or is_new_file:
                limit_lines = None
            else:
                if rel not in touched:
                    continue
                limit_lines = touched.get(rel)

        raw = view.read_bytes(rel, strict_git=view.mode != "index")
        if raw is None:
            unscanned.add(rel)
            continue
        try:
            text = raw.decode("utf-8-sig", errors="strict" if ratchet is not None else "replace")
        except UnicodeDecodeError as exc:
            unscanned.add(rel)
            errors.append(f"{rel}: cannot decode Markdown as UTF-8: {exc}")
            continue
        checked += 1
        rules = rules_by_tier[tier]
        extension = extension_tiers.get(tier)
        check_line = extension.check_line if extension else None
        # A marked block is one syntax unit. Check the entire block in selected
        # documents, including when an incremental diff only removed body lines.
        errors.extend(_check_fence_syntax(rel, tier, text))

        in_fence = False
        fence_char = ""
        fence_len = 0
        for lineno, line in enumerate(text.splitlines(), 1):
            fenced_line = in_fence
            m_fence = FENCE_RE.match(line)
            if m_fence:
                _, marker, info = m_fence.groups()
                if not in_fence and (marker[0] == "~" or "`" not in info):
                    in_fence, fence_char, fence_len = True, marker[0], len(marker)
                elif in_fence and marker[0] == fence_char and len(marker) >= fence_len and not info.strip(" \t"):
                    in_fence = False

            if limit_lines is not None and lineno not in limit_lines:
                continue
            if check_line and not fenced_line:
                try:
                    finding = check_line(rel, line)
                    if finding is not None:
                        rule, message = finding
                        _record_hygiene_finding(
                            ratchet, errors, rel, f"{tier}/{rule}", line, fenced_line,
                            f"{rel}:{lineno} [{tier}/{rule}]: {message}",
                        )
                except Exception as exc:
                    raise ProfileExtensionError(f"{rel}:{lineno} profile tier '{tier}' failed: {exc}") from exc
            for rule_name, patterns in rules:
                if rule_name == "commit_diary":
                    matches = [match for pat in patterns for match in pat.finditer(line)]
                    if matches:
                        commit_mentions.append((rel, lineno, tier, line, fenced_line, matches))
                    continue
                match = _first_rule_match(rule_name, patterns, line, in_fence=fenced_line)
                if match:
                    rule = f"{tier}/{rule_name}"
                    _record_hygiene_finding(
                        ratchet, errors, rel, rule, line, fenced_line,
                        f"{rel}:{lineno} [{rule}]: disallowed pattern '{match.group()}'",
                    )

    confirmed = _confirmed_commits(
        view.root,
        {match.group(1).lower() for _, _, _, _, _, matches in commit_mentions for match in matches},
    )
    for rel, lineno, tier, line, fenced_line, matches in commit_mentions:
        for match in matches:
            if match.group(1).lower() in confirmed:
                _record_hygiene_finding(
                    ratchet, errors, rel, f"{tier}/commit_diary", line, fenced_line,
                    f"{rel}:{lineno} [{tier}/commit_diary]: disallowed pattern '{match.group()}'",
                )
                break

    # Standing-doc visible non-whitespace character budgets
    tracked_set = set(all_paths)
    doc_budgets = _resolve_doc_budgets(hygiene_cfg, md_files, ordered_tiers, errors)
    for rel, ceiling in sorted(doc_budgets.items()):
        if rel not in tracked_set:
            errors.append(f"doc_budgets[{rel}]: budgeted document missing from repository snapshot")
            continue
        text = view.read_text(rel)
        if text is None:
            errors.append(f"doc_budgets[{rel}]: unable to read document")
            continue
        visible, raw_chars = visible_non_whitespace_count(text)
        pct = round((visible / ceiling) * 100.0, 1)
        budget_rows.append(
            {
                "path": rel,
                "visible_chars": visible,
                "raw_chars": raw_chars,
                "ceiling": ceiling,
                "utilization_pct": pct,
                "ok": visible <= ceiling,
            }
        )
        if visible > ceiling:
            errors.append(
                f"{rel} [doc_budget]: {visible} visible non-whitespace chars exceeds ceiling {ceiling} "
                f"(raw={raw_chars}) — keep prose readable (trim redundancy or split to linked docs; "
                "no telegraphic shorthand or ad-hoc abbreviations); if raising the ceiling is justified, "
                "state the reason and inform the user"
            )

    if ratchet is not None:
        ratchet.finish(view, errors, warnings, strict=strict_baseline, prune=prune, unscanned=unscanned)
    return checked, errors, budget_rows, backend


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--staged", action="store_true", help="Inspect staged index blobs and policy.")
    parser.add_argument("--worktree", action="store_true", help="Include untracked non-ignored Markdown files.")
    parser.add_argument("--base", help="Base git ref for incremental diff mode.")
    parser.add_argument("--head", help="Head git ref for incremental diff mode.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail if markdown-it-py is unavailable (also enforced automatically in CI).",
    )
    parser.add_argument("--list-budgets", action="store_true", help="Print standing-doc visible-char budget usage.")
    parser.add_argument("--strict-baseline", action="store_true", help="Fail on stale baseline allowances.")
    parser.add_argument("--prune", action="store_true", help="Remove stale allowances using a full worktree scan.")
    args = parser.parse_args(argv)

    warnings: list[str] = []
    checked, errors, budget_rows, backend = check(
        args.root,
        staged=args.staged,
        worktree=args.worktree,
        base=args.base,
        head=args.head,
        strict=args.strict,
        strict_baseline=args.strict_baseline,
        prune=args.prune,
        warnings=warnings,
    )
    if args.list_budgets:
        for row in budget_rows:
            status = "OK  " if row["ok"] else "OVER"
            print(
                f"{status} {row['visible_chars']:5d} / {row['ceiling']:<5d} "
                f"({row['utilization_pct']:5.1f}%, raw={row['raw_chars']}) {row['path']}"
            )
    for warning in warnings:
        print(f"WARNING: {warning}")
    for err in errors:
        print(f"ERROR: {err}")
    print(
        f"Documentation hygiene & budgets: {checked} pages checked, "
        f"{len(budget_rows)} budgeted, {len(errors)} violations (parser={backend})"
    )
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
