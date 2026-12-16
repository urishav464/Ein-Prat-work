"""Prove v2's doors leak nothing — against the harness's local PostgreSQL 16.

    python3 scripts/harness/db.py up
    python3 web/supabase/test_v2.py [--on N] [--export web/src/demo.json]
                                    [--export-workfile web/src/demo_workfile.json]
                                    [--export-dashboard web/src/demo_dashboard.json]
                                    [--export-speakers web/src/demo_speakers.json]

Builds a throwaway copy of the fixture (`db.py fresh v2test`), gives it the
grants a Supabase project hands out by itself — every table, sequence and new
function open to `anon` and `authenticated` — then runs supabase_schema.sql
over that (its REVOKEs are what stands between the public anon key and the
data) and v2.sql TWICE (it must be idempotent), links one trainee's Google
address, and checks, as the roles Supabase gives a browser:

  v2_my_home()
    anon                              → may not even call it
    authenticated, no claims          → «signed_out»
    authenticated, an e-mail sign-up  → «wrong_provider» (Google only)
    authenticated, unknown address    → «not_linked»
    authenticated, the linked address → «ok», case-insensitively, with ONLY
        that trainee's evenings and tasks — never the partner's own task —
        and no phone / contact / e-mail / details key anywhere in the answer
    the instructor's address (on the role='instructor' row) → «instructor»
        and the trainees to choose from — ids and names, nothing else; an
        address on a trainee's row AND the instructor's → the trainee
  v2_home_as(trainee)
    the instructor → exactly that trainee's own v2_my_home() answer
    anon, signed out, e-mail sign-up, a trainee, unknown address → refused
    the instructor's own row, an id that does not exist → «not_found»
  v2_set_task_status(task, status)
    anon, signed out, e-mail sign-up, unknown address, the instructor →
        refused, nothing changes
    the linked trainee, a pair task of their evening  → «ok»: status and
        updated_at change, and no other column; the partner's own task too
        (both of the pair see it on the workfile, as in the Streamlit app)
    another evening's task, a task that does not exist → «forbidden»; a
        status outside the table's three → «invalid_status»
  v2_workfile(evening)
    the pair's own evening → every task of it, its slots and their people;
        a phone ONLY inside lessons[].people[], no e-mail / contact anywhere
    another evening, unknown address → «forbidden»; anon cannot call
    the instructor → any evening, «viewer: instructor»; a missing one → not_found
  v2_add_task / v2_edit_task / v2_delete_task
    add: category and due date exactly what dm.add_task writes for the same
        text (dm.classify_task / dm.compute_due_date), a pair task, not
        generated; a bad category / empty or long text / another evening /
        the instructor → refused, nothing inserted
    edit: title, details, due date and slot change and nothing else; empty
        title kept, empty details cleared, no date kept; a slot of another
        evening, another evening's task, the instructor → refused, unchanged
    delete: another evening's task, the instructor → refused, still there
  the structure doors (v2_set_topic … v2_remove_person, stage 2ב)
    anon, signed out, e-mail sign-up, unknown address, another evening's
        slot or person, one that does not exist, the instructor → refused at
        every one of the nine, and nothing anywhere changes
    an empty topic, an unknown kind of slot, 4 minutes, a javascript: link,
        a fifth room, an invented status → refused by name
    a person added → «ok», and the answer IS a fresh v2_workfile (a phone only
        on a slot's people, no e-mail / contact); a status → one journal line
        in the trainee's name; removed → gone. What the doors write is
        test_v2_structure.py's: step for step against data_manager
  stage 3 of leaving Streamlit
    v2_speakers() — every linked trainee and the instructor: every speaker,
        the index's contact (the instructor's decision, 14.12.2026), the
        journal with who asked, what they taught (a titled name on a panel
        slot still found), the feedback without who wrote it; no e-mail,
        phone, student_id or task details; domains = dm.classify_domains;
        anon, signed out, e-mail sign-up, unknown address → refused
    the instructor's v2_my_home() carries the season's dashboard — every
        task, slot, journal line and budget line, no note or trainee id —
        and a trainee's answer has not gained a key
    v2_set_start_time(ids, HH:MM) — the instructor only; '25:00', '8:5', ''
        refused; ' 8:05 ' → «08:05» and the slots reflowed from it
    v2_reset_evening(evening) — the pair or the instructor; another pair's
        evening, a missing one, anon … refused. The evening empties, the
        template's tasks come back with dm's due dates, the journal stays
  the twins
    every needle of dm._CATEGORY_RULES and every task text in the fixture
    classifies the same in SQL; every category × date gets the same due date
  the catalog
    anon / authenticated hold no privilege on any table, view or sequence in
    `public`; EXECUTE on exactly the twenty-nine doors, for `authenticated`
    only, and on v2_ping for `anon` too; and no way into `v2_private`, the
    schema behind them

`--on N` picks a trainee of evening N. `--export PATH` writes the «ok» answer,
names replaced by placeholders, as the front end's demo data, and
`--export-workfile PATH` that trainee's workfile of evening N the same way —
every person's name and phone replaced, links, notes and task details
dropped. `--export-dashboard PATH` writes the instructor's home and
`--export-speakers PATH` the index the same way, for check_ui.py — names,
contacts, notes and who asked replaced. Prints one JSON line; exit 1 on any
failed check."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SQL = Path(__file__).with_name("v2.sql")
EMAIL = "trainee.test@example.org"
FORBIDDEN_KEYS = {"phone", "contact", "email", "details", "notes"}
GOOGLE = {"app_metadata": {"provider": "google"}}

# What a new Supabase project grants before any SQL of ours runs (its own
# setup migration): the public roles get everything, now and for every object
# created later. The local fixture never had these, so without them a
# «permission denied» below would prove nothing.
SUPABASE_DEFAULTS = """
GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;
GRANT ALL ON ALL TABLES    IN SCHEMA public TO anon, authenticated;
GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO anon, authenticated;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES    TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON FUNCTIONS TO anon, authenticated, service_role;
"""

# every privilege the public roles still hold in `public` and `v2_private`,
# one row each
LEAKS = """
SELECT 'relation', c.relname, r.role
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 CROSS JOIN (VALUES ('anon'), ('authenticated')) AS r(role)
 WHERE n.nspname IN ('public', 'v2_private') AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
   AND has_table_privilege(r.role, c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER')
UNION ALL
SELECT 'sequence', c.relname, r.role
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 CROSS JOIN (VALUES ('anon'), ('authenticated')) AS r(role)
 WHERE n.nspname IN ('public', 'v2_private') AND c.relkind = 'S'
   AND has_sequence_privilege(r.role, c.oid, 'USAGE, SELECT, UPDATE')
UNION ALL
SELECT 'function', n.nspname || '.' || p.proname, r.role
  FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
 CROSS JOIN (VALUES ('anon'), ('authenticated')) AS r(role)
 WHERE n.nspname IN ('public', 'v2_private') AND has_function_privilege(r.role, p.oid, 'EXECUTE')
UNION ALL
SELECT 'schema', 'v2_private', r.role
  FROM (VALUES ('anon'), ('authenticated')) AS r(role)
 WHERE has_schema_privilege(r.role, 'v2_private', 'USAGE')
 ORDER BY 1, 2, 3
"""
EXPECTED_LEAKS = [["function", "public.v2_accounts", "authenticated"],
                  ["function", "public.v2_add_budget", "authenticated"],
                  ["function", "public.v2_add_feedback", "authenticated"],
                  ["function", "public.v2_add_logistics", "authenticated"],
                  ["function", "public.v2_add_person", "authenticated"],
                  ["function", "public.v2_add_slot", "authenticated"],
                  ["function", "public.v2_add_task", "authenticated"],
                  ["function", "public.v2_delete_budget", "authenticated"],
                  ["function", "public.v2_delete_logistics", "authenticated"],
                  ["function", "public.v2_delete_slot", "authenticated"],
                  ["function", "public.v2_delete_task", "authenticated"],
                  ["function", "public.v2_edit_person", "authenticated"],
                  ["function", "public.v2_edit_task", "authenticated"],
                  ["function", "public.v2_home_as", "authenticated"],
                  ["function", "public.v2_link_account", "authenticated"],
                  ["function", "public.v2_my_home", "authenticated"],
                  # the one door for the anon key: no table, no person (the keep-alive, the version)
                  ["function", "public.v2_ping", "anon"],
                  ["function", "public.v2_ping", "authenticated"],
                  ["function", "public.v2_remove_person", "authenticated"],
                  ["function", "public.v2_reopen_slot", "authenticated"],
                  ["function", "public.v2_reset_evening", "authenticated"],
                  ["function", "public.v2_save_slot", "authenticated"],
                  ["function", "public.v2_set_invitation", "authenticated"],
                  ["function", "public.v2_set_logistics_done", "authenticated"],
                  ["function", "public.v2_set_person_status", "authenticated"],
                  ["function", "public.v2_set_start_time", "authenticated"],
                  ["function", "public.v2_set_task_status", "authenticated"],
                  ["function", "public.v2_set_topic", "authenticated"],
                  ["function", "public.v2_speakers", "authenticated"],
                  ["function", "public.v2_workfile", "authenticated"]]
INSTRUCTOR = "instructor.test@example.org"


def dsn_for(name: str) -> str:
    r = subprocess.run([sys.executable, str(ROOT / "scripts/harness/db.py"), "fresh", name],
                       capture_output=True, text=True, cwd=ROOT)
    out = json.loads(r.stdout.strip().splitlines()[-1])
    if not out.get("ok"):
        raise SystemExit(json.dumps(out))
    return out["dsn"]


def keys_in(obj) -> set:
    found = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            found.add(k)
            found |= keys_in(v)
    elif isinstance(obj, list):
        for v in obj:
            found |= keys_in(v)
    return found


def main(argv: list[str]) -> int:
    import psycopg2
    sys.path.insert(0, str(ROOT))
    import logging
    import streamlit                   # noqa: F401 — creates its loggers, then quiet them:
    logging.getLogger("streamlit.runtime.caching.cache_data_api").setLevel(logging.ERROR)
    import data_manager as dm          # the twins are checked against the real rules
    export = argv[argv.index("--export") + 1] if "--export" in argv else None
    export_wf = argv[argv.index("--export-workfile") + 1] if "--export-workfile" in argv else None
    export_dash = argv[argv.index("--export-dashboard") + 1] if "--export-dashboard" in argv else None
    export_sp = argv[argv.index("--export-speakers") + 1] if "--export-speakers" in argv else None
    conn = psycopg2.connect(dsn_for("v2test"))
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute(SUPABASE_DEFAULTS)
    # a stand-in for pg_cron's cron.schedule (named jobs replace each other, as
    # in pg_cron ≥ 1.4), so v2.sql's scheduling block runs here as it does live
    cur.execute("""CREATE SCHEMA IF NOT EXISTS cron;
                   CREATE TABLE IF NOT EXISTS cron.job (jobname text PRIMARY KEY, schedule text, command text);
                   CREATE OR REPLACE FUNCTION cron.schedule(job_name text, schedule text, command text)
                   RETURNS bigint LANGUAGE sql AS $$
                       INSERT INTO cron.job VALUES (job_name, schedule, command)
                       ON CONFLICT (jobname) DO UPDATE SET schedule = EXCLUDED.schedule, command = EXCLUDED.command
                       RETURNING 1::bigint $$""")
    cur.execute((ROOT / "supabase_schema.sql").read_text(encoding="utf-8"))
    sql = SQL.read_text(encoding="utf-8")
    cur.execute(sql)
    cur.execute(sql)                                  # idempotent
    cur.execute("SELECT jobname, schedule, command FROM cron.job")
    jobs = cur.fetchall()
    # Supabase's auth.users, as far as the account doors read it
    cur.execute("""CREATE SCHEMA IF NOT EXISTS auth;
                   CREATE TABLE IF NOT EXISTS auth.users (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                       email text, last_sign_in_at timestamptz, raw_app_meta_data jsonb)""")

    # the trainee: the first student with evenings (or on evening N with --on N —
    # the fixture's #05 has a timeline, so its demo carries slot tasks); the
    # partner on their first evening
    on = int(argv[argv.index("--on") + 1]) if "--on" in argv else None
    cur.execute("""SELECT s.id, s.name FROM students s
                    WHERE s.role = 'student'
                      AND EXISTS (SELECT 1 FROM assignments a WHERE a.student_id = s.id
                                     AND (%s::int IS NULL OR a.mishmar_id = %s::int))
                    ORDER BY s.id LIMIT 1""", (on, on))
    me_id, me_name = cur.fetchone()
    cur.execute("UPDATE students SET email = %s WHERE id = %s", (EMAIL, me_id))
    cur.execute("SELECT mishmar_id FROM assignments WHERE student_id = %s ORDER BY 1", (me_id,))
    my_mids = [r[0] for r in cur.fetchall()]
    cur.execute("""SELECT a.student_id FROM assignments a
                    WHERE a.mishmar_id = %s AND a.student_id <> %s LIMIT 1""", (my_mids[0], me_id))
    partner = cur.fetchone()
    # a task that belongs to the PARTNER alone must not reach this trainee
    partner_task = None
    if partner:
        cur.execute("""UPDATE tasks SET student_id = %s
                        WHERE id = (SELECT id FROM tasks WHERE mishmar_id = %s ORDER BY id LIMIT 1)
                        RETURNING id""", (partner[0], my_mids[0]))
        partner_task = cur.fetchone()[0]

    checks: dict[str, bool] = {}

    def call(role: str, claims: dict | None, sql: str = "SELECT public.v2_my_home()", args=()):
        cur.execute("RESET ROLE")
        cur.execute("SELECT set_config('request.jwt.claims', %s, false)",
                    (json.dumps(claims) if claims is not None else "",))
        cur.execute(f"SET ROLE {role}")
        try:
            cur.execute(sql, args)
            return cur.fetchone()[0]
        except psycopg2.errors.InsufficientPrivilege:
            return "denied"
        finally:
            cur.execute("RESET ROLE")

    # ---- reading: v2_my_home()
    checks["anon cannot call"] = call("anon", {"email": EMAIL, **GOOGLE}) == "denied"
    checks["no claims → signed_out"] = (call("authenticated", None) or {}).get("status") == "signed_out"
    checks["e-mail sign-up → wrong_provider"] = (call("authenticated", {
        "email": EMAIL, "app_metadata": {"provider": "email"}}) or {}).get("status") == "wrong_provider"
    checks["unknown address → not_linked"] = (call("authenticated", {
        "email": "someone@example.org", **GOOGLE}) or {}).get("status") == "not_linked"
    ok = call("authenticated", {"email": EMAIL.upper(), **GOOGLE})
    checks["linked address → ok (case-insensitive)"] = isinstance(ok, dict) and ok.get("status") == "ok"
    if checks["linked address → ok (case-insensitive)"]:
        got_mids = sorted(m["id"] for m in ok["mishmarim"])
        checks["only my evenings"] = got_mids == my_mids
        checks["only tasks of my evenings"] = all(t["mishmar_id"] in my_mids for t in ok["tasks"])
        checks["not the partner's own task"] = all(t["id"] != partner_task for t in ok["tasks"])
        checks["no phone/contact/email/details key"] = not (keys_in(ok) & FORBIDDEN_KEYS)
        checks["has tasks"] = len(ok["tasks"]) > 0

    # ---- the instructor: a list to choose from, then each trainee's own answer
    cur.execute("SELECT id FROM students WHERE role = 'instructor' ORDER BY id LIMIT 1")
    inst_id = (cur.fetchone() or [None])[0]
    checks["the fixture has an instructor row"] = inst_id is not None
    cur.execute("UPDATE students SET email = %s WHERE id = %s", (INSTRUCTOR, inst_id))
    cur.execute("SELECT id, name FROM students WHERE role = 'student'")
    roster = sorted(cur.fetchall())
    cur.execute("SELECT id FROM students WHERE role = 'student' AND id <> %s ORDER BY id LIMIT 1", (me_id,))
    other_id = cur.fetchone()[0]
    boss = {"email": INSTRUCTOR.upper(), **GOOGLE}
    trainee = {"email": EMAIL, **GOOGLE}

    lst = call("authenticated", boss)
    checks["instructor → the trainees to choose from, ids and names only"] = (
        isinstance(lst, dict) and lst.get("status") == "instructor" and lst["me"]["id"] == inst_id
        and sorted((t["id"], t["name"]) for t in lst["trainees"]) == roster
        and all(set(t) == {"id", "name"} for t in lst["trainees"])
        and not (keys_in(lst) & FORBIDDEN_KEYS))

    def view(claims: dict | None, student_id: int, role: str = "authenticated"):
        return call(role, claims, "SELECT public.v2_home_as(%s)", (student_id,))

    checks["v2_home_as(trainee) = that trainee's own answer"] = view(boss, me_id) == ok
    refused_view = {
        "anon": view(boss, me_id, role="anon") == "denied",
        "signed out": (view(None, me_id) or {}).get("status") == "signed_out",
        "e-mail sign-up": (view({"email": INSTRUCTOR, "app_metadata": {"provider": "email"}},
                                me_id) or {}).get("status") == "wrong_provider",
        "a trainee": (view(trainee, other_id) or {}).get("status") == "forbidden",
        "unknown address": (view({"email": "someone@example.org", **GOOGLE},
                                 me_id) or {}).get("status") == "forbidden",
    }
    checks["v2_home_as: anon / signed out / e-mail / a trainee / unknown refused"] = all(refused_view.values())
    checks["v2_home_as: the instructor's own row or a missing id → not_found"] = \
        (view(boss, inst_id) or {}).get("status") == "not_found" \
        and (view(boss, 2_000_000) or {}).get("status") == "not_found"

    # one address on both rows: since schema 10 the database refuses it outright
    # (caller() still reads a trainee's row first — a defence that can no longer fire)
    cur.execute("RESET ROLE")
    try:
        cur.execute("UPDATE students SET email = %s WHERE id = %s", (EMAIL, inst_id))
        checks["an address on a trainee and the instructor → refused by the database (schema 10)"] = False
    except psycopg2.errors.UniqueViolation:
        checks["an address on a trainee and the instructor → refused by the database (schema 10)"] = \
            (call("authenticated", trainee) or {}).get("status") == "ok"

    # ---- writing: v2_set_task_status()
    def row(task_id: int):
        cur.execute("SELECT to_jsonb(t) FROM tasks t WHERE id = %s", (task_id,))
        r = cur.fetchone()
        return r[0] if r else None

    def write(claims: dict | None, task_id: int, status: str, role: str = "authenticated"):
        return call(role, claims, "SELECT public.v2_set_task_status(%s, %s)", (task_id, status))

    me = {"email": EMAIL, **GOOGLE}
    cur.execute("""SELECT id FROM tasks WHERE mishmar_id = %s AND student_id IS NULL
                    AND status <> 'DONE' ORDER BY id LIMIT 1""", (my_mids[0],))
    pair_task = cur.fetchone()[0]
    cur.execute("SELECT id FROM tasks WHERE mishmar_id <> ALL(%s) ORDER BY id LIMIT 1", (my_mids,))
    foreign_task = cur.fetchone()[0]

    before = row(pair_task)
    refused = {
        "anon": write(me, pair_task, "DONE", role="anon") == "denied",
        "signed out": (write(None, pair_task, "DONE") or {}).get("status") == "signed_out",
        "e-mail sign-up": (write({"email": EMAIL, "app_metadata": {"provider": "email"}},
                                 pair_task, "DONE") or {}).get("status") == "wrong_provider",
        "unknown address": (write({"email": "someone@example.org", **GOOGLE},
                                  pair_task, "DONE") or {}).get("status") == "not_linked",
    }
    checks["write: anon / signed out / e-mail / unknown refused"] = all(refused.values())
    checks["write: a refused call changes nothing"] = row(pair_task) == before

    res = write({"email": EMAIL.upper(), **GOOGLE}, pair_task, "DONE")
    after = row(pair_task)
    checks["write: the pair's task → ok"] = (res or {}).get("status") == "ok" \
        and after["status"] == "DONE" and after["updated_at"] != before["updated_at"]
    checks["write: no other column changes"] = \
        {k: v for k, v in after.items() if k not in ("status", "updated_at")} == \
        {k: v for k, v in before.items() if k not in ("status", "updated_at")}
    write(me, pair_task, before["status"])            # back as it was

    guarded = {}
    for name, tid in (("another evening's task", foreign_task),
                      ("a task that does not exist", 2_000_000_000)):
        was = row(tid)
        guarded[name] = (write(me, tid, "DONE") or {}).get("status") == "forbidden" and row(tid) == was
    checks["write: other evening's / missing task → forbidden, unchanged"] = all(guarded.values())
    if partner_task is not None:
        was = row(partner_task)
        res = write(me, partner_task, "DONE")
        checks["write: the partner's own task → ok (both see it on the workfile)"] = \
            (res or {}).get("status") == "ok" and row(partner_task)["status"] == "DONE"
        write(me, partner_task, was["status"])        # back as it was
    was = row(pair_task)
    checks["write: a status outside the three → invalid_status, unchanged"] = \
        (write(me, pair_task, "FINISHED") or {}).get("status") == "invalid_status" and row(pair_task) == was
    # the instructor writes too (their call, 11.12.2026) — on any evening
    was = row(pair_task)
    res = write(boss, pair_task, "DONE")
    checks["write: the instructor → ok on a pair's task (since 11.12.2026 the instructor writes)"] = \
        (res or {}).get("status") == "ok" and row(pair_task)["status"] == "DONE"
    write(boss, pair_task, was["status"])              # back as it was
    cur.execute("RESET ROLE")
    cur.execute("SELECT id FROM tasks WHERE mishmar_id = 1 ORDER BY id LIMIT 1")
    staff_task = (cur.fetchone() or [None])[0]
    if staff_task:
        was = row(staff_task)
        res = write(boss, staff_task, "IN PROGRESS")
        checks["write: the instructor → ok on a staff evening's task (#01, no pair)"] = \
            (res or {}).get("status") == "ok" and row(staff_task)["status"] == "IN PROGRESS"
        write(boss, staff_task, was["status"])

    # ---- the workfile: one evening whole, for its pair and the instructor
    # The trainee's evening with the most slots (the one --on picked, if any).
    # An evening without any gets one slot and one person with a phone, in this
    # throwaway copy, so the phone rule is always exercised.
    cur.execute("""SELECT a.mishmar_id FROM assignments a
                    LEFT JOIN lessons l ON l.mishmar_id = a.mishmar_id
                    WHERE a.student_id = %s GROUP BY a.mishmar_id
                    ORDER BY (a.mishmar_id = %s) DESC, count(l.id) DESC, a.mishmar_id LIMIT 1""",
                (me_id, on or 0))
    wf_mid = cur.fetchone()[0]
    cur.execute("SELECT id FROM lessons WHERE mishmar_id = %s AND NOT is_break ORDER BY slot_order LIMIT 1",
                (wf_mid,))
    got = cur.fetchone()
    if got:
        slot = got[0]
    else:
        cur.execute("INSERT INTO lessons (mishmar_id, slot_order, title) VALUES (%s, 1, 'מקטע בדיקה') "
                    "RETURNING id", (wf_mid,))
        slot = cur.fetchone()[0]
    cur.execute("SELECT count(*) FROM lesson_speakers WHERE lesson_id = %s", (slot,))
    if not cur.fetchone()[0]:
        cur.execute("INSERT INTO lesson_speakers (lesson_id, name, phone) VALUES (%s, 'מועמד בדיקה', '050-1234567')",
                    (slot,))
    cur.execute("SELECT id FROM mishmarim WHERE id <> ALL(%s) ORDER BY id LIMIT 1", (my_mids,))
    other_mid = cur.fetchone()[0]
    cur.execute("SELECT id FROM lessons WHERE mishmar_id = %s ORDER BY id LIMIT 1", (other_mid,))
    other_slot = (cur.fetchone() or [None])[0]
    if other_slot is None:
        cur.execute("INSERT INTO lessons (mishmar_id, slot_order, title) VALUES (%s, 1, 'מקטע זר') RETURNING id",
                    (other_mid,))
        other_slot = cur.fetchone()[0]

    def wf(claims: dict | None, mid: int, role: str = "authenticated"):
        return call(role, claims, "SELECT public.v2_workfile(%s)", (mid,))

    def phone_paths(obj, path=()):
        out = []
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k == "phone":
                    out.append(path)
                out += phone_paths(v, path + (k,))
        elif isinstance(obj, list):
            for v in obj:
                out += phone_paths(v, path + ("[]",))
        return out

    mine = wf(trainee, wf_mid)
    cur.execute("SELECT count(*) FROM tasks WHERE mishmar_id = %s", (wf_mid,))
    n_tasks = cur.fetchone()[0]
    ok_wf = isinstance(mine, dict) and mine.get("status") == "ok"
    checks["workfile: the pair's own evening → ok, every task of it, its slots"] = ok_wf \
        and mine["viewer"] == "trainee" and mine["mishmar"]["id"] == wf_mid \
        and len(mine["tasks"]) == n_tasks and any(l["people"] for l in mine["lessons"])
    checks["workfile: a phone only on a slot's people; no e-mail / contact anywhere"] = ok_wf \
        and bool(phone_paths(mine)) and all(p == ("lessons", "[]", "people", "[]") for p in phone_paths(mine)) \
        and not (keys_in(mine) & {"email", "contact"})
    refused_wf = {
        "anon": wf(trainee, wf_mid, role="anon") == "denied",
        "signed out": (wf(None, wf_mid) or {}).get("status") == "signed_out",
        "e-mail sign-up": (wf({"email": EMAIL, "app_metadata": {"provider": "email"}}, wf_mid)
                           or {}).get("status") == "wrong_provider",
        "another evening": (wf(trainee, other_mid) or {}).get("status") == "forbidden",
        "unknown address": (wf({"email": "someone@example.org", **GOOGLE}, wf_mid)
                            or {}).get("status") == "forbidden",
    }
    checks["workfile: anon / signed out / e-mail / another evening / unknown refused"] = all(refused_wf.values())
    seen = wf(boss, other_mid)
    checks["workfile: the instructor → any evening, as the instructor; a missing one → not_found"] = \
        (seen or {}).get("status") == "ok" and seen["viewer"] == "instructor" \
        and (wf(boss, 2_000_000) or {}).get("status") == "not_found"

    # ---- the task board's writes
    def count_tasks(mid: int) -> int:
        cur.execute("SELECT count(*) FROM tasks WHERE mishmar_id = %s", (mid,))
        return cur.fetchone()[0]

    def add(claims, mid, text, cat=None, role="authenticated"):
        return call(role, claims, "SELECT public.v2_add_task(%s, %s, %s)", (mid, text, cat))

    def edit(claims, tid, text, details, due, lesson, role="authenticated"):
        return call(role, claims, "SELECT public.v2_edit_task(%s, %s, %s, %s, %s)",
                    (tid, text, details, due, lesson))

    def delete(claims, tid, role="authenticated"):
        return call(role, claims, "SELECT public.v2_delete_task(%s)", (tid,))

    cur.execute("SELECT gregorian_date FROM mishmarim WHERE id = %s", (wf_mid,))
    evening = cur.fetchone()[0]
    parity = {}
    added = []
    for text, cat in (("לקנות כיבוד לערב", None), ("לתאם עם המרצה", None),
                      ("משימה בלי שום מילת מפתח", None), ("לסדר פרחים", "קישוט")):
        res = add(trainee, wf_mid, text, cat)
        t = (res or {}).get("task") or {}
        want_cat = cat or dm.classify_task(text)
        parity[text] = (res or {}).get("status") == "ok" and t.get("category") == want_cat \
            and t.get("due_date") == dm.compute_due_date(evening, want_cat)
        if t.get("id"):
            added.append(t["id"])
    checks["add: category and due date exactly as dm.add_task"] = all(parity.values())
    new = row(added[0]) if added else {}
    checks["add: a pair task, open, not generated, no slot"] = bool(new) and new["student_id"] is None \
        and new["status"] == "TO DO" and new["generated"] is False and new["lesson_id"] is None
    before_n = count_tasks(wf_mid), count_tasks(other_mid)
    refused_add = {
        "bad category": (add(trainee, wf_mid, "x", "המצאה") or {}).get("status") == "invalid_category",
        "empty text": (add(trainee, wf_mid, "   ") or {}).get("status") == "invalid_text",
        "long text": (add(trainee, wf_mid, "א" * 301) or {}).get("status") == "invalid_text",
        "another evening": (add(trainee, other_mid, "x") or {}).get("status") == "forbidden",
        "anon": add(trainee, wf_mid, "x", role="anon") == "denied",
        "signed out": (add(None, wf_mid, "x") or {}).get("status") == "signed_out",
    }
    checks["add: bad category / empty / long / another evening / anon refused, nothing in"] = \
        all(refused_add.values()) and (count_tasks(wf_mid), count_tasks(other_mid)) == before_n
    res = add(boss, other_mid, "משימה של המדריך")
    boss_task = ((res or {}).get("task") or {}).get("id")
    checks["add: the instructor → ok on any evening, a pair task"] = \
        (res or {}).get("status") == "ok" and bool(boss_task) and row(boss_task)["student_id"] is None
    if boss_task:
        res = edit(boss, boss_task, "נערכה על ידי המדריך", "", None, None)
        ok_edit = (res or {}).get("status") == "ok" and row(boss_task)["task_description"] == "נערכה על ידי המדריך"
        ok_del = (delete(boss, boss_task) or {}).get("status") == "ok" and row(boss_task) is None
        checks["edit / delete: the instructor → ok on any evening"] = ok_edit and ok_del

    tid = added[0] if added else 0
    was = row(tid)
    res = edit(trainee, tid, "  כותרת חדשה  ", "פרטים חדשים", "2026-12-01", slot)
    now = row(tid)
    changed = {k for k in now if now[k] != was[k]} if was and now else {"?"}
    checks["edit: title, details, due date and slot — and nothing else"] = \
        (res or {}).get("status") == "ok" and now["task_description"] == "כותרת חדשה" \
        and now["details"] == "פרטים חדשים" and now["due_date"] == "2026-12-01" \
        and now["lesson_id"] == slot \
        and changed <= {"task_description", "details", "due_date", "lesson_id", "updated_at"}
    edit(trainee, tid, "", "", None, None)
    now = row(tid)
    checks["edit: empty title kept, empty details cleared, no date kept, slot cleared"] = \
        now["task_description"] == "כותרת חדשה" and now["details"] is None \
        and now["due_date"] == "2026-12-01" and now["lesson_id"] is None
    was = row(tid)
    was_foreign = row(foreign_task)
    refused_edit = {
        "a slot of another evening": (edit(trainee, tid, "x", "", None, other_slot) or {}).get("status") == "forbidden",
        "another evening's task": (edit(trainee, foreign_task, "x", "", None, None) or {}).get("status") == "forbidden",
        "anon": edit(trainee, tid, "x", "", None, None, role="anon") == "denied",
    }
    checks["edit: another evening's slot / task, anon refused — unchanged"] = \
        all(refused_edit.values()) and row(tid) == was and row(foreign_task) == was_foreign

    refused_del = {
        "another evening's task": (delete(trainee, foreign_task) or {}).get("status") == "forbidden",
        "anon": delete(trainee, tid, role="anon") == "denied",
    }
    checks["delete: another evening's task, anon refused — still there"] = \
        all(refused_del.values()) and row(foreign_task) is not None and row(tid) is not None
    gone = all((delete(trainee, t) or {}).get("status") == "ok" for t in added)
    checks["delete: the pair's own task → gone"] = gone and all(row(t) is None for t in added)

    # ---- the evening's structure (stage 2ב): who may write, and what comes back.
    # What each door WRITES is test_v2_structure.py's: every step against
    # data_manager, on two copies of the fixture.
    cur.execute("SELECT id FROM lesson_speakers WHERE lesson_id = %s ORDER BY id LIMIT 1", (slot,))
    my_person = cur.fetchone()[0]
    cur.execute("INSERT INTO lesson_speakers (lesson_id, name, phone) VALUES (%s, 'מועמד זר', '050-0000000') "
                "RETURNING id", (other_slot,))
    other_person = cur.fetchone()[0]

    def state() -> str:
        """Everything a structure door may touch, as one value."""
        cur.execute("RESET ROLE")
        cur.execute("""SELECT md5(concat_ws('|',
                         (SELECT string_agg(to_jsonb(x)::text, ',' ORDER BY x.id) FROM lessons x),
                         (SELECT string_agg(to_jsonb(x)::text, ',' ORDER BY x.id) FROM lesson_speakers x),
                         (SELECT string_agg(to_jsonb(x)::text, ',' ORDER BY x.id) FROM tasks x),
                         (SELECT string_agg(to_jsonb(x)::text, ',' ORDER BY x.id) FROM speakers x),
                         (SELECT string_agg(to_jsonb(x)::text, ',' ORDER BY x.id) FROM speaker_outreach x),
                         (SELECT string_agg(to_jsonb(x)::text, ',' ORDER BY x.id) FROM mishmarim x)))""")
        return cur.fetchone()[0]

    # each door: (the call on the pair's own evening, the same on another evening's)
    doors = {
        "v2_set_topic": ("SELECT public.v2_set_topic(%s, %s)", (wf_mid, "נושא"), (other_mid, "נושא")),
        "v2_add_slot": ("SELECT public.v2_add_slot(%s, %s)", (wf_mid, "lesson"), (other_mid, "lesson")),
        "v2_save_slot": ("SELECT public.v2_save_slot(%s, %s, %s, %s, %s, %s, %s)",
                         (slot, "כותרת", 75, "", "", "", ""), (other_slot, "כותרת", 75, "", "", "", "")),
        "v2_delete_slot": ("SELECT public.v2_delete_slot(%s)", (slot,), (other_slot,)),
        "v2_reopen_slot": ("SELECT public.v2_reopen_slot(%s)", (slot,), (other_slot,)),
        "v2_add_person": ("SELECT public.v2_add_person(%s, %s, %s, %s, %s)",
                          (slot, "מועמד", "", "", False), (other_slot, "מועמד", "", "", False)),
        "v2_edit_person": ("SELECT public.v2_edit_person(%s, %s, %s, %s)",
                           (my_person, "050-1", None, None), (other_person, "050-1", None, None)),
        "v2_set_person_status": ("SELECT public.v2_set_person_status(%s, %s)",
                                 (my_person, "📩 נשלחה פנייה"), (other_person, "📩 נשלחה פנייה")),
        "v2_remove_person": ("SELECT public.v2_remove_person(%s)", (my_person,), (other_person,)),
    }
    missing = {"v2_set_topic": (2_000_000, "נושא"), "v2_add_slot": (2_000_000, "lesson")}
    before = state()
    refused_structure = {}
    for name, (q, mine_args, other_args) in doors.items():
        gone_args = missing.get(name, (2_000_000_000,) + mine_args[1:])
        refused_structure[name] = {
            "anon": call("anon", trainee, q, mine_args) == "denied",
            "signed out": (call("authenticated", None, q, mine_args) or {}).get("status") == "signed_out",
            "e-mail sign-up": (call("authenticated", {"email": EMAIL, "app_metadata": {"provider": "email"}},
                                    q, mine_args) or {}).get("status") == "wrong_provider",
            "unknown address": (call("authenticated", {"email": "someone@example.org", **GOOGLE}, q, mine_args)
                                or {}).get("status") == "not_linked",
            "another evening": (call("authenticated", trainee, q, other_args) or {}).get("status") == "forbidden",
            "missing": (call("authenticated", trainee, q, gone_args) or {}).get("status") == "forbidden",
            # the instructor may write on any evening — but not on one that is not there
            "the instructor, a missing one": (call("authenticated", boss, q, gone_args)
                                              or {}).get("status") == "forbidden",
        }
    bad = {name: [k for k, v in r.items() if not v] for name, r in refused_structure.items()
           if not all(r.values())}
    checks["structure: anon / signed out / e-mail / unknown / another evening / missing (the instructor's "
           "too) refused, at every one of the nine doors"] = not bad
    if bad:
        checks[f"structure refusals that failed: {bad}"] = False
    invalid = {
        "an empty topic": (doors["v2_set_topic"][0], (wf_mid, "   "), "invalid_text"),
        "a kind of slot": (doors["v2_add_slot"][0], (wf_mid, "אולם"), "invalid_kind"),
        "four minutes": (doors["v2_save_slot"][0], (slot, "", 4, "", "", "", ""), "invalid_duration"),
        "a javascript: link": (doors["v2_save_slot"][0], (slot, "", 75, "", "", "", "javascript:alert(1)"),
                               "invalid_url"),
        "a fifth room": (doors["v2_add_person"][0], (slot, "מעביר", "", "חדר אוכל", False), "invalid_room"),
        "a status of one's own": (doors["v2_set_person_status"][0], (my_person, "סגרנו בערך"), "invalid_status"),
    }
    wrong_answers = [k for k, (q, args, want) in invalid.items()
                     if (call("authenticated", trainee, q, args) or {}).get("status") != want]
    checks["structure: empty topic / unknown kind / 4 minutes / javascript: / a fifth room / "
           "an invented status → refused by name"] = not wrong_answers
    checks["structure: no refused call changed anything"] = state() == before

    # one write all the way: the answer is the evening as v2_workfile shows it now
    res = call("authenticated", trainee, doors["v2_add_person"][0], (slot, "מועמד בדיקה ב", "050-7654321", "", False))
    fresh = wf(trainee, wf_mid)
    ok_struct = (res or {}).get("status") == "ok"
    checks["structure: a person added → ok, and the answer IS a fresh v2_workfile"] = ok_struct \
        and res["workfile"] == fresh and any(p["name"] == "מועמד בדיקה ב" for l in fresh["lessons"]
                                             for p in l["people"])
    checks["structure: the answer — a phone only on a slot's people; no e-mail / contact"] = ok_struct \
        and all(p == ("workfile", "lessons", "[]", "people", "[]") for p in phone_paths(res)) \
        and not (keys_in(res) & {"email", "contact"})
    added_person = (res or {}).get("result", {}).get("person")
    cur.execute("RESET ROLE")
    cur.execute("SELECT count(*) FROM speaker_outreach WHERE student_id = %s", (me_id,))
    journal_before = cur.fetchone()[0]
    res = call("authenticated", trainee, doors["v2_set_person_status"][0], (added_person, "📩 נשלחה פנייה"))
    cur.execute("RESET ROLE")
    cur.execute("SELECT count(*) FROM speaker_outreach WHERE student_id = %s", (me_id,))
    checks["structure: a status → ok, one line in the journal, in the trainee's name"] = \
        (res or {}).get("status") == "ok" and cur.fetchone()[0] == journal_before + 1
    res = call("authenticated", trainee, doors["v2_remove_person"][0], (added_person,))
    cur.execute("RESET ROLE")
    cur.execute("SELECT count(*) FROM lesson_speakers WHERE id = %s", (added_person or 0,))
    checks["structure: the person removed → ok, gone"] = (res or {}).get("status") == "ok" \
        and cur.fetchone()[0] == 0

    # the instructor writes on ANY evening (11.12.2026) — another pair's here —
    # and the journal records it in the instructor's own name
    res = call("authenticated", boss, doors["v2_add_person"][0], (other_slot, "מועמד המדריך", "", "", False))
    boss_person = ((res or {}).get("result") or {}).get("person")
    checks["structure: the instructor → ok on another pair's evening; the answer is the instructor's view"] = \
        (res or {}).get("status") == "ok" and res["workfile"]["viewer"] == "instructor" \
        and res["workfile"]["mishmar"]["id"] == other_mid
    cur.execute("RESET ROLE")
    cur.execute("SELECT count(*) FROM speaker_outreach WHERE student_id = %s", (inst_id,))
    boss_journal = cur.fetchone()[0]
    res = call("authenticated", boss, doors["v2_set_person_status"][0], (boss_person or 0, "📩 נשלחה פנייה"))
    cur.execute("RESET ROLE")
    cur.execute("SELECT count(*) FROM speaker_outreach WHERE student_id = %s", (inst_id,))
    checks["structure: the instructor's approach → one line in the journal, in the instructor's name"] = \
        (res or {}).get("status") == "ok" and cur.fetchone()[0] == boss_journal + 1
    res = call("authenticated", boss, doors["v2_remove_person"][0], (boss_person or 0,))
    checks["structure: the instructor removes it → ok"] = (res or {}).get("status") == "ok"

    # ---- logistics, the invitation, feedback and the budget (stage 2ג): who may
    # write, the refusals by name, what each door leaves. What they write next
    # to data_manager's own writes, step by step, is test_v2_structure.py's.
    cur.execute("RESET ROLE")

    def one(sql: str, args=()):
        cur.execute("RESET ROLE")
        cur.execute(sql, args)
        return cur.fetchone()

    my_item = one("INSERT INTO logistics_items (mishmar_id, kind, label) VALUES (%s, 'כיבוד', 'שתייה') "
                  "RETURNING id", (wf_mid,))[0]
    other_item = one("INSERT INTO logistics_items (mishmar_id, kind, label) VALUES (%s, 'כיבוד', 'זר') "
                     "RETURNING id", (other_mid,))[0]
    my_line = one("INSERT INTO budget (mishmar_id, expense_type, description, actual_cost) "
                  "VALUES (%s, 'מרצה', 'מרצה בדיקה', 100) RETURNING id", (wf_mid,))[0]
    other_line = one("INSERT INTO budget (mishmar_id, expense_type, description, actual_cost) "
                     "VALUES (%s, 'מרצה', 'זר', 100) RETURNING id", (other_mid,))[0]
    # the feedback form opens on the evening's day: the pair's evening goes
    # into the past for this section, one of their later evenings stays ahead
    wf_date = one("SELECT gregorian_date FROM mishmarim WHERE id = %s", (wf_mid,))[0]
    one("UPDATE mishmarim SET gregorian_date = '1.1.2026' WHERE id = %s RETURNING id", (wf_mid,))
    future_mid = one("SELECT id FROM mishmarim WHERE id = ANY(%s) AND id <> %s "
                     "AND to_date(gregorian_date, 'DD.MM.YYYY') > current_date ORDER BY id LIMIT 1",
                     (my_mids, wf_mid))
    a_break = one("SELECT id FROM lessons WHERE mishmar_id = %s AND is_break ORDER BY id LIMIT 1", (wf_mid,))
    fb_task = one("INSERT INTO tasks (mishmar_id, task_description, status, category) "
                  "VALUES (%s, 'משוב על המשמר — בדיקה', 'TO DO', 'אחרי') RETURNING id", (wf_mid,))[0]
    entries = json.dumps([{"lesson_id": slot, "rating": 4, "what_worked": "עבד טוב"}])
    lines = json.dumps([{"expense_type": "מרצה", "description": "  מרצה בדיקה ג  ", "actual_cost": 0},
                        {"expense_type": "כיבוד", "description": "", "actual_cost": 120},
                        {"expense_type": "אחר", "description": "", "actual_cost": 0}])

    def state_after() -> str:
        """Everything a 2ג door may touch, as one value."""
        return one("""SELECT md5(concat_ws('|',
                         (SELECT string_agg(to_jsonb(x)::text, ',' ORDER BY x.id) FROM logistics_items x),
                         (SELECT string_agg(to_jsonb(x)::text, ',' ORDER BY x.id) FROM budget x),
                         (SELECT string_agg(to_jsonb(x)::text, ',' ORDER BY x.id) FROM feedback x),
                         (SELECT string_agg(to_jsonb(x)::text, ',' ORDER BY x.id) FROM tasks x),
                         (SELECT string_agg(to_jsonb(x)::text, ',' ORDER BY x.id) FROM mishmarim x)))""")[0]

    after_doors = {
        "v2_add_logistics": ("SELECT public.v2_add_logistics(%s, %s)", (wf_mid, "עוגות"), (other_mid, "עוגות")),
        "v2_set_logistics_done": ("SELECT public.v2_set_logistics_done(%s, %s)", (my_item, True), (other_item, True)),
        "v2_delete_logistics": ("SELECT public.v2_delete_logistics(%s)", (my_item,), (other_item,)),
        "v2_set_invitation": ("SELECT public.v2_set_invitation(%s, %s)",
                              (wf_mid, "https://example.org/i.png"), (other_mid, "https://example.org/i.png")),
        "v2_add_feedback": ("SELECT public.v2_add_feedback(%s, %s::jsonb)", (wf_mid, entries), (other_mid, entries)),
        "v2_add_budget": ("SELECT public.v2_add_budget(%s, %s::jsonb)", (wf_mid, lines), (other_mid, lines)),
        "v2_delete_budget": ("SELECT public.v2_delete_budget(%s)", (my_line,), (other_line,)),
    }
    by_evening = {"v2_add_logistics", "v2_set_invitation", "v2_add_feedback", "v2_add_budget"}
    before = state_after()
    refused_after = {}
    for name, (q, mine_args, other_args) in after_doors.items():
        gone_args = ((2_000_000,) if name in by_evening else (2_000_000_000,)) + mine_args[1:]
        refused_after[name] = {
            "anon": call("anon", trainee, q, mine_args) == "denied",
            "signed out": (call("authenticated", None, q, mine_args) or {}).get("status") == "signed_out",
            "e-mail sign-up": (call("authenticated", {"email": EMAIL, "app_metadata": {"provider": "email"}},
                                    q, mine_args) or {}).get("status") == "wrong_provider",
            "unknown address": (call("authenticated", {"email": "someone@example.org", **GOOGLE}, q, mine_args)
                                or {}).get("status") == "not_linked",
            "another evening": (call("authenticated", trainee, q, other_args) or {}).get("status") == "forbidden",
            "missing": (call("authenticated", trainee, q, gone_args) or {}).get("status") == "forbidden",
            "the instructor, a missing one": (call("authenticated", boss, q, gone_args)
                                              or {}).get("status") == "forbidden",
        }
    bad = {name: [k for k, v in r.items() if not v] for name, r in refused_after.items()
           if not all(r.values())}
    checks["after: anon / signed out / e-mail / unknown / another evening / missing (the instructor's "
           "too) refused, at every one of the seven doors"] = not bad
    if bad:
        checks[f"after refusals that failed: {bad}"] = False
    fb_q, bud_q = after_doors["v2_add_feedback"][0], after_doors["v2_add_budget"][0]
    invalid_after = {
        "an empty label": (after_doors["v2_add_logistics"][0], (wf_mid, "   "), "invalid_text"),
        "a javascript: invitation": (after_doors["v2_set_invitation"][0], (wf_mid, "javascript:alert(1)"),
                                     "invalid_url"),
        "no done/undone": (after_doors["v2_set_logistics_done"][0], (my_item, None), "invalid"),
        "six stars": (fb_q, (wf_mid, json.dumps([{"lesson_id": slot, "rating": 6}])), "invalid_rating"),
        "stars as text": (fb_q, (wf_mid, json.dumps([{"lesson_id": slot, "rating": "4"}])), "invalid"),
        "a slot of another evening": (fb_q, (wf_mid, json.dumps([{"lesson_id": other_slot, "rating": 4}])),
                                      "invalid_slot"),
        "not a list": (fb_q, (wf_mid, json.dumps({"lesson_id": slot, "rating": 4})), "invalid"),
        "no stars at all": (fb_q, (wf_mid, json.dumps([{"lesson_id": slot, "rating": None}])), "nothing"),
        "a negative sum": (bud_q, (wf_mid, json.dumps([{"expense_type": "כיבוד", "actual_cost": -5}])),
                           "invalid_amount"),
        "a kind of expense": (bud_q, (wf_mid, json.dumps([{"expense_type": "מתנה", "actual_cost": 5}])),
                              "invalid_type"),
        "a speaker with no name": (bud_q, (wf_mid, json.dumps([{"expense_type": "מרצה", "description": " ",
                                                               "actual_cost": 5}])), "invalid_text"),
        "refreshments at 0 only": (bud_q, (wf_mid, json.dumps([{"expense_type": "כיבוד", "actual_cost": 0}])),
                                   "nothing"),
    }
    if a_break:
        invalid_after["a break"] = (fb_q, (wf_mid, json.dumps([{"lesson_id": a_break[0], "rating": 4}])),
                                    "invalid_slot")
    if future_mid:
        invalid_after["before the evening"] = (fb_q, (future_mid[0], entries), "too_early")
    wrong_after = {k: (call("authenticated", trainee, q, args) or {}).get("status")
                   for k, (q, args, want) in invalid_after.items()
                   if (call("authenticated", trainee, q, args) or {}).get("status") != want}
    checks["after: an empty label / javascript: / six stars / text stars / a foreign slot / a break / no stars / "
           "before the evening / a negative sum / an unknown kind / a nameless speaker → refused by name"] = \
        not wrong_after and bool(future_mid)
    if wrong_after:
        checks[f"after: wrong answers {wrong_after}"] = False
    checks["after: no refused call changed anything"] = state_after() == before

    # each door once, all the way
    res = call("authenticated", trainee, after_doors["v2_add_logistics"][0], (wf_mid, "  עוגות  "))
    new_item = ((res or {}).get("result") or {}).get("id")
    row_item = one("SELECT kind, label, detail, done FROM logistics_items WHERE id = %s", (new_item or 0,))
    checks["after: a refreshments row → ok, «כיבוד», stripped, no detail, open; in the answer"] = \
        (res or {}).get("status") == "ok" and row_item == ("כיבוד", "עוגות", None, False) \
        and any(i["id"] == new_item for i in res["workfile"]["logistics"]) \
        and res["workfile"] == wf(trainee, wf_mid)
    res = call("authenticated", trainee, after_doors["v2_set_logistics_done"][0], (new_item, True))
    checks["after: ✓ on it → done"] = (res or {}).get("status") == "ok" \
        and one("SELECT done FROM logistics_items WHERE id = %s", (new_item,))[0] is True
    res = call("authenticated", trainee, after_doors["v2_delete_logistics"][0], (new_item,))
    checks["after: 🗑 on it → gone"] = (res or {}).get("status") == "ok" \
        and one("SELECT count(*) FROM logistics_items WHERE id = %s", (new_item,))[0] == 0
    res = call("authenticated", trainee, after_doors["v2_set_invitation"][0], (wf_mid, " https://example.org/i.png "))
    set_ok = (res or {}).get("status") == "ok" and res["workfile"]["mishmar"]["invitation_url"] == "https://example.org/i.png"
    res = call("authenticated", trainee, after_doors["v2_set_invitation"][0], (wf_mid, ""))
    checks["after: the invitation's link set (stripped), then cleared to none"] = set_ok \
        and (res or {}).get("status") == "ok" \
        and one("SELECT invitation_url FROM mishmarim WHERE id = %s", (wf_mid,))[0] is None

    res = call("authenticated", trainee, fb_q, (wf_mid, entries))
    lessons_now = [dict(zip(("id", "slot_order", "is_break", "title", "lesson_role", "format", "start_time"), r))
                   for r in (cur.execute("RESET ROLE") or cur.execute(
                       "SELECT id, slot_order, is_break, title, lesson_role, format, start_time FROM lessons "
                       "WHERE mishmar_id = %s ORDER BY slot_order, id", (wf_mid,)) or cur.fetchall())]
    want_title = dm.slot_names(lessons_now).get(slot)
    fb_row = one("SELECT student_id, lesson_id, lesson_title, speaker_name, rating, what_worked, what_didnt "
                 "FROM feedback WHERE mishmar_id = %s ORDER BY id DESC LIMIT 1", (wf_mid,))
    spk = one("SELECT speaker_name FROM lessons WHERE id = %s", (slot,))[0]
    checks["after: feedback → one row in the trainee's name, the slot by dm.slot_names, its speaker, the words"] = \
        (res or {}).get("status") == "ok" and res["result"]["saved"] == 1 \
        and fb_row == (me_id, slot, want_title, spk, 4, "עבד טוב", None)
    checks["after: … and the evening's open feedback task closed"] = \
        one("SELECT status FROM tasks WHERE id = %s", (fb_task,))[0] == "DONE"
    fb_seen = (res or {}).get("workfile", {}).get("feedback", [])
    checks["after: the answer's feedback — `mine` for the writer, no student id; the instructor sees mine=false"] = \
        bool(fb_seen) and all(set(f) == {"id", "lesson_id", "lesson_title", "speaker_name", "rating",
                                         "what_worked", "what_didnt", "mine"} for f in fb_seen) \
        and any(f["mine"] and f["lesson_id"] == slot for f in fb_seen) \
        and not any(f["mine"] for f in (wf(boss, wf_mid) or {}).get("feedback", []))
    n_fb = one("SELECT count(*) FROM feedback WHERE mishmar_id = %s", (wf_mid,))[0]
    res = call("authenticated", trainee, fb_q, (wf_mid, entries))
    checks["after: the same slot again → nothing, no second row"] = (res or {}).get("status") == "nothing" \
        and one("SELECT count(*) FROM feedback WHERE mishmar_id = %s", (wf_mid,))[0] == n_fb
    # the instructor rates the same slot: their own row, in their own name
    res = call("authenticated", boss, fb_q, (wf_mid, entries))
    mine_rows = [f for f in (res or {}).get("workfile", {}).get("feedback", []) if f["mine"]]
    checks["after: the instructor's feedback → ok, one more row in the instructor's name, «mine» to them"] = \
        (res or {}).get("status") == "ok" and res["workfile"]["viewer"] == "instructor" \
        and one("SELECT count(*) FROM feedback WHERE mishmar_id = %s AND student_id = %s",
                (wf_mid, inst_id))[0] == 1 \
        and len(mine_rows) == 1 and one("SELECT count(*) FROM feedback WHERE mishmar_id = %s",
                                         (wf_mid,))[0] == n_fb + 1

    res = call("authenticated", trainee, bud_q, (wf_mid, lines))
    rows_bud = cur.execute("RESET ROLE") or cur.execute(
        "SELECT expense_type, description, amount::float, actual_cost::float FROM budget "
        "WHERE mishmar_id = %s AND id > %s ORDER BY id", (wf_mid, my_line)) or cur.fetchall()
    checks["after: budget → the speaker at 0 (came free), refreshments at 120, «אחר» at 0 skipped"] = \
        (res or {}).get("status") == "ok" and res["result"]["saved"] == 2 \
        and rows_bud == [("מרצה", "מרצה בדיקה ג", 0.0, 0.0), ("כיבוד", "כיבוד", 0.0, 120.0)] \
        and float(res["workfile"]["mishmar"]["budget_used"]) == 220.0 \
        and len(res["workfile"]["budget"]) == 3
    res = call("authenticated", trainee, after_doors["v2_delete_budget"][0], (my_line,))
    checks["after: 🗑 on a budget line → gone, the sum follows"] = (res or {}).get("status") == "ok" \
        and one("SELECT count(*) FROM budget WHERE id = %s", (my_line,))[0] == 0 \
        and float(res["workfile"]["mishmar"]["budget_used"]) == 120.0

    # leave the evening as it was, for the exports below
    one("UPDATE mishmarim SET gregorian_date = %s WHERE id = %s RETURNING id", (wf_date, wf_mid))
    one("DELETE FROM feedback WHERE mishmar_id = %s RETURNING 1", (wf_mid,))
    cur.execute("DELETE FROM budget WHERE mishmar_id IN (%s, %s)", (wf_mid, other_mid))
    cur.execute("DELETE FROM logistics_items WHERE id IN (%s, %s)", (my_item, other_item))
    cur.execute("DELETE FROM tasks WHERE id = %s", (fb_task,))

    # ---- stage 1 of leaving Streamlit: the nightly close, the ping, the accounts
    checks["cron: v2.sql (run twice) schedules ONE nightly close, 01:00 UTC, with Israel's date"] = \
        len(jobs) == 1 and jobs[0][1] == "0 1 * * *" and "v2_private.close_past_tasks" in jobs[0][2] \
        and "Asia/Jerusalem" in jobs[0][2]
    cur.execute("RESET ROLE")
    ping_anon = call("anon", None, "SELECT public.v2_ping()")
    ping_auth = call("authenticated", trainee, "SELECT public.v2_ping()")
    cur.execute("RESET ROLE")
    cur.execute("""SELECT p.prosecdef, p.prosrc FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
                    WHERE n.nspname = 'public' AND p.proname = 'v2_ping'""")
    secdef, body = cur.fetchone()
    checks["ping: anon and signed-in → {ok, v2}; invoker, reads no table"] = \
        ping_anon == ping_auth and ping_anon.get("ok") is True and isinstance(ping_anon.get("v2"), int) \
        and secdef is False and "from" not in body.lower()
    home = call("authenticated", trainee)
    checks["home: the trainee's answer carries the v2 version"] = (home or {}).get("v2") == ping_anon.get("v2")
    lst = call("authenticated", boss)
    checks["home: the instructor's answer carries every evening (id, date, topic, pair) and no e-mail"] = \
        isinstance(lst, dict) and lst.get("v2") == ping_anon.get("v2") \
        and sorted(m["id"] for m in lst.get("mishmarim", [])) == sorted(
            r[0] for r in (cur.execute("RESET ROLE") or cur.execute("SELECT id FROM mishmarim") or cur.fetchall())) \
        and not (keys_in(lst) & FORBIDDEN_KEYS)

    cur.execute("RESET ROLE")
    cur.execute("""INSERT INTO auth.users (email, last_sign_in_at, raw_app_meta_data) VALUES
                     (%s, now() - interval '1 day', '{"provider": "google"}'),
                     ('Stranger.Test@Example.ORG', now(), '{"provider": "google"}'),
                     ('password.only@example.org', now(), '{"provider": "email"}')""", (EMAIL,))
    accounts = lambda claims, role="authenticated": call(role, claims, "SELECT public.v2_accounts()")
    link = lambda claims, sid, em, role="authenticated": call(role, claims, "SELECT public.v2_link_account(%s, %s)",
                                                               (sid, em))
    acc = accounts(boss)
    people = {r["id"]: r for r in (acc or {}).get("people", [])}
    pending = [r["email"] for r in (acc or {}).get("pending", [])]
    checks["accounts: the instructor → every row, its address and last sign-in; the sign-ins on no row"] = \
        (acc or {}).get("status") == "ok" and people.get(me_id, {}).get("email") == EMAIL \
        and people[me_id].get("last_sign_in") is not None and people.get(inst_id, {}).get("me") is True \
        and pending == ["stranger.test@example.org"]
    checks["accounts: a trainee, an unknown address, signed out, anon → refused"] = \
        (accounts(trainee) or {}).get("status") == "forbidden" \
        and (accounts({"email": "someone@example.org", **GOOGLE}) or {}).get("status") == "forbidden" \
        and (accounts(None) or {}).get("status") == "signed_out" and accounts(trainee, role="anon") == "denied"
    res = link(boss, other_id, "  Stranger.Test@Example.ORG ")
    cur.execute("RESET ROLE")
    cur.execute("SELECT email FROM students WHERE id = %s", (other_id,))
    stored = cur.fetchone()[0]
    checks["link: the instructor links a pending sign-in → stored lower-case; it leaves «pending»"] = \
        (res or {}).get("status") == "ok" and stored == "stranger.test@example.org" \
        and "stranger.test@example.org" not in [r["email"] for r in res.get("pending", [])]
    refused_link = {
        "taken": (link(boss, other_id, EMAIL.upper()) or {}).get("status") == "taken",
        "self": (link(boss, inst_id, "new.address@example.org") or {}).get("status") == "self",
        "invalid_email": (link(boss, other_id, "not an address") or {}).get("status") == "invalid_email",
        "not_found": (link(boss, 2_000_000, "x@example.org") or {}).get("status") == "not_found",
        "a trainee": (link(trainee, other_id, "x@example.org") or {}).get("status") == "forbidden",
        "anon": link(trainee, other_id, "x@example.org", role="anon") == "denied",
    }
    cur.execute("RESET ROLE")
    cur.execute("SELECT email FROM students WHERE id = %s", (other_id,))
    checks[f"link: taken / self / invalid / missing / a trainee / anon → refused by name, unchanged"] = \
        all(refused_link.values()) and cur.fetchone()[0] == "stranger.test@example.org"
    if not all(refused_link.values()):
        checks[f"link refusals that failed: {[k for k, v in refused_link.items() if not v]}"] = False
    res = link(boss, other_id, "")
    cur.execute("RESET ROLE")
    cur.execute("SELECT email FROM students WHERE id = %s", (other_id,))
    checks["link: an empty address unlinks"] = (res or {}).get("status") == "ok" and cur.fetchone()[0] is None
    try:
        cur.execute("UPDATE students SET email = %s WHERE id = %s", (EMAIL, other_id))
        checks["schema 10: one address on two rows is refused by the database"] = False
    except psycopg2.errors.UniqueViolation:
        checks["schema 10: one address on two rows is refused by the database"] = True
    try:
        cur.execute("UPDATE students SET email = %s WHERE id = %s", ("Upper@Example.org", other_id))
        checks["schema 10: an address not in lower case is refused by the database"] = False
    except psycopg2.errors.CheckViolation:
        checks["schema 10: an address not in lower case is refused by the database"] = True
    cur.execute("DELETE FROM auth.users")

    # ---- stage 3 of leaving Streamlit: the speaker index, the dashboard, the
    # start time, a reset
    stranger = {"email": "someone@example.org", **GOOGLE}
    cur.execute("RESET ROLE")
    # a person the index must assemble: their contact, an approach with a note
    # in the trainee's name, a slot they taught under a title and inside a
    # panel's line, a feedback row whose writer must not come back
    cur.execute("""INSERT INTO speakers (name, contact, expertise_topics, source_type)
                   VALUES ('בודק המאגר', '050-0000000', 'הלכה', 'manual') RETURNING id""")
    sp_id = cur.fetchone()[0]
    cur.execute("""INSERT INTO speaker_outreach (speaker_id, mishmar_id, student_id, status, note)
                   VALUES (%s, %s, %s, '📩 נשלחה פנייה', 'הערה לבדיקה')""", (sp_id, wf_mid, me_id))
    cur.execute("""INSERT INTO lessons (mishmar_id, slot_order, title, speaker_name)
                   VALUES (%s, 90, 'מקטע המאגר', 'ד״ר בודק המאגר · מישהו אחר') RETURNING id""", (other_mid,))
    sp_lesson = cur.fetchone()[0]
    cur.execute("""INSERT INTO feedback (mishmar_id, student_id, speaker_name, lesson_title, rating, what_worked)
                   VALUES (%s, %s, 'ד״ר בודק המאגר · מישהו אחר', 'מקטע המאגר', 5, 'עבד') RETURNING id""", (other_mid, other_id))
    sp_fb = cur.fetchone()[0]
    idx = lambda claims, role="authenticated": call(role, claims, "SELECT public.v2_speakers()")
    got = idx(trainee)
    cur.execute("RESET ROLE")
    cur.execute("SELECT count(*) FROM speakers")
    n_speakers = cur.fetchone()[0]
    speakers = (got or {}).get("speakers", [])
    by_id = {s["id"]: s for s in speakers}
    me_sp = by_id.get(sp_id, {})
    checks["speakers: a trainee → every person in the index, as «trainee»"] = \
        (got or {}).get("status") == "ok" and got.get("viewer") == "trainee" and len(speakers) == n_speakers
    checks["speakers: the contact on the index is shown (the instructor's decision, 14.12.2026)"] = \
        me_sp.get("contact") == "050-0000000"
    checks["speakers: no e-mail, no candidate's phone, no feedback writer, no task details anywhere"] = \
        bool(speakers) and not (keys_in(got) & {"email", "phone", "student_id", "details"})
    checks["speakers: the journal in the trainee's name, with its note"] = \
        [(j["status"], j["mishmar_id"], j["student_name"], j["note"]) for j in me_sp.get("journal", [])] == \
        [("📩 נשלחה פנייה", wf_mid, me_name, "הערה לבדיקה")]
    checks["speakers: «taught here» found under a title and inside a panel's line"] = \
        me_sp.get("taught") == [{"mishmar_id": other_mid, "title": "מקטע המאגר"}]
    checks["speakers: the feedback, without who wrote it"] = \
        [(f["rating"], f["what_worked"], f["lesson_title"]) for f in me_sp.get("feedback", [])] == \
        [(5, "עבד", "מקטע המאגר")]
    order = [(not s["journal"], [ord(ch) for ch in s["name"]], s["id"]) for s in speakers]
    checks["speakers: the approached first, then by name (dm.get_speakers_with_status)"] = order == sorted(order)
    cur.execute("SELECT id, expertise_topics, lesson_fit, notes FROM speakers")
    wrong_dom = [i for i, t, f, n in cur.fetchall()
                 if by_id.get(i, {}).get("domains") != dm.classify_domains(t, f, n)]
    checks["speakers: every person's domains = dm.classify_domains"] = bool(speakers) and not wrong_dom
    inst_idx = idx(boss)
    checks["speakers: the instructor → the same index, as «instructor»"] = \
        (inst_idx or {}).get("viewer") == "instructor" and inst_idx.get("speakers") == speakers
    checks["speakers: anon / signed out / e-mail sign-up / unknown address → refused, nothing listed"] = \
        idx(trainee, role="anon") == "denied" \
        and idx(None) == {"status": "signed_out"} \
        and idx({"email": EMAIL, "app_metadata": {"provider": "email"}}) == {"status": "wrong_provider"} \
        and idx(stranger) == {"status": "not_linked"}
    speakers_answer = got

    # the dashboard rides on the instructor's home; the trainee's home is as it was
    dash = call("authenticated", boss)
    cur.execute("RESET ROLE")
    counts = {}
    for table in ("tasks", "lessons", "speaker_outreach", "budget"):
        cur.execute(f"SELECT count(*) FROM {table}")
        counts[table] = cur.fetchone()[0]
    checks["dashboard: the instructor's home carries every task, slot, approach and budget line"] = \
        isinstance(dash, dict) and len(dash.get("tasks", [])) == counts["tasks"] \
        and len(dash.get("slots", [])) == counts["lessons"] \
        and len(dash.get("journal", [])) == counts["speaker_outreach"] \
        and len(dash.get("budget", [])) == counts["budget"] \
        and all({"start_time", "budget_used"} <= set(m) for m in dash.get("mishmarim", []))
    checks["dashboard: no phone, contact, e-mail, note, details or trainee in it"] = \
        isinstance(dash, dict) and not (keys_in(dash) & (FORBIDDEN_KEYS | {"note", "student_id", "student_name"}))
    home = call("authenticated", trainee)
    checks["dashboard: the trainee's home is unchanged (no season data in it)"] = \
        set(home or {}) == {"status", "as_of", "me", "mishmarim", "tasks", "v2"} \
        and all(set(m) == {"id", "gregorian_date", "hebrew_date", "mishmar_type", "topic", "is_staff_built",
                           "owners"} for m in home["mishmarim"])
    dashboard_answer = dash

    # the start time: the instructor only, «HH:MM» or refused, the slots reflowed
    st_call = lambda claims, mids, hhmm, role="authenticated": call(
        role, claims, "SELECT public.v2_set_start_time(%s::int[], %s)", (mids, hhmm))
    st_refused = {
        "anon": st_call(boss, [wf_mid], "19:30", role="anon") == "denied",
        "signed out": st_call(None, [wf_mid], "19:30") == {"status": "signed_out"},
        "a trainee, on their own evening": st_call(trainee, [wf_mid], "19:30") == {"status": "forbidden"},
        "unknown address": st_call(stranger, [wf_mid], "19:30") == {"status": "forbidden"},
        "25:00": st_call(boss, [wf_mid], "25:00") == {"status": "invalid_time"},
        "8:5": st_call(boss, [wf_mid], "8:5") == {"status": "invalid_time"},
        "empty": st_call(boss, [wf_mid], "") == {"status": "invalid_time"},
    }
    cur.execute("RESET ROLE")
    cur.execute("SELECT start_time FROM mishmarim WHERE id = %s", (wf_mid,))
    checks["start time: anon / signed out / a trainee / unknown / a bad hour → refused, unchanged"] = \
        all(st_refused.values()) and cur.fetchone()[0] in (None, "", "20:00")
    if not all(st_refused.values()):
        checks[f"start time refusals that failed: {[k for k, v in st_refused.items() if not v]}"] = False
    res = st_call(boss, [wf_mid, other_mid, 2_000_000], " 8:05 ")
    cur.execute("RESET ROLE")
    cur.execute("SELECT id, start_time FROM mishmarim WHERE id IN (%s, %s) ORDER BY id", (wf_mid, other_mid))
    stamps = dict(cur.fetchall())
    cur.execute("""SELECT start_time FROM lessons WHERE mishmar_id = %s ORDER BY slot_order LIMIT 1""", (wf_mid,))
    first = (cur.fetchone() or [None])[0]
    checks["start time: the instructor → «08:05» on both evenings, the first slot reflowed, a missing one skipped"] = \
        res == {"status": "ok", "stamp": "08:05", "saved": [wf_mid, other_mid]} \
        and set(stamps.values()) == {"08:05"} and first == "08:05"
    st_call(boss, [wf_mid, other_mid], "20:00")

    # a reset: the pair of the evening or the instructor; the journal stays
    cur.execute("RESET ROLE")
    reset_mid = next(m for m in my_mids if m != wf_mid)
    cur.execute("INSERT INTO logistics_items (mishmar_id, kind, label) VALUES (%s, 'כיבוד', 'עוגה')", (reset_mid,))
    cur.execute("INSERT INTO budget (mishmar_id, expense_type, description, actual_cost) VALUES (%s, 'כיבוד', 'כיבוד', 50)",
                (reset_mid,))
    cur.execute("INSERT INTO lessons (mishmar_id, slot_order, title) VALUES (%s, 1, 'מקטע לאיפוס')", (reset_mid,))
    cur.execute("UPDATE mishmarim SET topic = 'נושא לאיפוס', invitation_url = 'https://example.org/x.png' WHERE id = %s",
                (reset_mid,))
    cur.execute("INSERT INTO speaker_outreach (speaker_id, mishmar_id, student_id, status) VALUES (%s, %s, %s, '⬜ לא פנינו')",
                (sp_id, reset_mid, me_id))
    cur.execute("SELECT count(*) FROM speaker_outreach")
    journal_before = cur.fetchone()[0]
    rs = lambda claims, mid, role="authenticated": call(role, claims, "SELECT public.v2_reset_evening(%s)", (mid,))
    rs_refused = {
        "anon": rs(trainee, reset_mid, role="anon") == "denied",
        "signed out": rs(None, reset_mid) == {"status": "signed_out"},
        "e-mail sign-up": rs({"email": EMAIL, "app_metadata": {"provider": "email"}}, reset_mid)
                          == {"status": "wrong_provider"},
        "unknown address": rs(stranger, reset_mid) == {"status": "not_linked"},
        "a trainee, another pair's evening": rs(trainee, other_mid) == {"status": "forbidden"},
        "the instructor, a missing evening": rs(boss, 2_000_000) == {"status": "forbidden"},
    }
    cur.execute("RESET ROLE")
    cur.execute("SELECT topic FROM mishmarim WHERE id = %s", (reset_mid,))
    checks["reset: anon / signed out / e-mail / unknown / another pair's / a missing evening → refused, untouched"] = \
        all(rs_refused.values()) and cur.fetchone()[0] == "נושא לאיפוס"
    if not all(rs_refused.values()):
        checks[f"reset refusals that failed: {[k for k, v in rs_refused.items() if not v]}"] = False
    res = rs(trainee, reset_mid)
    w = (res or {}).get("workfile") or {}
    template = [(c, t) for c, t in dm.DEFAULT_TASK_TEMPLATE]
    cur.execute("RESET ROLE")
    cur.execute("SELECT count(*) FROM speaker_outreach")
    checks["reset: the pair → the evening is empty, its topic and invitation cleared, the template back"] = \
        (res or {}).get("status") == "ok" and w.get("viewer") == "trainee" \
        and w["mishmar"]["topic"] is None and w["mishmar"]["invitation_url"] is None \
        and w["lessons"] == [] and w["logistics"] == [] and w["budget"] == [] and w["feedback"] == [] \
        and [(t["category"], t["task_description"]) for t in w["tasks"]] == template \
        and all(t["status"] == "TO DO" and t["due_date"] == dm.compute_due_date(w["mishmar"]["gregorian_date"],
                                                                               t["category"])
                for t in w["tasks"]) \
        and res["result"]["tasks_restored"] == len(template) and res["result"]["logistics"] == 1 \
        and res["result"]["budget"] == 1 and res["result"]["lessons"] >= 1
    checks["reset: the outreach journal is untouched"] = cur.fetchone()[0] == journal_before
    res = rs(boss, reset_mid)
    checks["reset: the instructor → ok on a pair's evening, the answer is the instructor's view"] = \
        (res or {}).get("status") == "ok" and res["workfile"]["viewer"] == "instructor" \
        and res["result"]["tasks"] == len(template) and res["result"]["tasks_restored"] == len(template)
    cur.execute("RESET ROLE")
    cur.execute("DELETE FROM feedback WHERE id = %s", (sp_fb,))
    cur.execute("DELETE FROM lessons WHERE id = %s", (sp_lesson,))
    cur.execute("DELETE FROM speakers WHERE id = %s", (sp_id,))   # its journal cascades

    # ---- the twins: the SQL copies of dm's rules must give the same answers
    cur.execute("RESET ROLE")
    texts = [n for _, needles in dm._CATEGORY_RULES for n in needles]
    cur.execute("SELECT DISTINCT task_description FROM tasks")
    texts += [r[0] for r in cur.fetchall()] + ["", "לשלוח תודה למרצים", "משימה בלי שום מילת מפתח"]
    cur.execute("SELECT t, v2_private.classify_task(t) FROM unnest(%s::text[]) AS t", (texts,))
    sql_cls = dict(cur.fetchall())
    wrong_cls = [t for t in texts if sql_cls.get(t) != dm.classify_task(t)]
    checks[f"twin: classify_task agrees on {len(set(texts))} texts (every needle, every task)"] = not wrong_cls
    cur.execute("SELECT t, v2_private.is_feedback_task(t) FROM unnest(%s::text[]) AS t",
                (texts + ["משוב וסיכום", "משובים", "סיכום ולקחים", None],))
    wrong_fb = [t for t, got in cur.fetchall() if got != dm.is_feedback_task({"task_description": t})]
    checks["twin: is_feedback_task agrees on every task text"] = not wrong_fb
    wrong_dates = []
    for d in ("15.10.2026", " 5.11.2026 ", "31.2.2027", "", "2026-10-15", "1.1.27", None,
              "10.12.2026\xa0", "\u202f3.12.2026\n", "3.12.2026\x1c"):
        cur.execute("SELECT v2_private.evening_date(%s)::text", (d,))
        got = cur.fetchone()[0]
        want = dm.parse_gregorian(d)
        if got != (want.isoformat() if want else None):
            wrong_dates.append(d)
    checks["twin: evening_date agrees with dm.parse_gregorian (incl. bad dates)"] = not wrong_dates
    # pystrip = str.strip() on every character Python calls whitespace, and on none
    # it does not (ZWSP, BOM): the twin must not lean on the database's locale
    spaces = [chr(c) for c in range(0x3001) if chr(c).isspace()]
    samples = [w + "x y" + w for w in spaces] + ["\u200bx\u200b", "\ufeffx", "", None, "  \xa0א ב\u3000"]
    cur.execute("SELECT t, v2_private.pystrip(t) FROM unnest(%s::text[]) WITH ORDINALITY AS u(t, i) ORDER BY i",
                (samples,))
    wrong_strip = [t for t, got in cur.fetchall() if got != (t or "").strip()]
    checks[f"twin: pystrip agrees with str.strip() on all {len(spaces)} whitespace characters"] = not wrong_strip
    wrong_due = []
    for d in ("15.10.2026", "1.1.2027", " 5.11.2026 ", "31.2.2027", "", "2026-10-15", "10.12.2026\xa0"):
        for c in [*dm.DEADLINE_OFFSETS_DAYS, None, "אחר"]:
            cur.execute("SELECT v2_private.due_date(%s, %s)::text", (d, c))
            if cur.fetchone()[0] != dm.compute_due_date(d, c):
                wrong_due.append((d, c))
    checks["twin: due_date agrees on every category × date (incl. bad dates)"] = not wrong_due

    # ---- the catalog
    for table in ("tasks", "students", "speakers", "v_tasks_full"):
        cur.execute("SET ROLE authenticated")
        try:
            cur.execute(f"SELECT 1 FROM {table} LIMIT 1")
            checks[f"authenticated cannot read {table}"] = False
        except psycopg2.errors.InsufficientPrivilege:
            checks[f"authenticated cannot read {table}"] = True
        finally:
            cur.execute("RESET ROLE")
    for inner in ("SELECT * FROM v2_private.caller()", f"SELECT v2_private.home_of({me_id})",
                  f"SELECT v2_private.sync_lesson_tasks({wf_mid})",
                  "SELECT v2_private.record_outreach('✅ סגור', 'x', 1, 1)",
                  "SELECT v2_private.set_instructor_email('x@example.org')",
                  "SELECT v2_private.close_past_tasks(current_date)",
                  f"SELECT v2_private.accounts_of({me_id})",
                  "SELECT v2_private.speakers_of('trainee')", "SELECT v2_private.dashboard_of()",
                  "SELECT v2_private.classify_domains('x', 'y', 'z')"):
        name = inner.split("v2_private.")[1].split("(")[0]
        cur.execute("SET ROLE authenticated")
        try:
            cur.execute(inner)
            checks[f"authenticated cannot call v2_private.{name}()"] = False
        except psycopg2.errors.InsufficientPrivilege:
            checks[f"authenticated cannot call v2_private.{name}()"] = True
        finally:
            cur.execute("RESET ROLE")
    cur.execute(LEAKS)
    leaks = [list(r) for r in cur.fetchall()]
    checks["catalog: only the twenty-nine doors, only for authenticated — and v2_ping for anon too"] = leaks == EXPECTED_LEAKS

    if export and checks.get("linked address → ok (case-insensitive)"):
        # placeholders for people: the demo must not carry real names
        names = {me_name: "חניך/ה לדוגמה"}
        for m in ok["mishmarim"]:
            for n in m["owners"]:
                names.setdefault(n, f"שותף/ה {len(names)}")
        demo = json.loads(json.dumps(ok, ensure_ascii=False))
        demo["me"]["name"] = names[me_name]
        # what the live app shows: an evening before as_of has had its tasks
        # closed by the daily close (dm.close_past_mishmar_tasks) — all but the
        # feedback. The fixture exempts #05 from it for the sweep's sake.
        from datetime import date
        def _d(s):
            d, m, y = (int(x) for x in s.split("."))
            return date(y, m, d)
        as_of = date.fromisoformat(demo["as_of"])
        past = {m["id"] for m in demo["mishmarim"] if _d(m["gregorian_date"]) < as_of}
        for t in demo["tasks"]:
            if t["mishmar_id"] in past and "משוב" not in t["task_description"]:
                t["status"] = "DONE"
        for m in demo["mishmarim"]:
            m["owners"] = [names.get(n, n) for n in m["owners"]]
        Path(export).write_text(json.dumps(demo, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    if export_wf and ok_wf and checks.get("linked address → ok (case-insensitive)"):
        # the same placeholders as the home export, and the people on the slots
        # replaced too: a speaker's name and phone are real people's
        names = {me_name: "חניך/ה לדוגמה"}
        for m in ok["mishmarim"]:
            for n in m["owners"]:
                names.setdefault(n, f"שותף/ה {len(names)}")
        people: dict[str, str] = {}

        def person(n: str) -> str:
            return people.setdefault(n, f"מרצה {len(people) + 1}")

        demo = json.loads(json.dumps(wf(trainee, wf_mid), ensure_ascii=False))
        m = demo["mishmar"]
        m["owners"] = [names.get(n, n) for n in m["owners"]]
        m["note"] = m["invitation_url"] = None
        for l in demo["lessons"]:
            for p in l["people"]:
                p["name"] = person(p["name"])
                p["phone"] = f"050-000000{len(people) % 10}" if p.get("phone") else None
                p["source_url"] = None
            if l.get("speaker_name"):
                l["speaker_name"] = " · ".join(person(n) for n in l["speaker_name"].split(" · "))
            l["source_url"] = None
        for i in demo["logistics"]:
            i["detail"] = None
        # as the live app shows it: the home export's past-evening close, so
        # the two demos agree about the same evening
        from datetime import date
        d, mo, y = (int(x) for x in m["gregorian_date"].split("."))
        past = date(y, mo, d) < date.fromisoformat(demo["as_of"])
        for t in demo["tasks"]:
            t["details"] = None
            if past and "משוב" not in t["task_description"]:
                t["status"] = "DONE"
        Path(export_wf).write_text(json.dumps(demo, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    if export_dash and isinstance(dashboard_answer, dict):
        # the instructor's dashboard as check_ui.py serves it: every person's
        # name a placeholder — the trainees, the pairs, the speakers on slots
        # and in the journal
        demo = json.loads(json.dumps(dashboard_answer, ensure_ascii=False))
        trainees = {t["name"]: f"חניך/ה {i + 1}" for i, t in enumerate(demo["trainees"])}
        demo["me"]["name"] = "מדריך/ה לדוגמה"
        for t in demo["trainees"]:
            t["name"] = trainees[t["name"]]
        for m in demo["mishmarim"]:
            m["owners"] = [trainees.get(n, n) for n in m["owners"]]
        people: dict[str, str] = {}

        def person(n: str) -> str:
            return people.setdefault(n, f"מרצה {len(people) + 1}")

        for l in demo["slots"]:
            if l.get("speaker_name"):
                l["speaker_name"] = " · ".join(person(n) for n in l["speaker_name"].split(" · "))
        for j in demo["journal"]:
            j["name"] = person(j["name"])
        for b in demo["budget"]:
            b["description"] = person(b["description"]) if b["expense_type"] == "מרצה" else b["description"]
        # a task's or a slot's text can carry a name too — students_tasks.md
        # has «קבלת פני <a staff member> והבוגרים»
        import re
        swap = {**trainees, **people}
        for row, key in [*((t, "task_description") for t in demo["tasks"]), *((l, "title") for l in demo["slots"])]:
            text = re.sub(r"קבלת פני .+? והבוגרים", "קבלת פני הבוגרים", row.get(key) or "")
            for real, fake in swap.items():
                text = text.replace(real, fake)
            row[key] = text if row.get(key) is not None else None
        Path(export_dash).write_text(json.dumps(demo, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    if export_sp and isinstance(speakers_answer, dict):
        # the index as check_ui.py serves it: names, contacts, notes and the
        # trainees replaced; topics, domains and the shape kept
        demo = json.loads(json.dumps(speakers_answer, ensure_ascii=False))
        for i, s in enumerate(demo["speakers"]):
            s["name"] = f"מרצה {i + 1}"
            s["contact"] = f"050-00000{i:02d}" if s.get("contact") else None
            s["notes"] = None
            s["verification_url"] = None
            for j in s["journal"]:
                j["student_name"] = "חניך/ה לדוגמה" if j.get("student_name") else None
                j["note"] = None
            for f in s["feedback"]:
                f["what_worked"] = "מה שעבד, לדוגמה" if f.get("what_worked") else None
                f["what_didnt"] = None
        Path(export_sp).write_text(json.dumps(demo, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    # The agents' and skills' reads (.claude/supabase-reads.md, run live through
    # the Supabase connection): every query there runs on this database as
    # written, the way execute_sql sends it (one string, one implicit
    # transaction), and begins read-only — so a change to v2.sql that breaks an
    # agent's query fails here, not in a Monday brief.
    import re as _re
    reads = (ROOT / ".claude/supabase-reads.md").read_text(encoding="utf-8")
    blocks = _re.findall(r"### (Q\d+)[^\n]*\n.*?```sql\n(.*?)```", reads, _re.S)
    fill = {"<id>": str(my_mids[0]), "<topic>": "מוסר", "<name>": 'ד"ר גדי'}
    ran = {}
    for name, q in blocks:
        for k, v in fill.items():
            q = q.replace(k, v)
        try:
            cur.execute(q)
            ran[name] = q.lstrip().startswith("set transaction read only;") and cur.fetchone()[0] is not None
        except psycopg2.Error as e:
            print(f"{name}: {e}", file=sys.stderr)
            ran[name] = False
    checks[f"agents' reads: all {len(blocks)} queries run as written, each read-only first"] = \
        len(blocks) >= 10 and all(ran.values())
    try:
        cur.execute("set transaction read only; update app_meta set value = value where false; select 1")
        refused = False
    except psycopg2.errors.ReadOnlySqlTransaction:
        refused = True
    checks["agents' reads: a write in that shape is refused by the database"] = refused
    checks["agents' reads: no query selects a trainee's address or who wrote a feedback row"] = \
        not _re.search(r"\bemail\b|f\.student_id", "".join(q for _, q in blocks))

    print(json.dumps({"ok": all(checks.values()), "checks": checks,
                      "public_role_privileges": leaks,
                      "trainee_evenings": my_mids,
                      "tasks_returned": len(ok["tasks"]) if isinstance(ok, dict) and "tasks" in ok else None},
                     ensure_ascii=False))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
