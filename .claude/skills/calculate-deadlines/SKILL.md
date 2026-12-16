---
name: calculate-deadlines
description: Check a Mishmar's task due dates against the rule that derives them from its date (topic −21d, speakers −14d, logistics −7d), and draft the fix for the instructor. Use when tasks are missing due dates, a Mishmar's date changed, or new tasks were added in bulk.
argument-hint: "[mishmar-id | all]"
allowed-tools: Bash, Read, Grep
---

# Calculate deadlines

Deadlines in this repo are **derived, never typed**, and they are **"המלצה — לא חוק"** — recommendations, not law. Never present them as hard deadlines.

## How

The rule lives in the database — use its SQL twins, never reimplement the offsets:

- `v2_private.classify_task(text)` maps a task description to a category (twin of `dm.classify_task`; the rule order is load-bearing — `אחרי` before `מרצים`, `לוגיסטיקה` before `תוכן`).
- `v2_private.due_date(gregorian_date, category)` applies the offsets (נושא −21, מרצים −14, הזמנה/כיבוד/קישוט/תוכן −7, לוגיסטיקה/יום המשמר 0, אחרי +7).
- The site already writes both on every task it adds (`v2_add_task`), so a missing date is rare — and on 16.12.2026 every task had both.

Read through the Supabase connection, by the rules in `.claude/supabase-reads.md` (read it first): **Q10** returns how many tasks lack a category or date, and every task whose stored date differs from the rule, with what the rule says.

**This skill writes nothing.** For one or two dates, point the pair or the instructor to the task editor on the site. For more (an evening that moved), draft one `UPDATE tasks t SET due_date = v2_private.due_date(m.gregorian_date, t.category) FROM mishmarim m WHERE m.id = t.mishmar_id AND t.id IN (…);` limited to the ids the instructor chose, show it, and let them run it in the SQL Editor.

## Rules

- Never overwrite a due date a human set — the site's task editor sets dates, so a stored date that differs from the rule is reported, and only the instructor decides which to change.
- `mishmarim.gregorian_date` is TEXT in d.m.Y (`15.10.2026`) — parse accordingly.
- Report per task (stored → derived); do not just say "differs".
- If a task's category is ambiguous, leave it and flag it rather than guessing.
