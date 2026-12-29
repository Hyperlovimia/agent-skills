#!/usr/bin/env python3
"""Manage and clean up t3-secretary private index files."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import sys

DEFAULT_INDICES_DIR = Path.home() / ".agents" / "skills" / "t3-secretary" / "indices"
TERMINAL_STATUSES = {
    "已完成",
    "已终止",
    "已取消",
    "completed",
    "terminated",
    "done",
    "cancelled",
    "canceled",
}
EMPTY_TODO_PLACEHOLDERS = {"暂无", "（暂无）", "(暂无)", "无", "（无）", "(无)", "none", "n/a", "-"}
UNCHECKED_BOX_RE = re.compile(r"^(?:[-*+]|\d+[.)])\s*\[\s\]\s*(.*)$")
CHECKED_BOX_RE = re.compile(r"^(?:[-*+]|\d+[.)])\s*\[[xX]\]\s*")
PLAIN_BULLET_RE = re.compile(r"^(?:[-*+]|\d+[.)])\s+(.*)$")
HEADING_RE = re.compile(r"^#{2,6}\s+(.*)$")
STATUS_HEADER_NAMES = {"状态", "任务状态", "status", "state"}
ID_HEADER_NAMES = {"代号", "任务代号", "id", "code"}


@dataclass
class IndexEntry:
    path: Path
    thread_id: str
    status: str
    updated_at: datetime
    total_pms: int
    active_pms: int
    open_todos: int

    @property
    def is_completed(self) -> bool:
        return (
            self.active_pms == 0
            and self.open_todos == 0
            and (self.total_pms > 0 or self.status.lower() == "completed")
        )


def resolve_indices_dir(custom_dir: str | None) -> Path:
    if custom_dir:
        return Path(custom_dir).expanduser().resolve()
    return DEFAULT_INDICES_DIR.resolve()


def parse_frontmatter(text: str) -> dict[str, str]:
    match = re.match(r"^---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)", text, re.DOTALL)
    if not match:
        return {}
    meta: dict[str, str] = {}
    for line in match.group(1).splitlines():
        line = re.sub(r"\s+#.*$", "", line).strip()
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        meta[key.strip()] = val.strip().strip("'\"")
    return meta


def _strip_md_decor(raw: str) -> str:
    return raw.strip().strip("`*_~").strip()


def _normalize_status_cell(raw: str) -> str:
    text = _strip_md_decor(raw)
    text = re.sub(r"^[\s✅✔☑❌✖🚫⏹•·\-]+", "", text).strip()
    text = re.sub(r"[（(][^）)]*[）)]\s*$", "", text).strip()
    return _strip_md_decor(text)


def _is_placeholder(body: str) -> bool:
    return not body or body.lower() in EMPTY_TODO_PLACEHOLDERS


def parse_index(path: Path) -> IndexEntry:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    meta = parse_frontmatter(text)
    thread_id = meta.get("secretary_thread_id") or path.stem
    status = meta.get("status", "active")
    updated_at = datetime.fromtimestamp(path.stat().st_mtime).astimezone()

    open_todos = 0
    total_pms = 0
    active_pms = 0
    section = ""
    in_fence = False
    status_col = 2
    in_ledger_table = False

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue

        heading = HEADING_RE.match(stripped)
        if heading:
            section = heading.group(1).strip()
            in_ledger_table = False
            status_col = 2
            continue

        if "台账" in section and stripped.startswith("|"):
            cells = [c.strip() for c in re.split(r"(?<!\\)\|", stripped.strip("|"))]
            if len(cells) < 3 or all(set(c) <= set("-: ") for c in cells):
                continue
            norm_cells = [_strip_md_decor(c) for c in cells]
            if not in_ledger_table and (
                norm_cells[0].lower() in ID_HEADER_NAMES
                or any(c.lower() in STATUS_HEADER_NAMES for c in norm_cells)
            ):
                for idx, col in enumerate(norm_cells):
                    if col.lower() in STATUS_HEADER_NAMES:
                        status_col = idx
                        break
                in_ledger_table = True
                continue
            in_ledger_table = True
            total_pms += 1
            raw_status = cells[status_col] if status_col < len(cells) else ""
            norm = _normalize_status_cell(raw_status)
            if norm.lower() not in TERMINAL_STATUSES and norm not in TERMINAL_STATUSES:
                active_pms += 1
            continue

        # Any unchecked checkbox anywhere outside code fences & ledger counts as open todo
        unchecked = UNCHECKED_BOX_RE.match(stripped)
        if unchecked:
            if not _is_placeholder(unchecked.group(1).strip()):
                open_todos += 1
            continue
        if CHECKED_BOX_RE.match(stripped):
            continue

        # In todo/decision/cleanup sections, top-level (non-indented) plain bullets also count
        is_todo_section = any(kw in section for kw in ("待办", "拍板", "清理"))
        is_top_level = not raw_line.startswith((" ", "\t"))
        if is_todo_section and is_top_level:
            plain = PLAIN_BULLET_RE.match(stripped)
            if plain and not _is_placeholder(plain.group(1).strip()):
                open_todos += 1

    return IndexEntry(path, thread_id, status, updated_at, total_pms, active_pms, open_todos)


def load_entries(directory: Path) -> list[IndexEntry]:
    if not directory.is_dir():
        return []
    return [parse_index(md) for md in sorted(directory.glob("*.md"))]


def format_list(entries: list[IndexEntry], directory: Path) -> str:
    if not entries:
        return f"暂无秘书索引文件（扫描目录：{directory}）"
    lines = ["THREAD_ID | STATE | PMS(ACTIVE/TOTAL) | OPEN_TODOS | UPDATED_AT | PATH"]
    for e in entries:
        state = "completed" if e.is_completed else "active"
        ts = e.updated_at.strftime("%Y-%m-%d %H:%M")
        lines.append(
            f"{e.thread_id} | {state} | {e.active_pms}/{e.total_pms} | {e.open_todos} | {ts} | {e.path}"
        )
    return "\n".join(lines)


def select_targets(
    entries: list[IndexEntry],
    *,
    delete_all: bool,
    thread_ids: list[str],
    completed_only: bool,
    older_than_days: float | None,
    now_utc: datetime | None = None,
) -> list[IndexEntry]:
    if delete_all:
        return list(entries)
    selected = list(entries)
    if thread_ids:
        wanted = set(thread_ids)
        selected = [e for e in selected if e.thread_id in wanted or e.path.stem in wanted]
    if completed_only:
        selected = [e for e in selected if e.is_completed]
    if older_than_days is not None:
        cutoff = (now_utc or datetime.now(timezone.utc)) - timedelta(days=older_than_days)
        selected = [e for e in selected if e.updated_at.astimezone(timezone.utc) < cutoff]
    return selected


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=stream.errors)

    parser = argparse.ArgumentParser(description="列出或清理 t3-secretary 秘书私有 TODO 索引文件。")
    parser.add_argument("--indices-dir", help="自定义索引目录（默认 ~/.agents/skills/t3-secretary/indices）")
    parser.add_argument("--list", action="store_true", help="列出所有秘书索引文件（默认行为）")
    parser.add_argument("--thread-id", action="append", default=[], help="按秘书 threadId 精确筛选删除（可重复指定）")
    parser.add_argument("--completed", action="store_true", help="仅筛选已终结的索引文件（可与其他条件取交集）")
    parser.add_argument("--older-than", type=float, metavar="DAYS", help="仅筛选超过指定天数（>0）未修改的索引文件")
    parser.add_argument("--all", action="store_true", help="删除全部索引文件（不可与其他筛选参数混用；需 --yes 或交互确认）")
    parser.add_argument("--dry-run", action="store_true", help="仅预览拟删除文件，不实际删除")
    parser.add_argument("--yes", "-y", action="store_true", help="跳过删除活跃索引或 --all 的交互确认")
    args = parser.parse_args()

    if args.older_than is not None and args.older_than <= 0:
        parser.error("--older-than 必须大于 0。")
    if args.all and (args.thread_id or args.completed or args.older_than is not None):
        parser.error("--all 不可与 --thread-id / --completed / --older-than 混用。")

    directory = resolve_indices_dir(args.indices_dir)
    entries = load_entries(directory)

    has_delete = bool(args.thread_id or args.completed or args.older_than is not None or args.all)
    if args.list or not has_delete:
        print(format_list(entries, directory))
        if not has_delete:
            return 0

    selected = select_targets(
        entries,
        delete_all=args.all,
        thread_ids=args.thread_id,
        completed_only=args.completed,
        older_than_days=args.older_than,
    )
    if not selected:
        print("没有匹配的索引文件需要清理。")
        return 0

    if args.dry_run:
        print(f"[dry-run] 将删除 {len(selected)} 个索引文件：")
        for e in selected:
            state = "completed" if e.is_completed else "active"
            print(f"  - {e.thread_id} [{state}]: {e.path}")
        return 0

    active_hits = [e for e in selected if not e.is_completed]
    needs_confirm = args.all or (bool(active_hits) and not args.thread_id)
    if needs_confirm and not args.yes:
        if not sys.stdin.isatty():
            print("错误：非交互环境下使用 --all 或删除未终结索引必须显式传入 --yes。", file=sys.stderr)
            return 1
        prompt = (
            f"确认删除 {len(selected)} 个索引文件（含 {len(active_hits)} 个活跃索引）？输入 yes 继续："
            if active_hits
            else f"确认删除全部 {len(selected)} 个索引文件？输入 yes 继续："
        )
        try:
            reply = input(prompt).strip().lower()
        except EOFError:
            print("已取消。", file=sys.stderr)
            return 1
        if reply != "yes":
            print("已取消。")
            return 1

    for e in selected:
        e.path.unlink(missing_ok=True)
        print(f"已删除：{e.thread_id} ({e.path})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
