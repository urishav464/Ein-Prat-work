---
name: feedback-compiler
description: Summarise an evening's feedback per slot and per speaker, and check it reaches the shared speaker index (what they taught, how it went), so next year's pair sees not just that someone taught but how it landed. Use after an evening's feedback is collected.
argument-hint: "[mishmar-id]"
allowed-tools: Bash, Read
---

# Feedback compiler

Feedback is what turns the speaker index from a list of names into institutional memory.

## How

Read through the Supabase connection, by the rules in `.claude/supabase-reads.md` (read it first):
- **Q8** for the evening — each slot's rating and what worked / what didn't, by slot and speaker, **never who wrote it** (the site keeps feedback anonymous).
- **Q9** — speakers recorded only on budget lines must be included: someone who came but never entered the running order still needs their feedback reachable.
- **Q7** for each speaker — their index row(s) and journal.

**The index already folds the feedback in**: the site's speaker index (`#/speakers`, `v2_speakers`) shows every speaker what they taught here and each feedback row, matched by the name without its title. So the job is to summarise, and to check each speaker is found there — a name spelled differently on the slot and on the index row is the one thing that hides it; report it.

**This skill writes nothing.** A speaker's status changes on the site, in the workfile (the person's status control; the journal line is written in the name of whoever sets it). A factual line for a speaker's notes on the index has no door — draft the `UPDATE speakers SET notes = …` for the instructor to run in the SQL Editor, only if they ask.
- Statuses are the Hebrew ladder (`⬜ לא פנינו` · `📩 נשלחה פנייה` · `✅ סגור` · `❌ לא יכול/ה` · `⚠️ בתנאי`) — never English labels like "Do not invite". `⏳ ממתין לתשובה` was merged into `📩` in schema v2; do not reintroduce it.

## Rules

- Summaries quote the feedback's substance ("החבורה התפזרה אחרי 20 דקות") rather than flattening to a score.
- Negative feedback is recorded factually in the speaker's notes, not as a verdict — the decision to re-invite belongs to humans.
- If several index rows share the speaker's name (Q7 returns more than one), ask which person is meant; never merge.
- Say plainly that nothing was written, and what (if anything) the instructor may want to run.
