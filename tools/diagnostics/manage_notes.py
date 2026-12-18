"""Explicit maintenance CLI for Agent Notes (new, list, promote, archive, seal-existing).

Write operations live strictly here rather than in ``tools/check.py`` (which is
always read-only). Zero external dependencies (Python 3.10+ stdlib only).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import sys
import tempfile
import unicodedata
from urllib.parse import unquote

TOOLS_DIR = Path(__file__).resolve().parents[1]
if str(TOOLS_DIR / "ci") not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR / "ci"))
if str(TOOLS_DIR / "diagnostics") not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR / "diagnostics"))

from md_parse import extract_links  # noqa: E402
from repo_view import RepoViewError, load_disk_json, make_view, normalize_rel, select_repo_policy  # noqa: E402
from validate_agent_notes import (  # noqa: E402
    LAYOUT_REL,
    LIFECYCLES,
    WIN_ILLEGAL_RE,
    _parse_header_block,
    _parse_seal_json,
    _validate_active_note,
    _validate_archived_header,
    _validate_first_time_archive_body,
    _validate_note_filename,
    note_filename_prefixes,
)

ROOT = Path(__file__).resolve().parents[2]
FALLBACK_ROOT_PRUNE_DIRS = {"run", "runs", "logs", "tmp", "temp"}
FALLBACK_ANY_DEPTH_PRUNE_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "build",
    "dist",
    "__pycache__",
}


def _atomic_replace_bytes(target: Path, data: bytes) -> None:
    """Write complete bytes to a same-directory temp file, then atomically replace target."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_note_", dir=target.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _create_exclusive_bytes(target: Path, data: bytes) -> None:
    """Atomically create a brand-new file with ``O_CREAT | O_EXCL``; unlink on partial write failure."""
    target.parent.mkdir(parents=True, exist_ok=True)
    created = False
    try:
        with open(target, "xb") as fh:
            created = True
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
    except BaseException:
        if created:
            target.unlink(missing_ok=True)
        raise


def _load_notes_cfg(root: Path) -> tuple[str, str, set[str], str, str]:
    try:
        policy = load_disk_json(root, select_repo_policy(root), required=True)
    except RepoViewError as exc:
        raise SystemExit(str(exc)) from exc
    cfg = policy.get("agent_notes", {})
    notes_root = str(cfg.get("root", ".agents/notes")).strip("/")
    seals_dir = str(cfg.get("seals_dir", f"{notes_root}/.seals")).strip("/")
    allowed_kinds = set(cfg.get("allowed_kinds", ["design", "validation", "workflow"]))
    res_cfg = policy.get("research_records", {})
    research_root = str(res_cfg.get("root", "experiments")).strip("/")
    research_seals_dir = str(res_cfg.get("seals_dir", f"{research_root}/.seals")).strip("/")
    return notes_root, seals_dir, allowed_kinds, research_root, research_seals_dir


def _rel_inside_root(root: Path, path: Path, label: str) -> str:
    try:
        return normalize_rel(path.resolve().relative_to(root.resolve()).as_posix())
    except ValueError as exc:
        raise SystemExit(f"{label} escapes repository root: {path}") from exc


def _record_date(date_str: str | None) -> str:
    date_str = date_str if date_str is not None else dt.date.today().isoformat()
    try:
        if dt.date.fromisoformat(date_str).isoformat() != date_str:
            raise ValueError
    except ValueError as exc:
        raise SystemExit(f"Invalid --date '{date_str}': expected YYYY-MM-DD") from exc
    return date_str


def _new_record_fields(title: str, topic: str | None, date_str: str | None) -> tuple[str, str]:
    title = title.strip()
    if len(title.splitlines()) != 1:
        raise SystemExit("Title must be a nonempty single line")
    if topic is None:
        topic = re.sub(rf"(?:\s|{WIN_ILLEGAL_RE.pattern})+", "-", title).strip("-.")
    if not topic:
        raise SystemExit("Specify a nonempty filename topic with --topic")
    return title, f"{_record_date(date_str)}-{topic}"


def _filename_prefixes(root: Path, *, required: bool = True) -> tuple[str, ...]:
    try:
        return note_filename_prefixes(load_disk_json(root, LAYOUT_REL, required=required))
    except RepoViewError as exc:
        raise SystemExit(str(exc)) from exc


def _same_record_name(left: str, right: str) -> bool:
    return any(
        unicodedata.normalize(form, left).casefold() == unicodedata.normalize(form, right).casefold()
        for form in ("NFKC", "NFC")
    )


def _write_new_record(root: Path, rel: str, text: str) -> int:
    target = root / rel
    parent_rel = _rel_inside_root(root, target.parent, "Record directory")
    if parent_rel != target.parent.relative_to(root).as_posix():
        raise SystemExit(f"Record directory must not be redirected: {rel}")
    try:
        _create_exclusive_bytes(target, text.encode("utf-8"))
    except OSError as exc:
        raise SystemExit(f"Cannot create {rel}: {exc}") from exc
    print(f"Created: {rel}")
    return 0


def _resolve_md_target(source_rel: str, raw_target: str) -> str | None:
    target = raw_target.strip().strip("<>")
    if not target or target.startswith(("#", "http://", "https://", "mailto:", "//", "data:")):
        return None
    path_part = unquote(target.split("#", 1)[0].split("?", 1)[0])
    if not path_part:
        return None
    parent = PurePosixPath(source_rel).parent.as_posix()
    resolved = posixpath.normpath(posixpath.join(parent, path_part))
    if resolved.startswith(".."):
        return None
    return resolved


def _load_sealed_paths(root: Path, seals_dir: str) -> set[str]:
    seals_path = root / seals_dir
    sealed: set[str] = set()
    if not seals_path.is_dir():
        return sealed
    for sf in seals_path.glob("*.json"):
        try:
            data = json.loads(sf.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and isinstance(data.get("path"), str):
            sealed.add(normalize_rel(data["path"]))
    return sealed


def _is_frozen_doc(
    rel: str,
    text: str,
    notes_root: str,
    research_root: str,
    sealed_research_paths: set[str],
) -> bool:
    if rel.startswith(f"{notes_root}/archived/"):
        return True
    if rel.startswith(f"{research_root}/") and rel in sealed_research_paths:
        header_lines, _ = _parse_header_block(text)
        for ln in header_lines:
            if re.match(r"^Seal:\s*sealed\s*$", ln):
                return True
    return False


def _build_inbound_index(
    root: Path,
    notes_root: str,
    research_root: str,
    research_seals_dir: str,
) -> dict[str, tuple[list[tuple[str, int, str]], list[tuple[str, int, str]]]]:
    """Single-pass scan of Markdown files -> ``{target_rel: (active_hits, frozen_hits)}``."""
    index: dict[str, tuple[list[tuple[str, int, str]], list[tuple[str, int, str]]]] = {}
    sealed_research_paths = _load_sealed_paths(root, research_seals_dir)
    try:
        paths = make_view(root, worktree=True).list_paths()
    except RepoViewError as exc:
        print(
            f"WARNING: falling back to filesystem Markdown scan ({exc})",
            file=sys.stderr,
        )
        found: list[str] = []
        for dirpath, dirnames, filenames in os.walk(root):
            rel_dir = Path(dirpath).relative_to(root).as_posix()
            prune = (
                FALLBACK_ANY_DEPTH_PRUNE_DIRS | FALLBACK_ROOT_PRUNE_DIRS
                if rel_dir == "."
                else FALLBACK_ANY_DEPTH_PRUNE_DIRS
            )
            dirnames[:] = sorted(d for d in dirnames if d not in prune)
            for fname in filenames:
                if not fname.endswith(".md"):
                    continue
                rel_path = fname if rel_dir == "." else f"{rel_dir}/{fname}"
                found.append(normalize_rel(rel_path))
        paths = sorted(found)

    for rel in paths:
        if not rel.endswith(".md") or rel.startswith("third_party/"):
            continue
        p = root / rel
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8-sig", errors="replace")
        frozen = _is_frozen_doc(rel, text, notes_root, research_root, sealed_research_paths)
        for link in extract_links(text):
            resolved = _resolve_md_target(rel, link.target)
            if not resolved or resolved == rel:
                continue
            bucket = index.setdefault(resolved, ([], []))
            entry = (rel, link.lineno, link.target)
            if frozen:
                bucket[1].append(entry)
            else:
                bucket[0].append(entry)
    return index


def find_inbound_links(
    root: Path,
    target_rel: str,
    notes_root: str,
    research_root: str,
    research_seals_dir: str | None = None,
) -> tuple[list[tuple[str, int, str]], list[tuple[str, int, str]]]:
    """Return ``(active_hits, frozen_hits)`` of Markdown links pointing to ``target_rel``."""
    seals_dir = research_seals_dir or f"{research_root}/.seals"
    idx = _build_inbound_index(root, notes_root, research_root, seals_dir)
    return idx.get(normalize_rel(target_rel), ([], []))


def _verify_existing_seals(root: Path, seals_dir: str, action: str) -> None:
    seals_root = root / seals_dir
    if not seals_root.is_dir():
        return
    for sf in sorted(seals_root.glob("*.json")):
        rel = normalize_rel(sf.relative_to(root).as_posix())
        data, err = _parse_seal_json(rel, sf.read_bytes())
        if err or data is None:
            raise SystemExit(f"Aborting {action} due to invalid existing seal: {err}")
        target = root / data["path"]
        if not target.is_file():
            raise SystemExit(f"Aborting {action}: sealed target missing: {data['path']}")
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual != data["sha256"]:
            raise SystemExit(f"Aborting {action}: hash mismatch on already-sealed {data['path']}")


def _write_seal_exclusive(
    seal_path: Path,
    archived_rel: str,
    content_bytes: bytes,
    sealed_at: str,
    *,
    migration: str | None = None,
) -> None:
    if seal_path.exists():
        existing, err = _parse_seal_json(seal_path.as_posix(), seal_path.read_bytes())
        if err:
            raise SystemExit(f"Refusing to overwrite corrupt existing seal: {err}")
        raise SystemExit(f"Seal already exists for {archived_rel}: {seal_path} (existing={existing})")
    payload: dict[str, str] = {
        "schema": "seal/1",
        "kind": "agent_note",
        "path": archived_rel,
        "sha256": hashlib.sha256(content_bytes).hexdigest(),
        "sealed_at": sealed_at,
    }
    if migration:
        payload["migration"] = migration
    raw = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    _create_exclusive_bytes(seal_path, raw)


def cmd_new(root: Path, title: str, kind: str, topic: str | None, date_str: str | None) -> int:
    notes_root, seals_dir, allowed_kinds, _research_root, _research_seals_dir = _load_notes_cfg(root)
    if kind not in allowed_kinds:
        raise SystemExit(f"Invalid Kind '{kind}' (allowed: {', '.join(sorted(allowed_kinds))})")
    title, stem = _new_record_fields(title, topic, date_str)
    filename = f"{stem}.md"
    rel = f"{notes_root}/proposed/{filename}"
    errors = _validate_note_filename(rel, filename, _filename_prefixes(root, required=False))
    if errors:
        raise SystemExit("\n".join(errors))

    for state in LIFECYCLES:
        for existing in (root / notes_root / state).glob("*"):
            if _same_record_name(existing.name, filename):
                raise SystemExit(f"Note identity already exists: {existing.relative_to(root).as_posix()}")
    for seal in (root / seals_dir).glob("*"):
        if _same_record_name(seal.name, f"{stem}.json"):
            raise SystemExit(f"Note identity already has a seal: {seal.relative_to(root).as_posix()}")

    text = (
        f"# 决策记录：{title}\n\n"
        f"Status: proposed\nKind: {kind}\n\n"
        "## 问题\n\n"
        "## 提案\n\n"
        "## 备选与取舍\n\n"
        "## 验收条件\n\n"
        "## 风险与边界\n"
    )
    return _write_new_record(root, rel, text)


def cmd_list(
    root: Path,
    *,
    as_json: bool,
    show_links: bool = False,
    sort_by: str = "lifecycle",
) -> int:
    notes_root, _seals_dir, _kinds, research_root, research_seals_dir = _load_notes_cfg(root)
    notes_dir = root / notes_root
    items: list[dict] = []
    note_texts: dict[str, str] = {}
    if notes_dir.is_dir():
        inbound_index = _build_inbound_index(root, notes_root, research_root, research_seals_dir)
        for lc in LIFECYCLES:
            lc_dir = notes_dir / lc
            if not lc_dir.is_dir():
                continue
            for md in sorted(lc_dir.glob("*.md")):
                rel = normalize_rel(md.relative_to(root).as_posix())
                text = md.read_text(encoding="utf-8-sig", errors="replace")
                if show_links:
                    note_texts[rel] = text
                lines = text.splitlines()
                title = lines[0].lstrip("#").strip() if lines else md.stem
                kind = ""
                status = lc
                header_lines, _ = _parse_header_block(text)
                for ln in header_lines:
                    if ln.startswith("Kind:"):
                        kind = ln.split(":", 1)[1].strip()
                    elif ln.startswith("Status:"):
                        status = ln.split(":", 1)[1].strip()
                active_refs, frozen_refs = inbound_index.get(rel, ([], []))
                items.append(
                    {
                        "path": rel,
                        "lifecycle": lc,
                        "status": status,
                        "kind": kind,
                        "title": title,
                        "active_backlinks": [f"{r}:{ln}" for r, ln, _ in active_refs],
                        "frozen_backlinks": [f"{r}:{ln}" for r, ln, _ in frozen_refs],
                    }
                )
        if show_links:
            existing_notes = set(note_texts)
            for item in items:
                rel = item["path"]
                outbound = sorted(
                    {
                        resolved
                        for link in extract_links(note_texts[rel])
                        if (resolved := _resolve_md_target(rel, link.target)) in existing_notes
                        and resolved != rel
                    }
                )
                item["outbound_note_links"] = outbound
        if sort_by == "refs":
            items.sort(key=lambda item: len(item["active_backlinks"]), reverse=True)
    if as_json:
        print(json.dumps({"notes": items}, indent=2, ensure_ascii=False))
        return 0
    if not items:
        print(f"No Agent Notes found under {notes_root}/")
        return 0
    for item in items:
        ref_cnt = len(item["active_backlinks"])
        print(f"[{item['lifecycle']:11s}] ({item['kind'] or '-':10s}) {item['path']}  (refs={ref_cnt})")
        for ref in item["active_backlinks"]:
            print(f"    <- {ref}")
        if show_links:
            for target in item["outbound_note_links"]:
                print(f"    -> {target}")
    return 0


def cmd_promote(root: Path, note_arg: str, target_state: str, reason: str | None) -> int:
    notes_root, _seals_dir, _kinds, research_root, research_seals_dir = _load_notes_cfg(root)
    src = (root / note_arg).resolve()
    if not src.is_file():
        raise SystemExit(f"Note not found: {note_arg}")
    src_rel = _rel_inside_root(root, src, "Note path")
    expected_prefix = f"{notes_root}/proposed/"
    if not src_rel.startswith(expected_prefix):
        raise SystemExit(f"promote expects a note under {expected_prefix}, got: {src_rel}")
    if target_state == "rejected" and not (reason and reason.strip()):
        raise SystemExit("--reason is required when promoting a note to rejected")

    text = src.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    lines = text.splitlines()
    header_lines, _ = _parse_header_block(text)
    if not header_lines:
        raise SystemExit(f"{src_rel}: missing valid header block (blank line 2 required)")

    new_status = f"Status: rejected — {reason.strip()}" if target_state == "rejected" else "Status: implemented"
    replaced = 0
    for idx in range(2, 2 + len(header_lines)):
        if re.match(r"^Status:\s*proposed\s*$", lines[idx]):
            lines[idx] = new_status
            replaced += 1
    if replaced != 1:
        raise SystemExit(f"{src_rel}: could not find exact 'Status: proposed' in header block")
    updated = ("\n".join(lines) + "\n").encode("utf-8")

    dest_rel = f"{notes_root}/{target_state}/{src.name}"
    dest = root / dest_rel
    if dest.exists():
        raise SystemExit(f"Destination already exists: {dest_rel}")

    active_refs, frozen_refs = find_inbound_links(
        root, src_rel, notes_root, research_root, research_seals_dir
    )
    _create_exclusive_bytes(dest, updated)
    try:
        src.unlink()
    except OSError:
        dest.unlink(missing_ok=True)
        raise

    print(f"Promoted: {src_rel} -> {dest_rel}")
    if target_state == "implemented":
        print("Reminder: rewrite '## 提案' -> present-tense '## 决策', fold '## 验收条件'/'## 风险与边界' into '## 影响与边界'.")
    if active_refs:
        print("Active inbound links to update:")
        for ref_file, lineno, raw in active_refs:
            print(f"  - {ref_file}:{lineno} ({raw})")
    if frozen_refs:
        print("Frozen historical references (DO NOT edit; interpreted at their original revision):")
        for ref_file, lineno, raw in frozen_refs:
            print(f"  - {ref_file}:{lineno} ({raw})")
    return 0


def cmd_archive(root: Path, note_arg: str, superseded_by: str | None, date_str: str | None) -> int:
    notes_root, seals_dir, allowed_kinds, research_root, research_seals_dir = _load_notes_cfg(root)
    src = (root / note_arg).resolve()
    if not src.is_file():
        raise SystemExit(f"Note not found: {note_arg}")
    src_rel = _rel_inside_root(root, src, "Note path")
    expected_prefix = f"{notes_root}/implemented/"
    if not src_rel.startswith(expected_prefix):
        raise SystemExit(f"Only notes under {expected_prefix} may be archived, got: {src_rel}")

    sealed_at = _record_date(date_str)

    # Pre-validate --superseded-by BEFORE any file write
    sup_path: Path | None = None
    sup_rel: str | None = None
    sup_orig_bytes: bytes | None = None
    if superseded_by:
        sup_path = (root / superseded_by).resolve()
        sup_rel = _rel_inside_root(root, sup_path, "--superseded-by")
        if not sup_path.is_file():
            raise SystemExit(f"--superseded-by file does not exist: {superseded_by}")
        if sup_path == src:
            raise SystemExit("--superseded-by cannot point to the note being archived itself")
        valid_active_prefixes = (f"{notes_root}/implemented/", f"{notes_root}/proposed/")
        if not sup_rel.startswith(valid_active_prefixes) or not sup_rel.endswith(".md"):
            raise SystemExit(
                f"--superseded-by must be an active writable Agent Note under "
                f"{notes_root}/implemented/ or {notes_root}/proposed/, got: {sup_rel}"
            )
        sup_orig_bytes = sup_path.read_bytes()

    # Pre-verify all existing seals before touching disk
    _verify_existing_seals(root, seals_dir, "archive")

    text = src.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    validation_errors = _validate_active_note(src_rel, "implemented", text, allowed_kinds)
    if validation_errors:
        joined = "\n  ".join(validation_errors)
        raise SystemExit(f"Refusing to archive invalid implemented note {src_rel}:\n  {joined}")

    lines = text.splitlines()
    header, after_header = _parse_header_block(text)
    kind = next(line.split(":", 1)[1].strip() for line in header if line.startswith("Kind:"))
    extra_header = [line for line in header if not line.startswith(("Status:", "Kind:"))]

    archived_rel = f"{notes_root}/archived/{src.name}"
    archived_dest = root / archived_rel
    if archived_dest.exists():
        raise SystemExit(f"Archived destination already exists: {archived_rel}")

    seal_path = root / seals_dir / f"{src.stem}.json"
    if seal_path.exists():
        raise SystemExit(f"Refusing to archive: seal already exists at {seal_path.relative_to(root).as_posix()}")

    active_refs, frozen_refs = find_inbound_links(
        root, src_rel, notes_root, research_root, research_seals_dir
    )

    new_lines = [
        *lines[:2],
        "Status: implemented",
        f"Kind: {kind}",
        f"Archived: {sealed_at}",
        *extra_header,
        *lines[after_header - 1 :],
    ]
    archived_bytes = ("\n".join(new_lines) + "\n").encode("utf-8")

    # Exclusive creations + atomic temp-file replacement with full rollback on any failure
    created_archive = False
    created_seal = False
    updated_sup = False
    try:
        _create_exclusive_bytes(archived_dest, archived_bytes)
        created_archive = True

        _write_seal_exclusive(seal_path, archived_rel, archived_bytes, sealed_at)
        created_seal = True

        if sup_path is not None and sup_rel is not None and sup_orig_bytes is not None:
            rel_link = posixpath.relpath(archived_rel, PurePosixPath(sup_rel).parent.as_posix())
            sup_text = sup_orig_bytes.decode("utf-8-sig").replace("\r\n", "\n").rstrip("\n")
            sup_text += f"\n\n- 取代历史归档：[{src.stem}]({rel_link})\n"
            _atomic_replace_bytes(sup_path, sup_text.encode("utf-8"))
            updated_sup = True

        src.unlink()
    except BaseException:
        if updated_sup and sup_path is not None and sup_orig_bytes is not None:
            _atomic_replace_bytes(sup_path, sup_orig_bytes)
        if created_seal:
            seal_path.unlink(missing_ok=True)
        if created_archive:
            archived_dest.unlink(missing_ok=True)
        raise

    print(f"Archived and sealed: {src_rel} -> {archived_rel}")
    print(f"Seal written: {normalize_rel(seal_path.relative_to(root).as_posix())}")
    if active_refs:
        print("Active inbound links to update (do NOT edit archived body):")
        for ref_file, lineno, raw in active_refs:
            print(f"  - {ref_file}:{lineno} ({raw})")
    if frozen_refs:
        print("Frozen historical references left untouched:")
        for ref_file, lineno, raw in frozen_refs:
            print(f"  - {ref_file}:{lineno} ({raw})")
    return 0


def cmd_seal_existing(root: Path, date_str: str | None, *, allow_legacy_incomplete: bool = False) -> int:
    notes_root, seals_dir, allowed_kinds, _res_root, _res_seals = _load_notes_cfg(root)
    sealed_at = date_str or dt.date.today().isoformat()
    dt.date.fromisoformat(sealed_at)

    seals_root = root / seals_dir
    archived_dir = root / notes_root / "archived"
    if not archived_dir.is_dir():
        print("No archived/ notes directory found.")
        return 0

    _verify_existing_seals(root, seals_dir, "seal-existing")

    # Pre-validate ALL unsealed candidates before writing any seal
    pending: list[tuple[Path, Path, str, bytes, bool, str | None]] = []
    for md in sorted(archived_dir.glob("*.md")):
        seal_path = seals_root / f"{md.stem}.json"
        if seal_path.exists():
            continue
        arch_rel = normalize_rel(md.relative_to(root).as_posix())
        orig_bytes = md.read_bytes()
        norm_bytes = orig_bytes.replace(b"\r\n", b"\n")
        needs_lf_norm = norm_bytes != orig_bytes
        text = norm_bytes.decode("utf-8-sig", errors="replace")
        header_errs = _validate_archived_header(arch_rel, text)
        if header_errs:
            raise SystemExit(
                f"Aborting seal-existing: {arch_rel} fails archived header check:\n  "
                + "\n  ".join(header_errs)
            )
        full_errs = _validate_first_time_archive_body(arch_rel, text, allowed_kinds)
        migration_tag: str | None = None
        if full_errs:
            if not allow_legacy_incomplete:
                raise SystemExit(
                    f"Aborting seal-existing: {arch_rel} fails full implemented contract "
                    "(pass --allow-legacy-incomplete only for genuine historical migration):\n  "
                    + "\n  ".join(full_errs)
                )
            migration_tag = "legacy-incomplete"
        pending.append((md, seal_path, arch_rel, norm_bytes, needs_lf_norm, migration_tag))

    created = 0
    for md, seal_path, arch_rel, norm_bytes, needs_lf_norm, migration_tag in pending:
        _write_seal_exclusive(seal_path, arch_rel, norm_bytes, sealed_at, migration=migration_tag)
        if needs_lf_norm:
            try:
                _atomic_replace_bytes(md, norm_bytes)
            except BaseException:
                seal_path.unlink(missing_ok=True)
                raise
        tag = " [legacy-incomplete]" if migration_tag else ""
        print(f"Sealed{tag}: {arch_rel} -> {normalize_rel(seal_path.relative_to(root).as_posix())}")
        created += 1

    print(f"seal-existing complete: {created} new seal(s) created (existing seals verified untouched).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    sub = parser.add_subparsers(dest="command", required=True)

    p_new = sub.add_parser("new", help="Create a proposed note from a title and a configured Kind.")
    p_new.add_argument("title", help="Single-line decision title.")
    p_new.add_argument("--kind", required=True, help="A Kind declared in agent_notes.allowed_kinds.")
    p_new.add_argument("--topic", help="Filename topic (default: derived from title).")
    p_new.add_argument("--date", help="First proposal date YYYY-MM-DD (default: today).")

    p_list = sub.add_parser("list", help="List Agent Notes and computed active backlinks.")
    p_list.add_argument("--json", action="store_true", dest="as_json")
    p_list.add_argument(
        "--links",
        action="store_true",
        help="Also show resolvable note-to-note outbound links (adds outbound_note_links in --json).",
    )
    p_list.add_argument(
        "--sort",
        choices=("lifecycle", "refs"),
        default="lifecycle",
        help=(
            "Sort order: 'lifecycle' (default) or 'refs' (descending count of non-frozen "
            "Markdown backlink occurrences; repeated references from one file count separately)."
        ),
    )

    p_prom = sub.add_parser("promote", help="Move a proposed note to implemented or rejected.")
    p_prom.add_argument("note", help="Repository-relative path to proposed note.")
    p_prom.add_argument("--to", choices=("implemented", "rejected"), required=True)
    p_prom.add_argument("--reason", help="One-line rejection reason (required for --to rejected).")

    p_arch = sub.add_parser("archive", help="Archive an implemented note and write its SHA-256 seal.")
    p_arch.add_argument("note", help="Repository-relative path to implemented note.")
    p_arch.add_argument("--superseded-by", help="Optional path to superseding active note to append backlink.")
    p_arch.add_argument("--date", help="Declared archive/seal date YYYY-MM-DD (default: today).")

    p_seal = sub.add_parser("seal-existing", help="Seal unsealed archived notes after verifying existing seals.")
    p_seal.add_argument("--date", help="Declared seal date YYYY-MM-DD (default: today).")
    p_seal.add_argument(
        "--allow-legacy-incomplete",
        action="store_true",
        help="Explicitly allow sealing legacy incomplete historical archives (records migration tag in seal).",
    )

    args = parser.parse_args(argv)
    root = args.root.resolve()
    if args.command == "new":
        return cmd_new(root, args.title, args.kind, args.topic, args.date)
    if args.command == "list":
        return cmd_list(root, as_json=args.as_json, show_links=args.links, sort_by=args.sort)
    if args.command == "promote":
        return cmd_promote(root, args.note, args.to, args.reason)
    if args.command == "archive":
        return cmd_archive(root, args.note, args.superseded_by, args.date)
    if args.command == "seal-existing":
        return cmd_seal_existing(root, args.date, allow_legacy_incomplete=args.allow_legacy_incomplete)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
