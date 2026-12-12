---
name: zotero-library-conventions
description: Personal AutoResearch Zotero library taxonomy, multi-collection filing rules, 3D orthogonal tag vocabulary (role/*, status/*, topic/*), Inbox triage SOP, and structured reading-note conventions. Use this skill whenever accessing, searching, organizing, filing, tagging, auditing, or writing notes for the user's Zotero library, cleaning 00_Inbox, or running AutoResearch tasks (finding baselines, benchmarks, related work, or rejected-idea pitfalls) against Zotero—even if the user does not mention this skill by name. Pair with `zotero-cli` for actual shell commands.
---

# Zotero AutoResearch 论文库规范

本技能定义本地 Zotero 论文库的分类架构、三维标签体系与操作护栏，确保不同会话与不同 Agent 对文献库的检索、归类与维护口径一致。执行具体读写命令时，配合 `zotero-cli` 技能使用（本地模式直连 Zotero 10+，无需云端 API Key）。

## 1. 分类架构（三层解耦 + 一文多挂）

使用数字前缀固定侧边栏顺序，将**工作流入口、在研课题、长期领域库、选题避坑库、参考归档**彻底解耦：

```text
00_Inbox                         # 新导入文献临时入口，等待 Agent 补元数据、打标签并分流
01_Active_Projects               # 当前在研课题工作集（如 2612_Benchmark）；结项后迁至 Past_Projects
02_Knowledge_Base                # 按长期稳定领域沉淀的核心论文库（AutoResearch 查新/综述主阵地）
  ├── Orbital_&_Satellite        # 卫星、轨道预测、星地网络与遥感
  ├── World_Models               # 世界模型与潜在动力学建模
  ├── Agent_&_Embodied           # LLM Agent、具身智能与故障诊断
  ├── Foundation_Models          # 通用、端侧与遥感基础模型
  └── Benchmarks_&_Envs          # 评测基准、数据集与仿真环境
03_Ideas_&_Graveyard             # 选题演进与已否决方向避坑库（如 2610_卫星记忆_已否决、2610_故障容错_已探索）
99_Reference_&_Archive           # 非论文参考文档（Docs_&_Prompts）与历史结项课题（Past_Projects）
```

### 归类核心原则
- **一文多挂**：Zotero 同一条目可挂载多个合集且不复制 PDF。跨领域或在研论文应同时挂入对应的课题夹与领域夹（例如卫星仿真基准同时挂 `01_Active_Projects/2612_Benchmark`、`02_Knowledge_Base/Benchmarks_&_Envs`、`02_Knowledge_Base/Orbital_&_Satellite`）。
- **禁止把核心基线埋进 Archive**：`99_Reference_&_Archive` 只放非论文文档和已结项课题壳子，仍有引用/对比价值的论文保留在 `02_Knowledge_Base`。
- **善用避坑库**：AutoResearch 构思新课题或筛选路线前，先检查 `03_Ideas_&_Graveyard` 及 `role/rejected` 条目，避免重复探索已否决方向。

## 2. 三维正交标签受控词表

每条有效文献应完整具备以下三个正交维度的标签，便于 Zotero 左下角标签选择器与 `zotero-cli search --mode tag` 交叉过滤：

| 维度 | 受控标签 | 含义与判定依据 |
| :--- | :--- | :--- |
| **`role/`**<br>科研角色 | `role/baseline`<br>`role/benchmark`<br>`role/seed`<br>`role/gap-source`<br>`role/rejected`<br>`role/reference` | 核心方法基线 / 直接对比对象<br>评测基准、数据集或仿真平台<br>领域奠基 / 经典必引论文<br>暴露痛点、诊断失败或启发新思路的论文<br>已否决路线反例（对应 `03_Ideas_&_Graveyard`）<br>工具文档、Prompt 指南、规范说明等非论文参考 |
| **`status/`**<br>阅读进度 | `status/deep-read`<br>`status/skimmed`<br>`status/to-read` | 精读（PDF 标注 ≥ 10 条，或同时具备标注与笔记）<br>略读（有少量标注或初步笔记）<br>待读（尚无标注与笔记） |
| **`topic/`**<br>研究主题 | `topic/satellite` `topic/world-model`<br>`topic/foundation-model` `topic/agent-memory`<br>`topic/agent-fault` `topic/embodied-agent`<br>`topic/benchmark` `topic/safe-rl`<br>`topic/prompting` | 每篇打 1~2 个核心主题。<br>**优先复用现有词表，禁止随意造同义新标签**；确需新增研究方向时，统一采用全小写 kebab-case（`topic/<domain>`），并同步更新本规范。 |

## 3. 入库与 `00_Inbox` 清理 SOP

处理新导入论文或用户要求“清理 Zotero Inbox”时，按顺序执行：

1. **查重**：运行 `zotero-cli --json duplicates find`。合并重复项时始终保留包含 PDF、标注或笔记更多的条目。
2. **校验与补全元数据**：
   - 检查 `itemType`、标题大小写（避免全大写）、作者、日期、会议/期刊、DOI 与摘要。
   - **以 PDF 首页及 arXiv / Crossref 实测为准**；无官方 DOI（如部分 USENIX 论文、网页文档）时保持留空，绝不编造。
   - 警惕 Zotero 按 ISBN 将单篇会议论文误抓成整本论文集（`itemType=book`、无作者、上万页），发现后直接原地 `edit` 修正以保留子附件和标注。
3. **分流归类**：按“一文多挂”原则将条目从 `00_Inbox` 分配至 `01`/`02`/`03`/`99` 对应合集。
4. **打齐三维标签**：补齐 `role/*`、`status/*`、`topic/*`。
5. **安全护栏**：
   - 任何删除（移入回收站）、重复合并或大批量覆盖写入前，先向用户列出受影响清单并确认。
   - 严禁绕过 Zotero API 直接用 SQL 修改 `zotero.sqlite`。

## 4. AutoResearch 检索与卡片笔记约定

### 常用精准召回命令
```bash
zotero-cli --json search --mode tag "role/benchmark"                  # 召回全部评测基准与仿真环境
zotero-cli --json search --mode tag "role/baseline,topic/satellite"   # 召回卫星方向核心基线
zotero-cli --json search --mode tag "role/rejected"                   # 查避坑库，防止重复提废 idea
```

### 结构化卡片笔记与避坑复盘
需要为关键论文写 AutoResearch 结构化卡片笔记，或在 `03_Ideas_&_Graveyard` 下记录已否决方向复盘时，按需读取并使用 [`references/note-template.md`](references/note-template.md) 中的标准模板写入 Zotero。

## 5. 双处同步约束

Zotero 库内 `99_Reference_&_Archive / Docs_&_Prompts` 中存有一份同步版独立笔记 `[README] AutoResearch Zotero 分类与标签规范`，供脱离本机 Skill 环境的客户端或插件自描述读取。后续若新增二级领域分类或扩充受控标签词表，须同步更新本文件与该 Zotero README 笔记。
