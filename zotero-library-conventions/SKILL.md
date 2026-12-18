---
name: zotero-library-conventions
description: Personal AutoResearch Zotero library layout (5 top-level collections, multi-collection filing), orthogonal role/* and optional topic/* tag rules, Inbox triage guardrails, and reading-note conventions. Use when accessing, searching, filing, tagging, or cleaning the user's Zotero library, or querying Zotero for baselines, benchmarks, or rejected-idea pitfalls. Pair with `zotero-cli`.
---

# Zotero AutoResearch 论文库规范

本技能定义本地 Zotero 论文库的分类架构、正交标签约定与操作护栏，是该库约定的**唯一规范事实源**（库内若保留说明笔记仅作指针，不维护双份镜像）。

具体读写命令、标签/语义检索语法、分页与破坏性操作确认规则，一律遵循 `zotero-cli`，此处不重复定义。在后台子代理或 `$t3-secretary` 异步任务中，仅当任务明确要求访问 Zotero 时才调用。

## 1. 五类顶层合集（一文多挂）

使用数字前缀固定侧边栏顺序，按职能解耦；**具体在研课题名与领域二级合集以库内实时列表为准**（入库前先用 `zotero-cli` 查询现有合集优先复用，不在此硬编码瞬态课题快照）：

| 顶层合集 | 职能与边界 |
| :--- | :--- |
| `00_Inbox` | 新导入文献临时入口，待去重、修元数据、打标并分流 |
| `01_Active_Projects` | 当前在研课题工作集；结项后迁至 `99_Reference_&_Archive/Past_Projects` |
| `02_Knowledge_Base` | 按长期研究领域建二级合集的核心论文库（领域归属事实源与综述/查新主阵地） |
| `03_Ideas_&_Graveyard` | 跨课题选题调研与已否决方向的文献避坑库 |
| `99_Reference_&_Archive` | 历史结项课题壳子（`Past_Projects`）与仅与文献库强相关的参考资料（`Docs_&_Prompts`） |

### 归类与跨载体边界
- **一文多挂**：跨领域或在研论文同时挂入对应课题夹与领域夹，不复制 PDF。
- **核心基线不入归档**：仍有引用或对比价值的论文保留在 `02_Knowledge_Base`，不随课题结项埋入 `99_Reference_&_Archive`。
- **查避坑再开题**：选题或筛选路线前，先检索 `03_Ideas_&_Graveyard` 与 `role/rejected`。
- **三端分工**：Zotero 只管文献集合与文献级选题避坑；具体项目仓内的实现/实验路线否决留在各仓库 `.agents/notes/rejected/`，通用常青知识与 Prompt 留在 Obsidian `10_Knowledge/`。

## 2. 正交标签规范

不再手动维护易漂移的阅读进度标签（阅读深浅直接以 Zotero 原生 PDF 标注与笔记事实为准），仅保留与目录正交的两类标签：

- **`role/*`（核心科研角色，必填其一）**：
  - `role/baseline`：核心方法基线 / 直接对比对象
  - `role/benchmark`：评测基准、数据集或仿真环境
  - `role/seed`：领域奠基 / 经典必引论文
  - `role/gap-source`：暴露痛点、诊断失败或启发新思路的论文
  - `role/rejected`：已否决路线反例（配合 `03_Ideas_&_Graveyard`）
  - `role/reference`：与文献库强相关的工具文档或非论文参考
- **`topic/*`（跨目录细粒度主题，可选）**：
  - 仅在需要跨 `02_Knowledge_Base` 二级合集横向聚合时补充，**不重复抄写所在领域合集名**，也不设与 `role/benchmark` 重复的 `topic/benchmark`。
  - 新增前先查询库内现有 `topic/*` 标签优先复用；确需新增时统一用全小写 kebab-case（`topic/<slug>`）。

## 3. 入库与 `00_Inbox` 清理独有护栏

清理 `00_Inbox` 时按「查重 → 核校元数据 → 一文多挂分流 → 补 `role/*`（按需补 `topic/*`）」推进，并守住以下本库专有防踩坑红线（常规删除/合并/批量确认见 `zotero-cli`）：

- **合并查重保资产**：合并重复条目时始终保留包含 PDF、标注或笔记更多的条目。
- **修整本论文集误抓**：Zotero 按 ISBN 常把单篇会议论文误抓为整本论文集（`itemType=book`、无作者、上万页），发现后务必**原地 `edit` 修正**以保住子附件和标注，不要删重导。
- **禁直改数据库**：严禁绕过 Zotero API 直接用 SQL 修改 `zotero.sqlite`。

## 4. 结构化卡片与避坑笔记

需要为关键论文写 AutoResearch 卡片笔记，或在 `03_Ideas_&_Graveyard` 下记录已否决方向避坑复盘时，按需读取 [`references/note-template.md`](references/note-template.md)。
