#!/usr/bin/env python3
"""Validate Skill dual-host contracts and shared global AGENTS.md sections."""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR / "ci"))
from repo_view import RepoViewError, make_view  # noqa: E402

ALLOWED_FM_KEYS = {
    "name",
    "description",
    "compatibility",
    "disable-model-invocation",
    "license",
    "allowed-tools",
    "metadata",
}
MAX_DESCRIPTION_LEN = 420
MIN_SHORT_DESC_LEN = 25
MAX_SHORT_DESC_LEN = 64
SHARED_AGENTS_PATHS = ("prompts/gemini/AGENTS.md", "prompts/codex/AGENTS.md")
SHARED_AGENTS_SECTIONS = ("多会话与 Git worktree", "写作与清理习惯")


def parse_frontmatter(text: str) -> tuple[dict[str, str] | None, bool, str | None]:
    """Return (fields, has_trailing_blank, error)."""
    match = re.match(r"^---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, re.DOTALL)
    if not match:
        return None, False, "missing or malformed YAML frontmatter"
    raw = match.group(1)
    has_trailing_blank = raw.endswith("\n") or raw.endswith("\r")
    fields: dict[str, str] = {}
    for line in raw.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line or line[0].isspace():
            continue
        key, val = line.split(":", 1)
        fields[key.strip()] = val.strip().strip("'\"")
    return fields, has_trailing_blank, None


def extract_h2_section(text: str, heading: str) -> str | None:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    target = f"## {heading}"
    start = None
    for idx, line in enumerate(lines):
        if line.strip() == target:
            start = idx
            break
    if start is None:
        return None
    body: list[str] = []
    for line in lines[start + 1 :]:
        if line.startswith("## "):
            break
        body.append(line)
    return "\n".join(body).strip()


def validate_snapshot(view) -> tuple[int, list[str]]:
    paths = sorted(view.list_paths())
    path_set = set(paths)
    errors: list[str] = []

    # 1. Forbid nested SKILL.md under tests/ or tools/ (CC Switch scans recursively)
    for rel in paths:
        parts = rel.split("/")
        if parts[-1] == "SKILL.md" and len(parts) != 2:
            if parts[0] in {"tests", "tools"}:
                errors.append(
                    f"{rel}: static SKILL.md under {parts[0]}/ will be mis-scanned by CC Switch; "
                    "build test fixtures dynamically in tempfile.TemporaryDirectory()"
                )

    skill_files = [rel for rel in paths if len(rel.split("/")) == 2 and rel.endswith("/SKILL.md")]
    for rel in skill_files:
        skill_name = rel.split("/", 1)[0]
        text = view.read_text(rel) or ""
        fields, has_trailing_blank, fm_err = parse_frontmatter(text)
        if fm_err or fields is None:
            errors.append(f"{rel}: {fm_err}")
            continue
        if has_trailing_blank:
            errors.append(f"{rel}: trailing blank line inside YAML frontmatter")

        unknown = sorted(set(fields) - ALLOWED_FM_KEYS)
        if unknown:
            errors.append(f"{rel}: unknown frontmatter keys: {', '.join(unknown)}")

        declared_name = fields.get("name", "")
        if declared_name != skill_name:
            errors.append(f"{rel}: frontmatter name '{declared_name}' must match directory '{skill_name}'")

        desc = fields.get("description", "")
        if not desc:
            errors.append(f"{rel}: missing frontmatter description")
        elif len(desc) > MAX_DESCRIPTION_LEN:
            errors.append(
                f"{rel}: description length {len(desc)} exceeds ceiling {MAX_DESCRIPTION_LEN}; tighten trigger scope"
            )

        raw_disable = fields.get("disable-model-invocation", "")
        if raw_disable and raw_disable.lower() not in {"true", "false"}:
            errors.append(f"{rel}: disable-model-invocation must be boolean, got '{raw_disable}'")
        disable_inv = raw_disable.lower() == "true"

        openai_rel = f"{skill_name}/agents/openai.yaml"
        if openai_rel not in path_set:
            errors.append(f"{openai_rel}: missing Codex metadata file (required for dual-host parity)")
            continue

        otxt = view.read_text(openai_rel) or ""
        if not re.search(r'^\s*display_name:\s*"[^"]+"\s*$', otxt, re.MULTILINE):
            errors.append(f"{openai_rel}: missing quoted interface.display_name")

        sm = re.search(r'^\s*short_description:\s*"([^"]+)"\s*$', otxt, re.MULTILINE)
        if not sm:
            errors.append(f"{openai_rel}: missing quoted interface.short_description")
        else:
            slen = len(sm.group(1))
            if not (MIN_SHORT_DESC_LEN <= slen <= MAX_SHORT_DESC_LEN):
                errors.append(
                    f"{openai_rel}: short_description length {slen} outside Codex range "
                    f"[{MIN_SHORT_DESC_LEN}, {MAX_SHORT_DESC_LEN}]"
                )

        disallow_imp = bool(re.search(r"^\s*allow_implicit_invocation:\s*false\b", otxt, re.MULTILINE))
        if disable_inv != disallow_imp:
            errors.append(
                f"{rel} <-> {openai_rel}: dual-host trigger mismatch "
                f"(disable-model-invocation={disable_inv}, allow_implicit_invocation=false is {disallow_imp})"
            )

    # 2. Verify shared sections between Gemini & Codex global AGENTS.md stay verbatim identical
    if all(p in path_set for p in SHARED_AGENTS_PATHS):
        p_a, p_b = SHARED_AGENTS_PATHS
        txt_a = view.read_text(p_a) or ""
        txt_b = view.read_text(p_b) or ""
        for heading in SHARED_AGENTS_SECTIONS:
            sec_a = extract_h2_section(txt_a, heading)
            sec_b = extract_h2_section(txt_b, heading)
            if sec_a is None:
                errors.append(f"{p_a}: missing shared section '## {heading}'")
            if sec_b is None:
                errors.append(f"{p_b}: missing shared section '## {heading}'")
            if sec_a is not None and sec_b is not None and sec_a != sec_b:
                errors.append(
                    f"{p_a} <-> {p_b}: shared section '## {heading}' diverged; keep both files verbatim identical"
                )

    return len(skill_files), errors


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Validate Skill dual-host contracts and global AGENTS.md parity.")
    parser.add_argument("--root", default=".", help="Repository root (default: .)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--staged", action="store_true", help="Inspect Git staged index snapshot")
    group.add_argument("--worktree", action="store_true", help="Inspect working tree (tracked + untracked)")
    group.add_argument("--ref", help="Inspect a specific Git commit/ref")
    args = parser.parse_args()

    try:
        view = make_view(Path(args.root), staged=args.staged, worktree=args.worktree, ref=args.ref)
        skill_count, errors = validate_snapshot(view)
    except RepoViewError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    for err in errors:
        print(f"ERROR: {err}")
    print(f"Skills contracts: {skill_count} skills checked, {len(errors)} violations")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
