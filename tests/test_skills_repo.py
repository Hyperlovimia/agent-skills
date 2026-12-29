"""Regression tests for t3-secretary cleanup_indices.py and tools/validate_skills.py.

All temporary Skill fixtures are built exclusively inside tempfile.TemporaryDirectory()
so CC Switch never mis-scans test fixtures as installable Skills.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
CLEANUP_SCRIPT = REPO_ROOT / "t3-secretary" / "scripts" / "cleanup_indices.py"
VALIDATE_SCRIPT = REPO_ROOT / "tools" / "validate_skills.py"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


cleanup_mod = _load_module("cleanup_indices_under_test", CLEANUP_SCRIPT)


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class CleanupIndicesTests(unittest.TestCase):
    def test_default_dir_points_to_home_agents_skills(self) -> None:
        expected = (Path.home() / ".agents" / "skills" / "t3-secretary" / "indices").resolve()
        self.assertEqual(cleanup_mod.resolve_indices_dir(None), expected)

    def test_markdown_parsing_and_and_intersection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            old_ts = time.time() - 10 * 86400

            # 1. Fresh completed with BOM, escaped pipe, decorated header & emoji status
            f1 = d / "fresh-done.md"
            f1.write_bytes(
                (
                    "\ufeff---\nsecretary_thread_id: fresh-done\n---\n\n"
                    "## 秘书全局待办 / 待用户拍板\n- （暂无）\n\n"
                    "## 在管项目经理台账\n| **代号** | **任务简称** | **状态** |\n| :--- | :--- | :--- |\n"
                    "| P01 | a\\|b | ✅ **已完成**（待归档） |\n"
                ).encode("utf-8")
            )

            # 2. Active with stale frontmatter updated_at but fresh mtime
            f2 = d / "active-stale-fm.md"
            f2.write_text(
                "---\nsecretary_thread_id: active-stale-fm\nupdated_at: 2020-01-01T00:00:00\n---\n\n"
                "## 秘书全局待办 / 待用户拍板\n- [ ] 待拍板\n\n"
                "## 在管项目经理台账\n| 代号 | 任务简称 | 状态 |\n| :--- | :--- | :--- |\n"
                "| P01 | x | 进行中 |\n",
                encoding="utf-8",
            )

            # 3. Old completed with indented sub-note under checked item (must NOT count as open todo)
            f3 = d / "old-done.md"
            f3.write_text(
                "---\nsecretary_thread_id: old-done\n---\n\n"
                "## 秘书全局待办 / 待用户拍板\n- [x] 已确认\n  - 用户选了方案 B\n\n"
                "## 在管项目经理台账\n| 任务代号 | 简介 | 任务状态 |\n| :--- | :--- | :--- |\n"
                "| P01 | x | canceled |\n",
                encoding="utf-8",
            )
            os.utime(f3, (old_ts, old_ts))

            # 4. Star & ordered unchecked boxes under custom heading + fenced example ignored
            f4 = d / "star-todo.md"
            f4.write_text(
                "---\nsecretary_thread_id: star-todo\n---\n\n"
                "### 待结案清理\n* [ ] 清理 P01\n1. [ ] 确认 report.md\n"
                "```markdown\n- [ ] 代码块示例不计入\n```\n\n"
                "## 在管项目经理台账\n| 代号 | 任务简称 | 状态 |\n| :--- | :--- | :--- |\n"
                "| P01 | x | 已完成 |\n",
                encoding="utf-8",
            )
            os.utime(f4, (old_ts, old_ts))

            # 5. Old active index (status with parenthetical note must stay active)
            f5 = d / "old-active.md"
            f5.write_text(
                "---\nsecretary_thread_id: old-active\nstatus: completed\n---\n\n"
                "## 秘书全局待办 / 待用户拍板\n- （暂无）\n\n"
                "## 在管项目经理台账\n| 代号 | 任务简称 | 状态 |\n| :--- | :--- | :--- |\n"
                "| P01 | x | 进行中（已完成阶段1） |\n",
                encoding="utf-8",
            )
            os.utime(f5, (old_ts, old_ts))

            e1, e2, e3, e4, e5 = [cleanup_mod.parse_index(p) for p in (f1, f2, f3, f4, f5)]
            self.assertTrue(e1.is_completed)
            self.assertEqual((e1.total_pms, e1.active_pms, e1.open_todos), (1, 0, 0))
            self.assertFalse(e2.is_completed)
            self.assertTrue(e3.is_completed)
            self.assertEqual(e3.open_todos, 0)
            self.assertFalse(e4.is_completed)
            self.assertEqual(e4.open_todos, 2)
            self.assertFalse(e5.is_completed)
            self.assertEqual(e5.active_pms, 1)

            # --completed --older-than 7 must take AND intersection (only old-done)
            dry = subprocess.run(
                [sys.executable, "-B", str(CLEANUP_SCRIPT), "--indices-dir", str(d), "--completed", "--older-than", "7", "--dry-run"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=True,
            )
            self.assertIn("old-done", dry.stdout)
            for other in ("fresh-done", "active-stale-fm", "star-todo", "old-active"):
                self.assertNotIn(other, dry.stdout)

            # CLI diagnostics must stay UTF-8 even when Windows pipes default to GBK.
            r0 = subprocess.run(
                [sys.executable, "-B", str(CLEANUP_SCRIPT), "--indices-dir", str(d), "--older-than", "0"],
                capture_output=True,
                env={**os.environ, "PYTHONIOENCODING": "gbk"},
            )
            self.assertEqual(r0.returncode, 2)
            self.assertIn("--older-than 必须大于 0", r0.stderr.decode("utf-8"))

            # --all mixed with filter rejected with rc=2
            rmix = subprocess.run(
                [sys.executable, "-B", str(CLEANUP_SCRIPT), "--indices-dir", str(d), "--all", "--completed"],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(rmix.returncode, 2)
            self.assertIn("不可与", rmix.stderr)

            # Non-TTY deletion hitting active index without --yes must fail cleanly with rc=1
            ract = subprocess.run(
                [sys.executable, "-B", str(CLEANUP_SCRIPT), "--indices-dir", str(d), "--older-than", "7"],
                input="",
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(ract.returncode, 1)
            self.assertIn("非交互环境", ract.stderr)
            self.assertNotIn("Traceback", ract.stderr)
            self.assertTrue(f5.exists())


class ValidateSkillsTests(unittest.TestCase):
    def _init_temp_repo(self, root: Path) -> None:
        _git(root, "init", "-q")
        _git(root, "config", "user.name", "Test")
        _git(root, "config", "user.email", "test@example.com")

    def _run_validator(self, root: Path, mode_flag: str = "--worktree") -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", str(VALIDATE_SCRIPT), "--root", str(root), mode_flag],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_valid_repo_passes_and_catches_contract_violations(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._init_temp_repo(root)

            # Valid explicit skill
            (root / "demo" / "agents").mkdir(parents=True)
            (root / "demo" / "SKILL.md").write_text(
                "---\nname: demo\ndescription: Short precise description.\ndisable-model-invocation: true\n---\n\nBody.\n",
                encoding="utf-8",
            )
            (root / "demo" / "agents" / "openai.yaml").write_text(
                'interface:\n  display_name: "Demo"\n  short_description: "Valid short description between 25 and 64 chars"\n\n'
                "policy:\n  allow_implicit_invocation: false\n",
                encoding="utf-8",
            )
            # Valid matching shared AGENTS sections
            shared = "## 多会话与 Git worktree\n\n- rule A\n\n## 写作与清理习惯\n\n- rule B\n"
            for rel in ("prompts/gemini/AGENTS.md", "prompts/codex/AGENTS.md"):
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("# 全局 AGENTS.md\n\n" + shared, encoding="utf-8")

            ok = self._run_validator(root, "--worktree")
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

            # Negative 1: trigger mismatch + short_description too short + nested test SKILL.md + diverged AGENTS
            (root / "demo" / "agents" / "openai.yaml").write_text(
                'interface:\n  display_name: "Demo"\n  short_description: "Too short"\n',
                encoding="utf-8",
            )
            (root / "tests" / "bad").mkdir(parents=True)
            (root / "tests" / "bad" / "SKILL.md").write_text("---\nname: bad\ndescription: x\n---\n", encoding="utf-8")
            (root / "prompts/codex/AGENTS.md").write_text(
                "# 全局 AGENTS.md\n\n## 多会话与 Git worktree\n\n- rule A\n\n## 写作与清理习惯\n\n- DIFFERENT\n",
                encoding="utf-8",
            )

            bad = self._run_validator(root, "--worktree")
            self.assertEqual(bad.returncode, 1)
            self.assertIn("short_description length", bad.stdout)
            self.assertIn("dual-host trigger mismatch", bad.stdout)
            self.assertIn("mis-scanned by CC Switch", bad.stdout)
            self.assertIn("shared section '## 写作与清理习惯' diverged", bad.stdout)


if __name__ == "__main__":
    unittest.main()
