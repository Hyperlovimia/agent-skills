"""Contracts for diagnostics supplied by installed repository modules."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
import runpy
from typing import Any

HOOKS_DIR = Path(__file__).resolve().parents[1] / "profile_hooks"


class ProfileExtensionError(ValueError):
    """An installed profile hook could not be loaded or run."""


@dataclass(frozen=True)
class DocumentTier:
    name: str
    prefixes: tuple[str, ...]
    omit_rules: tuple[str, ...] = ()
    governed_filenames: tuple[str, ...] = ()
    check_line: Callable[[str, str], tuple[str, str] | None] | None = None
    exclude_from_pattern_budget: bool = False


@dataclass
class CheckResult:
    name: str
    status: str  # "ok" | "info" | "warn" | "fail"
    summary: str
    details: dict[str, Any] = field(default_factory=dict)


def iter_hooks(hook: str, *args: object) -> Iterator[tuple[str, Any]]:
    """Run hooks beside the installed tools, independent of the inspected --root."""
    for path in sorted(HOOKS_DIR.glob("*.py")):
        if not path.is_file() or path.name.startswith((".", "_")):
            continue
        owner = f"{path.name}:{hook}"
        try:
            namespace = runpy.run_path(str(path))
            if hook in namespace:
                yield owner, namespace[hook](*args)
        except Exception as exc:
            raise ProfileExtensionError(f"Profile hook {owner} failed: {exc}") from exc


def legacy_document_tiers(hygiene: dict, policy: dict | None = None) -> tuple[DocumentTier, ...]:
    """Keep pre-extension prefix-only policies readable on the standalone base."""
    for key in ("experiment_record_prefixes", "paper_material_prefixes", "research_report_prefixes"):
        paths = hygiene.get(key, [])
        if not isinstance(paths, list) or not all(isinstance(path, str) for path in paths):
            raise ProfileExtensionError(f"docs_hygiene.{key} must be a list of strings")
    record_rules = ("commit_diary", "session_cot_leakage")
    record_prefixes = tuple(
        prefix.strip("/") + "/" for prefix in hygiene.get("experiment_record_prefixes", [])
    )
    records = (policy or {}).get("research_records", {})
    if not isinstance(records, dict):
        raise ProfileExtensionError("research_records must be an object")
    legacy_root = records.get("root")
    if legacy_root is not None and not isinstance(legacy_root, str):
        raise ProfileExtensionError("research_records.root must be a string")
    if legacy_root:
        record_prefixes += (legacy_root.strip("/") + "/",)
    return (
        DocumentTier(
            "experiment_record", record_prefixes, record_rules,
            governed_filenames=("README.md",), exclude_from_pattern_budget=True,
        ),
        DocumentTier(
            "paper_material", tuple(hygiene.get("paper_material_prefixes", [])), ("commit_diary",),
        ),
        DocumentTier(
            "research_report", tuple(hygiene.get("research_report_prefixes", [])), record_rules,
        ),
    )
