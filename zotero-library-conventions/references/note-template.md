# AutoResearch Zotero 笔记模板

需要向 Zotero 写入结构化论文卡片笔记或选题避坑笔记时，按以下 Markdown 模板通过 `zotero-cli notes create`（或 Local API）写入。保持精炼、信息密度高，方便后续 AutoResearch 直接消费而无需重读整篇 PDF。

## 1. 论文结构化卡片笔记（挂载为论文子笔记）

推荐标题：`[AutoResearch Card] <短标题>`

```markdown
# [AutoResearch Card] <论文短标题>

- **一句话贡献**：<用 1-2 句话概括解决什么问题、提出什么核心方法、达到什么效果>
- **科研角色**：`role/...` | **关键指标 / 结果**：<核心量化结果与对比基线>
- **代码 / 数据集**：<开源链接或“未开源”>

## Problem & Gap
- 现有方法的核心痛点是什么？

## Core Method
- 核心架构 / 算法机制（3-5 条要点，附关键模块名）

## Benchmark & Evaluation
- **环境 / 数据集**：
- **对比基线**：
- **核心指标**：

## Limitations & Research Opportunities
- 作者承认或隐含的局限（可直接转化为新 Idea 或 Baseline 攻击点）
- 对当前课题的可借鉴点（模块、评测设计、指标或失败案例）
```

## 2. 已否决方向避坑笔记（放在 `03_Ideas_&_Graveyard/<方向>` 下的独立笔记）

推荐标题：`[Postmortem] <YYMM> <方向名> — 否决原因`

```markdown
# [Postmortem] <YYMM> <方向名>

- **结论**：已否决 / 暂搁置（日期：YYYY-MM-DD）
- **相关代表论文**：<列出关键论文标题与 Zotero Key>

## 核心否决原因
1. <技术不可行 / 场景伪需求 / 已被同期工作完全覆盖 / 收益不显著等>
2. ...

## 重启条件（何时值得重看）
- 仅当出现 <具体前提条件> 时才值得重新评估。
```
