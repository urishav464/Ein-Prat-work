---
name: overdue-nudges
description: List open tasks past their recommended date and draft soft reminder messages for the pairs. Use when the instructor asks who is behind, or wants nudge messages to send.
argument-hint: "[mishmar-id | all]"
allowed-tools: Bash, Read
---

# Overdue nudges

**Deadlines here are "המלצה — לא חוק".** A reminder is a soft nudge from a partner, never a warning from a system. A DONE task never nags.

## How

- **Q3**'s `overdue` in `.claude/supabase-reads.md` (the Supabase connection, read-only — read the file's rules first): open tasks past their recommended date, evaluated in Postgres, with the evening, its pair (`owners`) and `days_late`.
- The soft wording is `dm.annotate_deadline`'s: «מומלץ היה לסגור N ימים קודם» — reuse it.
- Group by Mishmar, then by pair. `for` = «הזוג» means the task belongs to both partners; a name means that partner alone.
- An evening that already happened keeps only its feedback task open (the nightly close leaves it on purpose); a nudge about it is «שווה למלא את המשוב באתר», nothing more.

## Drafting

- Hebrew, warm, second person plural to the pair. Frame: what would help the evening, not what is late — e.g. "שווה לסגור את הנושא השבוע כדי שיישאר זמן טוב למרצים", not "המשימה באיחור".
- One message per pair covering all their overdue items, shortest path first (the current build phase's items lead).
- Include the recommended dates as context, marked as recommendations.
- The instructor sends the messages — the skill only drafts. Never send anything anywhere.
