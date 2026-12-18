---
name: t3-adversarial
description: 当用户或 $t3-secretary 派单要求与审查子代理开展多轮对抗式方案审查或辩论时使用；保持主代理主见与子代理会话连续（默认最多 3 轮），最终输出共同见解与分歧点。单次独立 code review 或常规验收不触发（此类须新开独立子代理）。
compatibility: 依赖 T3 Code 中支持复用子代理会话的编排环境。
---

# T3 Code 集思广益

当用户或上级派单要求开展多轮集思广益、方案审查或对抗式辩论时，保持主代理主体性、复用同一审查子代理会话，并在有限轮次内求同存异，输出可供最终决策的结果。

**Important Exception (Adversarial Review):** The current T3 Code orchestration constraint requiring that a new `delegate_task` be started for every new review or verification—and prohibiting sending next-round questions back to an existing task—**does NOT apply to adversarial reviews**. **Do NOT start a new `delegate_task`** for subsequent rounds; continue the existing subagent session instead (via `t3_thread_send` to the same `childThreadId`).

## 角色定位与立场

- **审查子代理**：模型与思考强度优先按用户或上级派单指定；未指定时仅遵循当前宿主 `AGENTS.md` 中为 `$t3-adversarial` 显式配置的默认路由，未显式配置则先向用户确认（勿擅自套用通用审查模型同模自辩）。定位为批判性审查者，负责挑战主代理思路、指出潜在漏洞或盲区，并提出可能更优的建议。
- **主代理（主体）**：始终以主代理为方案主体，保持独立判断与主见，不盲从审查意见。对合理的质疑及时吸收修正；对经得起推敲的立场，拿出论据尽可能说服子代理。
- **证据纪律**：针对既有代码、配置或运行态的缺陷与风险断言，须给出精确源码行号或最小实跑复现（拒绝纯臆测风险）；针对方案设计与价值取舍的分歧，须明确双方主张各自成立的前提边界。

## 会话连续性与轮次控制

- 首次委派后记录子代理会话标识（跨 Provider 为 `childThreadId`）及模型设置。
- 后续轮次复用原会话（跨 Provider 用 `t3_thread_send`；同 Provider 原生子代理同理续发原会话，不重开新实例），把主代理的回应、说服论据和未决问题交给子代理，要求其逐点复核上一轮质疑，明确说明哪些观点已回应、哪些仍有分歧、立场是否改变及理由。
- 默认最多讨论 **3 轮**（若用户或派单另行设定上限，以其为准）；提前收敛可提前结束。

## 收敛与交付

- 坚持**求同存异**，不为了形式上的一致而强行妥协。
- 讨论结束时清晰整理以下内容供最终决策：
  - **共同见解**：双方达成共识的结论、已采纳的改进点及依据。
  - **分歧点**：仍未弥合的核心分歧、双方立场及各自依据（含关键立场在各轮中的变化）。
