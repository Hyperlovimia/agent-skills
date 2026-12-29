# Agent Skills

个人维护的 AI Agent Skills 与配套提示词集合，涵盖 **T3 Code 多代理协作协议**、**个人知识/文献库规范（Obsidian & Zotero）**、**会话复盘与认知增强工具**、**可视化表达规范**以及 **Codex / Gemini 全局 `AGENTS.md`**。其中 Skills 支持通过 [CC Switch](https://github.com/farion1231/cc-switch) 直接导入与一键更新。

> **说明**：CC Switch 仅负责安装与同步 Skill 文件；`AGENTS.md` 需要自行复制到本地。

## 包含的 Skills

| Skill | 简介 | 运行环境与触发方式 |
| :--- | :--- | :--- |
| [`grilling`](grilling/SKILL.md) | **多轮设计访谈**（改编自 [`mattpocock/skills`](https://github.com/mattpocock/skills)，MIT）。先问当前能决定的问题，依赖这些答案的问题留到后续轮次。定稿前，用具体场景推演从请求到交付的全过程，找出遗漏和冲突。 | 用户明确要求逐轮讨论时使用，后台子代理不发起访谈。 |
| [`obsidian-vault-conventions`](obsidian-vault-conventions/SKILL.md) | **Obsidian 个人知识库规范**：冷热目录路由、`00_Meta/Bases/` 动态入口（零手动索引与派生日期）、极简 Frontmatter（含可选 `zotero` 单向外键）及 Pandoc 兼容相对图片路径。 | 依赖 Obsidian 1.12+ 官方 CLI（搭配 `obsidian-cli` / `obsidian-markdown` / `obsidian-bases`） |
| [`reframe`](reframe/SKILL.md) | **专家术语重构**（改编自 [`cursor/plugins` `pstack`](https://github.com/cursor/plugins/tree/main/pstack)，MIT）：歧义分流、按影响力教授核心专业术语、跨邻近领域类比、核验真实引用并重写问题描述。 | 通用（双宿主显式按需） |
| [`retro`](retro/SKILL.md) | **会话摩擦复盘**：将原始会话记录视为不可信数据做六维诊断，按“架构 > 门禁 > 行为测试 > 正向散文”阶梯呈报持久改进方案（审批后执行），对接 `repo-bootstrap` `doctor.py --json`。 | 通用（双宿主显式按需） |
| [`sharpen`](sharpen/SKILL.md) | **提示词深度打磨**（改编自 [`cursor/plugins` `pstack`](https://github.com/cursor/plugins/tree/main/pstack)，MIT）：通过“deeper not bigger”四问逼近一手材料、客观判据与最小原型实测后重写提示词。 | 通用（双宿主显式按需） |
| [`t3-adversarial`](t3-adversarial/SKILL.md) | **T3 Code 集思广益**：复用同一审查子代理会话开展多轮对抗式审查或辩论（默认 ≤3 轮），保持主代理主见并输出共同见解与分歧点。 | 依赖 T3 Code 会话复用能力（也可作为 `t3-secretary` 依赖技能） |
| [`t3-secretary`](t3-secretary/SKILL.md) | **T3 Code 秘书模式**：一秘书统筹多异构项目经理的异步协作协议，融合 [`bro`](https://github.com/cursor/plugins/tree/main/pstack/skills/bro) 通俗人话汇报、双层 TODO（`~/.agents/skills/t3-secretary/indices/` + 主仓库 `.agents/t3-secretary/`）、6h 定时汇报与产物三分类清理。 | 依赖 T3 Code 线程与定时任务工具（对抗审查场景依赖 [`t3-adversarial`](t3-adversarial/SKILL.md)） |
| [`visualize`](visualize/SKILL.md) | **可视化表达**：单条按需输出内嵌 HTML 图谱与对比组件；明确要求写入 Obsidian 时按 [`references/obsidian-artifact.md`](visualize/references/obsidian-artifact.md) 对齐 `obsidian-vault-conventions` 导出 Artifact Embed。 | 依赖宿主可视化工具或 Markdown 内嵌 HTML（双宿主显式按需：Codex `$visualize` / Antigravity `/visualize`） |
| [`writing-style`](writing-style/SKILL.md) | **写作与润色**。动笔前采用用户指定的规范。用户未指定时，根据文稿用途选择规范。交付前沿用同一套规范检查内容和结构，再用 `shuorenhua` 润色。 | 支持隐式触发。使用本仓库的全局提示词时，主对话负责写作，独立子代理负责复核与润色。 |
| [`zotero-library-conventions`](zotero-library-conventions/SKILL.md) | **AutoResearch Zotero 论文库规范**：五类顶层合集与一文多挂、`role/*` + 可选细粒度 `topic/*` 正交标签、`00_Inbox` 保旧 Key 护栏及跨 Obsidian `10_Knowledge/` 只读反查。 | 依赖 [`54yyyu/zotero-mcp`](https://github.com/54yyyu/zotero-mcp) 的 `zotero-cli`（建议搭配 Zotero 10+ 本地授权读写） |

> 每个 Skill 均配有 `agents/openai.yaml`，以保持 Antigravity 和 Codex 的触发方式一致。`grilling`、`reframe` 和 `sharpen` 均改编自开源项目，各自的目录中保留了原作者的 MIT `LICENSE`。为避免上游更新覆盖本地改动，这三个 Skill 由本仓库统一维护。各技能的详细规程只以对应的 `SKILL.md` 为准。

## 动机

### 1. 为什么拆成「秘书 + 项目经理」？
实际干活时，**思维活络的 Gemini** 和 **严谨保守的 GPT（Codex）** 性格反差极大：Gemini 思路开阔、主动性强、擅长抓全局；GPT 工程能力很强，但自带浓重的“防御性和保守思想”，动不动一坨车轱辘话，或在局部细节里钻牛角尖。在被 GPT 多次气红温的背景下，我发现让 Gemini 当**秘书**对齐需求、定目标，让 GPT 当**项目经理**实际执行，最终的效果会好特别多。

<details>
<summary>点击此处有惊喜🤣</summary>

> <del>你说得对，但需要首先说明的是，以下表述仅旨在就相关问题提供一种可能的、有限的、非穷尽性的分析视角，而不应被理解为对任何特定事实、结论、立场、意图或结果的无条件确认；当然，这并不意味着我否认相关事实、拒绝形成判断，或主张任何相反结论，只是说，在缺乏进一步背景信息、完整上下文及可独立验证的证据之前，我无法合理地排除其他解释的可能性，也不宜将当前表述视为唯一、最终或具有普遍适用性的答案。严格来说，即使在现有信息足以支持某种初步判断的情况下，这种支持也仅限于当前可获得的信息范围之内，并不必然延伸至尚未明确的情境、未被讨论的例外情况，或未来可能出现的新证据；但与此同时，我也不希望因为强调这些限制，而使人误以为现有信息毫无价值，或者任何判断都同样合理。换言之，我既不主张这一结论必然成立，也不主张它必然不成立；既不排除其在特定条件下成立的可能性，也不保证这些条件已经得到满足；既不能仅凭现有材料确认其完全正确，也不能仅凭尚存的不确定性断言其错误。需要特别指出的是，上述限定本身同样受到信息范围、语境理解及表述方式的限制，因此不应被视为对所有潜在例外的完整列举；如果其中某些限定看起来过于谨慎，这并不必然意味着相关问题本身极其复杂，也可能只是因为目前没有充分理由将其简化为更强、更明确的断言。反过来说，如果某些表述看起来相对明确，也不应据此推断我已排除所有替代解释，或愿意对该表述在任何语境下的适用性承担无条件责任。对于可能产生的误解，我愿意在获得更明确的语境后作进一步澄清，但这一意愿本身并不构成对任何特定解释、后续结果或澄清效果的保证；同样，澄清也并不必然意味着原表述存在错误，正如原表述未被证明错误，也不意味着它已经得到了充分证明。最后，为避免对以上内容作出超出其实际含义的推断，我想强调：这段话既不是对某一具体结论的完全肯定，也不是对该结论的完全否定，而是在现有条件下，对能够表达什么、不能确定什么，以及为什么暂时不宜作出更强断言所进行的一种有限说明。当然，这一说明本身也并非不受限制；如果需要，还可以进一步限定其适用范围，但是否有必要如此，仍取决于具体语境、实际目的，以及对表述精确程度的要求。以上仅供参考，不构成任何形式的绝对承诺；如有不同理解，应以相关事实、具体语境及进一步核实的结果为准，而不宜仅依据本段文字本身作出超出其明确含义的推断。</del>

😡😡😡😅😅给我恶心坏了。

</details>

### 2. 双层 TODO 与多任务并行
一旦秘书需要**“统筹全局，同时管好几个项目经理（Thread）”**，纯靠聊天记录在长对话压缩后迟早失忆。于是拆出双层 TODO：**“只给秘书看的私有 TODO 索引清单（一秘书对应一个）”** + **“秘书和项目经理都能看的单项目 `TODO.md`（一项目经理对应一个）”**。

关于多任务并行：秘书在主工作树 `.agents/t3-secretary/` 建好各项目的 `TODO.md`；改码任务按需启用宿主原生 worktree、默认复用主工作树 `.venv`，跨目录读写主工作树那份 `TODO.md`。

### 3. 调研要对抗审查，怎么不污染秘书？
碰到工程调研、架构选型这类需要双模型核对口径的活，保持扁平两层不动，按任务性质用**异构 PM**——写代码跑实验派给 GPT，调研定方案直接派给 Gemini 当项目经理，再让它在自己线程里挂上依赖技能 `$t3-adversarial`、请 GPT 当挑刺子代理。唇枪舌剑全消化在 PM 内部，秘书干干净净只收「推荐方案 + 共同见解 + 核心分歧点」。

### 4. ~~只恨财力不足😭~~ （已升级 Ultra 😋）
最初 Gemini 只有一个 20$ Pro 订阅、额度只有 GPT Pro 的 1/10，曾写过一版省额度外包配置把繁杂检索外包给 GPT 子代理。升级 Ultra 10x、额度充足后，[`prompts/gemini/AGENTS.md`](prompts/gemini/AGENTS.md) 已收敛回**优先使用 Antigravity 内置子代理（`invoke_subagent`）**，旧省额度外包版随之移除。

### 5. 一点写提示词的克制
**“现在基模越来越强大，很多工作流其实已被内化到大模型中。所以 SKILL 要精炼、少改已有内容，只添加必要功能和约束。”** 本仓库的 Skills 和 `AGENTS.md` 都尽量守住这条底线——只写清楚边界、权责和防踩坑护栏，不写长篇大论教大模型怎么走路。

## 通过 CC Switch 安装与更新

### 首次安装

- **方式一（手动添加，推荐）**：打开 CC Switch → **Skills → ⋯ → 仓库管理** → 添加仓库 `Hyperlovimia/agent-skills`、分支 `main`、技能路径留空 → 在 **发现** 页勾选安装。
- **方式二（深链接）**：复制下方链接在浏览器或运行框打开后，到 **发现** 页安装：

```text
ccswitch://v1/import?resource=skill&repo=Hyperlovimia/agent-skills&branch=main
```

### 后续更新与手动安装

- **CC Switch 更新**：进入 **Skills → 已安装 → 检查更新 → 更新 / 全部更新**。
- **手动安装**：克隆仓库后将所需 Skill 目录（含 `agents/`、`references/`、`scripts/`）复制到客户端 Skills 目录（如 `~/.agents/skills/`）：`git clone https://github.com/Hyperlovimia/agent-skills.git`。

## 配套全局提示词（Codex & Gemini `AGENTS.md`）

- **Codex 全局提示词**：[`prompts/codex/AGENTS.md`](prompts/codex/AGENTS.md)（[Raw 原文](https://raw.githubusercontent.com/Hyperlovimia/agent-skills/main/prompts/codex/AGENTS.md)）
  - 涵盖多会话与 Git worktree 隔离、写作与清理习惯、长时任务追踪（`wait_agent` / `Scheduled Task`）、静默委派与复杂度模型分工；将 [子代理配置片段](prompts/codex/config.toml) 合并到 `~/.codex/config.toml`。
- **Gemini（Antigravity + T3 Code）全局提示词**：[`prompts/gemini/AGENTS.md`](prompts/gemini/AGENTS.md)（[Raw 原文](https://raw.githubusercontent.com/Hyperlovimia/agent-skills/main/prompts/gemini/AGENTS.md)）
  - 涵盖多会话与 Git worktree 隔离、写作与清理习惯、长时任务追踪（`schedule` / `Scheduled Task`）、优先内置子代理（`invoke_subagent`）与 `$t3-adversarial` 默认跨 Provider 路由。

### 使用方式

- **通过 CC Switch 配置**：进入 **提示词** 对应客户端页面，新建或编辑预设并复制粘贴启用。
- **手动配置**：保存到 `~/.codex/AGENTS.md` 或 `~/.gemini/config/AGENTS.md`。因 T3 Code 只读取 `~/.gemini/AGENTS.md` 而非 `~/.gemini/config/AGENTS.md`，Windows 下为 Gemini 建一次硬链接即可：

```powershell
$src = "$env:USERPROFILE\.gemini\config\AGENTS.md"
$dst = "$env:USERPROFILE\.gemini\AGENTS.md"
if (-not (Test-Path $src)) { throw "源文件不存在: $src" }
if (Test-Path $dst) { throw "目标路径已存在: $dst" }
New-Item -ItemType HardLink -Path $dst -Target $src | Out-Null
fsutil hardlink list $dst
```

> **提示**：模型名称与仓库协作约定按个人环境替换；`AGENTS.md` 不会随 CC Switch 的 Skills 自动同步，更新后需同步到本地或预设。

<details>
<summary>已知问题：T3 Code 下 Gemini 内置子代理写文件 / 执行命令 60s 权限超时（#39029）与临时解法</summary>

- **现象与原因**：在 T3 Code 的 **Full access** 模式下，使用 [`prompts/gemini/AGENTS.md`](prompts/gemini/AGENTS.md) 派发 Antigravity 内置子代理（`invoke_subagent`）执行 `write_file`、`run_command`、跨工作区读取或调用 MCP 时，可能因后台子代理的审批请求未转发到 T3 Code，等待 60 秒后报 `timed out waiting for user response after 60s`。该问题为 T3 Code 已知上游 Bug（[pingdotgg/t3code#39029](https://github.com/pingdotgg/t3code/issues/39029)，修复 PR [pingdotgg/t3code#40447](https://github.com/pingdotgg/t3code/pull/40447) 尚未合并）。
- **临时解法（仅建议可控开发环境使用）**：打开 T3 Code 托管的 Antigravity Profile 配置文件（不要改全局 `~/.gemini/antigravity-cli/settings.json`）：
  - Windows：`%USERPROFILE%\.t3\userdata\providers\antigravity\<hash>\config\config.json`
  - macOS / Linux：`~/.t3/userdata/providers/antigravity/<hash>/config/config.json`

  保留原有字段（如 `plugins`），在顶层补充 `userSettings` 后**重启 T3 Code**（Antigravity 中 `Deny > Ask > Allow` 始终生效，可配合 `deny` 拦住高危操作；Windows PowerShell/CMD 命令规则需使用 `regex:` 前缀）：

  ```json
  {
    "plugins": {
      "swarm": {
        "enabled": true
      }
    },
    "userSettings": {
      "permissionPreset": "AGENT_PERMISSION_PRESET_TURBO",
      "autoExecutionPolicy": "CASCADE_COMMANDS_AUTO_EXECUTION_EAGER",
      "globalPermissionGrants": {
        "allow": [
          "command(*)",
          "read_file(*)",
          "write_file(*)",
          "read_url(*)",
          "execute_url(*)",
          "mcp(*)"
        ],
        "deny": [
          "command(rm -rf)",
          "command(regex:(^|[;&|]\\s*)rm\\s+.*-[a-zA-Z]*[rf])",
          "command(regex:(^|[;&|]\\s*)(Remove-Item|ri|del|rm)\\s+.*-(Recurse|Force))",
          "command(regex:(^|[;&|]\\s*)(rd|rmdir)\\s+/[sqSQ])",
          "command(regex:(^|[;&|]\\s*)git\\s+(reset\\s+--hard|clean\\s+-[a-zA-Z]*f|push\\s+.*--force))",
          "command(regex:(^|[;&|]\\s*)(format|diskpart|shutdown|Stop-Computer|Restart-Computer)\\b)",
          "write_file(.git/)",
          "write_file(/Users/<your-username>/.ssh)"
        ]
      }
    }
  }
  ```

- **注意**：上述 `allow` 会对该 Antigravity Profile 下的所有线程生效（含 Supervised 模式）；待 T3 Code 合并 `#40447` 并更新后，删除 `allow` 段即可恢复默认行为。

</details>

## 仓库维护与校验

本仓开发红线、全局决策笔记及提交前机械校验入口见 [AGENTS.md](AGENTS.md) 与 [决策笔记规范](docs/reference/agent-notes.md)。
