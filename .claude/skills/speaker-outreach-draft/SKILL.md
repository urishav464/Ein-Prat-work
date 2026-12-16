---
name: speaker-outreach-draft
description: Draft a polite Hebrew outreach message/email to a potential speaker for a specific Mishmar topic, after checking the shared journal that no one else is already talking to them; once it was sent, the pair marks it on the site. Use when a pair is ready to contact a speaker.
argument-hint: "[speaker-name] [mishmar-id]"
allowed-tools: Bash, Read
---

# Speaker outreach draft

## Before drafting — the shared-index check

Ten trainees search for speakers in parallel; an unupdated journal is how two pairs approach the same person without knowing.

1. **Q7** in `.claude/supabase-reads.md` (the Supabase connection, read-only — read the file's rules first) — every index row of the name and its journal: has anyone already approached them this year? If yes, stop and surface it. **Q4** for the evening itself (date, topic, the slot).
2. A refusal (`❌ לא יכול/ה`) is almost always for a specific date — worth trying again for a different evening; say so.
3. Several rows sharing the name = the ה7 situation — ask which person is meant, never merge.

## The draft

- Hebrew, warm and specific: who we are (מדרשת עין פרת, משמר — ערב לימוד של חמישי בלילה), the topic and why *they* fit it (their real expertise from the index row — nothing invented), the date (Hebrew + Gregorian) and time window, and an honest note about the modest budget.
- Titles rejoined for address (the index row's `title` before the name).
- **Never invent contact details.** The draft carries none. Whether a way to reach them is stored is on the site's speaker index (`#/speakers`) — where it is empty, point to the stored institutional URL (Q7's `url`) where a human can find one; do not search for or guess emails/phones.

## After the user confirms it was sent

The journal is written on the site, in the name of whoever made the approach — not from here. Tell the pair: in the workfile (`#/m/<id>`), on the slot — «➕ מועמד» with the name if the person is not there yet — then the person's status → «📩 נשלחה פנייה». That one change writes the journal line every other pair sees. Several index rows of that name → ask which person is meant; never choose.
