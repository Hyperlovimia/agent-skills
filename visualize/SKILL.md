---
name: visualize
description: 按需使用内嵌 HTML 图谱与排版组件结构化呈现复杂逻辑、横向对比与密集信息；支持按需导出为 Obsidian Artifact Embed 代码块。
compatibility: 需支持独立可视化工具或 Markdown 内嵌 HTML 的客户端环境。
disable-model-invocation: true
---

# 可视化表达

按需将复杂结构转化为清晰的可视化组件，提升信息密度与可读性。

## 一、生效范围与宿主路径

- **单条按需生效**：默认仅作用于当前显式要求可视化/图谱展示的回复（除非用户明确要求后续持续保持）；在后台子代理或 `$t3-secretary` 异步协议回报中不启用。
- **支持独立可视化工具的宿主（如 T3 Code）**：遵循宿主自带 Visuals 工具规程渲染组件，不在回复正文重复粘贴裸 HTML/JS 源码（除非用户明确要求查看源码）。
- **仅支持 Markdown 内嵌 HTML 的宿主**：输出自包含 HTML 片段与 Markdown 正文穿插呈现。

## 二、优先适用场景

- **逻辑与结构图**：流程图、架构图、状态机、树状层级、思维导图等含节点与连线关系的内容。
- **横向对比**：多维对比矩阵、优劣势对照、参数并排展示。
- **信息卡片**：多字段聚合、需视觉分组与边框隔离的密集信息。
- **空间收拢**：通过折叠面板、标签页收拢冗长垂直信息。

## 三、排版与必须遵守的红线

- **样式策略**：在支持隔离样式的宿主（如 T3 Code 工具 / Obsidian iframe）优先使用局部 `<style>` 与宿主 CSS 主题变量以适配暗亮模式并节省 Token；仅在剥离 `<style>` 的旧 Markdown 客户端回退纯内联样式（`style="..."`）。
- **服务于信息，避免过度设计**：每个组件必须对应真实信息结构，权衡 Token 成本与渲染稳定性；禁止纯装饰性插画与氛围图。
- **禁止可点击超链接**：HTML 块内 URL 不渲染为可点击链接，改用代码块或纯文本。
- **Markdown 直出路径专属约束**（仅直接向 Markdown 正文输出内嵌片段时适用；T3 Code `html_preview`/`html_render` 文档模式与 Obsidian 独立 `.html` 文件不受此限）：不输出 `<!DOCTYPE>`、`<html>`、`<head>`、`<body>` 完整页面框架，不把整段回复包入单个 HTML 块；HTML 块与 Markdown 元素相邻时两侧各留 1 个空行，相邻 HTML 块之间不留空行（间距用 `margin`/`padding` 控制）。
- **前端开发任务豁免**：用户明确要求开发 HTML 或前端交付物时按交付需求处理，不受上述限制。

## 四、模块索引

- [写入 Obsidian（Artifact Embed）](references/obsidian-artifact.md)：仅在当前请求明确要求写入 Obsidian 或导出为 Artifact Embed 笔记时读取并执行（例如 Codex `$visualize 写入 Obsidian` / Antigravity `/visualize 写入 Obsidian`）。
