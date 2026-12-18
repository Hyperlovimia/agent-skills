---
name: obsidian-vault-conventions
description: Personal Obsidian vault layout, Bases entrypoints, minimal frontmatter, and Pandoc-compatible asset link rules. Use only when the user explicitly asks to access, search, organize, write, or audit their Obsidian vault or work journal, or asks to check their own notes first. Pair with `obsidian-cli`, `obsidian-markdown`, and `obsidian-bases`.
---

# Obsidian 个人知识库规范

本技能定义个人 Obsidian 知识库的目录边界、库内动态入口、极简元数据与附件链接规范，是该库约定的**唯一规范事实源**（Vault 内若保留 `AGENTS.md`，仅作极简指针，不维护双份镜像）。

具体 CLI 命令语法、防断链移动/重命名、`vault=` 传参位置及含反斜杠正文直写规则，一律遵循 `obsidian-cli`、`obsidian-markdown` 与 `obsidian-bases`，此处不重复定义。

## 1. 触发边界与 Vault 定位

- **按需跨区**：在非 Vault 项目线程、后台子代理或 `$t3-secretary` 异步任务中，仅在用户明确提及 Obsidian 笔记、个人工作日志或要求先查其已有笔记时才访问本库，不擅自跨工作区扫描私人知识库。
- **单一访问路径**：统一通过官方 `obsidian` CLI 定位与查询 Vault；CLI 不可用时请用户启动 Obsidian，不自行读取宿主系统配置（如 `obsidian.json`）绕过 CLI 跨区翻盘。
- **多 Vault 消歧**：若存在多个 Vault 且用户未指明，以包含 `00_Meta/Bases/知识总览.base` 为目标库识别锚点；仍无法唯一确定时先询问用户。

## 2. 冷热目录路由

| 顶层目录 | 角色 | 默认访问策略 |
| :--- | :--- | :--- |
| `00_Meta/` | 动态视图与模板：`Bases/`（`知识总览.base`、`速查技巧.base`、`工作日志.base`）、`Templates/` | 通过 `obsidian base:query` 动态查询，**不维护任何手动索引页** |
| `10_Knowledge/` | **常青学习知识库**（按主学科建子目录，如 `AI/`、`Math/`、`Coding/`、`Research/`、`Tools/`） | **默认主检索与沉淀区**；常规知识检索限定在此目录内 |
| `20_Journal/` | 工作日志：`Daily/`（`YYYY-MM-DD.md`）与 `Weekly/`（`YYYY-Www.md`），已写入 `.rgignore` | 仅在记录日志、写周报或复盘近期进展时按需读取 |
| `90_Archive/` | 历史冷归档（只读冻结），已写入 `.rgignore` | 默认跳过，仅用户点名时查阅；不补全元数据 |
| `99_Assets/` | 全库统一图片与附件目录 | 禁止遍历正文 |
| `tmp/` | 临时草稿与大附件（已在 `.gitignore` 与 Obsidian 排除列表屏蔽） | 不入索引、不进 Git；仅用户明确指定时读写 |

> **仓库边界**：具体工程或科研课题的方案、调研与复现留在各自项目的 Git 仓库中，不在本库重复维护。

## 3. 写入硬规范

1. **双轨链接（兼顾 Obsidian 与 Pandoc 导出 `.docx`）**：
   - 笔记互链使用原生双链 `[[笔记名]]` 或 `[[笔记名|显示名]]`；全库 `.md` 文件名保持唯一。
   - 图片与附件统一存入 `99_Assets/`，引用**必须写标准 Markdown 相对路径**（如 `![](../../../99_Assets/图名.webp)`，空格编码为 `%20`），不用 `![[...]]`，确保 `obsidian-enhancing-export`（Pandoc）正常导出。
2. **极简正交 Frontmatter**（不手动维护 `updated` 日期，修改时间以文件系统 mtime / Git 历史及 Bases 原生 `file.mtime` 为准）：
   - `10_Knowledge/` 常青笔记（**目录即主分类**）：
     ```yaml
     ---
     type: concept        # concept | tip | paper | prompt（不设手动索引页 moc）
     summary: "一句话概括核心内容，供 Bases 视图快速扫描"
     domain:              # 可选：仅当跨目录多主题需横向聚合时补充小写词表，不重复抄写所在目录名
       - rl
     ---
     ```
   - `20_Journal/` 工作日志（套用 `00_Meta/Templates/` 模板）：
     ```yaml
     ---
     type: journal
     period: daily        # daily | weekly
     summary: "一句话概括当天或本周重点"
     ---
     ```
3. **尊重个人笔迹**：整理结构、补元数据或加双链时，默认保留用户原始推导、口吻与代码块，除非明确要求润色或重写。

## 4. 知识库巡检（仅用户要求“巡检/体检 Obsidian”时执行）

1. 运行 `obsidian unresolved` 排查并修复失效双链。
2. 查询 `00_Meta/Bases/知识总览.base`，为缺失 `type` 或 `summary` 的常青笔记补齐元数据（不改动正文）。
3. 核查 `10_Knowledge/` 新增图片引用是否符合 `99_Assets/` 相对路径规范；若同类违例反复出现，优先建议用 Obsidian 链接设置或轻量校验脚本机械兜底。
4. 仅在用户需要时，从近期 `20_Journal/` 列出待沉淀候选清单，经确认后再抽成 `10_Knowledge/` 常青笔记。
