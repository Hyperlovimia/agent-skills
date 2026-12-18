"""Shared read-only repository snapshot view for repository guards.

Supports four explicit views without mutating the working tree or Git index:
- ``staged``: reads file list and exact bytes from the Git index at creation.
- ``worktree``: reads tracked + untracked non-ignored files from disk.
- ``index``: reads tracked file list from Git index and bytes from disk.
- ``ref``: reads file list and exact bytes from a Git revision resolved at creation.

A missing file or blob returns ``None`` unless a strict read is requested.
Invalid snapshots and failed Git commands raise ``RepoViewError``.
``collect_changes`` reports file changes separately for each Git layer.
"""
from __future__ import annotations

from collections.abc import Collection
from contextlib import suppress
from dataclasses import dataclass, field
import json
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
from threading import Lock
from typing import Any
import weakref

HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
UNMERGED_INDEX = "Git index contains unmerged/conflicted entries; resolve conflicts before running guards"
REPO_POLICY_REL = "tools/ci/repo-policy.json"
ROOT_POLICY_REL = "repo-policy.json"


class RepoViewError(RuntimeError):
    """Raised when a requested Git snapshot, ref or policy cannot be read safely."""


def require_string_lists(config: dict, keys: tuple[str, ...], context: str) -> None:
    for key in keys:
        value = config.get(key, [])
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise RepoViewError(f"{context}.{key} must be an array of strings")


def normalize_rel(rel: str) -> str:
    return PurePosixPath(rel.replace("\\", "/")).as_posix()


def select_repo_policy(root: Path, snapshot_paths: Collection[str] | None = None) -> str:
    """Use the installed policy when present and allow a policy at the host root."""
    if snapshot_paths is None:
        for rel in (REPO_POLICY_REL, ROOT_POLICY_REL):
            path = root / rel
            if path.exists() or path.is_symlink():
                return rel
        return REPO_POLICY_REL
    if REPO_POLICY_REL not in snapshot_paths and ROOT_POLICY_REL in snapshot_paths:
        return ROOT_POLICY_REL
    return REPO_POLICY_REL


def _parse_json_object(raw: bytes, rel: str, mode: str) -> dict[str, Any]:
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        raise RepoViewError(f"Malformed JSON in {rel} ({mode} view): {exc}") from exc
    if not isinstance(data, dict):
        raise RepoViewError(f"Expected JSON object in {rel} ({mode} view)")
    return data


def load_disk_json(
    root: Path, rel: str, *, required: bool = False, mode: str = "worktree",
) -> dict[str, Any]:
    """Read an object from disk for worktree checks and maintenance commands."""
    path = root / normalize_rel(rel)
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            raise RepoViewError(f"Expected a regular JSON file at {rel} ({mode} view)")
        raw = path.read_bytes()
    except FileNotFoundError as exc:
        if required or path.is_symlink():
            raise RepoViewError(f"Required JSON file missing in {mode} view: {rel}") from exc
        return {}
    except OSError as exc:
        raise RepoViewError(f"Unable to read {rel} ({mode} view): {exc}") from exc
    return _parse_json_object(raw, rel, mode)


def _run_git(root: Path, args: list[str]) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.quotepath=false", *args],
            cwd=root,
            capture_output=True,
        )
    except OSError as exc:
        raise RepoViewError(f"failed to invoke git: {exc}") from exc


def assert_git_repo(root: Path) -> None:
    res = _run_git(root, ["rev-parse", "--is-inside-work-tree"])
    if res.returncode != 0 or res.stdout.decode("utf-8", errors="replace").strip().lower() != "true":
        err = res.stderr.decode("utf-8", errors="replace").strip()
        raise RepoViewError(f"not a valid Git working tree: {root}{f' ({err})' if err else ''}")


def _ref_genuinely_absent(root: Path, ref_name: str) -> tuple[bool, str]:
    """Return ``(True, '')`` ONLY when ``ref_name`` is confirmed absent (unborn branch).

    Uses ``git show-ref --exists <ref>`` (exit 2 = absent, exit 0 = exists even if
    dangling/corrupt) and falls back safely if ``--exists`` is unsupported.
    """
    exists = _run_git(root, ["show-ref", "--exists", ref_name])
    if exists.returncode == 2:
        return True, ""
    if exists.returncode == 0:
        return False, f"ref '{ref_name}' exists but points to an unreadable/corrupt commit"
    # Fallback for Git < 2.43 that lacks --exists
    err_txt = exists.stderr.decode("utf-8", errors="replace").strip()
    if "unknown option" in err_txt.lower() or "usage:" in err_txt.lower():
        gd = _run_git(root, ["rev-parse", "--git-path", ref_name])
        if gd.returncode == 0:
            ref_file = Path(gd.stdout.decode("utf-8", errors="replace").strip())
            if not ref_file.is_absolute():
                ref_file = (root / ref_file).resolve()
            if ref_file.exists():
                return False, f"ref file '{ref_name}' exists but HEAD commit is corrupt"
            verify = _run_git(root, ["show-ref", "--verify", "--quiet", ref_name])
            if verify.returncode != 0 and not verify.stderr.strip():
                return True, ""
    return False, err_txt or f"unable to verify ref '{ref_name}' (exit={exists.returncode})"


def _head_commit(root: Path) -> str | None:
    res = _run_git(root, ["rev-parse", "--verify", "--quiet", "HEAD^{commit}"])
    if res.returncode == 0:
        return res.stdout.decode("ascii").strip()
    # Confirm this is genuinely an unborn branch (HEAD points to a ref confirmed ABSENT),
    # NOT an existing branch whose commit object is missing/corrupt.
    sym = _run_git(root, ["symbolic-ref", "--quiet", "HEAD"])
    if sym.returncode == 0 and sym.stdout.strip():
        ref_name = sym.stdout.decode("utf-8", errors="replace").strip()
        absent, reason = _ref_genuinely_absent(root, ref_name)
        if absent:
            return None
        err = res.stderr.decode("utf-8", errors="replace").strip() or reason
        raise RepoViewError(
            f"Git branch ref '{ref_name}' in {root} is corrupt or unreadable: {err}"
        )
    err = res.stderr.decode("utf-8", errors="replace").strip() or sym.stderr.decode("utf-8", errors="replace").strip()
    raise RepoViewError(f"cannot determine Git HEAD state in {root}{f': {err}' if err else ''}")


def has_commits(root: Path) -> bool:
    assert_git_repo(root)
    return _head_commit(root) is not None


def _resolve_commit(root: Path, ref: str) -> str:
    res = _run_git(root, ["rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}"])
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace").strip()
        raise RepoViewError(f"invalid or unavailable Git ref '{ref}'{f': {err}' if err else ''}")
    return res.stdout.decode("ascii").strip()


def resolve_commit(root: Path, ref: str) -> str:
    assert_git_repo(root)
    return _resolve_commit(root, ref)


def assert_no_unmerged_index(root: Path) -> None:
    res = _run_git(root, ["ls-files", "-z", "--unmerged"])
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace").strip()
        raise RepoViewError(f"git ls-files --unmerged failed: {err}")
    if res.stdout:
        raise RepoViewError(UNMERGED_INDEX)


def _snapshot_objects(root: Path, commit: str | None) -> dict[str, bytes]:
    if commit is None:
        args = ["ls-files", "--stage", "-z"]
    else:
        args = ["ls-tree", "-r", "-z", commit]
    res = _run_git(root, args)
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace").strip()
        raise RepoViewError(f"git {args[0]} failed: {err}")

    objects: dict[str, bytes] = {}
    for record in res.stdout.split(b"\0"):
        if not record:
            continue
        metadata, sep, path = record.partition(b"\t")
        fields = metadata.split()
        if not sep or not path or len(fields) != 3:
            raise RepoViewError(f"unexpected record from git {args[0]}")
        if commit is None:
            _, oid, stage = fields
            if stage != b"0":
                raise RepoViewError(UNMERGED_INDEX)
        else:
            _, _, oid = fields
        # Keep Git's path verbatim, including characters with special meanings in revisions.
        objects[path.decode("utf-8", errors="surrogateescape")] = oid
    return objects


@dataclass(frozen=True)
class FileChange:
    """Git status and verbatim repository-relative paths.

    ``status`` is the single-letter Git code, or ``?`` for an untracked path.
    ``path`` is the affected path or the rename/copy destination. ``old_path``
    is the rename/copy source. ``new_mode`` is the Git mode on the target
    side, when available; a deletion has no target mode.
    """

    status: str
    path: str
    old_path: str | None = None
    new_mode: str | None = None


@dataclass(frozen=True)
class RepoChanges:
    committed: tuple[FileChange, ...] = ()
    staged: tuple[FileChange, ...] = ()
    unstaged: tuple[FileChange, ...] = ()
    untracked: tuple[FileChange, ...] = ()

    def affected_paths(self) -> set[str]:
        """Include deleted paths and both sides of a rename or copy."""
        return {
            path
            for group in (self.committed, self.staged, self.unstaged, self.untracked)
            for change in group
            for path in (change.path, change.old_path)
            if path is not None
        }


def _diff_file_changes(root: Path, revisions: list[str]) -> tuple[FileChange, ...]:
    res = _run_git(
        root,
        [
            "diff", "--raw", "-z", "--no-relative", "--no-ext-diff", "--no-textconv",
            "--find-renames", "--find-copies", "--ita-invisible-in-index", *revisions, "--",
        ],
    )
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace").strip()
        raise RepoViewError(f"git diff {' '.join(revisions)} failed: {err}")
    if not res.stdout:
        return ()
    if not res.stdout.endswith(b"\0"):
        raise RepoViewError("unterminated record from git diff --raw")

    tokens = iter(res.stdout[:-1].split(b"\0"))
    changes = []
    for header in tokens:
        fields = header.split()
        path = next(tokens, b"")
        if not header.startswith(b":") or len(fields) != 5 or not path:
            raise RepoViewError("unexpected record from git diff --raw")
        _, mode, _, _, status = fields
        old_path = None
        status_code = status[:1].decode("ascii")
        if status_code in {"R", "C"}:
            old_path = path.decode("utf-8", errors="surrogateescape")
            path = next(tokens, b"")
            if not path:
                raise RepoViewError("missing rename/copy destination from git diff --raw")
        changes.append(FileChange(
            status_code, path.decode("utf-8", errors="surrogateescape"), old_path,
            None if mode == b"000000" else mode.decode("ascii"),
        ))
    return tuple(changes)


def _index_changes(root: Path, head_commit: str | None) -> tuple[FileChange, ...]:
    # Without HEAD, Git compares the index with the empty tree.
    return _diff_file_changes(root, ["--cached", head_commit] if head_commit else ["--cached"])


def staged_changes(root: Path) -> tuple[FileChange, ...]:
    """Read HEAD-to-index changes without inspecting unstaged or untracked paths."""
    assert_git_repo(root)
    return _index_changes(root, _head_commit(root))


def collect_changes(root: Path, *, base: str | None = None, head: str | None = None) -> RepoChanges:
    """Collect changes at the repository root.

    With ``head``, return only the merge-base(base, head) to head diff.
    Otherwise the committed layer compares an optional base with HEAD,
    the staged layer compares HEAD with the index, and the unstaged layer
    compares the index with the working tree. An unborn HEAD is empty.
    The untracked layer contains non-ignored paths and uses status ``?``.
    """
    assert_git_repo(root)
    base_commit = _resolve_commit(root, base) if base is not None else None
    if head is not None:
        if base_commit is None:
            raise RepoViewError("a base Git ref is required with a head ref")
        head_commit = _resolve_commit(root, head)
        return RepoChanges(committed=_diff_file_changes(root, [f"{base_commit}...{head_commit}"]))

    head_commit = _head_commit(root)
    committed: tuple[FileChange, ...] = ()
    if base_commit is not None:
        if head_commit is None:
            committed = tuple(FileChange("D", path) for path in _snapshot_objects(root, base_commit))
        elif base_commit != head_commit:
            committed = _diff_file_changes(root, [base_commit, head_commit])

    staged = _index_changes(root, head_commit)
    unstaged = _diff_file_changes(root, [])
    res = _run_git(root, ["ls-files", "-z", "--others", "--exclude-standard"])
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace").strip()
        raise RepoViewError(f"git ls-files --others failed: {err}")
    untracked = tuple(
        FileChange("?", path.decode("utf-8", errors="surrogateescape"))
        for path in res.stdout.split(b"\0")
        if path
    )
    return RepoChanges(committed, staged, unstaged, untracked)


def _reap_batch(process: subprocess.Popen[bytes]) -> None:
    assert process.stdin is not None and process.stdout is not None
    try:
        with suppress(OSError):
            process.stdin.close()
        process.stdout.close()
    finally:
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


class _BlobBatch:
    """Read exact object payloads over a single binary Git pipe per view."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._lock = Lock()
        self._process: subprocess.Popen[bytes] | None = None
        self._reap: weakref.finalize | None = None

    def _close(self) -> None:
        reap = self._reap
        self._reap = None
        self._process = None
        if reap is not None:
            reap()

    def close(self) -> None:
        with self._lock:
            self._close()

    def read(self, oid: bytes) -> bytes | None:
        with self._lock:
            if self._process is None:
                try:
                    self._process = subprocess.Popen(
                        ["git", "cat-file", "--batch"],
                        cwd=self.root,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                    )
                except OSError as exc:
                    raise RepoViewError(f"failed to invoke git cat-file --batch: {exc}") from exc
                self._reap = weakref.finalize(self, _reap_batch, self._process)

            stdin, stdout = self._process.stdin, self._process.stdout
            assert stdin is not None and stdout is not None
            try:
                status = self._process.poll()
                if status is not None:
                    raise RepoViewError(f"git cat-file --batch exited unexpectedly ({status})")
                # Sending the object ID keeps the line protocol independent of the file name.
                stdin.write(oid + b"\n")
                stdin.flush()
                header = stdout.readline()
                if header == oid + b" missing\n":
                    return None
                fields = header.split()
                if len(fields) != 3 or fields[0] != oid or not fields[2].isdigit():
                    raise RepoViewError(f"invalid git cat-file response for {oid.decode('ascii')}: {header!r}")
                size = int(fields[2])
                payload = stdout.read(size)
                if len(payload) != size or stdout.read(1) != b"\n":
                    raise RepoViewError(f"truncated git cat-file payload for {oid.decode('ascii')}")
                return payload if fields[1] == b"blob" else None
            except BaseException as exc:
                # An interrupted exchange leaves the stream out of sync for the next read.
                self._close()
                if isinstance(exc, OSError):
                    raise RepoViewError(f"git cat-file --batch failed: {exc}") from exc
                raise


@dataclass(frozen=True)
class RepoView:
    root: Path
    mode: str  # "staged" | "worktree" | "index" | "ref"
    ref: str | None = None
    _commit: str | None = field(init=False, default=None, repr=False, compare=False)
    _objects: dict[str, bytes] | None = field(init=False, default=None, repr=False, compare=False)
    _batch: _BlobBatch | None = field(init=False, default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.mode not in {"staged", "worktree", "index", "ref"}:
            raise ValueError(f"Unsupported RepoView mode: {self.mode}")
        if self.mode == "ref":
            if not self.ref:
                raise RepoViewError("RepoView(mode='ref') requires an explicit Git ref")
            commit = resolve_commit(self.root, self.ref)
        else:
            assert_git_repo(self.root)
            commit = None
        if self.mode in {"staged", "ref"}:
            object.__setattr__(self, "_commit", commit)
            object.__setattr__(self, "_objects", _snapshot_objects(self.root, commit))
            object.__setattr__(self, "_batch", _BlobBatch(self.root))

    def __enter__(self) -> RepoView:
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()

    def close(self) -> None:
        """Release the batch process. A subsequent read can reopen it for the same snapshot."""
        if self._batch is not None:
            self._batch.close()

    def list_paths(self) -> list[str]:
        if self._objects is not None:
            return sorted(self._objects)

        args = ["ls-files", "-z", "--cached"]
        if self.mode == "worktree":
            args += ["--others", "--exclude-standard"]
        res = _run_git(self.root, args)
        if res.returncode != 0:
            err = res.stderr.decode("utf-8", errors="replace").strip()
            raise RepoViewError(f"git ls-files failed: {err}")
        raw_paths = res.stdout.decode("utf-8", errors="replace").split("\0")
        paths: set[str] = set()
        for p in raw_paths:
            if not p:
                continue
            norm = normalize_rel(p)
            if self.mode == "worktree" and not (self.root / norm).exists():
                continue
            paths.add(norm)
        return sorted(paths)

    def omitted_worktree_paths(self) -> set[str]:
        """Find absent files explicitly marked skip-worktree by Git."""
        res = _run_git(self.root, ["ls-files", "--cached", "-t", "-z"])
        if res.returncode != 0:
            err = res.stderr.decode("utf-8", errors="replace").strip()
            raise RepoViewError(f"git ls-files -t failed: {err}")
        skipped = {
            normalize_rel(record[2:].decode("utf-8", errors="surrogateescape"))
            for record in res.stdout.split(b"\0") if record.startswith(b"S ")
        }
        return {rel for rel in skipped if not (self.root / rel).exists()}

    def read_bytes(self, rel: str, *, strict_git: bool = False) -> bytes | None:
        norm = normalize_rel(rel)
        if self._objects is not None:
            assert self._batch is not None
            oid = self._objects.get(rel, self._objects.get(norm))
            raw = self._batch.read(oid) if oid is not None else None
            if raw is None and strict_git:
                kind = "staged" if self.mode == "staged" else "Git"
                prefix = self.ref or ""
                raise RepoViewError(f"failed to read {kind} object '{prefix}:{rel}': missing or not a blob")
            return raw
        disk = self.root / norm
        if disk.is_file():
            return disk.read_bytes()
        if strict_git:
            raise RepoViewError(f"expected file missing on disk: {norm}")
        return None

    def read_text(self, rel: str, *, strict_git: bool = False) -> str | None:
        raw = self.read_bytes(rel, strict_git=strict_git)
        if raw is None:
            return None
        return raw.decode("utf-8-sig", errors="replace")

    def repo_policy_path(self) -> str:
        return select_repo_policy(self.root, self._objects)

    def load_json(self, rel: str, *, required: bool = False) -> dict[str, Any]:
        if self._objects is None:
            return load_disk_json(self.root, rel, required=required, mode=self.mode)
        in_snapshot = rel in self._objects or normalize_rel(rel) in self._objects
        raw = self.read_bytes(rel, strict_git=in_snapshot)
        if raw is None:
            if required:
                raise RepoViewError(f"Required JSON file missing in {self.mode} view: {rel}")
            return {}
        return _parse_json_object(raw, rel, self.mode)


def make_view(
    root: Path,
    *,
    staged: bool = False,
    worktree: bool = False,
    ref: str | None = None,
) -> RepoView:
    root = Path(root).resolve()
    if staged and worktree:
        raise RepoViewError("--staged and --worktree are mutually exclusive snapshot views")
    if ref:
        return RepoView(root, mode="ref", ref=ref)
    if staged:
        return RepoView(root, mode="staged")
    if worktree:
        return RepoView(root, mode="worktree")
    return RepoView(root, mode="index")


def open_baseline_view(
    root: Path,
    *,
    staged: bool = False,
    base: str | None = None,
) -> tuple[RepoView | None, str]:
    """Resolve the trusted Git baseline view for append-only seal verification.

    - Explicit ``base`` MUST resolve to a valid commit (raises ``RepoViewError`` otherwise).
    - Without explicit ``base``: returns ``ref='HEAD'`` when commits exist, or
      ``(None, 'unborn')`` ONLY when the repository has 0 commits.
    """
    root = Path(root).resolve()
    if base:
        resolved = resolve_commit(root, base)
        return RepoView(root, mode="ref", ref=resolved), f"base:{base}"
    if has_commits(root):
        resolved = resolve_commit(root, "HEAD")
        return RepoView(root, mode="ref", ref=resolved), "HEAD"
    return None, "unborn"


def diff_changed_paths(view: RepoView, *, base: str | None, head: str | None) -> set[str]:
    """Select whole changed paths using the same index or ref blobs the guard reads."""
    if view.mode == "staged":
        previous, _ = open_baseline_view(view.root)
        before = previous._objects if previous is not None else {}
        after = view._objects
    elif base and head:
        base_commit = resolve_commit(view.root, base)
        head_commit = view._commit or resolve_commit(view.root, head)
        res = _run_git(view.root, ["merge-base", base_commit, head_commit])
        if res.returncode != 0 or not res.stdout.strip():
            err = res.stderr.decode("utf-8", errors="replace").strip()
            raise RepoViewError(f"cannot find a Git merge base for {base!r} and {head!r}{f': {err}' if err else ''}")
        before = _snapshot_objects(view.root, res.stdout.decode("ascii").strip())
        after = view._objects if view._objects is not None else _snapshot_objects(view.root, head_commit)
    else:
        return set()

    assert before is not None and after is not None
    return {path for path, oid in after.items() if oid != before.get(path)}


def diff_changed_lines(
    root: Path,
    *,
    staged: bool = False,
    base: str | None = None,
    head: str | None = None,
    pathspec: str = "*.md",
) -> tuple[dict[str, set[int]], set[str]]:
    """Return ``(changed_lines_by_file, newly_added_files)`` for incremental hygiene checks."""
    assert_git_repo(root)
    if staged:
        diff_args = ["--cached"]
    elif base and head:
        resolve_commit(root, base)
        resolve_commit(root, head)
        diff_args = [f"{base}...{head}"]
    else:
        return {}, set()

    added_res = _run_git(
        root,
        ["diff", "--name-only", "-z", "--diff-filter=A", *diff_args, "--", pathspec],
    )
    if added_res.returncode != 0:
        err = added_res.stderr.decode("utf-8", errors="replace").strip()
        raise RepoViewError(f"git diff --diff-filter=A failed: {err}")
    added = {
        normalize_rel(p)
        for p in added_res.stdout.decode("utf-8", errors="replace").split("\0")
        if p
    }

    res = _run_git(
        root,
        ["diff", "-U0", "--no-color", *diff_args, "--", pathspec],
    )
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace").strip()
        raise RepoViewError(f"git diff -U0 failed: {err}")

    changed: dict[str, set[int]] = {}
    current_file: str | None = None
    for line in res.stdout.decode("utf-8", errors="replace").splitlines():
        if line.startswith("+++ b/"):
            current_file = normalize_rel(line[6:].strip())
            changed.setdefault(current_file, set())
        elif current_file and line.startswith("@@ "):
            m = HUNK_RE.match(line)
            if m:
                start = int(m.group(1))
                count = int(m.group(2)) if m.group(2) is not None else 1
                for ln in range(start, start + count):
                    changed[current_file].add(ln)
    return changed, added
