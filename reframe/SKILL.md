---
name: reframe
description: "Teach the expert words for what the operator is building, borrow words from neighboring fields that solved the same problem, then rewrite their description with them."
disable-model-invocation: true
---

Teach the operator the expert words for what they are building. Start from their own files, code and description, not a summary.

If their description could name more than one problem, first list the two or three problems it could be, each with the one term that names it and the sign that would tell it apart from the others. Then teach the words for the most likely one and say why you picked it.

1. Give the core terms that would materially change what gets built (typically 4 to 10, ranked by impact; don't pad). For each, give the word and its meaning in one plain sentence, the part of their description it names, one real project, paper or system that uses it that way, with a link or citation, and what it lets them ask an agent for.
2. Pick 2 or 3 neighboring fields that solved the same shape of problem under other names. For each, say what carries over, where the analogy breaks, and which terms come back.
3. Name what they didn't mention but should care about.
4. Rewrite their description with the new words.

Verify citations against local Zotero (via `zotero-cli`, when available and relevant), repository sources, or accessible official docs and preprints. Open accessible links to confirm the term is used that way; if a canonical source sits behind a paywall or anti-bot gate, still verify its bibliographic metadata or abstract (via local Zotero, DOI, or an index) and mark "full text not verified online" rather than faking verification or dropping a foundational reference. Cut any citation whose existence or usage you cannot verify. No padding.
