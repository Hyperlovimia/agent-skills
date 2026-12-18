"""Validate Agent Notes tree, headers, skeletons, closed kinds and archive seals.

Zero external dependencies (Python 3.10+ stdlib only). Uses ``tools/ci/repo_view.py``
for strict ``--staged`` / ``--worktree`` / ``--base`` snapshot consistency.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
import unicodedata

TOOLS_DIR = Path(__file__).resolve().parents[1]
if str(TOOLS_DIR / "ci") not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR / "ci"))

from repo_view import RepoViewError, make_view, open_baseline_view, require_string_lists  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
LAYOUT_REL = "tools/ci/source-layout.json"

LIFECYCLES = ("proposed", "implemented", "rejected", "archived")
TITLE_RE = re.compile(r"^#\s+(?:决策记录|Agent Note)\s*[:：]\s*\S.*$")
DATE_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-(.+)\.md$")
WIN_ILLEGAL_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
H2_RE = re.compile(r"^##\s+(.+?)\s*#*\s*$")
PAREN_SUFFIX_RE = re.compile(r"(?:\s*[（(][^）)]*[）)])+\s*$")
ARCHIVED_DATE_RE = re.compile(r"^Archived:\s*(\d{4}-\d{2}-\d{2})\s*$")
REJECTED_STATUS_RE = re.compile(r"^Status:\s*rejected\s*(?:—|--|-)\s*\S.+$")

DEFAULT_FORBIDDEN_PREFIXES = (
    "tmp_",
    "temp_",
    "scratch_",
    "new_",
    "old_",
    "backup_",
    "latest_",
    "final_",
)

SECTION_ALIASES: dict[str, set[str]] = {
    "problem": {"问题", "problem"},
    "proposal": {"提案", "proposal"},
    "decision": {"决策", "decision"},
    "alternatives": {
        "备选与取舍",
        "备选方案",
        "已考虑的替代方案",
        "曾考虑的替代方案",
        "alternatives considered",
        "alternatives",
    },
    "acceptance": {"验收条件", "验收标准", "acceptance criteria"},
    "risks": {"风险与边界", "风险", "risks"},
    "consequences": {"影响与边界", "后果", "影响", "consequences"},
    "plan": {"计划", "plan", "迁移计划", "migration plan"},
}


def _canonical_section(raw_heading: str) -> str | None:
    cleaned = PAREN_SUFFIX_RE.sub("", raw_heading.strip()).strip().lower()
    for canon, aliases in SECTION_ALIASES.items():
        if cleaned in aliases:
            return canon
    return None


def _extract_h2_sections(text: str) -> list[tuple[int, str, str | None]]:
    sections: list[tuple[int, str, str | None]] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    for lineno, line in enumerate(text.splitlines(), 1):
        m_fence = FENCE_RE.match(line)
        if m_fence:
            marker = m_fence.group(1)
            if not in_fence:
                in_fence, fence_char, fence_len = True, marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
            continue
        if in_fence:
            continue
        m_h2 = H2_RE.match(line)
        if m_h2:
            raw = m_h2.group(1).strip()
            sections.append((lineno, raw, _canonical_section(raw)))
    return sections


def _parse_header_block(text: str) -> tuple[list[str], int]:
    """Return ``(header_lines_after_title, first_blank_after_header_lineno)``."""
    lines = text.splitlines()
    if len(lines) < 3 or lines[1].strip() != "":
        return [], 0
    header_lines: list[str] = []
    idx = 2
    while idx < len(lines) and lines[idx].strip() != "":
        header_lines.append(lines[idx])
        idx += 1
    return header_lines, idx + 1


def _validate_note_filename(
    rel: str,
    filename: str,
    forbidden_prefixes: tuple[str, ...],
) -> list[str]:
    errors: list[str] = []
    if any(ch.isspace() for ch in filename):
        errors.append(f"{rel}: filename must not contain whitespace")
    if WIN_ILLEGAL_RE.search(filename):
        errors.append(f"{rel}: filename contains illegal Windows path characters")
    if filename.endswith(".") or filename[:-3].endswith("."):
        errors.append(f"{rel}: filename stem must not end with a dot")

    m = DATE_FILE_RE.match(filename)
    if not m:
        errors.append(f"{rel}: filename must follow YYYY-MM-DD-<topic>.md")
        return errors

    date_str, topic = m.group(1), m.group(2)
    try:
        dt.date.fromisoformat(date_str)
    except ValueError:
        errors.append(f"{rel}: invalid calendar date prefix '{date_str}'")

    topic_lower = topic.lower()
    # Dated notes reserve final_ independently of the source filename policy.
    if topic_lower.startswith(("final_", *forbidden_prefixes)):
        errors.append(f"{rel}: topic part uses forbidden version-copy prefix")
    return errors


def note_filename_prefixes(layout: dict) -> tuple[str, ...]:
    require_string_lists(layout, ("forbidden_filename_prefixes",), LAYOUT_REL)
    return tuple(layout.get("forbidden_filename_prefixes", DEFAULT_FORBIDDEN_PREFIXES))


def _validate_active_note(
    rel: str,
    lifecycle: str,
    text: str,
    allowed_kinds: set[str],
) -> list[str]:
    errors: list[str] = []
    lines = text.splitlines()
    if not lines or not TITLE_RE.match(lines[0]):
        errors.append(f"{rel}:1: line 1 must start with '# 决策记录：' or '# Agent Note:' followed by a title")
    if len(lines) < 2 or lines[1].strip() != "":
        errors.append(f"{rel}:2: line 2 must be blank")

    header_lines, _ = _parse_header_block(text)
    status_lines = [ln for ln in header_lines if ln.startswith("Status:")]
    kind_lines = [ln for ln in header_lines if ln.startswith("Kind:")]
    if any(ln.startswith("Archived:") for ln in header_lines):
        errors.append(f"{rel}: active note must not contain an 'Archived:' line")

    if len(status_lines) != 1:
        errors.append(f"{rel}: header must contain exactly one 'Status:' line")
    else:
        st = status_lines[0].strip()
        if lifecycle == "proposed" and st != "Status: proposed":
            errors.append(f"{rel}: expected 'Status: proposed' in proposed/, got '{st}'")
        elif lifecycle == "implemented" and st != "Status: implemented":
            errors.append(f"{rel}: expected 'Status: implemented' in implemented/, got '{st}'")
        elif lifecycle == "rejected" and not REJECTED_STATUS_RE.match(st):
            errors.append(f"{rel}: rejected note must use 'Status: rejected — <one-line reason>'")

    if len(kind_lines) != 1:
        errors.append(f"{rel}: header must contain exactly one 'Kind:' line")
    else:
        kind_val = kind_lines[0].split(":", 1)[1].strip()
        if allowed_kinds and kind_val not in allowed_kinds:
            errors.append(
                f"{rel}: invalid Kind '{kind_val}' (allowed: {', '.join(sorted(allowed_kinds))})"
            )

    sections = _extract_h2_sections(text)
    if not sections:
        errors.append(f"{rel}: missing required '##' sections")
        return errors

    if sections[0][2] != "problem":
        errors.append(f"{rel}:{sections[0][0]}: first '##' section must be '## 问题' or '## Problem'")

    present = {canon for _, _, canon in sections if canon is not None}

    if lifecycle == "proposed":
        for req, label in (
            ("problem", "## 问题 / ## Problem"),
            ("proposal", "## 提案 / ## Proposal"),
            ("alternatives", "## 备选与取舍 / ## Alternatives considered"),
            ("acceptance", "## 验收条件 / ## Acceptance criteria"),
            ("risks", "## 风险与边界 / ## Risks"),
        ):
            if req not in present:
                errors.append(f"{rel}: proposed note missing required section {label}")
    elif lifecycle == "implemented":
        for req, label in (
            ("problem", "## 问题 / ## Problem"),
            ("decision", "## 决策 / ## Decision"),
            ("alternatives", "## 备选与取舍 / ## Alternatives considered"),
            ("consequences", "## 影响与边界 / ## Consequences"),
        ):
            if req not in present:
                errors.append(f"{rel}: implemented note missing required section {label}")
        for lineno, raw, canon in sections:
            if canon in {"proposal", "plan", "acceptance"}:
                errors.append(
                    f"{rel}:{lineno}: implemented note must not retain proposal-stage heading '## {raw}'"
                )
    elif lifecycle == "rejected":
        for req, label in (
            ("problem", "## 问题 / ## Problem"),
            ("proposal", "## 提案 / ## Proposal"),
            ("alternatives", "## 备选与取舍 / ## Alternatives considered"),
        ):
            if req not in present:
                errors.append(f"{rel}: rejected note missing required section {label}")

    return errors


def _archived_date_index(lines: list[str]) -> int:
    # Older seals place Archived on line 4. New archives keep Status/Kind on lines 3-4.
    return 4 if len(lines) >= 4 and lines[3].startswith("Kind:") else 3


def _validate_archived_header(rel: str, text: str) -> list[str]:
    errors: list[str] = []
    lines = text.splitlines()
    if len(lines) < 4:
        return [f"{rel}: archived note too short to hold required header"]
    if not TITLE_RE.match(lines[0]):
        errors.append(f"{rel}:1: archived note missing '# 决策记录：' / '# Agent Note:' title")
    if lines[1].strip() != "":
        errors.append(f"{rel}:2: line 2 must be blank")
    if lines[2].strip() != "Status: implemented":
        errors.append(f"{rel}:3: archived note line 3 must be 'Status: implemented'")
    date_index = _archived_date_index(lines)
    m_arch = ARCHIVED_DATE_RE.match(lines[date_index].strip()) if len(lines) > date_index else None
    if not m_arch:
        errors.append(f"{rel}:{date_index + 1}: expected 'Archived: YYYY-MM-DD'")
    else:
        try:
            dt.date.fromisoformat(m_arch.group(1))
        except ValueError:
            errors.append(f"{rel}:{date_index + 1}: invalid Archived date '{m_arch.group(1)}'")
    return errors


def _validate_first_time_archive_body(rel: str, text: str, allowed_kinds: set[str]) -> list[str]:
    """Validate full ``implemented`` contract (Kind + decision skeleton) for newly archived notes."""
    errors = _validate_archived_header(rel, text)
    lines = text.splitlines()
    date_index = _archived_date_index(lines)
    if len(lines) > date_index and ARCHIVED_DATE_RE.match(lines[date_index].strip()):
        del lines[date_index]
        body_without_archived = "\n".join(lines)
        for err in _validate_active_note(rel, "implemented", body_without_archived, allowed_kinds):
            if err not in errors:
                errors.append(err)
    return errors


def _parse_seal_json(rel: str, raw: bytes) -> tuple[dict | None, str | None]:
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"{rel}: malformed seal JSON ({exc})"
    if not isinstance(data, dict):
        return None, f"{rel}: seal must be a JSON object"
    if data.get("schema") != "seal/1":
        return None, f"{rel}: seal schema must be 'seal/1', got {data.get('schema')!r}"
    if data.get("kind") != "agent_note":
        return None, f"{rel}: seal kind must be 'agent_note', got {data.get('kind')!r}"
    for field in ("path", "sha256", "sealed_at"):
        if not isinstance(data.get(field), str) or not data[field].strip():
            return None, f"{rel}: seal missing required string field '{field}'"
    if not re.fullmatch(r"[0-9a-f]{64}", data["sha256"]):
        return None, f"{rel}: seal sha256 must be a 64-char lowercase hex digest"
    try:
        dt.date.fromisoformat(data["sealed_at"])
    except ValueError:
        return None, f"{rel}: invalid sealed_at date '{data['sealed_at']}'"
    return data, None


def check(
    root: Path = ROOT,
    *,
    staged: bool = False,
    worktree: bool = False,
    base: str | None = None,
) -> tuple[int, list[str]]:
    root = Path(root).resolve()
    try:
        view = make_view(root, staged=staged, worktree=worktree)
        policy = view.load_json(view.repo_policy_path(), required=True)
        forbidden_prefixes = note_filename_prefixes(view.load_json(LAYOUT_REL))
        baseline_view, _baseline_label = open_baseline_view(root, staged=staged, base=base)
    except RepoViewError as exc:
        return 0, [str(exc)]

    notes_cfg = policy.get("agent_notes", {})
    notes_root = str(notes_cfg.get("root", ".agents/notes")).strip("/")
    seals_dir = str(notes_cfg.get("seals_dir", f"{notes_root}/.seals")).strip("/")
    allowed_kinds = set(notes_cfg.get("allowed_kinds", ["design", "validation", "workflow"]))

    all_paths = view.list_paths()
    notes_prefix = notes_root + "/"
    seals_prefix = seals_dir + "/"
    note_area_paths = [p for p in all_paths if p.startswith(notes_prefix) or p.startswith(seals_prefix)]

    errors: list[str] = []
    checked = 0

    # Enumerate baseline seals using the BASELINE policy's seals_dir (union with current seals_dir)
    # so migrating seals_dir in policy cannot silently drop historical seals.
    baseline_seals: dict[str, dict] = {}
    baseline_seals_dir = seals_dir
    if baseline_view is not None:
        try:
            baseline_paths = baseline_view.list_paths()
            baseline_policy_path = baseline_view.repo_policy_path()
            if baseline_policy_path in baseline_paths:
                base_policy = baseline_view.load_json(baseline_policy_path, required=True)
                base_notes_cfg = base_policy.get("agent_notes", {})
                base_notes_root = str(base_notes_cfg.get("root", ".agents/notes")).strip("/")
                baseline_seals_dir = str(
                    base_notes_cfg.get("seals_dir", f"{base_notes_root}/.seals")
                ).strip("/")
            base_seals_prefixes = {baseline_seals_dir + "/", seals_prefix}
            for rel in baseline_paths:
                if any(rel.startswith(pref) for pref in base_seals_prefixes) and rel.endswith(".json"):
                    raw = baseline_view.read_bytes(rel, strict_git=True)
                    if raw is None:
                        errors.append(f"Baseline seal missing or unreadable: {rel}")
                        continue
                    data, err = _parse_seal_json(rel, raw)
                    if err:
                        errors.append(f"Baseline seal corrupt ({err})")
                    elif data is not None:
                        baseline_seals[rel] = data
        except RepoViewError as exc:
            return 0, [str(exc)]

    if not note_area_paths and not baseline_seals:
        return 0, errors

    seen_names_nfkc: dict[str, str] = {}
    seen_names_nfc: dict[str, str] = {}
    archived_notes: dict[str, bytes] = {}
    archived_texts: dict[str, str] = {}
    current_seals: dict[str, dict] = {}

    for rel in note_area_paths:
        # Seals directory (checked before notes_prefix so custom external seals_dir also works)
        if rel.startswith(seals_prefix):
            seal_sub = rel[len(seals_prefix) :]
            if "/" in seal_sub or not seal_sub.endswith(".json"):
                errors.append(f"{rel}: seals must be flat JSON files directly under {seals_dir}/")
                continue
            try:
                raw = view.read_bytes(rel, strict_git=True)
            except RepoViewError as exc:
                errors.append(str(exc))
                continue
            if raw is None:
                errors.append(f"{rel}: unreadable seal file")
                continue
            data, err = _parse_seal_json(rel, raw)
            if err:
                errors.append(err)
            elif data is not None:
                current_seals[rel] = data
            continue

        if not rel.startswith(notes_prefix):
            continue
        sub = rel[len(notes_prefix) :]
        parts = PurePosixPath(sub).parts
        if not parts:
            continue

        # Block any INDEX.md anywhere under .agents/notes/
        if parts[-1].lower() == "index.md":
            errors.append(f"{rel}: centralized INDEX.md is forbidden under {notes_root}/")
            continue

        # Optional .agents/notes/README.md
        if len(parts) == 1:
            if parts[0] == "README.md":
                continue
            errors.append(f"{rel}: unexpected file at {notes_root}/ root (only README.md is allowed)")
            continue

        lifecycle = parts[0]
        if lifecycle not in LIFECYCLES:
            errors.append(
                f"{rel}: unknown lifecycle directory '{lifecycle}' (allowed: {', '.join(LIFECYCLES)})"
            )
            continue

        if len(parts) != 2:
            errors.append(
                f"{rel}: Agent Notes must sit directly under {notes_root}/{lifecycle}/ (no nested class subdirectories)"
            )
            continue

        filename = parts[1]
        if not filename.endswith(".md"):
            errors.append(f"{rel}: only .md files are allowed under {notes_root}/{lifecycle}/")
            continue

        checked += 1
        errors.extend(_validate_note_filename(rel, filename, forbidden_prefixes))

        # Global filename uniqueness (case-insensitive + Unicode NFC/NFKC)
        key_nfkc = unicodedata.normalize("NFKC", filename).casefold()
        key_nfc = unicodedata.normalize("NFC", filename).casefold()
        if key_nfkc in seen_names_nfkc:
            errors.append(
                f"{rel}: duplicate note identity collides with {seen_names_nfkc[key_nfkc]} (case/NFKC)"
            )
        else:
            seen_names_nfkc[key_nfkc] = rel
        if key_nfc in seen_names_nfc and seen_names_nfc[key_nfc] != rel:
            if seen_names_nfc[key_nfc] != seen_names_nfkc.get(key_nfkc):
                errors.append(
                    f"{rel}: duplicate note identity collides with {seen_names_nfc[key_nfc]} (Unicode NFC)"
                )
        else:
            seen_names_nfc[key_nfc] = rel

        try:
            raw_bytes = view.read_bytes(rel, strict_git=True)
        except RepoViewError as exc:
            errors.append(str(exc))
            continue
        if raw_bytes is None:
            errors.append(f"{rel}: unable to read note bytes")
            continue
        text = raw_bytes.decode("utf-8-sig", errors="replace")

        if lifecycle == "archived":
            archived_notes[rel] = raw_bytes
            archived_texts[rel] = text
            errors.extend(_validate_archived_header(rel, text))
        else:
            errors.extend(_validate_active_note(rel, lifecycle, text, allowed_kinds))

    # Cross-check archived notes <-> .seals/*.json (1-to-1)
    baseline_targets = {b["path"] for b in baseline_seals.values()}
    sealed_targets: dict[str, str] = {}
    for seal_rel, seal_data in sorted(current_seals.items()):
        target_path = seal_data["path"]
        expected_stem = PurePosixPath(seal_rel).stem
        expected_target = f"{notes_root}/archived/{expected_stem}.md"
        if target_path != expected_target:
            errors.append(
                f"{seal_rel}: seal path '{target_path}' does not match expected '{expected_target}'"
            )
        if target_path in sealed_targets:
            errors.append(
                f"{seal_rel}: duplicate seal for target '{target_path}' (already sealed by {sealed_targets[target_path]})"
            )
            continue
        if target_path not in archived_notes:
            errors.append(f"{seal_rel}: sealed target missing from archived/: {target_path}")
            continue
        actual_sha = hashlib.sha256(archived_notes[target_path]).hexdigest()
        if actual_sha != seal_data["sha256"]:
            errors.append(
                f"{target_path}: archived note content does not match seal SHA-256 in {seal_rel}"
            )
        # Newly frozen archived notes (not already in baseline_seals) must satisfy the full
        # implemented contract (Kind + skeleton), unless explicitly marked legacy-incomplete.
        if target_path not in baseline_targets and seal_data.get("migration") != "legacy-incomplete":
            for body_err in _validate_first_time_archive_body(
                target_path, archived_texts[target_path], allowed_kinds
            ):
                if body_err not in errors:
                    errors.append(body_err)
        sealed_targets[target_path] = seal_rel

    for arch_rel in sorted(archived_notes):
        if arch_rel not in sealed_targets:
            errors.append(
                f"{arch_rel}: archived note is missing its seal in {seals_dir}/ "
                "(use tools/diagnostics/manage_notes.py archive or seal-existing)"
            )
            if arch_rel not in baseline_targets:
                for body_err in _validate_first_time_archive_body(
                    arch_rel, archived_texts[arch_rel], allowed_kinds
                ):
                    if body_err not in errors:
                        errors.append(body_err)

    # Append-only & anti-unseal check against trusted Git baseline (full JSON equality)
    for base_seal_rel, base_seal in sorted(baseline_seals.items()):
        base_target = base_seal["path"]
        base_sha = base_seal["sha256"]
        expected_cur_seal_rel = (
            base_seal_rel
            if baseline_seals_dir == seals_dir
            else f"{seals_dir}/{PurePosixPath(base_seal_rel).name}"
        )
        if expected_cur_seal_rel not in current_seals:
            errors.append(
                f"{base_seal_rel}: previously sealed archive entry was deleted or lost during seals_dir change "
                f"(expected {expected_cur_seal_rel})"
            )
        else:
            cur_seal = current_seals[expected_cur_seal_rel]
            if cur_seal != base_seal:
                errors.append(
                    f"{expected_cur_seal_rel}: previously sealed entry was modified relative to baseline "
                    "(including sealed_at/kind/path/sha256 immutability)"
                )
        if base_target not in archived_notes:
            errors.append(
                f"{base_target}: previously archived note was deleted or un-archived (frozen contract violation)"
            )
        else:
            cur_sha = hashlib.sha256(archived_notes[base_target]).hexdigest()
            if cur_sha != base_sha:
                errors.append(
                    f"{base_target}: previously archived note bytes were modified relative to baseline"
                )

    return checked, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--staged", action="store_true", help="Inspect staged Git index snapshot.")
    parser.add_argument("--worktree", action="store_true", help="Include untracked working-tree files.")
    parser.add_argument("--base", help="Trusted Git ref baseline for append-only seal verification.")
    args = parser.parse_args(argv)

    checked, errors = check(args.root, staged=args.staged, worktree=args.worktree, base=args.base)
    for err in errors:
        print(f"ERROR: {err}")
    print(f"Agent Notes: {checked} notes checked, {len(errors)} violations")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
