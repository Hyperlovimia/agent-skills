# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "markdown-it-py>=3.0,<4.0",
# ]
# ///
"""Validate relative Markdown links, heading anchors and retired-path guardrails.

Uses ``tools/ci/repo_view.py`` for strict ``--staged`` / ``--worktree`` snapshot
consistency and ``tools/diagnostics/md_parse.py`` (``markdown-it-py`` via PEP 723
/ ``uv`` when available, with explicit fallback reporting).
"""
from __future__ import annotations

import argparse
from pathlib import Path, PurePosixPath
import posixpath
import re
import sys
from urllib.parse import unquote

TOOLS_DIR = Path(__file__).resolve().parents[1]
if str(TOOLS_DIR / "ci") not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR / "ci"))
if str(TOOLS_DIR / "diagnostics") not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR / "diagnostics"))

from md_parse import (  # noqa: E402
    extract_anchors,
    extract_links,
    get_parser_backend,
    github_slug,
    is_effective_strict,
    require_full_parser,
)
from profile_extensions import ProfileExtensionError, iter_hooks  # noqa: E402
from repo_view import RepoView, RepoViewError, make_view, require_string_lists  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
LAYOUT_REL = "tools/ci/source-layout.json"
SKIP_PREFIXES = ("http://", "https://", "mailto:", "//", "data:", "tel:", "javascript:")


def check(
    root: Path = ROOT,
    *,
    staged: bool = False,
    worktree: bool = False,
    strict: bool = False,
) -> tuple[int, list[str], str]:
    root = Path(root).resolve()
    backend = get_parser_backend()
    if is_effective_strict(strict):
        try:
            require_full_parser("validate_docs_links")
        except RuntimeError as exc:
            return 0, [str(exc)], backend

    try:
        with make_view(root, staged=staged, worktree=worktree) as view:
            return _check_snapshot(view, backend)
    except (RepoViewError, ProfileExtensionError) as exc:
        return 0, [str(exc)], backend


def _check_snapshot(view: RepoView, backend: str) -> tuple[int, list[str], str]:
    policy_path = view.repo_policy_path()
    policy = view.load_json(policy_path, required=True)
    layout = view.load_json(LAYOUT_REL)
    require_string_lists(layout, ("retired_paths",), LAYOUT_REL)

    hygiene_cfg = policy.get("docs_hygiene", {})
    context = f"{policy_path}.docs_hygiene"
    if not isinstance(hygiene_cfg, dict):
        raise RepoViewError(f"{context} must be an object")
    require_string_lists(hygiene_cfg, ("exempt_prefixes", "core_entry_docs"), context)
    exempt_prefixes = tuple(hygiene_cfg.get("exempt_prefixes", ["third_party/", ".agents/notes/archived/"]))
    core_entry_docs = set(hygiene_cfg.get("core_entry_docs", []))
    retired_paths = [p.strip("/") for p in layout.get("retired_paths", []) if p.strip("/")]

    all_paths = view.list_paths()
    outbound_exemptions: set[str] = set()
    for owner, paths in iter_hooks("link_exemptions", view, all_paths, policy):
        if not isinstance(paths, (set, frozenset)) or any(not isinstance(path, str) for path in paths):
            raise ProfileExtensionError(f"Profile hook {owner} must return a set of paths")
        outbound_exemptions.update(paths)

    tracked_set = set(all_paths)
    md_files = sorted(
        rel
        for rel in all_paths
        if rel.endswith(".md")
        and rel not in outbound_exemptions
        and not rel.startswith(exempt_prefixes)
    )

    anchor_cache: dict[str, set[str]] = {}
    text_cache: dict[str, str] = {}

    def get_text(rel: str) -> str | None:
        if rel not in text_cache:
            content = view.read_text(rel)
            if content is None:
                return None
            text_cache[rel] = content
        return text_cache[rel]

    def get_anchors(rel: str) -> set[str]:
        if rel not in anchor_cache:
            content = get_text(rel) or ""
            anchor_cache[rel] = extract_anchors(content)
        return anchor_cache[rel]

    retired_patterns = [
        (
            retired,
            re.compile(
                rf"(?<![/\\\w.-])(?:\.\.?[/\\])*{re.escape(retired)}(?:[/\\][\w./\\*-]*|(?![\w.-]))"
            ),
        )
        for retired in retired_paths
    ]

    errors: list[str] = []

    for core in sorted(core_entry_docs):
        if core not in tracked_set:
            errors.append(f"Core entry document missing from repository snapshot: {core}")

    checked = 0
    for rel in md_files:
        text = get_text(rel)
        if text is None:
            continue
        checked += 1
        parent = PurePosixPath(rel).parent.as_posix()

        if rel in core_entry_docs and retired_patterns:
            for lineno, line in enumerate(text.splitlines(), 1):
                for retired, pat in retired_patterns:
                    if pat.search(line):
                        errors.append(
                            f"{rel}:{lineno}: retired path reference '{retired}' in core entry doc"
                        )

        for link in extract_links(text):
            target = link.target.strip().strip("<>")
            if not target or target.startswith(SKIP_PREFIXES):
                continue
            if target.startswith("#"):
                frag = unquote(target[1:])
                if frag and frag not in get_anchors(rel) and github_slug(frag) not in get_anchors(rel):
                    errors.append(f"{rel}:{link.lineno}: broken local anchor '#{frag}'")
                continue

            if re.match(r"^[A-Za-z]:[/\\]", target) or target.startswith("/"):
                errors.append(f"{rel}:{link.lineno}: absolute filesystem path in link: {target}")
                continue

            path_part, _, frag = target.partition("#")
            path_part = unquote(path_part.split("?")[0])
            resolved = posixpath.normpath(posixpath.join(parent, path_part))
            if resolved.startswith("..") or resolved == ".":
                errors.append(f"{rel}:{link.lineno}: link escapes repository root: {target}")
                continue

            # Strictly verify target existence against the active RepoView path set (no gitignored disk fallback)
            target_exists = (
                resolved in tracked_set
                or any(item.startswith(resolved + "/") for item in tracked_set)
            )
            if not target_exists:
                errors.append(f"{rel}:{link.lineno}: broken relative link: {target} (-> {resolved})")
                continue

            if frag and resolved.endswith(".md"):
                frag_decoded = unquote(frag)
                anchors = get_anchors(resolved)
                if frag_decoded not in anchors and github_slug(frag_decoded) not in anchors:
                    errors.append(
                        f"{rel}:{link.lineno}: broken anchor '#{frag_decoded}' in {resolved}"
                    )

    return checked, errors, backend


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--staged", action="store_true", help="Validate staged index blobs and policy.")
    parser.add_argument("--worktree", action="store_true", help="Include untracked non-ignored Markdown files.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail if markdown-it-py is unavailable (also enforced automatically in CI).",
    )
    args = parser.parse_args(argv)

    count, errors, backend = check(
        args.root,
        staged=args.staged,
        worktree=args.worktree,
        strict=args.strict,
    )
    for err in errors:
        print(f"ERROR: {err}")
    print(f"Documentation links & anchors: {count} pages, {len(errors)} errors (parser={backend})")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
