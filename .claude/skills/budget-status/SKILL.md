---
name: budget-status
description: Report a Mishmar's (or the season's) spending against the ₪500-per-Mishmar indication, and suggest how to split between speakers and refreshments. Reports — never alarms. Use for any budget question.
argument-hint: "[mishmar-id | season]"
allowed-tools: Bash, Read
---

# Budget status

**The programme's principle, stated in the opening deck and `system_rules.md`: ₪500 per Mishmar is an average *indication* covering speakers AND refreshments together. There is deliberately no ceiling. Overrun is NOT an error** — it draws from the season-wide line and cheap evenings balance it.

So this skill **reports and never alarms**. The correct tone for an over-indication Mishmar is: "מעל האינדיקציה — לידיעה, לא לדאגה."

## How

Read through the Supabase connection, by the rules in `.claude/supabase-reads.md` (read it first; every query begins `set transaction read only;`):
- **Q1** — every evening with its `spent` and `days` (`days` < 0: it already happened).
- **Q3**'s `budget` — the season's total, how many evenings are behind us and what they cost: the average is over the evenings **that happened** (`past_spent / past_evenings`), never over all 18 — dividing by the whole season reads as a collapsing average all year. None happened yet → «עוד לא התקיים משמר», not 0.
- **Q9** — one evening's lines, split by `type` (מרצה / כיבוד / אחר). A «מרצה» line names a speaker who came, even one who never entered the running order.
- The sums are computed, never stored — nothing to write.

## Output

- Per Mishmar: spent so far, split speakers/refreshments/other, position vs the ₪500 indication (neutral wording).
- Season: total spent vs `18 × 500` as context (18 evenings on the calendar), list of over-indication evenings framed as information.
- Planning help, if asked: a reasonable default split is speaker travel/fee first, refreshments from the remainder — but note that many speakers come as volunteers (0 ₪ is common in the data).
- Never invent figures; missing amounts stay unknown, not estimated.
