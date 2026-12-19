---
name: obsidian-vault-conventions
description: Personal Obsidian vault layout, Bases entrypoints, minimal frontmatter (with optional Zotero key linkage), and Pandoc-compatible asset link rules. Use only when the user explicitly asks to access, search, organize, write, or audit their Obsidian vault or work journal, or asks to check their own notes first. Pair with `obsidian-cli`, `obsidian-markdown`, and `obsidian-bases`.
---

# Obsidian 个人知识库规范

本技能定义个人 Obsidian 知识库的目录边界、库内动态入口、极简元数据、Zotero 单向外键联动与附件链接规范，是该库约定的**唯一规范事实源**（Vault 内若保留 `AGENTS.md`，仅作极简强制加载指针与不可逆防损底线，不维护双份镜像）。

具体 CLI 命令语法、防断链移动/重命名、`vault=` 传参位置及含反斜杠正文直写规则，一律遵循 `obsidian-cli`、`obsidian-markdown` 与 `obsidian-bases`，此处不重复定义。

## 1. 触发边界与 Vault 定位

- **按需跨区**：在非 Vault 项目线程、后台子代理或 `$t3-secretary` 异步任务中，仅在用户明确提及 Obsidian 笔记、个人工作日志或要求先查其已有笔记时才访问本库，不擅自跨工作区扫描私人知识库（前台交互式研究 Zotero 论文时，允许按 `zotero-library-conventions` 对 `path=10_Knowledge` 执行只读反查）。
- **访问路径与离线降级**：跨工作区统一通过官方 `obsidian` CLI 定位与查询 Vault，不自行读取宿主系统配置（如 `obsidian.json`）绕过 CLI 跨区翻盘；若当前工作区本身即为 Vault 目录且桌面端未启动，允许对 `10_Knowledge/` 执行受 `.rgignore` 约束的纯只读检索（如 `rg`），移动/重命名/Bases 查询仍须启动 Obsidian CLI。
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

> **仓库边界**：具体工程或科研课题的方案、调研与复现留在各自项目的 Git 仓库中，不在本库重复维护；论文 PDF 与文献元数据留在 Zotero，本库承载全部人类论文精读、公式推导与跨论文研究复盘。

## 3. 写入硬规范

1. **双轨链接（兼顾 Obsidian 与 Pandoc 导出 `.docx`）**：
   - 笔记互链使用原生双链 `[[笔记名]]` 或 `[[笔记名|显示名]]`；全库 `.md` 文件名保持唯一。
   - 图片与附件统一存入 `99_Assets/`，引用**必须写标准 Markdown 相对路径**（如 `![](../../../99_Assets/图名.webp)`，空格编码为 `%20`），不用 `![[...]]`，确保 `obsidian-enhancing-export`（Pandoc）正常导出。
2. **极简正交 Frontmatter**（不手动维护 `updated` 日期，常青笔记以文件系统 mtime / Git 历史及 Bases 原生 `file.mtime` 为准，工作日志以文件名日期 `file.name` 为准）：
   - `10_Knowledge/` 常青笔记（**目录即主分类**）：
     ```yaml
     ---
     type: concept        # concept | tip | paper | prompt（不设手动索引页 moc）
     summary: "一句话概括核心内容，供 Bases 视图快速扫描"
     domain:              # 可选：仅当跨目录多主题需横向聚合时补充小写词表，不重复抄写所在目录名
       - rl
     zotero:              # 可选：关联 Zotero 论文的 8 位 item_key 列表（多对多，由 Agent 顺手写入/巡检回填，不要求人类手填）
       - ABCD1234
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
3. **跨库关联 Zotero（零集中索引）**：以 Frontmatter `zotero` 列表作为唯一单向不可变外键，**正文不双写 `zotero://` 链接**（避免同文件冗余与 Pandoc 导出死链）；正向从笔记查 Zotero 条目、PDF 或标注时直接调用 `zotero-cli --json get metadata <KEY>`。
4. **尊重个人笔迹与 Git 自动备份安全**：整理结构、补元数据或加双链时，默认保留用户原始推导、口吻与代码块，除非明确要求润色或重写。若 Vault 启用了 Git 自动备份（如 `obsidian-git`），批量迁移或整理前先检查 `git status` 并分阶段本地提交，未经明确要求不执行 `git push` 或破坏性历史改写。

## 4. 知识库巡检（仅用户要求“巡检/体检 Obsidian”时执行）

1. 运行 `obsidian unresolved` 排查并修复失效双链。
2. 查询 `00_Meta/Bases/知识总览.base`，为缺失 `type` 或 `summary` 的常青笔记补齐元数据（不改动正文），并按需为已入 Zotero 库的论文/概念笔记补齐 `zotero` 外键。
3. 核查 `10_Knowledge/` 新增图片引用是否符合 `99_Assets/` 相对路径规范；若同类违例反复出现，优先建议用 Obsidian 链接设置或轻量校验脚本机械兜底。
4. 仅在用户需要时，从近期 `20_Journal/` 列出待沉淀候选清单，经确认后再抽成 `10_Knowledge/` 常青笔记。
