#!/usr/bin/env python3
"""Assign the season's trainees to the Mishmarim they build, and write the
result everywhere it is recorded. Deterministic (an exact search in a fixed
order), so re-running gives the same answer and produces no diff.

Writes:
  migrations/2026-09-assign-trainees.sql   — run in the Supabase SQL Editor
  Mishmer-section/2026-27/schedule.md      — the owners column
  Mishmer-section/2026-27/students.md      — the per-trainee table
  students_tasks.md                        — the «אחראים» lines (the first-run seed)

Rules, asserted below, not assumed:
  1. #01–#02 stay צוות — the staff build them.
  2. The evenings × 2 slots spread as evenly as they go over the trainees
     (16 × 2 = 32 over 8 since #08, #11 and #13 were cancelled → all eight
     get 4; it was 17 × 2 = 34 → six 4, two 5, and before that 19 × 2 = 38).
  3. Two different trainees per Mishmar, and all the season's pairs distinct.
  4. **MIN_BUILD_DAYS between a trainee's own evenings**, measured on the real
     calendar read from schedule.md — not "no two consecutive Mishmarim". The
     evenings are not evenly spaced (#03→#04 and #15→#16 are a fortnight
     apart, the rest a week), and the number that matters is the app's own
     build window: a topic is due 21 days before the evening. At a 14-day
     spacing the topic deadline of a pair's next Mishmar falls a week before
     their current one happens — they build the next evening out of the last
     week of this one. 21 days is what makes that stop.
  5. AWAY and TOGETHER — the season's two human facts, declared here so the
     draw honours them and the assertions prove it.
  6. CANCELLED evenings are out of the draw, and FIXED evenings keep their
     pair: the ones that happened, the one being built, and a pair the
     instructor placed by hand. The draw fills the rest around them.
"""
import itertools, re, sys
from pathlib import Path
from datetime import date, timedelta

# The eight trainees of תשפ״ז. איתי בן יהודה left the programme in September;
# his four evenings were redistributed and his row is deleted from the database.
# Later in September יעל שם טוב left too, and טליה קור took her four evenings
# unchanged. **טליה sits in יעל's list position on purpose — do not re-sort.**
# `rng.sample(NAMES, 2)` and the pool order read the index, so an in-place swap
# keeps the seeded draw identical and no other pair moves.
NAMES = ["איתי בן מנחם", "אלה מאיר", "זואה כהן", "יותם ספיר",
         "טליה קור", "כליל בלאוקופף", "רוני פרנקל", "רותם דרור"]

# name → students.id. FROZEN, never re-derived: these ids are already the live
# database's truth (and `students.id` is referenced by assignments, outreach,
# feedback and tasks). Re-shuffling them would rename all eight rows for
# nothing. **id 4 belonged to איתי בן יהודה and is retired** — a future
# trainee gets a new id, never his.
STUDENT_IDS = {
    "זואה כהן": 1, "אלה מאיר": 2, "רוני פרנקל": 3, "איתי בן מנחם": 5,
    "יותם ספיר": 6, "רותם דרור": 7, "כליל בלאוקופף": 9,
}
# Trainees who joined after the ids were frozen. They have no id here: the SQL
# inserts them BY NAME on MAX(id)+1 — exactly the id `apply_trainee_roster`
# gives them in the app — so the two paths agree whichever one runs first.
# A replacement is a new row, never a rename of the leaver's: the row carries
# the leaver's Google email (their login) and their outreach/search history.
NEW_TRAINEES = ("טליה קור",)
# Rows to remove, each guarded by the NAMES we expect to find on it (the
# person, or the «חניך N» placeholder of a database seeded before the names),
# so a DELETE can never take out a person who happens to sit on that id now.
RETIRED_ROWS = {4: ("איתי בן יהודה", "חניך 4"), 8: ("יעל שם טוב", "חניך 8"),
                10: ("חניך 10",)}

STAFF = (1, 2)
# Evenings cancelled after the draw: no Mishmar on 5.11 or on 26.11 (the
# instructor, 2.11.2026), and none on 10.12 after all (11.12.2026 — #12 on 3.12
# was held, #13 was not). Their rows stay in schedule.md marked «בוטל». The
# migration moves what an evening already holds to the evening named here
# (#08's speaker searches → #10: אלה + כליל had started building it), then
# deletes the row — and refuses to, rather than lose work, if the evening
# holds slots, a budget, logistics, feedback or a task someone worked on.
CANCELLED = {8: ("5.11.2026", 10), 11: ("26.11.2026", None), 13: ("10.12.2026", None)}
MISHMARIM = [m for m in range(3, 22) if m not in CANCELLED]     # #03–#21 less the cancelled
MIN_BUILD_DAYS = 21                     # = the app's topic deadline
_BASE, _EXTRA = divmod(2 * len(MISHMARIM), len(NAMES))
LOADS = sorted([_BASE] * (len(NAMES) - _EXTRA) + [_BASE + 1] * _EXTRA)
ROOT = Path(__file__).resolve().parent.parent
SCHEDULE_MD = ROOT / "Mishmer-section/2026-27/schedule.md"

# Mishmarim a trainee cannot take, whatever the draw says.
AWAY = {"אלה מאיר": {3, 4}}             # abroad until the day before 8.10
# Trainees who must share exactly one evening. אלה + זואה shared #13, and #13
# was cancelled (11.12.2026) with every later pair kept as told — so the
# constraint is lifted rather than met by moving anyone.
TOGETHER: tuple[str, str] | None = None
# Evenings whose pair is no longer the draw's to change. Since 11.12.2026 that
# is ALL of them: the evenings up to #12 have happened, and the trainees were
# told the pairs of #14–#21 (2.11.2026) — cancelling #13 moves nobody. (On
# 2.11.2026 it was #03–#07, #09 and #10 — אלה + כליל, the instructor's call when
# #08, which they had started, was cancelled.)
FIXED = {
    3: ("יותם ספיר", "רותם דרור"),      4: ("זואה כהן", "כליל בלאוקופף"),
    5: ("אלה מאיר", "טליה קור"),        6: ("איתי בן מנחם", "רותם דרור"),
    7: ("יותם ספיר", "רוני פרנקל"),     9: ("איתי בן מנחם", "זואה כהן"),
    10: ("אלה מאיר", "כליל בלאוקופף"),  12: ("טליה קור", "יותם ספיר"),
    14: ("כליל בלאוקופף", "רוני פרנקל"), 15: ("איתי בן מנחם", "טליה קור"),
    16: ("אלה מאיר", "רוני פרנקל"),     17: ("זואה כהן", "רותם דרור"),
    18: ("איתי בן מנחם", "כליל בלאוקופף"), 19: ("טליה קור", "רוני פרנקל"),
    20: ("אלה מאיר", "רותם דרור"),      21: ("זואה כהן", "יותם ספיר"),
}

# The pairs the trainees have been told (round G, 2.11.2026: #08 and #11
# cancelled, #10 to אלה + כליל, and the two moves that rebalanced the loads —
# טליה into #12, רוני into #16). Not a constraint — the search's preference,
# so that whatever the rules allow stays where the pairs expect it; `kept`
# prints how many slots survived, and all of them is the proof that a change
# moved nobody.
# Frozen here rather than read back out of schedule.md, so this script stays
# a pure function of its constants and a second run cannot drift.
PREFERRED = {
    3:  ("יותם ספיר", "רותם דרור"),      4:  ("זואה כהן", "כליל בלאוקופף"),
    5:  ("אלה מאיר", "טליה קור"),        6:  ("איתי בן מנחם", "רותם דרור"),
    7:  ("יותם ספיר", "רוני פרנקל"),
    9:  ("איתי בן מנחם", "זואה כהן"),    10: ("אלה מאיר", "כליל בלאוקופף"),
    12: ("טליה קור", "יותם ספיר"),
    14: ("כליל בלאוקופף", "רוני פרנקל"),
    15: ("איתי בן מנחם", "טליה קור"),    16: ("אלה מאיר", "רוני פרנקל"),
    17: ("זואה כהן", "רותם דרור"),       18: ("איתי בן מנחם", "כליל בלאוקופף"),
    19: ("טליה קור", "רוני פרנקל"),      20: ("אלה מאיר", "רותם דרור"),
    21: ("זואה כהן", "יותם ספיר"),
}


# The generated Markdown is read by people, so counts are spelled out.
HEB_NUM = {1: "אחד", 2: "שניים", 3: "שלושה", 4: "ארבעה", 5: "חמישה", 6: "שישה",
           7: "שבעה", 8: "שמונה", 9: "תשעה", 10: "עשרה"}


def read_dates() -> dict[int, date]:
    """The real calendar, read from schedule.md — the season's source of truth.
    Copying the dates into this file would create a second one."""
    out = {}
    for mid, d, m, y in re.findall(r"^\| (\d\d) \| (\d+)\.(\d+)\.(\d{4}) \|",
                                   SCHEDULE_MD.read_text(encoding="utf-8"), flags=re.M):
        out[int(mid)] = date(int(y), int(m), int(d))
    missing = [m for m in MISHMARIM if m not in out]
    assert not missing, f"schedule.md has no date for {missing}"
    return out


def search(dates: dict[int, date]):
    """The assignment that keeps the most slots where the pairs expect them,
    found exactly rather than drawn. The evenings are filled in date order,
    each from the trainees who are free, not away, under their load and far
    enough from their own previous evening; the pair the trainees were told
    is tried first, and a branch is dropped the moment it can no longer beat
    the best one found or still reach every load. Exact, because a draw can
    miss: once the early evenings were fixed (2.11.2026) the seeded greedy
    draw dead-ended at #19–#21 in all of 150,000 tries, while complete
    assignments existed. Deterministic: the order tried is fixed, and the
    first assignment with the best score wins."""
    top = _BASE + 1
    load = {n: 0 for n in NAMES}
    last: dict[str, date | None] = {n: None for n in NAMES}
    pairs: dict[int, tuple] = {}
    used: set = set()
    for mid in MISHMARIM:
        if mid in FIXED:                     # a fact, not a choice
            pr = tuple(sorted(FIXED[mid]))
            assert pr not in used, f"#{mid}: a fixed pair repeats"
            used.add(pr)
            pairs[mid] = pr
            for n in pr:
                load[n] += 1
                last[n] = dates[mid]
    rest = [m for m in MISHMARIM if m not in FIXED]
    best: dict = {"score": -1, "pairs": None}

    def feasible(i: int) -> bool:
        slots = 2 * (len(rest) - i)
        short = sum(max(0, _BASE - load[n]) for n in NAMES)
        over = sum(1 for n in NAMES if load[n] == top)
        return short <= slots and over <= _EXTRA and all(v <= top for v in load.values())

    def go(i: int, score: int) -> None:
        if score + 2 * (len(rest) - i) <= best["score"] or not feasible(i):
            return
        if i == len(rest):
            if sorted(load.values()) == LOADS and (TOGETHER is None or any(set(p) == set(TOGETHER) for p in pairs.values())):
                best["score"], best["pairs"] = score, dict(pairs)
            return
        mid = rest[i]
        # who may have this evening, the evening's previous holders first
        free = [n for n in NAMES
                if load[n] < top and mid not in AWAY.get(n, ())
                and (last[n] is None or (dates[mid] - last[n]).days >= MIN_BUILD_DAYS)]
        options = [tuple(sorted(pr)) for pr in itertools.combinations(free, 2)]
        options = [pr for pr in options if pr not in used]
        options.sort(key=lambda pr: -len(set(pr) & set(PREFERRED[mid])))
        for pr in options:
            prev = {n: last[n] for n in pr}
            used.add(pr)
            pairs[mid] = pr
            for n in pr:
                load[n] += 1
                last[n] = dates[mid]
            go(i + 1, score + len(set(pr) & set(PREFERRED[mid])))
            for n in pr:
                load[n] -= 1
                last[n] = prev[n]
            del pairs[mid]
            used.discard(pr)

    fixed_score = sum(len(set(pairs[m]) & set(PREFERRED[m])) for m in FIXED)
    go(0, fixed_score)
    return best["pairs"]


def kept(pairs) -> int:
    """How many of the slots a candidate leaves where the pairs expect them."""
    return sum(len(set(pairs[m]) & set(PREFERRED[m])) for m in MISHMARIM)


def main():
    dates = read_dates()
    # every assignment the search returns obeys every rule, so «best» only
    # means «moves the fewest pairs»
    pairs = search(dates)
    assert pairs, "no assignment satisfied the rules"
    # ---- assertions: the rules, checked, not assumed ----
    load = {n: 0 for n in NAMES}
    seen = set()
    when: dict[str, list[date]] = {n: [] for n in NAMES}
    for mid in MISHMARIM:
        a, b = pairs[mid]
        assert a != b, f"#{mid} has one trainee twice"
        assert (a, b) not in seen, f"pair repeats at #{mid}"
        seen.add((a, b))
        for n in (a, b):
            load[n] += 1
            when[n].append(dates[mid])
            assert mid in FIXED or mid not in AWAY.get(n, ()), f"{n} is away for #{mid}"
        if mid in FIXED:
            assert set(pairs[mid]) == set(FIXED[mid]), f"#{mid} is fixed to {FIXED[mid]}"
    assert not set(CANCELLED) & set(pairs), "a cancelled evening was drawn"
    assert sorted(load.values()) == LOADS, load
    for n, days in when.items():
        gaps = [(y - x).days for x, y in zip(days, days[1:])]
        assert all(g >= MIN_BUILD_DAYS for g in gaps), (n, gaps)
    assert TOGETHER is None or any(set(p) == set(TOGETHER) for p in pairs.values()), TOGETHER
    assert set(STUDENT_IDS) | set(NEW_TRAINEES) == set(NAMES), "STUDENT_IDS/NEW_TRAINEES and NAMES disagree"
    assert not set(STUDENT_IDS) & set(NEW_TRAINEES), "a trainee is both frozen and new"
    assert not {w for who in RETIRED_ROWS.values() for w in who} & set(NAMES), \
        "a retired row carries a current name"
    # ---- SQL ----
    sql = [f"-- The season's {len(NAMES)} trainees and the evenings they build.",
           "-- Generated by scripts/assign_trainees.py (an exact search). Idempotent: run as often as needed.",
           "BEGIN;"]
    for n in NAMES:
        if n in STUDENT_IDS:
            sql.append(f"UPDATE students SET name = '{n}' WHERE id = {STUDENT_IDS[n]};")
    # New trainees before the DELETEs — the app inserts before it deletes too,
    # so MAX(id)+1 is the same number on both paths.
    # The MAX sits in a subquery on purpose: an aggregate with no GROUP BY
    # returns one row even when WHERE filters out every row, so the flat
    # «SELECT MAX(id)+1 … WHERE NOT EXISTS» inserts id 1 on the second run.
    for n in NEW_TRAINEES:
        sql.append("INSERT INTO students (id, name, role) SELECT top.id + 1, "
                   f"'{n}', 'student' FROM (SELECT COALESCE(MAX(id), 0) AS id FROM students) top "
                   f"WHERE NOT EXISTS (SELECT 1 FROM students WHERE name = '{n}');")
    for dead, who in sorted(RETIRED_ROWS.items()):
        names_in = ", ".join(f"'{w}'" for w in who)
        sql.append(f"DELETE FROM students WHERE id = {dead} AND name IN ({names_in});"
                   "   -- assignments cascade; other student_id refs go NULL")
    # The cancelled evenings: refuse if one holds work that a delete would
    # lose, move what moves (the topic if the target has none, the speaker
    # searches and the outreach journal's rows), then delete — each DELETE
    # guarded by the date, so it can only ever take out the evening meant.
    gone = ", ".join(str(m) for m in sorted(CANCELLED))
    # A task moved off «TO DO» is someone's work — except a DONE stamped after
    # the evening's date: that is the past-evening closer's (dm.close_past_
    # mishmar_tasks, and its nightly twin in v2.sql), which closes an evening
    # from the day after it, and #13 was cancelled the day after its date.
    # A saved speaker scan moves with an evening that has a target; one with
    # none would cascade away with it (speaker_searches is ON DELETE CASCADE).
    def worked(mid: int, when_: str) -> str:
        d, mo, y = (int(x) for x in when_.split("."))
        after = date(y, mo, d) + timedelta(days=1)
        return (f" OR EXISTS (SELECT 1 FROM tasks WHERE mishmar_id = {mid} AND status <> 'TO DO'"
                f" AND NOT (status = 'DONE' AND updated_at >= timestamptz '{after.isoformat()} 00:00 Asia/Jerusalem'))")
    lost = ", ".join(str(m) for m, (_, into) in sorted(CANCELLED.items()) if not into) or "NULL"
    sql.append("-- The cancelled evenings: nothing a delete would lose, or stop here.")
    sql.append("DO $$ BEGIN IF EXISTS (SELECT 1 FROM lessons WHERE mishmar_id IN (%s))"
               " OR EXISTS (SELECT 1 FROM budget WHERE mishmar_id IN (%s))"
               " OR EXISTS (SELECT 1 FROM logistics_items WHERE mishmar_id IN (%s))"
               " OR EXISTS (SELECT 1 FROM feedback WHERE mishmar_id IN (%s))"
               " OR EXISTS (SELECT 1 FROM speaker_searches WHERE mishmar_id IN (%s))"
               "%s"
               " THEN RAISE EXCEPTION 'a cancelled evening (%s) holds slots, budget, logistics, feedback,"
               " a saved speaker search or a task in progress — move it by hand first'; END IF; END $$;"
               % (gone, gone, gone, gone, lost,
                  "".join(worked(m, w) for m, (w, _) in sorted(CANCELLED.items())), gone))
    for mid, (when_, into) in sorted(CANCELLED.items()):
        if into:
            sql.append(f"UPDATE mishmarim SET topic = (SELECT topic FROM mishmarim WHERE id = {mid}) "
                       f"WHERE id = {into} AND coalesce(topic, '') = '' "
                       f"AND (SELECT coalesce(topic, '') FROM mishmarim WHERE id = {mid}) <> '';")
            sql.append(f"UPDATE speaker_searches SET mishmar_id = {into} WHERE mishmar_id = {mid};")
            sql.append(f"UPDATE speaker_outreach SET mishmar_id = {into} WHERE mishmar_id = {mid};")
        sql.append(f"DELETE FROM mishmarim WHERE id = {mid} AND gregorian_date = '{when_}';"
                   "   -- its template tasks and assignments cascade")
    sql.append(f"DELETE FROM assignments WHERE mishmar_id BETWEEN {MISHMARIM[0]} AND {MISHMARIM[-1]};")
    for mid in MISHMARIM:
        for n in pairs[mid]:
            if n in STUDENT_IDS:
                sql.append("INSERT INTO assignments (mishmar_id, student_id) VALUES "
                           f"({mid}, {STUDENT_IDS[n]}) ON CONFLICT DO NOTHING;")
            else:
                sql.append("INSERT INTO assignments (mishmar_id, student_id) "
                           f"SELECT {mid}, id FROM students WHERE name = '{n}' ON CONFLICT DO NOTHING;")
    sql.append("COMMIT;")
    (ROOT / "migrations").mkdir(exist_ok=True)
    (ROOT / "migrations/2026-09-assign-trainees.sql").write_text("\n".join(sql) + "\n", encoding="utf-8")

    def owners(mid):
        return " + ".join(pairs[mid])
    # ---- schedule.md: the owners column of #03–#21 ----
    sched = SCHEDULE_MD
    txt = sched.read_text(encoding="utf-8")
    def fix_row(m):
        mid = int(m.group(1))
        # staff evenings keep their owners; a cancelled one is marked by hand («בוטל», ❌)
        if mid in STAFF or mid in CANCELLED:
            return m.group(0)
        return m.group(0).replace(m.group(2), owners(mid), 1)
    txt = re.sub(r"^\| (\d\d) \|[^\n]*?\| ((?:חניך \d+ \+ חניך \d+)|(?:[^|]+ \+ [^|]+?)) \|", fix_row, txt, flags=re.M)
    txt = re.sub(r"^האחראים הם [^\n]*\n",
                 f"האחראים הם {HEB_NUM[len(NAMES)]} החניכים של השנה — השיבוץ נוצר על ידי "
                 "`scripts/assign_trainees.py` ומוחל במסד דרך "
                 "`migrations/2026-09-assign-trainees.sql`.\n", txt, count=1, flags=re.M)
    sched.write_text(txt, encoding="utf-8")
    # ---- students_tasks.md: the seed's owners lines AND its index table ----
    # The first-run seed builds the student list from the index table's first
    # column and the assignments from the «אחראים» lines; both must carry the
    # real names, or a fresh database gets placeholders and no pairs.
    seed = ROOT / "students_tasks.md"
    t = seed.read_text(encoding="utf-8")
    # a cancelled evening leaves the seed whole — anchor, heading and tasks —
    # or a fresh database would create it, and the roster check would see an
    # evening the database no longer has
    for mid in CANCELLED:
        t = re.sub(rf'<a id="משמר-{mid:02d}"></a>\n.*?(?=<a id="משמר-|\Z)', "", t, flags=re.S)
    cur = None
    out = []
    in_index = False
    index_done = False
    for line in t.splitlines(keepends=True):
        m = re.match(r"### משמר #(\d\d) ", line)
        if m:
            cur = int(m.group(1))
        if cur is None and line.startswith("| חניך") and not index_done and not in_index:
            # header row of the index table: emit the header + one row per trainee
            in_index = True
            out.append("| חניך/ה | משמרים | סה״כ |\n|---|---|---|\n")
            for n in NAMES:
                mine = [mid for mid in MISHMARIM if n in pairs[mid]]
                cells = " · ".join(f"[#{mid:02d}](#משמר-{mid:02d})" for mid in mine)
                out.append(f"| {n} | {cells} | {len(mine)} |\n")
            continue
        if in_index:
            if line.startswith("|") and "**צוות**" not in line:
                continue              # the old header separator / placeholder rows
            if "**צוות**" in line:
                out.append(line)
                in_index = False
                index_done = True
                continue
        if cur is None and line.startswith("> **שמות:**"):
            line = (f"> **שמות:** {HEB_NUM[len(NAMES)]} החניכים של השנה — השיבוץ נוצר על ידי "
                    "`scripts/assign_trainees.py` ומוחל במסד דרך "
                    "`migrations/2026-09-assign-trainees.sql`; הזריעה הראשונה קוראת "
                    "את השמות מהטבלה שלמטה.\n")
        if cur and cur not in STAFF and "**אחראים:**" in line:
            line = re.sub(r"\*\*אחראים:\*\* (?:חניך \d+|[^+·]+?) \+ (?:חניך \d+|[^·\n]+?)(?= ·|\n)",
                          f"**אחראים:** {owners(cur)}", line)
        out.append(line)
    seed.write_text("".join(out), encoding="utf-8")
    # ---- students.md: rewritten table ----
    rows = []
    for n in NAMES:
        mine = [mid for mid in MISHMARIM if n in pairs[mid]]
        gaps = [(dates[b] - dates[a]).days for a, b in zip(mine, mine[1:])]
        rows.append(f"| {n} | {', '.join(f'{mid:02d}' for mid in mine)} | "
                    f"{len(mine)} | {min(gaps)} ימים |")
    total = sum(len(p) for p in pairs.values())
    more = sum(1 for n in NAMES if load[n] == _BASE + 1)
    cancelled = " ו-".join(f"#{m:02d} ({w[:-5]})" for m, (w, _) in sorted(CANCELLED.items()))
    students = ROOT / "Mishmer-section/2026-27/students.md"
    students.write_text(
        "# חניכים — תשפ״ז / 2026-27\n\n"
        f"> {HEB_NUM[len(NAMES)]} חניכים. השיבוץ מכסה **משמרים #03–21 בלבד** — #01 (משמר בוגרים) ו-#02 נבנים על ידי הצוות,\n"
        f"> ו-{cancelled} בוטלו (2.11.2026 ו-11.12.2026).\n"
        "> נוצר על ידי `scripts/assign_trainees.py` (חיפוש מלא בסדר קבוע, ולכן ניתן לשחזור), ומוחל במסד דרך\n"
        "> `migrations/2026-09-assign-trainees.sql`. המסד הוא האמת; הקבצים כאן מתעדים אותו.\n\n"
        f"## השיבוץ\n\nסך הכל {total} שיבוצים ({len(MISHMARIM)} משמרים × 2) על {len(NAMES)} חניכים: "
        + (f"{HEB_NUM[more]} עם {_BASE + 1} משמרים ו{HEB_NUM[len(NAMES) - more]} עם {_BASE}.\n\n" if more
           else f"כל אחד ואחת עם {_BASE} משמרים.\n\n") +
        "| חניך/ה | משמרים | סה״כ | מרווח מינימלי |\n|---|---|---|---|\n" + "\n".join(rows) + "\n\n"
        "## כללי השיבוץ\n\n1. **שני אחראים לכל משמר** — לא ל-#01–02.\n"
        f"2. **עומס מאוזן** — {total} שיבוצים על {len(NAMES)} = {total / len(NAMES):.2f} בממוצע; "
        + (f"{more}×{_BASE + 1} + {len(NAMES) - more}×{_BASE}.\n" if more else f"{len(NAMES)}×{_BASE}.\n") +
        f"3. **בלי זוגות חוזרים** — {len(MISHMARIM)} הזוגות שונים זה מזה "
        f"(מתוך {len(NAMES) * (len(NAMES) - 1) // 2} האפשריים).\n"
        f"4. **חלון בנייה מלא** — לפחות {MIN_BUILD_DAYS} ימים בין שני משמרים של אותו אדם, בלוח השנה\n"
        "   האמיתי ולא בספירת משבצות. זה בדיוק התאריך המומלץ לסגירת נושא שהאפליקציה מחשבת\n"
        "   (‎21 יום לפני הערב), ולכן אף זוג לא בונה משמר מתוך השבוע האחרון של המשמר הקודם שלו.\n"
        "5. **אילוצים אישיים** — נרשמים ב-`AWAY` וב-`TOGETHER` בראש הסקריפט, ונבדקים בהרצה.\n"
        f"6. **מה שכבר נקבע לא זז** — מאז 11.12.2026 כל הזוגות קבועים (`FIXED`): המשמרים שהתקיימו,\n"
        f"   והזוגות של המשמרים הבאים כפי שנמסרו לחניכים. {cancelled} בוטלו (`CANCELLED`).\n",
        encoding="utf-8")
    print("student ids:", {n: STUDENT_IDS.get(n, "MAX+1") for n in NAMES})
    print(f"kept {kept(pairs)}/{total} slots from the previous pairing")
    for mid in MISHMARIM:
        moved = " *" if set(pairs[mid]) != set(PREFERRED[mid]) else "  "
        print(f" {moved}#{mid:02d} {dates[mid].strftime('%d.%m')}: {owners(mid)}")
    print("load:", load)
    print("wrote migrations/2026-09-assign-trainees.sql, schedule.md, students.md, students_tasks.md")


if __name__ == "__main__":
    main()
