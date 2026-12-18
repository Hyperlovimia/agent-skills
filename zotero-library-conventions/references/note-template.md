# AutoResearch Zotero 笔记模板

写入结构化论文卡片或选题避坑复盘时保持高信息密度，方便后续直接消费而无需重读整篇 PDF。科研角色与主题保留在条目原生标签中，不在正文重复抄写。

## 1. 论文结构化卡片（挂载为论文子笔记）

通过 `zotero-cli notes create --item-key <ITEM_KEY>` 写入；标题前缀固定为 `[AutoResearch Card]`：

```markdown
# [AutoResearch Card] <论文短标题>

- **一句话贡献**：<问题 + 核心方法 + 核心效果>
- **关键结果**：<核心量化指标与对比基线>
- **代码 / 数据集**：<开源链接或“未开源”>

## Problem & Gap
- 现有方法的核心痛点。

## Core Method
- 核心机制与关键模块（3–5 条要点）。

## Benchmark & Evaluation
- 环境/数据集、对比基线与核心指标。

## Limitations & Opportunities
- 作者承认或隐含的局限（潜在新 Idea 或 Baseline 攻击点）与可借鉴点。
```

## 2. 已否决方向避坑复盘（置于 `03_Ideas_&_Graveyard/<方向>` 下的独立笔记）

用于记录跨课题文献调研后否决的方向；标题前缀固定为 `[Postmortem]`：

```markdown
# [Postmortem] <YYMM> <方向名>

- **状态**：已否决 / 暂搁置（YYYY-MM-DD）
- **关键代表文献**：<标题 + Zotero Key>

## 核心否决依据
1. <技术不可行 / 已被同期工作覆盖 / 收益不显著等可核验依据>

## 重启触发条件
- 仅当出现 <具体前提变化> 时才值得重新评估。
```
