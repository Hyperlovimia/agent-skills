# Agent Notes

本目录按四态生命周期存放具有长期价值的决策记录。运行 `python tools/diagnostics/manage_notes.py list` 查看总览与反向引用。

- `proposed/`：实施前提案（按需创建）
- `implemented/`：已落地现行决策（与代码同批同步事实）
- `rejected/`：有防坑价值的否决记录
- `archived/`：永久冻结的历史快照（配 `.seals/` 单文件 SHA-256 封印）

书写、分类与归档细则见 [决策笔记规范](../../docs/reference/agent-notes.md)。
