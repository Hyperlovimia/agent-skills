# AGENTS.md

本仓库维护个人跨项目 Agent Skills、配套双端全局 `AGENTS.md` 与高门槛全局治理决策笔记，并通过 CC Switch 分发各 Skill 目录。

## 开始工作前

- 调整全局 `AGENTS.md`、Skill 触发架构或考虑新增跨项目治理机制前，先检索活跃决策笔记：`rg --hidden "<关键词>" .agents/notes/`，或运行 `python tools/diagnostics/manage_notes.py list`。

## 本仓 Skill 编写与双宿主红线

- **精准触发，反对 pushy `description`**：只写清晰触发条件与必要的负面排除边界，不写“即使未提及也强行唤醒”等泛化推销词；常驻 `description` 保持精炼（≤420 字符）。
- **双宿主开关对称**：每个顶层 Skill 须配备 `agents/openai.yaml`，且 `short_description` 长度严格落在 `25–64` 字符；显式按需 Skill 必须成对配置 `SKILL.md` 的 `disable-model-invocation: true` 与 `agents/openai.yaml` 的 `policy.allow_implicit_invocation: false`。
- **单一事实源与零重复**：不复述宿主、依赖技能（如 `obsidian-cli`、`zotero-cli`）或全局 `AGENTS.md` 已写清的命令与护栏；不维护双份人工镜像与可由 Git/文件时间/工具实时派生的手动字段；明确后台子代理与 `$t3-secretary` 异步回报的防误触边界。
- **CC Switch 扫描安全**：CC Switch 会全仓递归锚定 `SKILL.md` 文件名；单元测试夹具一律在 `tempfile.TemporaryDirectory()` 中动态构造，严禁在 `tests/` 磁盘落盘任何静态 `SKILL.md`。
- **双端全局 `AGENTS.md` 同步**：`prompts/gemini/AGENTS.md` 与 `prompts/codex/AGENTS.md` 的共享段落（`## 多会话与 Git worktree`、`## 写作与清理习惯`）必须保持逐字一致，并由机械校验守卫。

## 验证与交付

- 交付实质性任务前，主动回顾本次工作，重点看哪些方案被推翻、哪里反复返工、用户纠正了什么，以及发现了哪些隐藏约束或可复用的解法。仅对符合[决策笔记规范](docs/reference/agent-notes.md)的**全局性**取舍或被否决的方案，在 `.agents/notes/` 新增或更新笔记，并在交付时简要告知用户。业务仓或 `repo-bootstrap` 模板的内部决策留在各自仓库。
- 提交前由 `.githooks/pre-commit`（以及日常自检）执行以下三步；**勿调用** Codex 内置 `.system/skill-creator/scripts/quick_validate.py`（其硬编码白名单不兼容 `disable-model-invocation` 与 `compatibility`）：

```bash
python tools/check.py --worktree --strict
python tools/validate_skills.py --worktree
python -m unittest discover -s tests -p "test_*.py" -v
```
