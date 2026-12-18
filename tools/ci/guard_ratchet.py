"""Count exact, reviewed findings and atomically remove unused allowances."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import stat

from repo_view import RepoView, RepoViewError


SCHEMA = "guard-baseline/1"


@dataclass(frozen=True, order=True)
class FindingKey:
    path: str
    rule: str
    fingerprint: str


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key {key!r}")
        result[key] = value
    return result


def _read_allowances(raw: bytes) -> dict[FindingKey, int]:
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_object)
    if not isinstance(data, dict) or set(data) != {"schema", "entries"} or data["schema"] != SCHEMA:
        raise ValueError(f"expected schema {SCHEMA!r} and an entries array")
    if not isinstance(data["entries"], list):
        raise ValueError("entries must be an array")

    allowances: dict[FindingKey, int] = {}
    for index, entry in enumerate(data["entries"], 1):
        if not isinstance(entry, dict) or set(entry) != {"path", "rule", "fingerprint", "count"}:
            raise ValueError(f"entry {index} must contain path, rule, fingerprint and count")
        path, rule, fingerprint, count = (entry[name] for name in ("path", "rule", "fingerprint", "count"))
        if (
            not isinstance(path, str)
            or path in {"", "."}
            or "\\" in path
            or "\x00" in path
            or PureWindowsPath(path).drive
            or PurePosixPath(path).is_absolute()
            or ".." in PurePosixPath(path).parts
            or PurePosixPath(path).as_posix() != path
        ):
            raise ValueError(f"entry {index} needs a canonical repository-relative path")
        if not isinstance(rule, str) or not re.fullmatch(r"[a-z][a-z0-9_-]*(?:/[a-z][a-z0-9_-]*)?", rule):
            raise ValueError(f"entry {index} has an invalid rule identifier")
        if not isinstance(fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
            raise ValueError(f"entry {index} fingerprint must be a lowercase SHA-256 digest")
        if type(count) is not int or count <= 0:
            raise ValueError(f"entry {index} count must be a positive integer")
        key = FindingKey(path, rule, fingerprint)
        if key in allowances:
            raise ValueError(f"entry {index} duplicates an earlier path, rule and fingerprint")
        allowances[key] = count
    return allowances


def _replace_baseline(path: Path, expected: bytes, content: bytes) -> None:
    """Use a same-directory lock file as the atomic replacement, like the Git index."""
    if path.resolve() != path:
        raise RepoViewError(f"cannot prune a redirected baseline path: {path}")
    lock = path.with_name(f".{path.name}.lock")
    try:
        output = lock.open("xb")
    except FileExistsError as exc:
        raise RepoViewError(f"baseline is already locked for pruning: {lock}") from exc
    try:
        with output:
            if path.read_bytes() != expected:
                raise RepoViewError(f"baseline changed during pruning: {path}; rerun the check")
            output.write(content)
            output.flush()
            if os.name != "nt":
                os.fchmod(output.fileno(), stat.S_IMODE(path.stat().st_mode))
            os.fsync(output.fileno())
        if path.resolve() != path or path.read_bytes() != expected:
            raise RepoViewError(f"baseline changed during pruning: {path}; rerun the check")
        os.replace(lock, path)
    except BaseException:
        lock.unlink(missing_ok=True)
        raise


@dataclass
class GuardRatchet:
    path: str
    raw: bytes
    allowances: dict[FindingKey, int]
    observed: Counter[FindingKey] = field(default_factory=Counter, init=False)

    @classmethod
    def load(cls, view: RepoView, path: str, paths: list[str]) -> GuardRatchet | None:
        if path not in paths:
            return None
        raw = view.read_bytes(path, strict_git=view.mode != "index")
        if raw is None:
            return None
        try:
            return cls(path, raw, _read_allowances(raw))
        except (ValueError, RecursionError) as exc:
            raise RepoViewError(f"Invalid {path} ({view.mode} view): {exc}") from exc

    def record(self, path: str, rule: str, content: object, message: str, errors: list[str]) -> None:
        normalized = json.dumps(content, sort_keys=True, separators=(",", ":"))
        key = FindingKey(path, rule, hashlib.sha256(normalized.encode("ascii")).hexdigest())
        self.observed[key] += 1
        observed = self.observed[key]
        allowed = self.allowances.get(key, 0)
        if observed > allowed:
            errors.append(
                f"{message} [baseline path={path!r}, rule={rule}, fingerprint={key.fingerprint}, "
                f"observed={observed}, allowed={allowed}]"
            )

    def finish(
        self,
        view: RepoView,
        errors: list[str],
        warnings: list[str] | None,
        *,
        strict: bool,
        prune: bool,
        unscanned: set[str],
    ) -> None:
        stale = [
            key for key, allowed in sorted(self.allowances.items())
            if key.path not in unscanned and self.observed[key] < allowed
        ]
        if stale and view.mode == "worktree":
            omitted = view.omitted_worktree_paths()
            stale = [key for key in stale if key.path not in omitted]
        if not stale:
            return
        if prune and not errors:
            if view.mode != "worktree" or unscanned:
                raise RepoViewError("--prune requires a complete worktree scan")
            stale_keys = set(stale)
            entries = []
            for key, allowed in sorted(self.allowances.items()):
                count = self.observed[key] if key in stale_keys else allowed
                if count:
                    entries.append({"path": key.path, "rule": key.rule, "fingerprint": key.fingerprint, "count": count})
            payload = json.dumps({"schema": SCHEMA, "entries": entries}, indent=2) + "\n"
            _replace_baseline(view.root / self.path, self.raw, payload.encode("utf-8"))
            return

        messages = [
            f"{self.path}: stale allowance for {key.path} [{key.rule}] {key.fingerprint} "
            f"(observed={self.observed[key]}, allowed={self.allowances[key]})"
            for key in stale
        ]
        if strict:
            errors.extend(messages)
        elif warnings is not None:
            warnings.extend(messages)
