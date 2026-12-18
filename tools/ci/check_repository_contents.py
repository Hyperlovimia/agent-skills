"""Reject runtime/cache/build products, secrets and weights in Git.

Inspects the active snapshot via ``tools/ci/repo_view.py`` using only the standard
library. With ``--staged``, the policy and paths come from the Git index.

Controlled model weight exemptions use ``content_guard.allowed_weight_paths``
with exact repository-relative paths (no wildcards), and ONLY relax the weight
suffix check — never secrets, cache dirs, or runtime output roots.
"""
from __future__ import annotations

import argparse
import fnmatch
from pathlib import Path, PurePosixPath
import sys

CI_DIR = Path(__file__).resolve().parent
if str(CI_DIR) not in sys.path:
    sys.path.insert(0, str(CI_DIR))

from repo_view import REPO_POLICY_REL, RepoViewError, make_view, normalize_rel  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
GLOB_META_CHARS = set("*?[]")
WEIGHT_SUFFIXES = {".pth", ".ckpt", ".safetensors", ".onnx", ".pt", ".bin"}
PURE_RUNTIME_ROOTS = {"run", "runs", "logs", "tmp", "temp"}
ENV_TEMPLATE_NAMES = {".env.example", ".env.sample", ".env.template"}


def _is_allowed(name: str, allowed_patterns: list[str]) -> bool:
    for pattern in allowed_patterns:
        if name == pattern or fnmatch.fnmatchcase(name, pattern):
            return True
    return False


def _validate_weight_exemptions(
    raw_paths: list[str], policy_path: str,
) -> tuple[set[str], list[tuple[str, str]]]:
    exact: set[str] = set()
    errors: list[tuple[str, str]] = []
    for entry in raw_paths:
        if not isinstance(entry, str) or not entry.strip():
            errors.append((policy_path, f"content_guard.allowed_weight_paths contains invalid entry: {entry!r}"))
            continue
        if any(ch in entry for ch in GLOB_META_CHARS):
            errors.append(
                (
                    policy_path,
                    f"content_guard.allowed_weight_paths must use exact repo-relative paths (wildcards forbidden): '{entry}'",
                )
            )
            continue
        norm = normalize_rel(entry.strip())
        path = PurePosixPath(norm)
        if not path.parts or ".." in path.parts or path.is_absolute():
            errors.append((policy_path, f"content_guard.allowed_weight_paths contains invalid path: '{entry}'"))
            continue
        exact.add(norm)
    return exact, errors


def forbidden_reason(
    name: str,
    guard_cfg: dict,
    *,
    allowed_weight_exact: set[str] | None = None,
) -> str | None:
    path = PurePosixPath(name)
    parts = path.parts
    if not parts or path.is_absolute() or ".." in parts:
        return "invalid repository-relative path"

    output_roots = set(guard_cfg.get("forbidden_output_roots", []))
    cache_dirs = set(guard_cfg.get("forbidden_cache_dirs", []))
    suffixes = {s.lower() for s in guard_cfg.get("forbidden_suffixes", [])}
    filenames = set(guard_cfg.get("forbidden_filenames", []))
    filename_suffixes = tuple(s.lower() for s in guard_cfg.get("forbidden_filename_suffixes", []))
    filename_lower = path.name.lower()
    suffix = path.suffix.lower()
    weight_exact = allowed_weight_exact or set()
    is_forbidden_weight = suffix in suffixes and suffix in WEIGHT_SUFFIXES

    # Pure runtime/temp roots can never be admitted via allowed_paths globs.
    if parts[0] in (output_roots & PURE_RUNTIME_ROOTS):
        return "runtime/build output root"

    if any(
        part in cache_dirs or part.startswith(".venv") or part.endswith(".egg-info")
        for part in parts[:-1]
    ):
        return "cache or local dependency environment"
    if filename_lower == "credentials.json" or (
        path.name not in ENV_TEMPLATE_NAMES
        and (filename_lower == ".env" or filename_lower.startswith(".env."))
    ):
        return "generated file or secret"
    if filename_lower.endswith(filename_suffixes):
        return "private machine configuration"

    # General path exemptions still work for generated files and soft output roots.
    if not is_forbidden_weight and _is_allowed(name, guard_cfg.get("allowed_paths", [])):
        return None

    if parts[0] in output_roots:
        return "runtime/build output root"
    if path.name in filenames or path.name.startswith(".coverage."):
        return "generated file or secret"
    if suffix in suffixes:
        if is_forbidden_weight and name in weight_exact:
            return None
        return "generated file, secret or model weight"
    return None


def _case_collisions(paths: list[str]) -> list[tuple[str, str]]:
    spellings: dict[str, str] = {}
    collisions: dict[str, str] = {}
    for path in paths:
        parent = ""
        for component in path.split("/"):
            prefix = parent + component
            # Keep the parent spelling so only siblings are compared.
            previous = spellings.setdefault(parent + component.casefold(), prefix)
            if previous != prefix:
                collisions[prefix] = previous
            parent = prefix + "/"
    return [
        (prefix, f"case-insensitive path collision with {previous!r}")
        for prefix, previous in collisions.items()
    ]


def check(root: Path = ROOT, *, staged: bool = False, worktree: bool = False) -> list[tuple[str, str]]:
    root = Path(root).resolve()
    policy_path = REPO_POLICY_REL
    try:
        with make_view(root, staged=staged, worktree=worktree) as view:
            policy_path = view.repo_policy_path()
            policy = view.load_json(policy_path, required=True)
            paths = view.list_paths()
    except RepoViewError as exc:
        return [(policy_path, str(exc))]

    guard_cfg = policy.get("content_guard")
    if not isinstance(guard_cfg, dict):
        return [(policy_path, f"Missing or invalid {policy_path}.content_guard object")]
    allowed_weight_exact, cfg_errors = _validate_weight_exemptions(
        list(guard_cfg.get("allowed_weight_paths", [])), policy_path
    )
    errors: list[tuple[str, str]] = list(cfg_errors)
    for name in paths:
        reason = forbidden_reason(name, guard_cfg, allowed_weight_exact=allowed_weight_exact)
        if reason:
            errors.append((name, reason))
    if guard_cfg.get("forbid_case_collisions") is True:
        errors.extend(_case_collisions(paths))
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--staged", action="store_true", help="Read policy from staged Git index.")
    parser.add_argument(
        "--worktree",
        action="store_true",
        help="Also check untracked, non-ignored files.",
    )
    args = parser.parse_args(argv)
    errors = check(args.root, staged=args.staged, worktree=args.worktree)
    for name, reason in errors:
        print(f"ERROR: {name}: {reason}")
    print(f"Repository content policy: {len(errors)} forbidden files")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
