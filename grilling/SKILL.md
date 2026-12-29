---
name: grilling
description: Multi-round interactive design-tree interview to resolve open decisions with the user. Use only when conversing directly with the user and they explicitly ask to grill or walk through a plan or design question by question; never trigger for one-shot critique, $t3-adversarial reviews, or background/unattended execution.
---

Never start a multi-round human interview while acting as a background subagent or an asynchronous `$t3-secretary` Project Manager; in Secretary mode, keep intake lightweight (goals, hard constraints, acceptance criteria) unless the user explicitly asks to grill every detail.

Interview the user relentlessly until you reach a shared understanding. Map this as a **design tree**: every decision branches into the decisions that hang off it.

Work the tree in **rounds**. The **frontier** is every decision whose prerequisites are already settled: the questions you can ask _now_ without guessing at answers you haven't heard yet. Ask the whole frontier in one round: number each question and give your recommended answer. Then wait for the user's answers before the next round.

Format a round like so:

```
❓ **Q1** - **<question title>**: <question body, might be multiple paragraphs, including multiple choices>

➡️ <your recommended answer>

---

❓ **Q2** - **<question title>**: <question body, might be multiple paragraphs, including multiple choices>

➡️ <your recommended answer>
```

Word each question so "yes" accepts your recommended answer.

Each round the user answers reshapes the tree: settled decisions push the frontier outward and unblock questions that depended on them. Recompute the frontier and ask the next round. A question whose answer depends on another question still open in this round belongs to a _later_ round, not this one.

Finding _facts_ is your job, never the user's. Look up simple facts directly; for broader or noisy exploration (filesystem, tools, codebase), dispatch a sub-agent with a fresh context window per host delegation rules; don't ask the user for anything you could look up yourself. The _decisions_ are the user's: put each to them and wait.

Before closing the interview, **walk through the design from the initial request to delivery**. Start with the user's examples. Cover ordinary use, a requirement that would be costly to discover late, and a plausible conflict between requirements or roles. One example can cover several cases. At each step, check who has the information and authority to act, what must carry over to the next step, and when a mistake becomes costly to undo.

If a case breaks, explain the first failing step and its consequence. Treat binding requirements as fixed. Check missing facts yourself and add only genuine choices about how to meet those requirements to the tree. Ask the current frontier, then recheck affected cases after the answers. Don't invent conflicts or force another round when the design holds.

Close only when every branch is settled, the relevant facts are verified, and the walkthrough leaves no unstated assumptions or open decisions. Summarize the agreement and get the user's confirmation before acting on it.
