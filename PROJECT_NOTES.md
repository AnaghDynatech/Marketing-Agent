# Project Notes

A running record of things explicitly requested to be documented here - added
only when asked, not automatically.

---

## Research Agent — topic scoring parameters

_Added 2026-12-02_

Each topic the Research Agent proposes gets a `score` from **0 to 100**. The
score itself is produced by the LLM (not computed by separate code) using a
fixed rubric given in its prompt (`backend/research_agent/llm_client.py`,
`SYSTEM_PROMPT` and `_WEB_SEARCH_EXTRACT_PROMPT`):

| Factor | Weight |
|---|---|
| Relevance to the target industry | 40 |
| Recency | 30 |
| Usefulness to a company (B2B) audience | 20 |
| Distinctness from the other topics chosen in the same batch | 10 |

Rules given to the model:
- Use the full 0-100 range; reserve 90+ for topics that are clearly the best.
- No two topics in the same returned batch may share the same score.
- Anything scoring below 50 is considered weak.

What the code itself enforces afterward (`llm_client.py`):
- Clamps any out-of-range score to 0-100.
- Rejects (and asks the model to retry once) if any two topics in the batch
  have the same score.
- Drops any topic scoring below `MIN_SCORE = 50` (`_finalize`).
- Sorts the remaining topics by score, highest first, and caps the list to
  the number requested.

### Example (for industry = "IT")

**Topic A: "Microsoft Copilot adds new agent orchestration features"**
(published 2 days ago, directly about a current IT product)

| Factor | Points earned | Out of |
|---|---|---|
| Relevance to IT | 35 | 40 |
| Recency (2 days old) | 28 | 30 |
| Usefulness to a company audience | 18 | 20 |
| Distinctness from other topics in the batch | 9 | 10 |
| **Total score** | **90** | 100 |

→ Kept, and ranked near the top (90+ means "clearly one of the best").

**Topic B: "General overview of cloud computing trends in 2020"**
(5+ years old, generic, similar to other cloud topics already picked)

| Factor | Points earned | Out of |
|---|---|---|
| Relevance to IT | 20 | 40 |
| Recency (5 years old) | 5 | 30 |
| Usefulness to a company audience | 10 | 20 |
| Distinctness (similar to other topics already chosen) | 5 | 10 |
| **Total score** | **40** | 100 |

→ **Dropped automatically** - 40 is below the `MIN_SCORE` cutoff of 50, so
this topic never reaches the Topics page, even though the model scored it.
