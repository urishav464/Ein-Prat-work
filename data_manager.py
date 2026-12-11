"""
data_manager.py — the single data seam for the Mishmar management app.

SCOPE IS HARDCODED: שנה ב' · תשפ"ז · 5787 · 2026-2027 · מדרשת עין פרת.
18 Mishmarim (21 on the calendar; #08, #11 and #13 cancelled), 8 trainees. There is
no year-switcher and there must not be one.

STORAGE IS SUPABASE. Nothing else in the codebase talks to it. Credentials come
from Streamlit Secrets (SUPABASE_URL, SUPABASE_KEY) — there is no .env file and
no local database, because the app runs on Streamlit Cloud where the container
disk is wiped on every redeploy.

TWO HALVES, and the split is forced by the platform: the REST API can read and
write rows but CANNOT create tables. Structure therefore lives in
`supabase_schema.sql`, pasted once into the Supabase SQL Editor, and this module
only uses it. Anything needing a join or an aggregate is a VIEW in that file,
because PostgREST cannot express one.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date as _date, datetime as _datetime, timedelta as _timedelta
from typing import Any, Optional

# --------------------------------------------------------------------------
# Scope constants — do not generalise
# --------------------------------------------------------------------------

ACADEMIC_YEAR_HE = 'תשפ"ז'
ACADEMIC_YEAR_NUM = 5787
GREGORIAN_SPAN = "2026-2027"
PROGRAMME = "שנה ב'"
INSTITUTION = "מדרשת עין פרת"

TOTAL_MISHMARIM = 18          # 21 on the calendar, #08 and #11 cancelled (2.11.2026), #13 (11.12.2026)
TOTAL_STUDENTS = 8
STAFF_BUILT_MISHMARIM = (1, 2)

# ₪500 per Mishmar is an *average indication* covering speakers and refreshments
# together. Overspend on one night is NOT an error — it is drawn from the
# season-wide line and balanced by the many cheap nights. Deliberately no ceiling.
PER_MISHMAR_BUDGET_NIS = 500
SEASON_BUDGET_CEILING_NIS = None

TASK_STATUSES = ("TO DO", "IN PROGRESS", "DONE")
SPEAKER_SOURCE_TYPES = ("original_44", "web_search", "manual")

# The outreach ladder, from templates/mishmar-workfile-template.md.
# ⚠️ Three documents word this differently ("✅ אישר/לימד" vs "✅ אישר" vs
# "✅ סגור"). The code follows the work-file template; reconciling the prose is
# Uri's call, so it is flagged rather than silently rewritten.
# «⏳ ממתין לתשובה» מוזג לתוך «📩 נשלחה פנייה» (סכימה v2) — היו אותו מצב.
SPEAKER_STATUSES = (
    "⬜ לא פנינו", "📩 נשלחה פנייה",
    "✅ סגור", "❌ לא יכול/ה", "⚠️ בתנאי",
)

TASK_CATEGORIES = (
    "נושא", "מרצים", "הזמנה", "כיבוד", "קישוט", "תוכן", "לוגיסטיקה",
    "יום המשמר", "אחרי",
)

# Days BEFORE the Mishmar each category is recommended to close. Negative = after.
# The opening deck calls these "המלצה — לא חוק", and that framing is load-bearing:
# a trainee sees a nudge; only the instructor view treats a passed date as action.
DEADLINE_OFFSETS_DAYS = {
    "נושא": 21, "מרצים": 14, "הזמנה": 7, "כיבוד": 7,
    "קישוט": 7, "תוכן": 7, "לוגיסטיקה": 0, "יום המשמר": 0, "אחרי": -7,
}

CACHE_TTL_DAYS_OK = 60
CACHE_TTL_HOURS_FAIL = 1

REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
TASKS_MD = os.path.join(REPO_ROOT, "students_tasks.md")
SPEAKERS_MD = os.path.join(REPO_ROOT, "Mishmer-section", "speakers", "database.md")

# Titles are NOT part of a name. Split out on the way in, joined for display.
_TITLE_RE = re.compile(
    r"^\s*(ד[״\"']ר|דר[׳']|פרופ[׳']?|פרופסור|הרב(?:נית)?|עו[״\"']ד)\s+(.+)$"
)


# --------------------------------------------------------------------------
# Connection
# --------------------------------------------------------------------------


class StorageUnavailable(RuntimeError):
    """No credentials, no client library, or the schema was never installed.

    Raised rather than returning empty so the UI can say what to fix instead of
    rendering a convincingly empty app.
    """


_client = None
_key_info: dict = {}


def normalize_supabase_url(url: str) -> str:
    """Accept what a person actually pastes, not only the canonical form.

    The client appends `/rest/v1` itself, so a URL that already ends in it
    builds `/rest/v1/rest/v1/<table>` and PostgREST answers PGRST125 "Invalid
    path specified in request URL" — which looks nothing like a credentials
    problem and reads, wrongly, as a missing schema. Supabase's dashboard does
    display that REST endpoint, so pasting it is the obvious mistake to make.
    Surrounding whitespace is stripped too: the client rejects it outright, and
    a trailing newline is easy to carry into a secrets box.
    """
    clean = (url or "").strip().rstrip("/")
    for suffix in ("/rest/v1", "/rest"):
        if clean.endswith(suffix):
            clean = clean[: -len(suffix)].rstrip("/")
    # The dashboard URL cannot be repaired by trimming — it is a different host
    # entirely — and it is the other easy paste, since it is what the browser
    # address bar shows while you are copying the keys.
    if "supabase.com/dashboard" in clean or "supabase.com/project" in clean:
        raise StorageUnavailable(
            "ה-`SUPABASE_URL` הוא כתובת הדשבורד, לא כתובת ה-API. צריך "
            "`https://<project-ref>.supabase.co` — Supabase → Project Settings "
            "→ API → Project URL."
        )
    return clean


def describe_key(key: str) -> dict:
    """Which Supabase role does this key actually carry?

    Worth doing locally, because "wrong key type" is otherwise diagnosed by
    guesswork: a legacy key is a JWT whose payload names the role outright, and
    the current keys announce themselves by prefix. Reading it turns "it might
    be the anon key" into "your key says role=anon", which is the difference
    between a hint and an answer. Signature is NOT verified and must not be —
    this only reads a claim in order to explain an error.
    """
    key = (key or "").strip()
    if not key:
        return {"role": None, "kind": "missing"}
    # Current-generation keys: the role is the prefix.
    if key.startswith("sb_secret_"):
        return {"role": "service_role", "kind": "secret"}
    if key.startswith("sb_publishable_"):
        return {"role": "anon", "kind": "publishable"}
    parts = key.split(".")
    if len(parts) == 3:
        try:
            import base64
            payload = parts[1] + "=" * (-len(parts[1]) % 4)
            claims = json.loads(base64.urlsafe_b64decode(payload))
            return {"role": claims.get("role"), "kind": "legacy_jwt"}
        except Exception:
            pass
    return {"role": None, "kind": "unrecognised"}


def get_client():
    """The Supabase client, built once per process from Streamlit Secrets."""
    global _client
    if _client is not None:
        return _client

    try:
        from supabase import create_client
    except ImportError as exc:
        raise StorageUnavailable(
            "החבילה `supabase` לא מותקנת. הוסיפו אותה ל-requirements.txt."
        ) from exc

    url = key = None
    try:
        import streamlit as st

        url = st.secrets.get("SUPABASE_URL")
        key = st.secrets.get("SUPABASE_KEY")
    except Exception:
        pass
    # Env vars are a fallback for scripts and tests only. The deployed app is
    # expected to use Streamlit Secrets.
    url = url or os.environ.get("SUPABASE_URL")
    key = key or os.environ.get("SUPABASE_KEY")

    if not url or not key:
        raise StorageUnavailable(
            "חסרים SUPABASE_URL / SUPABASE_KEY ב-Secrets של Streamlit. "
            "ראו DEPLOY.md."
        )
    global _key_info
    _key_info = describe_key(key)
    _client = create_client(normalize_supabase_url(url), (key or "").strip())
    return _client


def set_client(client) -> None:
    """Inject a client. Used by tests; the app never calls this."""
    global _client
    _client = client


def _t(table: str):
    return get_client().table(table)


def _rows(resp) -> list[dict]:
    return list(getattr(resp, "data", None) or [])


def _one(resp) -> Optional[dict]:
    rows = _rows(resp)
    return rows[0] if rows else None


def _now_iso() -> str:
    return _datetime.utcnow().isoformat()


# The schema the CODE expects. supabase_schema.sql stamps its own number into
# app_meta on every run, and the app compares the two on start. Without this
# check a database one version behind looks perfectly healthy and then throws a
# redacted APIError deep inside a screen — which is exactly how a missing
# `logistics_items` blanked the whole workfile instead of saying «run the SQL».
REQUIRED_SCHEMA_VERSION = 10   # 10: students.email lower-case, unique (v2 sign-in)


def _missing_relation(exc: Exception) -> bool:
    """Is this «that table/column does not exist» rather than a real failure?"""
    low = f"{type(exc).__name__}: {exc}".lower()
    return any(k in low for k in ("pgrst205", "pgrst204", "pgrst106",
                                  "could not find the table",
                                  "could not find the", "does not exist"))


def schema_version() -> Optional[int]:
    """The version stamped in the database, or None if it was never stamped."""
    try:
        row = _one(_t("app_meta").select("value").eq("key", "schema_version").execute())
        return int((row or {}).get("value"))
    except Exception:
        return None


def storage_ready() -> dict:
    """Cheap probe: are the credentials good and has the schema been installed?"""
    try:
        get_client()
    except StorageUnavailable as exc:
        return {"ok": False, "reason": str(exc)}
    try:
        _rows(_t("app_meta").select("key").limit(1).execute())
        found = schema_version()
        return {"ok": True, "reason": "",
                "schema_version": found,
                "required_version": REQUIRED_SCHEMA_VERSION,
                "schema_stale": found is None or found < REQUIRED_SCHEMA_VERSION}
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}"
        low = detail.lower()

        # Each of these needs a DIFFERENT fix, and they are indistinguishable
        # from the client unless the code is read. Guessing "the tables are
        # missing" for all of them sends someone to the SQL Editor to re-run a
        # schema that was never the problem.
        if "pgrst125" in low or "invalid path" in low:
            reason = (
                "ה-`SUPABASE_URL` שגוי. הוא צריך להיות **כתובת הפרויקט בלבד** — "
                "`https://<project-ref>.supabase.co` — בלי `/rest/v1` בסוף. "
                "Supabase → Project Settings → API → Project URL."
            )
        elif any(k in low for k in ("permission denied", "42501", "row-level security")):
            # A SELECT blocked by RLS returns no rows, not an error — so 42501
            # "permission denied for table" is a missing table GRANT, which is
            # what the schema's REVOKE leaves anon with. The key names its own
            # role, so say which one arrived rather than guessing.
            role = (_key_info or {}).get("role")
            need = (
                "האפליקציה דורשת את מפתח ה-**service_role** (או מפתח "
                "`sb_secret_...`) — Supabase → Project Settings → API."
            )
            if role == "service_role":
                # The key is right, so the GRANTs really are missing.
                reason = (
                    "המפתח אכן `service_role`, ולכן חסרות ההרשאות על הטבלאות "
                    "עצמן. **הריצו שוב את `supabase_schema.sql`** — הגרסה "
                    "העדכנית מוסיפה `GRANT` מפורש ל-service_role, שחסר היה קודם."
                )
            elif role:
                reason = f"המפתח שהוגדר הוא **`{role}`**, והרשאותיו נשללו במכוון. " + need
            else:
                reason = "לא הצלחתי לזהות את סוג המפתח. " + need
        elif any(k in low for k in ("pgrst301", "jwt", "invalid api key", "401")):
            reason = (
                "המפתח `SUPABASE_KEY` נדחה. ודאו שהעתקתם את מפתח ה-**service_role** "
                "במלואו. Supabase → Project Settings → API."
            )
        elif any(k in low for k in ("pgrst205", "pgrst106", "could not find the table",
                                    "does not exist")):
            reason = (
                "ההתחברות ל-Supabase עובדת אבל הטבלאות חסרות. הריצו את "
                "`supabase_schema.sql` ב-SQL Editor."
            )
        else:
            reason = (
                "ההתחברות ל-Supabase נכשלה, והסיבה לא מזוהה. בדקו את "
                "`SUPABASE_URL` ו-`SUPABASE_KEY` ב-Secrets, ושה-"
                "`supabase_schema.sql` רץ ב-SQL Editor."
            )
        return {"ok": False, "reason": f"{reason} ({detail[:160]})"}


# --------------------------------------------------------------------------
# Names
# --------------------------------------------------------------------------

GERSHAYIM = "״"
GERESH = "׳"


def normalize_name(name: Optional[str]) -> str:
    """Fold Hebrew gershayim/geresh to ASCII, matching the name_norm column.

    Without this a trainee typing ד"ר fails to find ד״ר — and then the write
    path creates a SECOND row for the same human, splitting one person in two.
    """
    return (name or "").replace(GERSHAYIM, '"').replace(GERESH, "'").strip()


def split_title(full: str) -> tuple[Optional[str], str]:
    """('ד״ר', 'חגי בן ארצי') — a title is a credential, not part of the name."""
    m = _TITLE_RE.match(full or "")
    return (m.group(1), m.group(2).strip()) if m else (None, (full or "").strip())


def display_name(row: dict) -> str:
    title = (row or {}).get("title")
    name = (row or {}).get("name") or ""
    return f"{title} {name}".strip() if title else name


# --------------------------------------------------------------------------
# Markdown parsing — seeding only
# --------------------------------------------------------------------------

# Any name in the first cell — it used to accept only «חניך N», so once the
# real names were written into the file a fresh seed found zero students
# and zero assignments. The header, the separator and the bold «צוות» row
# are skipped by the caller.
_RE_INDEX_ROW = re.compile(r"^\|\s*([^|*]+?)\s*\|(.+?)\|\s*\d+\s*\|\s*$")
_RE_MISHMAR_HEAD = re.compile(r"^###\s*משמר\s*#(\d+)\s*·\s*([^·]+?)\s*·\s*(.+?)\s*$")
_RE_META = re.compile(r"^\*\*סוג:\*\*\s*(.+?)\s*·\s*\*\*אחראים:\*\*\s*(.+?)\s*$")
_RE_WORKFILE = re.compile(r"\*\*קובץ עבודה:\*\*\s*`([^`]+)`")
_RE_SECTION = re.compile(r"^\*\*\[(TO DO|IN PROGRESS|DONE)\]\*\*\s*$")
_RE_TASK = re.compile(r"^-\s*\[([ xX])\]\s*(.+?)\s*$")
_RE_SPEAKER_ROW = re.compile(r"^\|(.+)\|\s*$")


def parse_tasks_md(path: str = TASKS_MD) -> dict:
    """students_tasks.md carries dates, type, ownership AND tasks, so it seeds
    the whole schema — there is no second parser for schedule.md."""
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().split("\n")

    students: list[str] = []
    mishmarim: list[dict] = []
    assignments: list[tuple[int, str]] = []
    tasks: list[dict] = []
    current: Optional[dict] = None
    section = "TO DO"

    for line in lines:
        m = _RE_INDEX_ROW.match(line)
        if m and current is None:
            name = re.sub(r"\s+", " ", m.group(1)).strip()
            if name and name not in ("חניך", "חניך/ה", "צוות") \
                    and not set(name) <= set("-: ") and name not in students:
                students.append(name)
            continue

        m = _RE_MISHMAR_HEAD.match(line)
        if m:
            current = {
                "id": int(m.group(1)),
                "gregorian_date": m.group(2).strip(),
                "hebrew_date": m.group(3).strip(),
                "mishmar_type": None, "note": None, "workfile_path": None,
            }
            mishmarim.append(current)
            section = "TO DO"
            continue

        if current is None:
            continue

        m = _RE_META.match(line)
        if m:
            current["mishmar_type"] = m.group(1).strip()
            owners_raw = m.group(2)
            if "·" in owners_raw:
                owners_raw, _, note = owners_raw.partition("·")
                current["note"] = note.strip().strip("*") or None
            for owner in owners_raw.split("+"):
                owner = re.sub(r"\s+", " ", owner.strip())
                # a real name or a placeholder — anything but the staff marker;
                # the seed keeps only owners it can resolve to a student row
                if owner and owner != "צוות":
                    assignments.append((current["id"], owner))
            continue

        m = _RE_WORKFILE.search(line)
        if m:
            current["workfile_path"] = m.group(1)
            continue

        m = _RE_SECTION.match(line)
        if m:
            section = m.group(1)
            continue

        m = _RE_TASK.match(line)
        if m:
            done = m.group(1).lower() == "x"
            tasks.append({
                "mishmar_id": current["id"],
                "task_description": m.group(2).strip(),
                # A ticked box is DONE regardless of which block it sits in.
                "status": "DONE" if done else section,
            })

    return {"students": students, "mishmarim": mishmarim,
            "assignments": assignments, "tasks": tasks}


def parse_speakers_md(path: str = SPEAKERS_MD) -> list[dict]:
    """Parse the 8-column speaker table, splitting titles out of names."""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        text = fh.read()

    start = text.find("## הטבלה")
    if start < 0:
        return []
    end = text.find("**סטטוסים:**", start)
    block = text[start: end if end > 0 else len(text)]

    out: list[dict] = []
    for line in block.split("\n"):
        m = _RE_SPEAKER_ROW.match(line.strip())
        if not m:
            continue
        cells = [c.strip() for c in m.group(1).split("|")]
        if len(cells) != 8:
            continue
        raw = cells[0].strip("*_ ")
        if raw in ("שם",) or set(raw) <= set("-: "):
            continue
        title, name = split_title(raw)
        out.append({
            "name": name, "title": title,
            "expertise_topics": cells[1], "lesson_fit": cells[2],
            "region": cells[3], "status": cells[4],
            "notes": " · ".join(x for x in (cells[5], cells[7]) if x and x != "—"),
            "contact": cells[6], "verification_url": None,
            "source_type": "original_44",
        })
    return out


# --------------------------------------------------------------------------
# Seeding
# --------------------------------------------------------------------------


def seed_from_markdown(force: bool = False) -> dict:
    """Load students_tasks.md and the speaker database into Supabase, once.

    Guarded by app_meta so it is safe on every start. Unlike the SQLite era we
    do NOT rename the Markdown afterwards: the database now lives off-container
    and survives redeploys, while the checkout is recreated from git on every
    one — renaming a file there would achieve nothing and would break the next
    deploy's seed.
    """
    result = {"seeded": False, "reason": "", "students": 0, "mishmarim": 0,
              "tasks": 0, "speakers": 0}

    existing = _one(_t("app_meta").select("*").eq("key", "seeded").execute())
    if existing and not force:
        result["reason"] = "already seeded"
        return result

    if not os.path.exists(TASKS_MD):
        result["reason"] = f"{os.path.basename(TASKS_MD)} not found"
        return result

    parsed = parse_tasks_md(TASKS_MD)
    speakers = parse_speakers_md(SPEAKERS_MD)

    students = [
        {"id": i, "name": n, "role": "student"}
        for i, n in enumerate(parsed["students"], start=1)
    ]
    # The instructor is a first-class row so tasks can be reassigned to Uri.
    students.append({"id": 100, "name": "Uri", "role": "instructor"})
    if students:
        _t("students").upsert(students).execute()

    mishmarim = [{
        "id": m["id"], "gregorian_date": m["gregorian_date"],
        "hebrew_date": m["hebrew_date"], "mishmar_type": m["mishmar_type"],
        "note": m["note"], "workfile_path": m["workfile_path"],
        "is_staff_built": m["id"] in STAFF_BUILT_MISHMARIM,
    } for m in parsed["mishmarim"]]
    if mishmarim:
        _t("mishmarim").upsert(mishmarim).execute()

    name_to_id = {s["name"]: s["id"] for s in students}
    links = [
        {"mishmar_id": mid, "student_id": name_to_id[sn]}
        for mid, sn in parsed["assignments"] if sn in name_to_id
    ]
    if links:
        _t("assignments").upsert(links).execute()

    by_id = {m["id"]: m for m in mishmarim}
    task_rows = []
    for t in parsed["tasks"]:
        category = classify_task(t["task_description"])
        greg = (by_id.get(t["mishmar_id"]) or {}).get("gregorian_date", "")
        task_rows.append({
            "mishmar_id": t["mishmar_id"], "student_id": None,
            "task_description": t["task_description"], "status": t["status"],
            "category": category, "due_date": compute_due_date(greg, category),
        })
    if task_rows:
        _t("tasks").insert(task_rows).execute()

    if speakers:
        _t("speakers").upsert(speakers, on_conflict="name,source_type").execute()

    _t("app_meta").upsert({"key": "seeded", "value": _now_iso()}).execute()
    result.update(seeded=True, reason="seeded",
                  students=len(parsed["students"]),
                  mishmarim=len(mishmarim), tasks=len(task_rows),
                  speakers=len(speakers))
    return result


def bootstrap() -> dict:
    """Called once at app start."""
    ready = storage_ready()
    if not ready["ok"]:
        return {"seeded": False, "reason": ready["reason"], "storage_ok": False}
    out = seed_from_markdown()
    # Idempotent and cheap (one query; writes only rows whose value changed),
    # so it also upgrades a database seeded before domains existed.
    try:
        out["domains"] = backfill_speaker_domains()
    except Exception:
        pass
    out["storage_ok"] = True
    out["schema_version"] = ready.get("schema_version")
    out["required_version"] = REQUIRED_SCHEMA_VERSION
    out["schema_stale"] = bool(ready.get("schema_stale"))
    return out


# --------------------------------------------------------------------------
# Deadlines — pure Python, no storage
# --------------------------------------------------------------------------

# First match wins, so order matters. Two rules carry the weight:
#   * "אחרי" before "מרצים", or "עדכון מאגר המרצים" (an after-the-night task)
#     is filed as speaker work and dated two weeks too early.
#   * "לוגיסטיקה" before "תוכן", so "סידור חדרי חבורות (ביום המשמר)" is not
#     read as content work merely because it mentions חבורות.
_CATEGORY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    # «תודה»: «לשלוח תודה למרצים» read as «מרצים» and was dated two weeks early
    ("אחרי",      ("(אחרי)", "סיכום ולקחים", "תודות", "תודה", "עדכון מאגר", "משוב")),
    # «מתנות»: the gifts for speakers who came for free are handed over on the
    # evening itself (the instructor, 13.10) — not after it, and not «מרצים»
    ("יום המשמר", ("ביום המשמר", "סידור חדר", "חדרים", "קבלת פני", "הצעת שתי", "מתנות")),
    ("נושא",      ("סגירת נושא", "בחירת נושא", "נושא המשמר")),
    ("מרצים",     ("מרצים", "מרצה")),
    ("הזמנה",     ("הזמנה", "הזמנת", "קנבה", "הדפסה", "הפצה")),
    ("כיבוד",     ("כיבוד", "רשימת קניות", "ארוחת", "קניות")),
    ("קישוט",     ("קישוט",)),
    ("תוכן",      ("חברותות", "חבורות", "מקורות", "טקסט", "לוח זמנים", "לוז", "שיעור")),
)


def classify_task(description: str) -> Optional[str]:
    """None is a legitimate answer — better than inventing a deadline."""
    text = description or ""
    for category, needles in _CATEGORY_RULES:
        if any(n in text for n in needles):
            return category
    return None


def parse_gregorian(date_str: str) -> Optional[_date]:
    m = re.match(r"^\s*(\d{1,2})\.(\d{1,2})\.(\d{4})\s*$", date_str or "")
    if not m:
        return None
    d, mo, y = (int(g) for g in m.groups())
    try:
        return _date(y, mo, d)
    except ValueError:
        return None


def compute_due_date(gregorian_date: str, category: Optional[str]) -> Optional[str]:
    if not category or category not in DEADLINE_OFFSETS_DAYS:
        return None
    base = parse_gregorian(gregorian_date)
    if base is None:
        return None
    return (base - _timedelta(days=DEADLINE_OFFSETS_DAYS[category])).isoformat()


def _he_days(n: int) -> str:
    """'1 ימים' reads as broken Hebrew to every trainee."""
    return "יום" if n == 1 else ("יומיים" if n == 2 else f"{n} ימים")


def annotate_deadline(task: dict, today: Optional[_date] = None) -> dict:
    """Attach days_left and a nudge. The deck calls these dates a
    recommendation, so the wording stays soft and a DONE task never nags."""
    today = today or _date.today()
    out = dict(task)
    out["days_left"] = None
    out["overdue"] = False
    out["nudge"] = ""

    if task.get("status") == "DONE" or not task.get("due_date"):
        return out
    try:
        due = _date.fromisoformat(str(task["due_date"])[:10])
    except (ValueError, TypeError):
        return out

    days = (due - today).days
    out["days_left"] = days
    if days < 0:
        out["overdue"] = True
        out["nudge"] = f"מומלץ היה לסגור {_he_days(abs(days))} קודם"
    elif days == 0:
        out["nudge"] = "מומלץ לסגור היום"
    elif days <= 3:
        out["nudge"] = f"מומלץ לסגור בעוד {_he_days(days)}"
    return out


def backfill_task_metadata() -> dict:
    """Fill category/due_date on tasks missing them. Never overwrites."""
    rows = _rows(_t("tasks").select("id,task_description,category,due_date,mishmar_id")
                 .is_("category", "null").execute())
    dates = {m["id"]: m["gregorian_date"] for m in get_all_mishmarim()}
    filled = 0
    for r in rows:
        category = classify_task(r["task_description"])
        if not category:
            continue
        _t("tasks").update({
            "category": category,
            "due_date": compute_due_date(dates.get(r["mishmar_id"], ""), category),
        }).eq("id", r["id"]).execute()
        filled += 1
    return {"examined": len(rows), "filled": filled,
            "unclassified": len(rows) - filled}


# --------------------------------------------------------------------------
# Mishmarim, students, tasks
# --------------------------------------------------------------------------


def get_all_mishmarim() -> list[dict]:
    mishmarim = _rows(_t("mishmarim").select("*").order("id").execute())
    spend = {b["mishmar_id"]: b["budget_used"]
             for b in _rows(_t("v_mishmar_budget").select("*").execute())}
    for m in mishmarim:
        m["budget_used"] = float(spend.get(m["id"], 0) or 0)
        m["budget_nominal"] = PER_MISHMAR_BUDGET_NIS
    return mishmarim


def get_mishmar(mishmar_id: int) -> Optional[dict]:
    """One evening, taken from the season list. The picker, the trainee home
    and the dashboard already hold `get_all_mishmarim` in the read cache, so
    the two by-id round-trips this used to make (mishmarim + v_mishmar_budget)
    fetched rows that were already in memory — measured: a cold workfile
    10 → 6 queries, 1.7 → 1.06 s."""
    return next((m for m in get_all_mishmarim() if m["id"] == mishmar_id), None)


def set_mishmar_topic(mishmar_id: int, topic: str) -> bool:
    resp = _t("mishmarim").update({"topic": topic}).eq("id", mishmar_id).execute()
    return bool(_rows(resp))


_RE_HHMM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def set_mishmar_start_time(mishmar_id: int, hhmm: str) -> bool:
    """Move the evening's opening hour, and reflow every slot behind it.

    Stored as text in `HH:MM`, exactly like `lessons.start_time`, and refused
    outright if it is not — a start time that does not parse would silently
    fall back to 20:00 inside `recompute_lesson_times` and the instructor would
    see the change "work" and do nothing."""
    stamp = (hhmm or "").strip()
    m = _RE_HHMM.match(stamp)
    if not m:
        return False
    stamp = f"{int(m.group(1)):02d}:{m.group(2)}"
    _t("mishmarim").update({"start_time": stamp}).eq("id", mishmar_id).execute()
    recompute_lesson_times(mishmar_id, stamp)
    return True


def get_students() -> list[dict]:
    return _rows(_t("students").select("*").order("id").execute())


def get_student_by_email(email: str) -> Optional[dict]:
    """A trainee only: the instructor's row carries an address too (it opens
    the trainees' screens on the v2 site), and under Google sign-in that must
    not log the instructor in as a trainee with no evenings — admin comes
    from `admin_emails`."""
    if not (email or "").strip():
        return None
    rows = _rows(_t("students").select("*").ilike("email", email.strip())
                 .eq("role", "student").execute())
    return rows[0] if rows else None


def set_student_email(student_id: int, email: Optional[str]) -> bool:
    """Lower-case and trimmed, as schema 10's CHECK demands and as the site's
    v2_link_account stores it (its twin) — Google answers with the address in
    lower case, and v2_private.caller() matches it exactly."""
    value = (email or "").strip().lower() or None
    resp = _t("students").update({"email": value}).eq("id", student_id).execute()
    return bool(_rows(resp))


def get_all_assignments() -> list[dict]:
    """Every (mishmar_id, student_id) pair — one cached read shared by the
    trainee's own list and the season's owners. The home used to read
    `assignments` twice per cold run: once filtered, once whole."""
    return _rows(_t("assignments").select("mishmar_id,student_id").execute())


def get_mishmarim_for_student(student_id: int) -> list[dict]:
    ids = [l["mishmar_id"] for l in get_all_assignments()
           if l["student_id"] == student_id]
    if not ids:
        return []
    return [m for m in get_all_mishmarim() if m["id"] in ids]


def get_partners(mishmar_id: int, exclude_student_id: Optional[int] = None) -> list[dict]:
    links = _rows(_t("assignments").select("student_id")
                  .eq("mishmar_id", mishmar_id).execute())
    ids = [l["student_id"] for l in links if l["student_id"] != exclude_student_id]
    if not ids:
        return []
    return _rows(_t("students").select("id,name").in_("id", ids).execute())


def get_tasks_for_mishmar(mishmar_id: int) -> list[dict]:
    return _rows(_t("v_tasks_full").select("*")
                 .eq("mishmar_id", mishmar_id).order("id").execute())


def get_tasks_for_student(student_id: int) -> list[dict]:
    """Every task on this trainee's Mishmarim — shared pair tasks included."""
    mine = [m["id"] for m in get_mishmarim_for_student(student_id)]
    if not mine:
        return []
    rows = _rows(_t("v_tasks_full").select("*").in_("mishmar_id", mine)
                 .order("mishmar_id").order("id").execute())
    return [r for r in rows
            if r.get("student_id") is None or r.get("student_id") == student_id]


def update_task_status(task_id: int, new_status: str) -> bool:
    if new_status not in TASK_STATUSES:
        raise ValueError(f"status must be one of {TASK_STATUSES}, got {new_status!r}")
    resp = _t("tasks").update(
        {"status": new_status, "updated_at": _now_iso()}
    ).eq("id", task_id).execute()
    return bool(_rows(resp))


def add_task(mishmar_id: int, task_description: str,
             student_id: Optional[int] = None, status: str = "TO DO",
             category: Optional[str] = None,
             lesson_id: Optional[int] = None,
             details: Optional[str] = None,
             generated: bool = False) -> Optional[int]:
    """`lesson_id` ties the task to one slot of the evening. It is never
    guessed here — seeding inserts hundreds of rows and a lookup per row would
    be hundreds of queries. A caller that KNOWS the slot passes it; everyone
    else leaves it NULL and the door falls back to suggest_lesson_for_task.

    `generated=True` is written by ONE caller — `sync_lesson_tasks` — and marks
    the row as the reconciler's to rename, retire or adopt. Everything a human
    or the chat writes stays False and is therefore untouchable. The seed's
    template rows are NOT generated: they belong to the evening, not to a slot."""
    if status not in TASK_STATUSES:
        raise ValueError(f"status must be one of {TASK_STATUSES}, got {status!r}")
    category = category or classify_task(task_description)
    m = get_mishmar(mishmar_id)
    resp = _t("tasks").insert({
        "mishmar_id": mishmar_id, "student_id": student_id,
        "task_description": task_description, "status": status,
        "category": category, "lesson_id": lesson_id,
        "details": details, "generated": generated,
        "due_date": compute_due_date(m["gregorian_date"], category) if m else None,
    }).execute()
    row = _one(resp)
    return row.get("id") if row else None


def get_student(student_id: int) -> Optional[dict]:
    return _one(_t("students").select("*").eq("id", student_id).execute())


def edit_task(task_id: int, description: Optional[str] = None,
              details: Optional[str] = None,
              due_date: Optional[str] = None) -> bool:
    """Edit a task's text fields. Only non-None values are written; an empty
    string clears the field. due_date is ISO or None."""
    fields: dict[str, Any] = {"updated_at": _now_iso()}
    if description is not None and description.strip():
        fields["task_description"] = description.strip()
    if details is not None:
        fields["details"] = details.strip() or None
    if due_date is not None:
        fields["due_date"] = due_date or None
    resp = _t("tasks").update(fields).eq("id", task_id).execute()
    return bool(_rows(resp))


def delete_task(task_id: int) -> bool:
    return bool(_rows(_t("tasks").delete().eq("id", task_id).execute()))


def get_task(task_id: int) -> Optional[dict]:
    return _one(_t("tasks").select("*").eq("id", task_id).execute())


def find_mishmarim_by_topic(topic: str) -> list[dict]:
    """Mishmarim this season whose topic resembles the given one."""
    t = (topic or "").strip()
    if not t:
        return []
    return _rows(_t("mishmarim").select("id,gregorian_date,hebrew_date,topic")
                 .ilike("topic", f"%{t}%").order("id").execute())


def get_budget_speaker_names(mishmar_id: int) -> list[str]:
    """Speakers recorded on budget lines — people who came but may never have
    been added to the running order, and who must still be reviewable."""
    rows = _rows(_t("budget").select("description")
                 .eq("mishmar_id", mishmar_id).eq("expense_type", "מרצה").execute())
    seen, out = set(), []
    for r in rows:
        name = (r.get("description") or "").strip()
        if name and name not in seen:
            seen.add(name)
            out.append(name)
    return out


# --------------------------------------------------------------------------
# The phase model — the app's answer to "what is my next step?"
#
# A Mishmar is built in a fixed order the deadline offsets already encode:
# close a topic (−21d), then speakers and content (−14d), then logistics
# (−7d), then the after-work. The UI shows a trainee ONLY the current
# phase's tasks — everything at once is how 40 cards attack a person from
# every direction on day one.
# --------------------------------------------------------------------------

PHASES = (
    {"key": "topic",     "label": "נושא",        "icon": "🎯",
     "categories": ("נושא",)},
    {"key": "content",   "label": "מרצים ותוכן", "icon": "🎤",
     "categories": ("מרצים", "תוכן")},
    {"key": "logistics", "label": "לוגיסטיקה",   "icon": "📦",
     "categories": ("הזמנה", "כיבוד", "קישוט", "לוגיסטיקה", "יום המשמר")},
    {"key": "after",     "label": "אחרי הערב",   "icon": "🌙",
     "categories": ("אחרי",)},
)

_PHASE_OF_CATEGORY = {c: p["key"] for p in PHASES for c in p["categories"]}


def mishmar_progress(mishmar_id: Optional[int] = None,
                     mishmar: Optional[dict] = None,
                     tasks: Optional[list[dict]] = None) -> dict:
    """Phase state for one Mishmar.

    Accepts preloaded rows so a 21-Mishmar pipeline costs two queries, not 42.
    A task with no category counts as content (the middle of the build), so an
    unclassified task can never silently vanish from every phase.

    Phase 1 is complete when the topic is SET — that is the real-world signal,
    and the נושא tasks are auto-closed by both write paths when it happens.

    An empty phase counts as complete ONLY once it has been reached — every
    phase before it complete. «Empty means done» used to hold unconditionally,
    which was harmless while the seed gave every phase a task. Since schema 8
    retired the generic «סגירת מרצים» rows, phase 2 has no tasks at all until
    the topic closes and the skeleton creates the per-slot ones — so on every
    Mishmar without a topic the stepper drew a ✓ on «מרצים ותוכן» and a green
    bar toward לוגיסטיקה while נושא still read 0/1. Reached-and-empty stays
    complete, so an empty last phase never becomes the eternal «current».
    """
    m = mishmar or get_mishmar(mishmar_id)
    if tasks is None:
        tasks = get_tasks_for_mishmar(m["id"])

    phases: list[dict] = []
    for spec in PHASES:
        ts = [t for t in tasks
              if _PHASE_OF_CATEGORY.get(t.get("category") or "תוכן") == spec["key"]]
        done = sum(1 for t in ts if t.get("status") == "DONE")
        reached = all(p["complete"] for p in phases)
        complete = (done == len(ts)) if ts else reached
        if spec["key"] == "topic":
            complete = bool(m.get("topic")) or (bool(ts) and done == len(ts))
        phases.append({**spec, "tasks": ts, "done": done,
                       "total": len(ts), "complete": complete})

    current = next((i for i, p in enumerate(phases) if not p["complete"]),
                   len(phases) - 1)
    total = len(tasks)
    done = sum(1 for t in tasks if t.get("status") == "DONE")
    open_current = [t for t in phases[current]["tasks"] if t.get("status") != "DONE"]
    open_current.sort(key=lambda t: str(t.get("due_date") or "9999"))
    return {
        "mishmar": m,
        "phases": phases,
        "current": current,
        "done": done,
        "total": total,
        "pct": (done / total) if total else 0.0,
        "next_task": open_current[0] if open_current else None,
    }


def phase_of(task: dict) -> dict:
    """The build phase a task belongs to — the PHASES entry. A task with no
    category counts as content, exactly as `mishmar_progress` counts it."""
    key = _PHASE_OF_CATEGORY.get(task.get("category") or "תוכן", "content")
    return next(p for p in PHASES if p["key"] == key)


_PAST_CLOSED_KEY = "past_closed"


def is_feedback_task(task: dict) -> bool:
    """The evening's feedback task — the template's «משוב וסיכום», the seed's
    «משוב על המשמר — …». The one task a past evening keeps open (the
    instructor: «רק המשוב חשוב לי שיהיה עדיין פתוח»), and the one the
    feedback form closes when it is sent — one predicate for both."""
    return "משוב" in (task.get("task_description") or "")


def close_past_mishmar_tasks(today: Optional[_date] = None) -> dict:
    """An evening that has happened closes its tasks — all but its feedback
    task (`is_feedback_task`). Trainees were drowning in «סגירת מרצה» and
    «כיבוד» cards that went on being «late» for weeks after the night itself,
    and the instructor wants only the feedback left open: the gifts are
    handed over on the night, the thanks and the index update are not what
    a pair should still be chased for.

    ONCE per evening: `app_meta.past_closed` remembers «id@d.m.Y» for every
    evening already closed, so a task a pair reopens afterwards (↩), or adds
    after the evening, stays open — the closer never fights a human. The DATE
    is part of the memory: an evening whose date is moved (a postponement,
    fixed in SQL) is a new evening to the closer and closes again when the new
    date passes. A bare «id» — the first deploy's format, and the harness
    fixture's exemption — matches the evening whatever its date. The evening's
    own day is not past: the night runs to 02:00. Idempotent; costs one
    app_meta read when nothing is newly past.

    Undo (a wrongly closed evening): every row this closes carries the same
    `updated_at` stamp — `UPDATE tasks SET status = 'TO DO' WHERE mishmar_id =
    N AND updated_at = '<stamp>'` in the SQL Editor."""
    today = today or _date.today()
    row = _one(_t("app_meta").select("value").eq("key", _PAST_CLOSED_KEY).execute())
    marks = {x.strip() for x in ((row or {}).get("value") or "").split(",") if x.strip()}
    past = {m["id"]: m["gregorian_date"].strip() for m in get_all_mishmarim()
            if (d := parse_gregorian(m.get("gregorian_date"))) and d < today}
    newly = sorted(mid for mid, when in past.items()
                   if str(mid) not in marks and f"{mid}@{when}" not in marks)
    if not newly:
        return {"mishmarim": [], "closed": 0}
    rows = _rows(_t("tasks").select("id,task_description")
                 .in_("mishmar_id", newly).neq("status", "DONE").execute())
    ids = [r["id"] for r in rows if not is_feedback_task(r)]
    if ids:
        _t("tasks").update({"status": "DONE", "updated_at": _now_iso()}) \
            .in_("id", ids).execute()
    marks |= {f"{mid}@{past[mid]}" for mid in newly}
    _t("app_meta").upsert({"key": _PAST_CLOSED_KEY,
                           "value": ",".join(sorted(marks, key=lambda s: (int(s.split("@")[0]), s)))},
                          on_conflict="key").execute()
    return {"mishmarim": newly, "closed": len(ids)}


def get_all_tasks() -> list[dict]:
    """Every task with its Mishmar context, one query — for pipeline views."""
    return _rows(_t("v_tasks_full").select("*")
                 .order("mishmar_id").order("id").execute())


def get_overdue_tasks() -> list[dict]:
    """Open tasks past their recommended date. CURRENT_DATE is evaluated in
    Postgres, so this does not drift with the app server's clock."""
    return _rows(_t("v_overdue_tasks").select("*").order("due_date").execute())


# --------------------------------------------------------------------------
# Budget
# --------------------------------------------------------------------------


def add_budget_entry(mishmar_id: int, expense_type: str, amount: float = 0,
                     actual_cost: float = 0,
                     description: Optional[str] = None) -> Optional[int]:
    """actual_cost=0 is meaningful: the speaker came free."""
    row = _one(_t("budget").insert({
        "mishmar_id": mishmar_id, "expense_type": expense_type,
        "description": description, "amount": amount, "actual_cost": actual_cost,
    }).execute())
    return row.get("id") if row else None


def get_budget_summary(today: Optional[_date] = None) -> dict:
    """Season-wide spend. There is no ceiling to compare against, by decision:
    `over_nominal` is information, not an alarm.

    The number the instructor actually asked for is `avg_per_past`: what a
    Mishmar that ALREADY HAPPENED cost on average. Dividing by all 21 would
    read as a collapsing average all season; dividing by the evenings behind
    us is the only honest denominator. `gregorian_date` is d.m.Y TEXT, so the
    comparison goes through `parse_gregorian` and never through string order.
    """
    today = today or _date.today()
    per = []
    for m in get_all_mishmarim():
        when = parse_gregorian(m["gregorian_date"])
        per.append({"id": m["id"], "gregorian_date": m["gregorian_date"],
                    "topic": m.get("topic"), "spent": m.get("budget_used") or 0,
                    "past": bool(when and when < today)})
    past = [r for r in per if r["past"]]
    past_spent = sum(r["spent"] for r in past)
    return {
        "per_mishmar": per,
        "total_spent": sum(r["spent"] for r in per),
        "nominal_per_mishmar": PER_MISHMAR_BUDGET_NIS,
        "season_ceiling": SEASON_BUDGET_CEILING_NIS,
        "over_nominal": [r["id"] for r in per if r["spent"] > PER_MISHMAR_BUDGET_NIS],
        "past_count": len(past),
        "past_spent": past_spent,
        # None, not 0 — «no Mishmar has happened yet» is not «costs nothing».
        "avg_per_past": (past_spent / len(past)) if past else None,
    }


# --------------------------------------------------------------------------
# Speakers
# --------------------------------------------------------------------------


class AmbiguousSpeaker(ValueError):
    """Several index rows carry this name.

    Not hypothetical: flag ה7 recorded up to four people called אורי, with the
    standing instruction "אל תאחד אותם על דעתך". Guessing would be that merge.
    """

    def __init__(self, name: str, candidates: list[dict]):
        super().__init__(f"{len(candidates)} speakers named {name!r} — pick one by id")
        self.name = name
        self.candidates = candidates


def add_new_speaker(name: str, expertise_topics: Optional[str] = None,
                    verification_url: Optional[str] = None,
                    source_type: str = "web_search",
                    status: str = "⬜ לא פנינו",
                    lesson_fit: Optional[str] = None,
                    region: Optional[str] = None, contact: Optional[str] = None,
                    notes: Optional[str] = None,
                    title: Optional[str] = None) -> Optional[int]:
    """Grow the index. Contact details are never fabricated — leave them None."""
    if source_type not in SPEAKER_SOURCE_TYPES:
        raise ValueError(f"source_type must be one of {SPEAKER_SOURCE_TYPES}")
    if title is None:
        title, name = split_title(name)
    row = _one(_t("speakers").upsert({
        "name": name, "title": title, "expertise_topics": expertise_topics,
        "verification_url": verification_url, "source_type": source_type,
        "status": status, "lesson_fit": lesson_fit, "region": region,
        "contact": contact, "notes": notes,
    }, on_conflict="name,source_type").execute())
    return row.get("id") if row else None


def get_speaker_by_name(name: str) -> list[dict]:
    """A LIST, deliberately — see AmbiguousSpeaker. Never silently merges."""
    norm = normalize_name(name)
    if not norm:
        return []
    return _rows(_t("speakers").select("*").ilike("name_norm", f"%{norm}%")
                 .order("source_type").execute())


def get_speaker_status(name: str) -> list[dict]:
    norm = normalize_name(name)
    if not norm:
        return []
    return _rows(_t("v_speaker_status").select("*")
                 .ilike("name_norm", f"%{norm}%").execute())


def get_speakers_with_status(only_contacted: bool = False) -> list[dict]:
    q = _t("v_speaker_status").select("*")
    if only_contacted:
        q = q.eq("has_outreach", True)
    return sorted(_rows(q.execute()),
                  key=lambda r: (not r.get("has_outreach"), r.get("name") or ""))


def search_speakers_by_topic(topic: str, lesson: Optional[str] = None) -> list[dict]:
    """A STARTING POINT, not the candidate set — speaker_search must still run
    a live web search alongside this.

    `notes` is searched too, and that is load-bearing: the parser files
    "מה העביר אצלנו" there, and גדי תורג'מן is filed under "הלכה, מחשבת הרמב"ם"
    while his notes read "מועמד טבעי לכל משמר תשובה". Topics alone hid exactly
    the person a תשובה search most wanted.
    """
    t = (topic or "").strip()
    if not t:
        return []
    rows = _rows(
        _t("speakers").select("*")
        .or_(f"expertise_topics.ilike.%{t}%,name.ilike.%{t}%,notes.ilike.%{t}%")
        .execute()
    )
    if lesson:
        # An unrecorded lesson_fit means "never written down", not "unsuitable" —
        # dropping those silently would bury real candidates.
        rows = [r for r in rows
                if not r.get("lesson_fit")
                or r["lesson_fit"] == "TBD"
                or lesson in r["lesson_fit"]]
    return sorted(rows, key=lambda r: (r.get("source_type") or "", r.get("name") or ""))


def resolve_speaker(name: Optional[str] = None, speaker_id: Optional[int] = None,
                    create_if_missing: bool = False) -> Optional[dict]:
    """Exactly one speaker row, or AmbiguousSpeaker."""
    if speaker_id is not None:
        return _one(_t("speakers").select("*").eq("id", speaker_id).execute())

    # the title is its own column, never part of name_norm — «ד״ר X» typed in
    # the workfile must find X, not upsert a second «manual» X over her contact
    # (every status change and close goes through here via record_outreach)
    norm = normalize_name(split_title(name or "")[1])
    if not norm:
        return None
    exact = _rows(_t("speakers").select("*").eq("name_norm", norm).execute())
    if len(exact) > 1:
        raise AmbiguousSpeaker(norm, exact)
    if exact:
        return exact[0]
    if not create_if_missing:
        return None
    new_id = add_new_speaker(name=name, source_type="manual")
    return _one(_t("speakers").select("*").eq("id", new_id).execute()) if new_id else None


def record_outreach(status: str, name: Optional[str] = None,
                    speaker_id: Optional[int] = None,
                    mishmar_id: Optional[int] = None,
                    student_id: Optional[int] = None,
                    note: Optional[str] = None) -> dict:
    """THE single writer for outreach.

    Current status is derived from this log by v_speaker_status. Before it
    existed, closing a speaker wrote only lessons.speaker_status, so the shared
    index never learned and the next pair got a stale answer — defeating the one
    mechanism that stops two pairs approaching the same person.
    """
    if status not in SPEAKER_STATUSES:
        raise ValueError(f"status must be one of {SPEAKER_STATUSES}, got {status!r}")

    speaker = resolve_speaker(name=name, speaker_id=speaker_id, create_if_missing=True)
    if not speaker:
        raise ValueError("no speaker name or id supplied")

    _t("speaker_outreach").insert({
        "speaker_id": speaker["id"], "mishmar_id": mishmar_id,
        "student_id": student_id, "status": status, "note": note,
    }).execute()

    # Keep the work-file's display in step. A mirror of the log, never a source.
    if mishmar_id is not None:
        _t("lessons").update({"speaker_status": status}) \
            .eq("mishmar_id", mishmar_id).eq("speaker_name", speaker["name"]).execute()

    return {"speaker_id": speaker["id"], "name": speaker["name"], "status": status}


def get_all_outreach() -> list[dict]:
    """The whole outreach log, newest first, one query. The index page used to
    call get_outreach_for_speaker per row — 46 HTTPS round-trips per rerun,
    which is the whole reason the page felt slow. Group this in Python."""
    return _rows(_t("v_outreach_full").select("*").order("id", desc=True).execute())


def get_outreach_for_speaker(speaker_id: int) -> list[dict]:
    return _rows(_t("v_outreach_full").select("*").eq("speaker_id", speaker_id)
                 .order("id", desc=True).execute())


# --------------------------------------------------------------------------
# Lessons, feedback, chat
# --------------------------------------------------------------------------


LESSON_DEFAULT_MINUTES = 75
BREAK_DEFAULT_MINUTES = 30
EVENING_START = "20:00"


def mishmar_start(mishmar_id: int) -> str:
    """When this evening opens — `mishmarim.start_time`, EVENING_START when the
    row says nothing. Everything about the evening's clock derives from it, so
    anything that wants to print or compute the hour asks here rather than
    reaching for the season's default."""
    row = get_mishmar(mishmar_id) or {}
    return (row.get("start_time") or "").strip() or EVENING_START


def create_default_timeline(mishmar_id: int) -> int:
    """The real evening skeleton: three 75-minute lessons with 30-minute
    breaks · a 15-minute break · one hour of חבורות, starting at the Mishmar's
    own start time (20:00 unless the instructor moved it). Titles, roles and
    formats stay EMPTY by design — the skeleton is time, the pair pours the
    content. Returns the number of rows created; refuses (0) if any lessons
    exist."""
    if get_lessons(mishmar_id):
        return 0
    slots = [
        {"is_break": False, "duration_minutes": 75},
        {"is_break": True,  "duration_minutes": 30},
        {"is_break": False, "duration_minutes": 75},
        {"is_break": True,  "duration_minutes": 30},
        {"is_break": False, "duration_minutes": 75},
        {"is_break": True,  "duration_minutes": 15},
        {"is_break": False, "duration_minutes": 60, "lesson_role": "חבורות"},
    ]
    for i, slot in enumerate(slots, 1):
        _t("lessons").insert({"mishmar_id": mishmar_id, "slot_order": i, **slot}).execute()
    recompute_lesson_times(mishmar_id)
    # The slots and their tasks are born together — that is the whole point.
    sync_lesson_tasks(mishmar_id)
    return len(slots)


def recompute_lesson_times(mishmar_id: int, first_start: Optional[str] = None) -> None:
    """Start times are DERIVED: the evening's own start time plus the cumulative
    durations before each slot. Editing a duration reflows the whole evening —
    nobody hand-types times that then silently overlap.

    `first_start` defaults to the MISHMAR's start time, not to the season's
    20:00. That default is the whole of the start-time feature: every caller
    that reflows the clock after a duration edit, a new slot or a deletion —
    six of them — then works from the hour this evening actually begins,
    without any of them knowing the column exists."""
    _invalidate(('lessons',))          # the caller may have just inserted rows
    rows = get_lessons(mishmar_id)
    try:
        h, m = (int(x) for x in (first_start or mishmar_start(mishmar_id)).split(":"))
    except ValueError:
        h, m = 20, 0
    minutes = h * 60 + m
    for i, r in enumerate(rows, 1):
        stamp = f"{(minutes // 60) % 24:02d}:{minutes % 60:02d}"
        fields: dict[str, Any] = {}
        if r.get("start_time") != stamp:
            fields["start_time"] = stamp
        if int(r.get("slot_order") or 0) != i:
            fields["slot_order"] = i        # close the gap a deletion left
        if fields:
            _t("lessons").update(fields).eq("id", r["id"]).execute()
        dur = r.get("duration_minutes") or (
            BREAK_DEFAULT_MINUTES if r.get("is_break") else LESSON_DEFAULT_MINUTES)
        minutes += int(dur)


def get_lesson_speakers(mishmar_id: int,
                        lessons: Optional[list[dict]] = None) -> dict[int, list[dict]]:
    """All candidate speakers for a Mishmar's lessons, grouped by lesson_id —
    ONE query, per the one-query-per-list rule. Pass the lessons you already
    hold and it is exactly one."""
    lesson_ids = [l["id"] for l in (lessons if lessons is not None
                                    else get_lessons(mishmar_id))]
    if not lesson_ids:
        return {}
    rows = _rows(_t("lesson_speakers").select("*")
                 .in_("lesson_id", lesson_ids).order("id").execute())
    out: dict[int, list[dict]] = {}
    for r in rows:
        out.setdefault(r["lesson_id"], []).append(r)
    return out


def add_lesson_speaker(lesson_id: int, name: str, phone: Optional[str] = None,
                       student_id: Optional[int] = None) -> Optional[int]:
    """A candidate joins a lesson's list — and the shared index learns the
    person exists (source manual, the phone as contact). The index write is an
    upsert on the normalised name, so a known person is not duplicated."""
    name = (name or "").strip()
    if not name:
        return None
    row = _one(_t("lesson_speakers").insert({
        "lesson_id": lesson_id, "name": name, "phone": (phone or "").strip() or None,
    }).execute())
    try:
        # EXACT name (resolve_speaker strips the title the way add_new_speaker stores it).
        # get_speaker_by_name is a substring search: «תמר» found «תמר כהן»,
        # never joined the index, and her phone was written onto his row.
        existing = resolve_speaker(name=name)
        if not existing:
            add_new_speaker(name=name, source_type="manual",
                            contact=(phone or "").strip() or None,
                            notes="נוסף כמועמד ממבנה הערב")
        elif phone and not (existing.get("contact") or "").strip("TBD "):
            _t("speakers").update({"contact": phone.strip()}).eq(
                "id", existing["id"]).execute()
    except AmbiguousSpeaker:
        pass   # several known people share the name — never merge on our own
    return row.get("id") if row else None


def update_lesson_speaker_status(candidate_id: int, status: str,
                                 mishmar_id: Optional[int] = None,
                                 student_id: Optional[int] = None) -> bool:
    """Candidate status routes through the journal's single writer too.
    Returns False when the journal could NOT log it — several index rows
    share the name — so the UI can say so instead of the log silently
    missing an approach."""
    if status not in SPEAKER_STATUSES:
        raise ValueError(f"status must be one of {SPEAKER_STATUSES}")
    row = _one(_t("lesson_speakers").update({"status": status})
               .eq("id", candidate_id).execute())
    if row:
        try:
            record_outreach(status, name=row["name"], mishmar_id=mishmar_id,
                            student_id=student_id)
        except AmbiguousSpeaker:
            return False
    return True


def close_lesson_speaker(lesson_id: int, name: str,
                         mishmar_id: Optional[int] = None,
                         student_id: Optional[int] = None,
                         candidate_id: Optional[int] = None) -> dict:
    """«סגרתי את X»: X becomes the lesson's speaker, the journal logs ✅, and
    the other candidates vanish — X stays as the single closed row.

    `candidate_id` is the row the click was on, and it decides. Without one
    the name decides — exactly or as part of a longer name, first by id — and
    a click on «תמר» closed «תמר כהן» when she was listed first. v2's
    `v2_private.close_speaker` is this function's twin, always by id."""
    name = (name or "").strip()
    cands = _rows(_t("lesson_speakers").select("*").eq("lesson_id", lesson_id)
                  .order("id").execute())
    if candidate_id is not None:
        match = next((c for c in cands if c["id"] == candidate_id), None)
    else:
        match = next((c for c in cands
                      if normalize_name(c["name"]) == normalize_name(name)
                      or normalize_name(name) in normalize_name(c["name"])), None)
    closed_name = (match or {}).get("name") or name
    _t("lessons").update({"speaker_name": closed_name}).eq("id", lesson_id).execute()
    removed = []
    for c in cands:
        if match and c["id"] == match["id"]:
            _t("lesson_speakers").update({"status": "✅ סגור"}).eq("id", c["id"]).execute()
        else:
            _t("lesson_speakers").delete().eq("id", c["id"]).execute()
            removed.append(c["name"])
    logged = True
    try:
        record_outreach("✅ סגור", name=closed_name, mishmar_id=mishmar_id,
                        student_id=student_id)
    except AmbiguousSpeaker:
        logged = False      # the UI says so — never pick one of the namesakes
    return {"closed": closed_name, "removed": removed, "logged": logged}


# A panel: several speakers on one stage at once. Every one of them is closed,
# and closing one never removes another — the opposite of close_lesson_speaker,
# where closing X means the others are no longer needed. The slot's
# speaker_name is DERIVED from the rows: every «✅ סגור», in the order they were
# added, so the timeline, the invitation and the feedback all read the panel.
PANEL_SEP = " · "


def close_panelist(candidate_id: int, mishmar_id: Optional[int] = None,
                   student_id: Optional[int] = None) -> dict:
    """«סגרתי את X» on a panel: X's row becomes ✅ — through the journal's single
    writer, like any status — and the other panelists stay as they are."""
    logged = update_lesson_speaker_status(candidate_id, "✅ סגור",
                                          mishmar_id=mishmar_id, student_id=student_id)
    row = _one(_t("lesson_speakers").select("lesson_id,name").eq("id", candidate_id).execute())
    speakers = refresh_panel_speakers(row["lesson_id"]) if row else ""
    return {"closed": (row or {}).get("name"), "speakers": speakers, "logged": logged}


def refresh_panel_speakers(lesson_id: int) -> str:
    """speaker_name = every closed panelist, in the order they were added."""
    rows = _rows(_t("lesson_speakers").select("name,status")
                 .eq("lesson_id", lesson_id).order("id").execute())
    joined = PANEL_SEP.join(r["name"] for r in rows if r.get("status") == "✅ סגור")
    _t("lessons").update({"speaker_name": joined or None}).eq("id", lesson_id).execute()
    return joined


def adopt_panel_speaker(lesson: dict) -> bool:
    """A slot that BECOMES a panel keeps the speaker it already closed. Closing
    by a name with no candidate row behind it leaves speaker_name alone on the
    slot, and the first refresh would drop it. Called once, when the slot
    changes kind — never from a refresh, or a panelist removed on purpose
    would come straight back."""
    name = (lesson.get("speaker_name") or "").strip()
    if not name or PANEL_SEP.strip() in name:
        return False
    rows = _rows(_t("lesson_speakers").select("id,name,status")
                 .eq("lesson_id", lesson["id"]).order("id").execute())
    match = next((r for r in rows if normalize_name(r["name"]) == normalize_name(name)), None)
    if match:
        if match.get("status") != "✅ סגור":
            _t("lesson_speakers").update({"status": "✅ סגור"}).eq("id", match["id"]).execute()
        return False
    _t("lesson_speakers").insert({"lesson_id": lesson["id"], "name": name,
                                  "status": "✅ סגור"}).execute()
    return True


def _storage_upload(path: str, data: bytes,
                    content_type: str = "application/octet-stream") -> tuple[Optional[str], Optional[str]]:
    """One file into the public `sources` bucket → `(public_url, error)`.

    Creates the bucket on first use (service_role may). A failure never blocks
    the pair — the UI falls back to a paste-a-link field — but it says WHAT
    failed: a silent `None` once turned a Storage misconfiguration into a button
    that looked broken.
    """
    try:
        storage = get_client().storage
        try:
            storage.create_bucket("sources", options={"public": True})
        except Exception:
            pass   # already exists, or creation denied — the upload will tell
        storage.from_("sources").upload(
            path, data, {"content-type": content_type, "upsert": "true"})
        url = storage.from_("sources").get_public_url(path)
        return (str(url), None) if url else (None, "לא התקבל קישור ציבורי לקובץ")
    except Exception as exc:                      # noqa: BLE001 — reported, not swallowed
        return None, f"{type(exc).__name__}: {exc}"[:200]


def _safe_filename(filename: Optional[str], default: str) -> str:
    """A Storage object key must be ASCII — Supabase answers `InvalidKey` to a
    Hebrew file name, and every sheet a pair uploads is named in Hebrew
    («הסוד_על_המקורות.pdf» was the first to fail). `\w` matches Hebrew, so
    the stem is rebuilt from ASCII letters, digits, `_` and `-` only; a stem
    that was ALL Hebrew becomes `default`, and the extension survives on its
    own so the invitation's image check still sees it."""
    name = (filename or default).strip()
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    stem = re.sub(r"[^A-Za-z0-9_\-]+", "_", stem)
    stem = re.sub(r"[_\-]{2,}", "_", stem).strip("_-") or default
    ext = re.sub(r"[^A-Za-z0-9]+", "", ext).lower()
    return f"{stem}.{ext}" if ext else stem


def _content_tag(data: bytes) -> str:
    """Eight hex chars of the content, in the key: a re-upload of a slot's
    sheet gets a NEW public URL, so the browser and Supabase's CDN cannot
    keep serving the old file under the old one for an hour."""
    return hashlib.sha1(data).hexdigest()[:8]


def upload_source_sheet(mishmar_id: int, lesson_id: int,
                        filename: str, data: bytes) -> tuple[Optional[str], Optional[str]]:
    """A slot's source sheet → `(public_url, error)`."""
    safe = _safe_filename(filename, "source")
    return _storage_upload(
        f"mishmar-{int(mishmar_id):02d}/lesson-{int(lesson_id)}-{_content_tag(data)}-{safe}", data)


_IMAGE_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
                "webp": "image/webp", "gif": "image/gif"}


def upload_invitation(mishmar_id: int, filename: str,
                      data: bytes) -> tuple[Optional[str], Optional[str]]:
    """The evening's invitation is ONE image — the poster that goes out on
    WhatsApp — uploaded next to the source sheets and stored as
    `mishmarim.invitation_url` by the caller. `(public_url, error)`."""
    safe = _safe_filename(filename, "invitation")
    ext = safe.rsplit(".", 1)[-1].lower() if "." in safe else ""
    if ext not in _IMAGE_TYPES:
        return None, "ההזמנה היא תמונה — PNG, JPG או WEBP"
    return _storage_upload(
        f"mishmar-{int(mishmar_id):02d}/invitation-{_content_tag(data)}-{safe}", data,
        _IMAGE_TYPES[ext])


def set_lesson_source(lesson_id: int, url: Optional[str]) -> None:
    _t("lessons").update({"source_url": (url or "").strip() or None}).eq(
        "id", lesson_id).execute()


def get_all_lessons() -> list[dict]:
    """Every slot in the season, one query — for the instructor's season-wide
    checks (open speaker slots, the same person on two evenings)."""
    return _rows(_t("lessons").select("*").order("mishmar_id").order("slot_order").execute())


def get_lessons(mishmar_id: int) -> list[dict]:
    return _rows(_t("lessons").select("*").eq("mishmar_id", mishmar_id)
                 .order("slot_order").order("id").execute())


def upsert_lesson(mishmar_id: int, slot_order: int, title: Optional[str] = None,
                  start_time: Optional[str] = None, description: Optional[str] = None,
                  lesson_role: Optional[str] = None, speaker_name: Optional[str] = None,
                  speaker_status: Optional[str] = None, fmt: Optional[str] = None,
                  student_id: Optional[int] = None) -> Optional[int]:
    """Insert or update one slot. Only non-None fields are written."""
    existing = _one(_t("lessons").select("*").eq("mishmar_id", mishmar_id)
                    .eq("slot_order", slot_order).execute())

    fields = {"start_time": start_time, "title": title, "description": description,
              "lesson_role": lesson_role, "speaker_name": speaker_name,
              "format": fmt}
    given = {k: v for k, v in fields.items() if v is not None}

    # speaker_status is NOT written here. It mirrors the outreach log, and
    # setting it directly would recreate the second writer this design removes.
    status_request = speaker_status

    if existing:
        lesson_id = existing["id"]
        if given:
            _t("lessons").update(given).eq("id", lesson_id).execute()
    else:
        row = _one(_t("lessons").insert(
            {"mishmar_id": mishmar_id, "slot_order": slot_order, **given}).execute())
        lesson_id = row.get("id") if row else None

    if status_request:
        who = speaker_name or (existing or {}).get("speaker_name")
        if who:
            try:
                record_outreach(status_request, name=who, mishmar_id=mishmar_id,
                                student_id=student_id)
            except AmbiguousSpeaker:
                # Several people share this name (ה7). Record nothing rather
                # than pick one; the UI asks which person is meant.
                pass
    return lesson_id


def update_lesson(lesson_id: int, title: Optional[str] = None,
                  description: Optional[str] = None,
                  lesson_role: Optional[str] = None,
                  fmt: Optional[str] = None) -> bool:
    """The slot editor's save, keyed on the slot's ID. `upsert_lesson` keys on
    `slot_order`, and the v2 site renumbers an evening's slots while this app
    may hold rows up to CACHE_TTL_SECONDS old: by position, a save from a stale
    card would land on whichever slot now sits there. Only non-None fields are
    written; "" clears one."""
    fields = {"title": title, "description": description,
              "lesson_role": lesson_role, "format": fmt}
    given = {k: v for k, v in fields.items() if v is not None}
    if not given:
        return False
    return bool(_rows(_t("lessons").update(given).eq("id", lesson_id).execute()))


def delete_lesson(lesson_id: int) -> bool:
    return bool(_rows(_t("lessons").delete().eq("id", lesson_id).execute()))


def set_lesson_duration(mishmar_id: int, lesson_id: int, minutes: int) -> None:
    """Change one slot's length and reflow the evening's start times."""
    _t("lessons").update({"duration_minutes": int(minutes)}).eq("id", lesson_id).execute()
    recompute_lesson_times(mishmar_id)


def _next_slot_order(mishmar_id: int) -> int:
    """One past the LAST slot. `len(rows) + 1` collided after a deletion: with
    orders 1,2,4,5 it produced 5 again, and the new break sorted next to the
    old 5 — mid-evening instead of at the end."""
    rows = get_lessons(mishmar_id)
    return (max(int(r.get("slot_order") or 0) for r in rows) + 1) if rows else 1


def add_lesson_slot(mishmar_id: int, minutes: int = 60,
                    role: Optional[str] = None) -> None:
    """Append an empty slot at the end of the evening. `role="חבורות"` makes it
    a second round of חבורות — presenters, rooms and source sheets — instead
    of a lesson; `is_chavurot` reads the role, so the UI follows."""
    order = _next_slot_order(mishmar_id)
    row: dict[str, Any] = {"mishmar_id": mishmar_id, "slot_order": order,
                           "duration_minutes": int(minutes)}
    if role:
        row["lesson_role"] = role
    _t("lessons").insert(row).execute()
    recompute_lesson_times(mishmar_id)


def add_break(mishmar_id: int, minutes: int = 15) -> None:
    order = _next_slot_order(mishmar_id)
    _t("lessons").insert({"mishmar_id": mishmar_id, "slot_order": order,
                          "is_break": True, "duration_minutes": int(minutes)}).execute()
    recompute_lesson_times(mishmar_id)


def delete_lesson_candidate(candidate_id: int) -> bool:
    return bool(_rows(_t("lesson_speakers").delete().eq("id", candidate_id).execute()))


def reopen_lesson_speaker(lesson_id: int) -> bool:
    """Un-close a slot's speaker so the candidates list comes back.

    Closing used to be one-way — `_candidate_rows` returns early whenever
    `speaker_name` is set — and people change their minds. The outreach journal
    is NOT touched: that a person was approached and said yes is history, and
    the next pair needs to see it even if this evening went another way.
    """
    return bool(_rows(_t("lessons").update(
        {"speaker_name": None, "speaker_status": SPEAKER_STATUSES[0]}
    ).eq("id", lesson_id).execute()))


# --------------------------------------------------------------------------
# Owners, budget detail, logistics
# --------------------------------------------------------------------------


def get_owners_by_mishmar() -> dict[int, list[str]]:
    """Which pair owns each Mishmar — TWO queries for all 21, grouped here.

    «זוג חניכים» told the instructor nothing; the names do. Per-Mishmar
    get_partners() would have been 21 round-trips on the dashboard.
    """
    links = get_all_assignments()
    if not links:
        return {}
    # get_students(), not a narrower select: the login screen has just cached
    # it, and a different column list is a different cache entry — one more
    # round-trip on every cold home and dashboard for the same names
    names = {s["id"]: s["name"] for s in get_students()}
    out: dict[int, list[str]] = {}
    for l in links:
        who = names.get(l["student_id"])
        if who:
            out.setdefault(l["mishmar_id"], []).append(who)
    for v in out.values():
        v.sort()
    return out


def get_budget_rows() -> dict[int, list[dict]]:
    """Every budget line, grouped by Mishmar — one query. The dashboard shows
    WHO was paid, not just how much, for the evenings that already happened."""
    out: dict[int, list[dict]] = {}
    for r in _rows(_t("budget").select("*").order("id").execute()):
        out.setdefault(r["mishmar_id"], []).append(r)
    return out


LOGISTICS_KINDS = ("כיבוד", "חלל", "אחר")


def get_logistics(mishmar_id: int) -> dict[str, list[dict]]:
    """The evening's logistics rows grouped by kind — one query.
    The refreshments list and the חבורות room allocation are the same shape:
    a label, an optional detail, and whether it is handled."""
    out: dict[str, list[dict]] = {k: [] for k in LOGISTICS_KINDS}
    try:
        rows = _rows(_t("logistics_items").select("*")
                     .eq("mishmar_id", mishmar_id).order("id").execute())
    except Exception as exc:
        # A database that has not had the migration run yet must degrade to an
        # empty panel with an explanation — never take the screen down. Only
        # «no such table» is swallowed; anything else is a real bug and stays loud.
        if _missing_relation(exc):
            out["_missing"] = True        # type: ignore[assignment]
            return out
        raise
    for r in rows:
        out.setdefault(r["kind"], []).append(r)
    return out


def add_logistics_item(mishmar_id: int, kind: str, label: str,
                       detail: Optional[str] = None) -> Optional[int]:
    if kind not in LOGISTICS_KINDS:
        raise ValueError(f"kind must be one of {LOGISTICS_KINDS}, got {kind!r}")
    row = _one(_t("logistics_items").insert({
        "mishmar_id": mishmar_id, "kind": kind,
        "label": label.strip(), "detail": (detail or "").strip() or None,
    }).execute())
    return row.get("id") if row else None


def toggle_logistics_item(item_id: int, done: bool) -> bool:
    return bool(_rows(_t("logistics_items").update({"done": bool(done)})
                      .eq("id", item_id).execute()))


def delete_logistics_item(item_id: int) -> bool:
    return bool(_rows(_t("logistics_items").delete().eq("id", item_id).execute()))


def set_invitation(mishmar_id: int, text: Optional[str] = None,
                   url: Optional[str] = None) -> bool:
    fields: dict[str, Any] = {}
    if text is not None:
        fields["invitation_text"] = text.strip() or None
    if url is not None:
        fields["invitation_url"] = url.strip() or None
    if not fields:
        return False
    return bool(_rows(_t("mishmarim").update(fields).eq("id", mishmar_id).execute()))


# --------------------------------------------------------------------------
# Reset
# --------------------------------------------------------------------------


# The task list a reset restores — what the EVENING owns, once per Mishmar.
# Everything that belongs to one slot (a speaker, a source sheet, the חבורות
# rooms) is created by `sync_lesson_tasks` when the slot exists, and dies with
# it; putting those here too was how a deleted slot kept its orphan task.
# It used to re-read students_tasks.md, which for some evenings carries
# leftovers of an earlier plan («מי הבוגרים שמובילים את החבורות», «תוכן
# ומקורות — סבב א׳»); a reset that brings those back does not feel like a
# reset. Text only: no names, dates or sums. Edit the tuple, not the code.
DEFAULT_TASK_TEMPLATE: tuple[tuple[str, str], ...] = (
    ("נושא",      "סגירת נושא"),
    ("הזמנה",     "הזמנה — עיצוב והפצה"),
    ("כיבוד",     "כיבוד להפסקות"),
    ("יום המשמר", "סידור הבית מדרש"),
    ("יום המשמר", "קבלת פנים ופתיחה"),
    ("יום המשמר", "מתנות למרצים אשר הגיעו בחינם"),
    ("אחרי",      "משוב וסיכום"),
)


def reseed_mishmar_tasks(mishmar_id: int) -> int:
    """Give ONE Mishmar the uniform task template — categories given, due
    dates derived from the evening's date exactly as the first seed did."""
    m = get_mishmar(mishmar_id)
    if not m:
        return 0
    rows = [{
        "mishmar_id": mishmar_id,
        "task_description": text,
        "status": "TO DO",
        "category": category,
        "due_date": compute_due_date(m["gregorian_date"], category),
    } for category, text in DEFAULT_TASK_TEMPLATE]
    _t("tasks").insert(rows).execute()
    return len(rows)


# The four rooms a חבורה can sit in. A closed list on purpose: «איפה אתם?» on
# the night is answered from here, and free text made every evening's answer
# different.
CHAVUROT_ROOMS: tuple[str, ...] = (
    "בית מדרש", "כיתת בית מדרש", "כיתת שבייד", "ספריית שבייד",
)
# The first presenter is assumed to sit here; the template's «סידור הבית מדרש»
# covers that room on the night. Every OTHER room a presenter picks needs its own
# day-of task — created and retired by sync_lesson_tasks as the rooms change.
DEFAULT_ROOM = CHAVUROT_ROOMS[0]


# The wording this module writes — and the ONE place it is enumerated in code.
# `supabase_schema.sql` repeats the same set once, in the one-time backfill that
# flags rows created before `tasks.generated` existed; the two must stay in step
# if a text here ever changes. Nothing else matches on these strings: ownership
# is the flag (`_is_generated`), never the words.
_CHAVUROT_SLOT_TASKS: tuple[tuple[str, str], ...] = (
    ("תוכן",      "מי מעביר את התוכן — חבורות"),
    ("תוכן",      "דפי מקורות למעבירי החבורות"),
    ("לוגיסטיקה", "חלוקת חללים למעבירי החבורות"),
)

# An evening can hold more than one round of חבורות — the alumni evening held
# two, and #01 does too. Everything about a round is a fact about THAT round:
# its presenters, its source sheets, its rooms. When there is more than one,
# the wording says which — the same «— סבב א׳» the seeded task list already
# uses, so `_round_number` reads it back.
_ROUND_ORDINALS: tuple[str, ...] = ("א׳", "ב׳", "ג׳", "ד׳")


def round_suffix(round_index: int, round_total: int) -> str:
    """«— סבב ב׳» for the second of two rounds; nothing at all for the only
    round of an ordinary evening, which must keep reading «חבורות»."""
    if round_total < 2 or not 1 <= round_index <= len(_ROUND_ORDINALS):
        return ""
    return f" — סבב {_ROUND_ORDINALS[round_index - 1]}"


def _slot_tasks(lesson: dict, index: int,
                presenters: Optional[list[dict]] = None,
                round_index: int = 1, round_total: int = 1,
                rooms_taken: tuple[str, ...] = ()) -> tuple[tuple[str, str], ...]:
    """The tasks a slot OWNS — (category, description). A חבורות slot is a
    different animal: several presenters, a source sheet each, and rooms to
    split between them. With two or more presenters, each room other than the
    בית מדרש needs setting up on the night — one «סידור <חלל>» per distinct room.

    `rooms_taken` are the rooms an EARLIER round already claimed: a room is
    arranged once for the evening, not once per round that sits in it, so the
    first round to use it owns the day-of task."""
    if _is_chavurot(lesson):
        suffix = round_suffix(round_index, round_total)
        rooms: list[str] = []
        if presenters and len(presenters) >= 2:
            for c in presenters:
                r = c.get("room")
                if r and r != DEFAULT_ROOM and r in CHAVUROT_ROOMS \
                        and r not in rooms and r not in rooms_taken:
                    rooms.append(r)
        return tuple((cat, text + suffix) for cat, text in _CHAVUROT_SLOT_TASKS) \
            + tuple(("יום המשמר", f"סידור {r}") for r in rooms)
    return (
        ("מרצים", f"סגירת מרצה — שיעור {index}"),
        ("תוכן",  f"דף מקורות — שיעור {index}"),
    )


_RE_ROUND_SUFFIX = re.compile(r"\s+—\s+סבב\s+\S+$")


_RE_SLOT_INDEX = re.compile(r"\s+—\s+שיעור\s+\d+$")


def _rename_key(text: Optional[str]) -> str:
    """What a generated task IS, independent of which round or which number it
    currently carries: «דף מקורות — שיעור 3» and «דף מקורות — שיעור 2» are the
    same job on the same slot after a deletion renumbered the evening, and so
    are «… — חבורות» and «… — חבורות — סבב א׳».

    Used only to pair an existing row with the wording its slot expects NOW.
    The two generated texts of any one slot never share a key («סגירת מרצה» vs
    «דף מקורות»), so a pairing is unambiguous; a slot that changed KIND (a
    lesson became חבורות) shares no key at all, and its old tasks retire as
    before."""
    return _RE_SLOT_INDEX.sub("", _base_slot_text(text)).strip()


def _base_slot_text(text: Optional[str]) -> str:
    """The wording without its round suffix — «מי מעביר את התוכן — חבורות»
    whether the evening has one round or three. Ownership and satisfaction are
    decided on the base; only the visible text carries the round."""
    return _RE_ROUND_SUFFIX.sub("", (text or "").strip()).strip()


def _is_generated(task: dict) -> bool:
    """Is this row THIS module's to rename, retire or adopt?

    **Provenance, not wording.** `tasks.generated` (schema 7) is written true by
    exactly one caller — `sync_lesson_tasks` — so a task a trainee wrote can
    never be touched by the reconciler, not even if they happen to word it
    EXACTLY like a generated one. Until schema 7 ownership was a text match
    against the module's own vocabulary, and a coincidence of wording meant a
    deleted task; the column's one-time backfill in `supabase_schema.sql` marks
    the rows that were generated before the flag existed.

    A missing key reads False — but it cannot happen in the app: the schema
    gate refuses to run against a database older than `REQUIRED_SCHEMA_VERSION`,
    which is what keeps a stale DB from looking like "nothing is ours"."""
    return bool(task.get("generated"))


def _slot_task_satisfied(lesson: dict, text: str,
                         presenters: Optional[list[dict]]) -> bool:
    """Is the work this slot-owned task asks for already visible on the slot?
    A closed speaker satisfies «סגירת מרצה»; a source sheet on the slot
    satisfies «דף מקורות»; one presenter satisfies «מי מעביר»; every presenter
    with a sheet / a room satisfies the other two חבורות tasks. Derived, not
    ticked — the pair closed the speaker and the task stayed open, three
    separate times."""
    t = _base_slot_text(text)          # «… — סבב ב׳» asks the same question
    ps = presenters or []
    if t.startswith("סגירת מרצה"):
        if is_panel(lesson):
            # a panel is closed when every speaker still in play is — not
            # when the first one says yes; a «❌» is out of play
            live = [p for p in ps if p.get("status") != "❌ לא יכול/ה"]
            return bool(live) and all(p.get("status") == "✅ סגור" for p in live)
        return bool((lesson.get("speaker_name") or "").strip())
    if t.startswith("דף מקורות — שיעור"):
        return bool((lesson.get("source_url") or "").strip())
    if t == "מי מעביר את התוכן — חבורות":
        return bool(ps)
    if t == "דפי מקורות למעבירי החבורות":
        return bool(ps) and all((p.get("source_url") or "").strip() for p in ps)
    if t == "חלוקת חללים למעבירי החבורות":
        return bool(ps) and all((p.get("room") or "").strip() for p in ps)
    return False


def sync_lesson_tasks(mishmar_id: int) -> dict:
    """Make the task board match the evening's structure.

    The two lists used to be built separately and only guessed at each other:
    the timeline came from `create_default_timeline`, the tasks from a flat
    template, and nothing tied a task to the slot it is about. So deleting the
    חבורות slot left «תוכן ומקורות לחבורות» behind, and «פתח» on a task landed
    on a panel instead of on its slot.

    Idempotent: creates only what is missing (matched on lesson_id + text),
    removes only OPEN slot-owned tasks whose slot is gone, and never touches a
    DONE row — history is not tidied away.
    """
    _invalidate(("lessons", "tasks", "lesson_speakers"))   # the caller may have just written
    lessons = [l for l in get_lessons(mishmar_id) if not l.get("is_break")]
    tasks = get_tasks_for_mishmar(mishmar_id)
    # one query for every presenter — the rooms decide the day-of tasks
    presenters = get_lesson_speakers(mishmar_id, lessons=lessons) if lessons else {}
    live_ids = {l["id"] for l in lessons}
    by_lesson: dict[int, set[str]] = {}
    for t in tasks:
        if t.get("lesson_id"):
            by_lesson.setdefault(t["lesson_id"], set()).add(
                (t.get("task_description") or "").strip())

    open_by_lesson: dict[int, list[dict]] = {}
    rows_by_lesson: dict[int, list[dict]] = {}
    for t in tasks:
        if t.get("lesson_id"):
            rows_by_lesson.setdefault(t["lesson_id"], []).append(t)
            if t.get("status") != "DONE":
                open_by_lesson.setdefault(t["lesson_id"], []).append(t)

    # Open tasks tied to NO slot but written in our wording — a slot deleted
    # the bare way (ON DELETE SET NULL), or a sync from before the link
    # existed. They used to be invisible here: the sync created a second copy
    # beside them, and their «פתח» door guessed a slot from «שיעור 2» — on the
    # alumni evening, the חבורות round. Now a slot that still expects the text
    # ADOPTS the orphan (same row, lesson_id set), and the rest are retired.
    orphans: dict[str, list[dict]] = {}
    for t in tasks:
        if not t.get("lesson_id") and t.get("status") != "DONE" and _is_generated(t):
            orphans.setdefault(t["task_description"].strip(), []).append(t)

    created = removed = adopted = completed = renamed = 0
    rounds = [l["id"] for l in lessons if _is_chavurot(l)]
    rooms_taken: list[str] = []
    for i, l in enumerate(lessons, 1):
        have = by_lesson.get(l["id"], set())
        ps = presenters.get(l["id"], [])
        owned = _slot_tasks(l, i, ps,
                            round_index=rounds.index(l["id"]) + 1 if l["id"] in rounds else 1,
                            round_total=len(rounds), rooms_taken=tuple(rooms_taken))
        expected = {text for _, text in owned}
        for _, text in owned:
            if text.startswith("סידור "):
                rooms_taken.append(text[len("סידור "):])
        # The evening changed shape under a slot: it gained or lost a round of
        # חבורות («מי מעביר את התוכן — חבורות» ⇄ «… — סבב א׳»), or a deletion
        # renumbered it («דף מקורות — שיעור 3» ⇄ «… — שיעור 2»).
        # Same work, same row — RENAMED before
        # anything is created, so the task keeps its details, its due date and
        # its place on the board instead of being deleted and born again.
        #
        # This is the ONE thing that touches a DONE row, and only its label:
        # a round closed while the evening had two, then the second round went
        # away — leaving a DONE «… — סבב א׳» that no longer matched anything,
        # and a fresh bare copy of the same finished work beside it. Nothing is
        # deleted here and no status changes; the base wording must match, so
        # this can never reach across to a different task.
        want_by_base = {}
        for _, text in owned:
            want_by_base.setdefault(_rename_key(text), text)
        for t in rows_by_lesson.get(l["id"], []):
            text = (t.get("task_description") or "").strip()
            if text in expected or not _is_generated(t):
                continue
            target = want_by_base.get(_rename_key(text))
            if target and target not in have:
                edit_task(t["id"], description=target)
                t["task_description"] = target      # the retire pass reads this row again
                have.discard(text)
                have.add(target)
                renamed += 1
        for category, text in owned:
            done = _slot_task_satisfied(l, text, ps)
            if text in have:
                # the slot already shows the work — an open task for it is stale
                for t in open_by_lesson.get(l["id"], []):
                    if done and (t.get("task_description") or "").strip() == text:
                        update_task_status(t["id"], "DONE")
                        completed += 1
                continue
            if orphans.get(text):
                orphan = orphans[text].pop(0)
                link_task_to_lesson(orphan["id"], l["id"])
                if done:
                    update_task_status(orphan["id"], "DONE")
                    completed += 1
                adopted += 1
                continue
            add_task(mishmar_id, text, category=category, lesson_id=l["id"],
                     status="DONE" if done else "TO DO", generated=True)
            created += 1
        # The slot changed shape — a lesson became חבורות, stopped being one,
        # or its number moved. Its old generated tasks now ask for work nobody
        # will do; only OUR wording is retired, and only while still open.
        for t in open_by_lesson.get(l["id"], []):
            text = (t.get("task_description") or "").strip()
            if text not in expected and _is_generated(t):
                _t("tasks").delete().eq("id", t["id"]).execute()
                removed += 1

    # Orphans nobody adopted: our wording, no slot that wants it.
    for rest in orphans.values():
        for t in rest:
            _t("tasks").delete().eq("id", t["id"]).execute()
            removed += 1

    # A task that names a slot which no longer exists, still open: the work it
    # asks for cannot be done. (`ON DELETE SET NULL` means only rows deleted
    # through `delete_lesson_with_tasks` keep their id, so this is a safety net
    # for slots removed some other way.)
    for t in tasks:
        lid = t.get("lesson_id")
        if lid and lid not in live_ids and t.get("status") != "DONE" and _is_generated(t):
            _t("tasks").delete().eq("id", t["id"]).execute()
            removed += 1
    return {"created": created, "removed": removed, "adopted": adopted,
            "completed": completed, "renamed": renamed}


def delete_lesson_with_tasks(mishmar_id: int, lesson_id: int) -> dict:
    """Remove one row of the evening AND the open tasks IT generated.

    Tasks marked DONE stay: they record work that happened. A task a human tied
    to this slot also stays — the FK's `ON DELETE SET NULL` unties it, and it
    goes back to being an ordinary task of the evening. Deleting it with the
    slot threw away work nobody asked to throw away. The clock reflows, so the
    slots after this one do not keep stale start times.
    """
    _invalidate(("tasks",))
    tasks = [t for t in get_tasks_for_mishmar(mishmar_id)
             if t.get("lesson_id") == lesson_id and t.get("status") != "DONE"
             and _is_generated(t)]
    for t in tasks:
        _t("tasks").delete().eq("id", t["id"]).execute()
    _t("lessons").delete().eq("id", lesson_id).execute()
    recompute_lesson_times(mishmar_id)
    return {"tasks": len(tasks)}


def add_chavurot_presenter(lesson_id: int, name: str, room: Optional[str] = None,
                           student_id: Optional[int] = None) -> Optional[int]:
    """A presenter joins a חבורות slot with a room instead of a phone."""
    cid = add_lesson_speaker(lesson_id, name, student_id=student_id)
    if cid and room:
        set_candidate_room(cid, room)
    return cid


def set_candidate_room(candidate_id: int, room: Optional[str]) -> None:
    """Which of the four spaces this חבורה sits in. Empty clears it."""
    room = (room or "").strip() or None
    if room and room not in CHAVUROT_ROOMS:
        raise ValueError(f"room must be one of {CHAVUROT_ROOMS}, got {room!r}")
    _t("lesson_speakers").update({"room": room}).eq("id", candidate_id).execute()


def set_candidate_phone(candidate_id: int, phone: Optional[str]) -> None:
    """A candidate's phone, editable after the fact. The shared index learns it
    too when its own contact is still empty — the rule add_lesson_speaker
    already applies on the way in. Never overwrites a contact the index has."""
    phone = (phone or "").strip() or None
    row = _one(_t("lesson_speakers").update({"phone": phone})
               .eq("id", candidate_id).execute())
    if not phone or not row:
        return
    try:
        # exact, like add_lesson_speaker — a substring match wrote the phone
        # onto a different person whose name merely contains this one
        existing = resolve_speaker(name=row.get("name") or "")
        if existing and not (existing.get("contact") or "").strip("TBD "):
            _t("speakers").update({"contact": phone}).eq("id", existing["id"]).execute()
    except AmbiguousSpeaker:
        pass


def set_candidate_source(candidate_id: int, url: Optional[str]) -> None:
    """A presenter's own source sheet — one per חבורה, not one per evening."""
    _t("lesson_speakers").update(
        {"source_url": (url or "").strip() or None}).eq("id", candidate_id).execute()


def roster_placeholders() -> list[dict]:
    """Student rows still named «חניך N» — the sign that this database was
    seeded before the real names landed in students_tasks.md."""
    return [s for s in get_students()
            if s.get("role") == "student" and (s.get("name") or "").startswith("חניך")]


def roster_drift() -> dict:
    """What students_tasks.md says that the database does not — by NAME, so it
    survives the ids.

    `roster_placeholders` only ever caught a database seeded before the names
    existed. But the roster keeps changing after that: a trainee leaves, the
    pairs are re-drawn. Without this the dashboard had nothing to notice, the
    «apply» card disappeared the moment it was first used, and a later change
    to the Markdown had no way into the database at all.

    Returns `mishmarim` (the evenings whose pair differs), `added` (in the file,
    not in the database), `removed` (in the database, not in the file) and
    `file_pairs` (what the file says, for showing beside what the database
    says). Empty everywhere means the two agree."""
    parsed = parse_tasks_md(TASKS_MD)
    names = parsed["students"]
    if not names:
        return {"error": "students_tasks.md carries no trainee names",
                "mishmarim": [], "added": [], "removed": [], "file_pairs": {}}
    live = {s["name"] for s in get_students() if s.get("role") == "student"}
    want: dict[int, set[str]] = {}
    for mid, nm in parsed["assignments"]:
        if mid not in STAFF_BUILT_MISHMARIM and nm in names:
            want.setdefault(mid, set()).add(nm)
    have: dict[int, set[str]] = {}
    for mid, owners in get_owners_by_mishmar().items():
        if mid not in STAFF_BUILT_MISHMARIM:
            have[mid] = set(owners)
    return {
        "mishmarim": sorted(mid for mid in set(want) | set(have)
                            if want.get(mid, set()) != have.get(mid, set())),
        "added": sorted(n for n in names if n not in live),
        "removed": sorted(live - set(names)),
        "file_pairs": {mid: sorted(who) for mid, who in want.items()},
    }


def apply_trainee_roster() -> dict:
    """Bring `students` and `assignments` in line with students_tasks.md —
    the same mapping the SQL migration applies, done by the app under the
    instructor's confirmation.

    **Matched by name, not by position.** This used to write the names onto
    ids 1..N in the index table's order, which could only ever express «the
    placeholders got their names»: it could not say that a trainee had left
    (id 4 now), and with a retired id in the middle it would have renumbered
    everybody — renaming every row in a live database, and silently moving
    each person's outreach and feedback history onto a different human.
    So: a row whose name is in the file stays exactly where it is, a name with
    no row is inserted on MAX(id)+1 — never on a gap, because a gap is a
    retired id (a leaver's), and the migration's guarded DELETE of that id is
    then all that stands between the newcomer and removal; the SQL migration
    inserts on the same MAX(id)+1, so both paths hand out the same id — and a
    trainee row whose name is
    absent from the file is deleted (`assignments` cascade, every other
    `student_id` reference goes NULL by the FK). Then the trainee Mishmarim's
    pairs are replaced from the «אחראים» lines. Idempotent: a second run
    changes nothing. Staff-built evenings are never touched.

    A trainee replaced by another is a delete plus an insert, never a rename:
    the leaver's row carries their Google email (their login) and their
    outreach and search history, none of which belongs to the newcomer."""
    parsed = parse_tasks_md(TASKS_MD)
    names = parsed["students"]
    if not names:
        return {"error": "students_tasks.md carries no trainee names"}
    _invalidate(("students", "assignments"))
    everyone = get_students()
    existing = [s for s in everyone if s.get("role") == "student"]
    by_name = {s["name"]: int(s["id"]) for s in existing}
    taken = {int(s["id"]) for s in everyone}
    created = deleted = 0
    name_to_id: dict[str, int] = {}
    for n in names:
        if n in by_name:
            name_to_id[n] = by_name[n]
            continue
        new_id = max(taken, default=0) + 1
        _t("students").insert({"id": new_id, "name": n, "role": "student"}).execute()
        taken.add(new_id)
        name_to_id[n] = new_id
        created += 1
    gone = [s for s in existing if s["name"] not in names]
    for s in gone:
        _t("students").delete().eq("id", int(s["id"])).execute()
        deleted += 1
    links = sorted({(mid, name_to_id[nm]) for mid, nm in parsed["assignments"]
                    if nm in name_to_id and mid not in STAFF_BUILT_MISHMARIM})
    for mid in sorted({mid for mid, _ in links}):
        _t("assignments").delete().eq("mishmar_id", mid).execute()
    if links:
        _t("assignments").insert([{"mishmar_id": m, "student_id": s} for m, s in links]).execute()
    return {"names": len(names), "created": created, "deleted": deleted,
            "removed": [s["name"] for s in gone], "assignments": len(links)}


def reset_mishmar(mishmar_id: int) -> dict:
    """Wipe one evening back to «choose a topic», and give it the uniform task template.

    Deletes the evening's own rows — lessons (cascading lesson_speakers),
    tasks, budget, feedback, logistics — and clears the topic and invitation.

    What it deliberately does NOT delete is `speaker_outreach`: that journal is
    the SHARED memory of who has been approached this season. Erasing it here
    would silently delete another pair's knowledge, and «X said no for the 12th»
    is worth keeping even when this evening starts over.
    """
    counts = {
        "lessons": len(_rows(_t("lessons").delete().eq("mishmar_id", mishmar_id).execute())),
        "tasks": len(_rows(_t("tasks").delete().eq("mishmar_id", mishmar_id).execute())),
        "budget": len(_rows(_t("budget").delete().eq("mishmar_id", mishmar_id).execute())),
        "feedback": len(_rows(_t("feedback").delete().eq("mishmar_id", mishmar_id).execute())),
        "logistics": len(_rows(_t("logistics_items").delete()
                               .eq("mishmar_id", mishmar_id).execute())),
    }
    _t("mishmarim").update({"topic": None, "invitation_text": None,
                            "invitation_url": None}).eq("id", mishmar_id).execute()
    counts["tasks_restored"] = reseed_mishmar_tasks(mishmar_id)
    return counts


# --------------------------------------------------------------------------
# Speaker domains — the index's filter
#
# 46 people carry 33 distinct free-text tags, nearly all of them used once, so
# a tag filter matched exactly one person and the index felt broken. These are
# broad domains modelled on how the institutions we actually invite from
# organise themselves (הרטמן · ון ליר · בית אבי חי). The mapping is keyword-
# based and PURE; a speaker we cannot place stays unclassified rather than
# being guessed into a domain.
# --------------------------------------------------------------------------

SPEAKER_DOMAINS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("תלמוד והלכה", ("תלמוד", "הלכה", "הלכתי", "גמרא", "משנה", "פסיקה", "רמב\"ם")),
    ("מקרא", ("תנ\"ך", "מקרא", "תורה", "נביאים", "פרשנות המקרא")),
    ("מחשבת ישראל והגות", ("מחשבת ישראל", "הגות", "הוגה", "פילוסופיה יהודית",
                           "מחשבה יהודית", "תיאולוגיה", "אמונה")),
    ("פילוסופיה ואתיקה", ("פילוסופיה", "אתיקה", "מוסר", "אקזיסטנציאליזם", "ערכים")),
    ("היסטוריה", ("היסטוריה", "היסטוריון", "שואה", "עם ישראל לדורותיו")),
    ("ציונות, מדינה וחברה", ("ציונות", "מדינה", "חברה", "פוליטי", "מדיניות",
                             "צבא", "מלחמה", "משפט", "כלכלה", "מגדר", "פמיניז")),
    ("קבלה, חסידות ורוחניות", ("קבלה", "חסידות", "חסידי", "מיסטיקה", "רוחניות",
                               "ברסלב", "תפילה", "אושר פנימי")),
    ("דת, חילון וזהות", ("חילון", "חילוני", "זהות", "דת ומדינה", "יהדות חילונית",
                         "דתיות", "תשובה", "ימים נוראים")),
    ("פסיכולוגיה וחינוך", ("פסיכולוגיה", "טיפול", "נפש", "חינוך", "הוראה", "למידה")),
    ("ספרות ושירה", ("ספרות", "שירה", "פיוט", "משורר", "סופר", "כתיבה")),
    ("אמנות, קולנוע ומוזיקה", ("אמנות", "קולנוע", "סרט", "מוזיקה", "ניגון",
                               "תיאטרון", "צילום", "שפה קולנועית")),
    ("דתות והשוואתי", ("בודהיז", "מזרח", "יוגה", "השוואתי", "נצרות", "אסלאם", "דתות")),
)


def classify_domains(*texts: Optional[str]) -> list[str]:
    """Every broad domain the given free text touches — possibly none.

    Pure, no queries, no writes: the index page classifies 46 rows per render
    for free, and the backfill uses the same function so screen and database
    can never disagree.
    """
    blob = normalize_name(" ".join(t or "" for t in texts))
    if not blob.strip():
        return []
    # normalize_name folds ״→" and ׳→' — the same fold the speaker names get,
    # so a tag typed «רמב״ם» matches a needle written «רמב"ם».
    return [name for name, needles in SPEAKER_DOMAINS
            if any(normalize_name(n) in blob for n in needles)]


def backfill_speaker_domains() -> dict:
    """Fill speakers.domains from the free-text tags. Idempotent: only rows
    whose stored value differs are written."""
    rows = _rows(_t("speakers")
                 .select("id,expertise_topics,lesson_fit,notes,domains").execute())
    written = 0
    for r in rows:
        want = ", ".join(classify_domains(
            r.get("expertise_topics"), r.get("lesson_fit"), r.get("notes")))
        if (r.get("domains") or "") != want:
            _t("speakers").update({"domains": want or None}).eq("id", r["id"]).execute()
            written += 1
    return {"examined": len(rows), "written": written}


# --------------------------------------------------------------------------
# Saved speaker searches
# --------------------------------------------------------------------------


def save_search(topic: str, results: dict, mishmar_id: Optional[int] = None,
                lesson_topic: str = "", angle: str = "",
                student_id: Optional[int] = None) -> Optional[int]:
    """Keep a scan — EVERY scan, the ones that found nothing included.

    A search costs a model call and up to eight web searches; without this,
    coming back to the screen pays it again and a partner cannot see what has
    already been tried. And the runs that returned nothing are exactly the
    ones the instructor learns from: the map shows how the topic was read, the
    queries show where it went wrong. The caller stores the SLIM record
    (`chat_agent.slim_for_storage`): map, queries, candidates without their
    evidence snippets, rejections, outcome, cost — a few KB, never the raw web.
    Nothing is deleted on a schedule; the instructor has `delete_search`."""
    row = _one(_t("speaker_searches").insert({
        "mishmar_id": mishmar_id, "student_id": student_id,
        "topic": topic, "lesson_topic": lesson_topic or None,
        "angle": angle or None, "results_json": results,
    }).execute())
    return row.get("id") if row else None


def get_searches_for(mishmar_ids: list[int], limit: int = 30) -> list[dict]:
    """A pair's own searches — every Mishmar they own, newest first. The
    screen used to list the one Mishmar selected in the form, which hid a
    search saved under another of the pair's evenings (or under none)."""
    ids = sorted({int(i) for i in mishmar_ids if i is not None})
    if not ids:
        return []
    try:
        rows = _rows(_t("speaker_searches").select("*")
                     .in_("mishmar_id", ids).order("id", desc=True).limit(limit).execute())
    except Exception as exc:
        if _missing_relation(exc):
            return []
        raise
    return _decode_search_rows(rows)


def get_all_searches(limit: int = 200) -> list[dict]:
    """The season's searches, for the instructor's table — with the trainee's
    name resolved here (one extra cached read), not per row."""
    try:
        rows = _rows(_t("speaker_searches").select("*")
                     .order("id", desc=True).limit(limit).execute())
    except Exception as exc:
        if _missing_relation(exc):
            return []
        raise
    names = {int(s["id"]): s["name"] for s in get_students()}
    for r in _decode_search_rows(rows):
        r["student_name"] = names.get(int(r["student_id"]), "") if r.get("student_id") else ""
    return rows


def _decode_search_rows(rows: list[dict]) -> list[dict]:
    for r in rows:
        if isinstance(r.get("results_json"), str):
            try:
                r["results_json"] = json.loads(r["results_json"])
            except (ValueError, TypeError):
                r["results_json"] = {}
    return rows


def mark_search_added(search_id: Optional[int], name: str) -> None:
    """The one thing about a search that only becomes known later: whether the
    pair actually took a name from it. Appended once, on the row's own JSON."""
    if not search_id or not (name or "").strip():
        return
    row = _one(_t("speaker_searches").select("id,results_json")
               .eq("id", int(search_id)).execute())
    if not row:
        return
    data = row.get("results_json") or {}
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except (ValueError, TypeError):
            data = {}
    added = list(data.get("added") or [])
    if name in added:
        return
    added.append(name)
    _t("speaker_searches").update({"results_json": {**data, "added": added}}) \
        .eq("id", int(search_id)).execute()


def mark_search_dismissed(search_id: Optional[int], name: str, why: str) -> None:
    """«👎 לא מתאים» on a card: the name and the reason, on the row's own JSON
    beside `added`. Marking the same name again replaces its reason. The next
    scan of the same evening reads these back (`search_avoid`), never returns
    the name, and reads the reason as a correction («אקדמי מדי»)."""
    name, why = (name or "").strip(), (why or "").strip()
    if not search_id or not name:
        return
    row = _one(_t("speaker_searches").select("id,results_json")
               .eq("id", int(search_id)).execute())
    if not row:
        return
    data = row.get("results_json") or {}
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except (ValueError, TypeError):
            data = {}
    marks = [d for d in (data.get("dismissed") or [])
             if isinstance(d, dict) and d.get("name") != name]
    marks.append({"name": name, "why": why})
    _t("speaker_searches").update({"results_json": {**data, "dismissed": marks}}) \
        .eq("id", int(search_id)).execute()


def search_avoid(mishmar_id: Optional[int]) -> list[dict]:
    """Every «לא מתאים» on this evening's saved searches, oldest first — the
    scout keeps the newest reason per person. Read from the same cached call
    the screen's history makes, so asking costs no query."""
    if not mishmar_id:
        return []
    marks: list[dict] = []
    for row in reversed(get_searches_for([mishmar_id])):          # newest first → oldest first
        marks += [d for d in ((row.get("results_json") or {}).get("dismissed") or [])
                  if isinstance(d, dict) and d.get("name")]
    return marks


def evening_people(mishmar_id: Optional[int]) -> list[str]:
    """The names already on the evening — every candidate, presenter and
    panelist row, and each closed speaker (a panel's line split back into its
    people) — so a scan does not spend a place on someone the pair has."""
    if not mishmar_id:
        return []
    lessons = get_lessons(mishmar_id)
    names = [n.strip() for l in lessons
             for n in (l.get("speaker_name") or "").split(PANEL_SEP.strip()) if n.strip()]
    for rows in get_lesson_speakers(mishmar_id, lessons).values():
        names += [(r.get("name") or "").strip() for r in rows if (r.get("name") or "").strip()]
    return list(dict.fromkeys(names))


def delete_search(search_id: int) -> None:
    """The instructor's «🗑» — there is no retention rule, only a human's call."""
    _t("speaker_searches").delete().eq("id", int(search_id)).execute()


# --------------------------------------------------------------------------
# Distance from the Midrasha
#
# The Mishmar ends at 02:00, so a speaker who finishes at 23:30 still has to
# drive home — distance weighs more here than it would at a daytime event.
# The bands are the ones written in the speakers database itself.
# --------------------------------------------------------------------------

_REGION_BANDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("🟢", ("ירושלים", "מעלה אדומים", "כפר אדומים", "גוש עציון", "אפרת",
            "אלון שבות", "עלמון", "ענתות", "מבשרת", "הר הצופים", "גבעת רם",
            # Jerusalem institutions — an affiliation alone must place them
            "האוניברסיטה העברית", "העברית בירושלים", "הרטמן", "ון ליר", "שזר",
            "בצלאל", "מכללת הרצוג")),   # not «פרדס» (פרדס חנה) and not «הדר» (a first name)
    ("🟡", ("בית שמש", "מודיעין", "תל אביב", "רמת גן", "גבעתיים", "רעננה",
            "כפר סבא", "הרצליה", "פתח תקווה", "רחובות", "נס ציונה", "המרכז",
            "בר אילן", "בר-אילן", "אריאל", "שילה", "עפרה")),
    ("🔴", ("חיפה", "צפת", "טבריה", "כרמיאל", "עכו", "נהריה", "הגליל", "הגולן",
            "באר שבע", "אילת", "שדרות", "אשקלון", "אשדוד", "הנגב", "הדרום",
            "הצפון", "ניו יורק", "בוסטון", "לונדון", "ארצות הברית")),
)


def region_match(*texts: Optional[str]) -> tuple[str, str]:
    """(🟢 / 🟡 / 🔴 by travel time to the Midrasha, the place that decided it),
    or ("⚪", "") when nothing says.

    Pure and evidence-only: it reads places that appeared in what the search
    returned. An unknown location stays ⚪ rather than being guessed at. The
    place is returned so a card can SAY it — the chip printed the model's
    region_hint («מיקום לא ידוע») while the flag had been found in the
    affiliation (בר-אילן), and the two contradicted each other on screen.
    """
    blob = " ".join(t or "" for t in texts)
    if not blob.strip():
        return "⚪", ""
    for flag, places in _REGION_BANDS:
        for p in places:
            if p in blob:
                return flag, p
    return "⚪", ""


def region_flag(*texts: Optional[str]) -> str:
    return region_match(*texts)[0]


def get_teaching_history() -> dict[str, dict]:
    """Per speaker NAME: the evenings they taught and the feedback they got —
    two queries for the whole index, grouped here.

    Keyed by name because that is what survives: `lessons.speaker_name` is text
    and `feedback.speaker_name` is stored by name on purpose, so the record
    outlives a deleted slot.
    """
    out: dict[str, dict] = {}
    for l in _rows(_t("lessons").select("mishmar_id,title,speaker_name").execute()):
        name = (l.get("speaker_name") or "").strip()
        if name:
            out.setdefault(name, {"taught": [], "feedback": []})["taught"].append(l)
    for f in _rows(_t("feedback").select("*").order("id", desc=True).execute()):
        name = (f.get("speaker_name") or "").strip()
        if name:
            out.setdefault(name, {"taught": [], "feedback": []})["feedback"].append(f)
    return out


# --------------------------------------------------------------------------
# Tasks ↔ evening slots
#
# «לסגור מי מעביר חבורות סבב א׳» is a task about ONE row of the running order,
# not about the Mishmar in general. Two ways a task knows its slot:
#
#   1. `tasks.lesson_id` — an EXPLICIT link, written when a human (or the chat)
#      creates the task from a slot, or picks a slot in the task editor.
#   2. `suggest_lesson_for_task` — a pure guess from the task's own wording,
#      used only as a fallback for the «פתח» door. Nothing is persisted from a
#      guess: a wrong door costs a click, a wrong stored link is wrong data.
#
# NULL is the common, correct answer — כיבוד, קישוט and הזמנה belong to no slot.
# --------------------------------------------------------------------------

# Hebrew ordinals as they actually appear in the seeded task list, plus the
# digit forms. The geresh/gershayim are stripped before matching, so 'סבב א׳',
# "סבב א'" and 'סבב א' are one key.
_ORDINALS = {
    "ראשון": 1, "ראשונה": 1, "א": 1,
    "שני": 2, "שנייה": 2, "שניה": 2, "ב": 2,
    "שלישי": 3, "שלישית": 3, "ג": 3,
    "רביעי": 4, "רביעית": 4, "ד": 4,
}

_GERESH = str.maketrans("", "", "׳״'\"")


def _norm_task_text(text: Optional[str]) -> str:
    return (text or "").translate(_GERESH)


def _is_chavurot(lesson: dict) -> bool:
    return ("חבורות" in (lesson.get("lesson_role") or "")
            or "חבורות" in (lesson.get("format") or "")
            or "חבורות" in (lesson.get("title") or "")
            or "חברותות" in (lesson.get("title") or ""))


# The UI asked the same question with a narrower test (`lesson_role == "חבורות"`),
# so a slot the pair marked as חבורות in the FORMAT field never grew its
# presenters list. One predicate, used by both.
is_chavurot = _is_chavurot


def slot_names(lessons: list[dict]) -> dict[int, str]:
    """Every slot of the evening by name — ONE naming, shared by the structure
    panel, the feedback form and the rooms panel, in this app and on the site.

    Two rules the screens used to get wrong on their own:
    · a round of חבורות is recognised by `is_chavurot` (role OR format OR
      title). The feedback form asked `lesson_role == "חבורות"`, so a round the
      pair marked in the FORMAT field was listed as «שיעור 2».
    · names must be UNIQUE. `feedback.lesson_title` is the key for «one
      submission per slot per trainee», so when #01's two rounds both read
      «חבורות», feedback on the first silently blocked the second. A round in
      an evening that holds several says which one it is.

    The lesson numbering counts every non-break slot, exactly as
    `_slot_tasks` numbers «סגירת מרצה — שיעור N» — the two must agree.
    Pure. Its twin is `v2_private.slot_names` in web/supabase/v2.sql — the
    site's feedback door names a slot with it, so a trainee rating on the
    site and on this app is locked by the same key; test_v2_structure.py
    compares the two. Change one, change the other."""
    slots = [l for l in lessons if not l.get("is_break")]
    rounds = [l["id"] for l in slots if is_chavurot(l)]
    names: dict[int, str] = {}
    for i, l in enumerate(slots, 1):
        title = (l.get("title") or "").strip()
        if is_chavurot(l):
            names[l["id"]] = (title or "חבורות") + round_suffix(
                rounds.index(l["id"]) + 1, len(rounds))
        else:
            names[l["id"]] = title or f"שיעור {i}"
    # two slots the pair gave the same title: the time tells them apart
    seen: dict[str, int] = {}
    for name in names.values():
        seen[name] = seen.get(name, 0) + 1
    for l in slots:
        if seen.get(names[l["id"]], 0) > 1 and l.get("start_time"):
            names[l["id"]] += f" ({l['start_time']})"
    return names


def is_panel(lesson: dict) -> bool:
    """Several speakers at once on one stage — format, role or title says
    «פאנל», the way is_chavurot reads «חבורות». A חבורות slot is never a panel:
    its presenters sit in rooms of their own."""
    if _is_chavurot(lesson):
        return False
    return any("פאנל" in (lesson.get(k) or "") for k in ("format", "lesson_role", "title"))


def suggest_lesson_for_task(task: dict, lessons: list[dict]) -> Optional[int]:
    """The slot a task is probably about — or None, which is a real answer.

    Pure: no queries, no writes. Callers already hold both lists, so the door
    on every task card costs nothing. Ambiguity resolves to None on purpose —
    the repo's standing rule is that we never invent a link we cannot justify.
    """
    text = _norm_task_text(task.get("task_description")) + " " + \
        _norm_task_text(task.get("details"))
    if not text.strip():
        return None
    slots = [l for l in lessons if not l.get("is_break")]
    if not slots:
        return None

    # 1. a closed speaker named in the task text — the strongest signal there is.
    for l in slots:
        name = (l.get("speaker_name") or "").strip()
        if len(name) >= 3 and name in text:
            return l["id"]

    # 2. חבורות: pick the round if the text names one, else the only such slot.
    if "חבורות" in text or "חברותות" in text:
        rounds = [l for l in slots if _is_chavurot(l)]
        if rounds:
            n = _round_number(text)
            if n and n <= len(rounds):
                return rounds[n - 1]["id"]
            if len(rounds) == 1:
                return rounds[0]["id"]
            return None            # several rounds, no round named — don't guess
        return None

    # 3. an explicit ordinal or number on a lesson/slot word.
    n = _slot_number(text)
    if n and n <= len(slots):
        return slots[n - 1]["id"]

    # 4. the slot's own title, when the pair gave it one worth matching.
    for l in slots:
        title = _norm_task_text(l.get("title")).strip()
        if len(title) >= 4 and title in text:
            return l["id"]
    return None


def _round_number(text: str) -> Optional[int]:
    m = re.search(r"סבב\s+(\S+)", text)
    if not m:
        return None
    token = m.group(1).strip(" .,:־-")
    if token.isdigit():
        return int(token)
    return _ORDINALS.get(token)


def _slot_number(text: str) -> Optional[int]:
    m = re.search(r"(?:שיעור|מקטע|מפגש)\s+(\S+)", text)
    if not m:
        return None
    token = m.group(1).strip(" .,:־-")
    if token.isdigit():
        return int(token)
    return _ORDINALS.get(token)


def link_task_to_lesson(task_id: int, lesson_id: Optional[int]) -> bool:
    """Tie a task to one slot of the evening — or untie it with None."""
    resp = _t("tasks").update(
        {"lesson_id": lesson_id, "updated_at": _now_iso()}
    ).eq("id", task_id).execute()
    return bool(_rows(resp))


def get_tasks_for_lesson(mishmar_id: Optional[int] = None,
                         tasks: Optional[list[dict]] = None) -> dict[int, list[dict]]:
    """Every EXPLICITLY linked task of a Mishmar, grouped by lesson_id.

    Takes preloaded rows so the workfile — which already holds every task —
    groups them for free instead of paying a second query per render."""
    if tasks is None:
        tasks = get_tasks_for_mishmar(mishmar_id)
    out: dict[int, list[dict]] = {}
    for t in tasks:
        if t.get("lesson_id"):
            out.setdefault(t["lesson_id"], []).append(t)
    return out


def add_feedback(mishmar_id: int, rating: Optional[int] = None,
                 speaker_name: Optional[str] = None, lesson_id: Optional[int] = None,
                 lesson_title: Optional[str] = None,
                 student_id: Optional[int] = None, what_worked: Optional[str] = None,
                 what_didnt: Optional[str] = None) -> Optional[int]:
    """lesson_title carries per-slot feedback BY NAME, so it survives slot
    deletion and reads well years later."""
    if rating is not None and not 1 <= int(rating) <= 5:
        raise ValueError("rating must be between 1 and 5")
    row = _one(_t("feedback").insert({
        "mishmar_id": mishmar_id, "student_id": student_id, "lesson_id": lesson_id,
        "lesson_title": lesson_title,
        "speaker_name": speaker_name, "rating": rating,
        "what_worked": what_worked, "what_didnt": what_didnt,
    }).execute())
    return row.get("id") if row else None


def get_feedback_for_mishmar(mishmar_id: int) -> list[dict]:
    return _rows(_t("feedback").select("*").eq("mishmar_id", mishmar_id)
                 .order("id").execute())


def get_feedback_for_speaker(name: str) -> list[dict]:
    """What a trainee two years from now gets that today's trainee does not:
    not just that someone taught here, but whether it worked."""
    return _rows(_t("feedback").select("*").eq("speaker_name", name)
                 .order("id", desc=True).execute())


def add_chat_message(role: str, content: str, mishmar_id: Optional[int] = None,
                     student_id: Optional[int] = None) -> Optional[int]:
    if role not in ("user", "assistant"):
        raise ValueError("role must be 'user' or 'assistant'")
    row = _one(_t("chat_messages").insert({
        "mishmar_id": mishmar_id, "student_id": student_id,
        "role": role, "content": content,
    }).execute())
    return row.get("id") if row else None


def get_chat_history(mishmar_id: Optional[int] = None,
                     student_id: Optional[int] = None, limit: int = 100) -> list[dict]:
    q = _t("chat_messages").select("*")
    if mishmar_id is not None:
        q = q.eq("mishmar_id", mishmar_id)
    if student_id is not None:
        q = q.eq("student_id", student_id)
    return list(reversed(_rows(q.order("id", desc=True).limit(limit).execute())))


# --------------------------------------------------------------------------
# Search cache
# --------------------------------------------------------------------------


def _cache_key(query: str, backend: str = "", region: str = "") -> str:
    return hashlib.sha256(f"{query}|{backend}|{region}".encode("utf-8")).hexdigest()


def cache_get(query: str, backend: str = "", region: str = "") -> Optional[list[dict]]:
    row = _one(_t("search_cache").select("*")
               .eq("query_hash", _cache_key(query, backend, region)).execute())
    if not row:
        return None
    try:
        created = _datetime.fromisoformat(str(row["created_at"]).replace("Z", "+00:00"))
    except (ValueError, KeyError, TypeError):
        return None
    age = _datetime.now(created.tzinfo) - created
    # Two lifetimes, chosen by whether the call worked. Without the short one a
    # single blocked afternoon poisons the cache for the rest of the season.
    limit = (_timedelta(days=CACHE_TTL_DAYS_OK) if row.get("ok")
             else _timedelta(hours=CACHE_TTL_HOURS_FAIL))
    if age > limit:
        return None
    payload = row.get("results_json")
    return json.loads(payload) if isinstance(payload, str) else payload


def cache_put(query: str, results: list[dict], ok: bool = True,
              backend: str = "", region: str = "") -> None:
    _t("search_cache").upsert({
        "query_hash": _cache_key(query, backend, region),
        "query_text": query, "results_json": results,
        "ok": bool(ok), "created_at": _now_iso(),
    }).execute()


# --------------------------------------------------------------------------

if __name__ == "__main__":
    ready = storage_ready()
    print("storage:", ready)
    if ready["ok"]:
        print(bootstrap())
        print("scope:", PROGRAMME, ACADEMIC_YEAR_HE, "—", INSTITUTION)


# --------------------------------------------------------------------------
# The read cache — why a click costs one run and (almost) no network
#
# Streamlit reruns the whole script per interaction, and a run here used to
# make 9–24 SEQUENTIAL round-trips to Supabase (the same `mishmarim` rows
# fetched 3–7 times by different screens' helpers). At ~150–300 ms each that
# is the 3–6 s the trainees felt on every click. Pure reads are memoised per
# process with a short TTL; EVERY write clears the whole cache, so a change by
# anyone is visible to everyone on the next run. Streamlit Cloud is a single
# process, which is what makes that invalidation global.
#
# Off switch for tests and scripts that write around the seam:
#   MISHMAR_NO_CACHE=1
# --------------------------------------------------------------------------

import functools as _functools

# 15 minutes. Every write made through the app clears its tables at once, in
# the one process that serves everybody, so the TTL guards only against writes
# made OUTSIDE the app (the SQL Editor, a migration) — those now show within
# 15 minutes, or at once after a reboot. At 120 s the first click after any
# two-minute pause was a cold run: ✓ on the hero 7 queries / 1.1 s and the
# page dimmed; at 900 s the same click is 2 queries / 0.33 s.
CACHE_TTL_SECONDS = 900

# Each read names the tables it depends on (views expand to their base
# tables); each write names the tables it touches. A write clears only the
# reads that can have changed — after a ✓ on a task the fragment refills the
# task rows, not the Mishmar list, the budget view and the assignments too.
# A write that is not sure (seeding, the migration backfill) clears everything.
_READS = {
    "get_all_mishmarim":        ("mishmarim", "budget"),
    # get_mishmar also reads v_mishmar_budget: registered as mishmarim-only,
    # «סיכום תקציב» showed ₪0 for two minutes after its own save
    "get_mishmar":              ("mishmarim", "budget"),
    "get_students":             ("students",),
    "get_student":              ("students",),
    "get_student_by_email":     ("students",),
    "get_all_assignments":      ("assignments",),
    "get_mishmarim_for_student": ("assignments", "mishmarim", "budget"),
    "get_partners":             ("assignments", "students"),
    "get_tasks_for_mishmar":    ("tasks", "mishmarim"),
    "get_tasks_for_student":    ("tasks", "mishmarim", "assignments"),
    "get_all_tasks":            ("tasks", "mishmarim"),
    "get_task":                 ("tasks",),
    "get_overdue_tasks":        ("tasks", "mishmarim", "assignments", "students"),
    "get_lessons":              ("lessons",),
    "get_all_lessons":          ("lessons",),
    "get_lesson_speakers":      ("lesson_speakers", "lessons"),
    "get_feedback_for_mishmar": ("feedback",),
    "get_feedback_for_speaker": ("feedback",),
    "get_budget_speaker_names": ("budget",),
    "get_speakers_with_status": ("speakers", "speaker_outreach"),
    "get_all_outreach":         ("speaker_outreach", "speakers", "mishmarim", "students"),
    "get_outreach_for_speaker": ("speaker_outreach",),
    "get_speaker_by_name":      ("speakers",),
    "get_speaker_status":       ("speakers", "speaker_outreach"),
    "search_speakers_by_topic": ("speakers", "speaker_outreach"),
    "find_mishmarim_by_topic":  ("mishmarim",),
    "get_chat_history":         ("chat_messages",),
    "get_owners_by_mishmar":    ("assignments", "students"),
    # reads the two tables AND students_tasks.md; the file is deployed with the
    # code, so the tables are what can change under it
    "roster_drift":             ("assignments", "students"),
    "get_budget_rows":          ("budget",),
    "get_logistics":            ("logistics_items",),
    "get_teaching_history":     ("lessons", "feedback"),
    "get_searches_for":         ("speaker_searches",),
    "get_all_searches":         ("speaker_searches", "students"),
    # the three the audit found outside the registry: a speaker lookup used
    # by every write path, and the web-search cache — one DB round-trip per
    # _fetch, so a thorough scan paid up to 26 lookups before any network.
    "resolve_speaker":          ("speakers",),
    "cache_get":                ("search_cache",),
}
_ALL = None   # «not sure» — clear everything
_WRITES = {
    "add_task": ("tasks",), "update_task_status": ("tasks",),
    "edit_task": ("tasks",), "delete_task": ("tasks",),
    "link_task_to_lesson": ("tasks",),
    "set_mishmar_topic": ("mishmarim",), "set_student_email": ("students",),
    # the column lives on mishmarim, and every slot's clock is derived from it
    "set_mishmar_start_time": ("mishmarim", "lessons"),
    "upsert_lesson": ("lessons", "speaker_outreach", "speakers"),
    "update_lesson": ("lessons",),
    "delete_lesson": ("lessons", "tasks"),          # tasks: ON DELETE SET NULL
    "create_default_timeline": ("lessons", "tasks"), "recompute_lesson_times": ("lessons",),
    "set_lesson_duration": ("lessons",), "add_lesson_slot": ("lessons",),
    "add_break": ("lessons",),
    "delete_lesson_with_tasks": ("lessons", "tasks"),
    "sync_lesson_tasks": ("tasks",),
    "set_candidate_room": ("lesson_speakers",),
    "add_chavurot_presenter": ("lesson_speakers", "speakers"),
    "set_candidate_source": ("lesson_speakers",),
    "set_candidate_phone": ("lesson_speakers", "speakers"),
    "upload_invitation": ("mishmarim",),
    "add_lesson_speaker": ("lesson_speakers", "speakers"),
    "update_lesson_speaker_status": ("lesson_speakers", "speaker_outreach", "speakers"),
    "close_lesson_speaker": ("lesson_speakers", "lessons", "speaker_outreach", "speakers"),
    "close_panelist": ("lesson_speakers", "lessons", "speaker_outreach", "speakers"),
    "refresh_panel_speakers": ("lessons",),
    "adopt_panel_speaker": ("lesson_speakers",),
    "delete_lesson_candidate": ("lesson_speakers",),
    "set_lesson_source": ("lessons",), "upload_source_sheet": ("lessons",),
    "add_budget_entry": ("budget",), "add_feedback": ("feedback",),
    "record_outreach": ("speaker_outreach", "speakers", "lessons"),
    "add_new_speaker": ("speakers",),
    "add_chat_message": ("chat_messages",),
    "reopen_lesson_speaker": ("lessons",),
    "add_logistics_item": ("logistics_items",),
    "toggle_logistics_item": ("logistics_items",),
    "delete_logistics_item": ("logistics_items",),
    "set_invitation": ("mishmarim",),
    "save_search": ("speaker_searches",),
    "mark_search_added": ("speaker_searches",), "delete_search": ("speaker_searches",),
    "mark_search_dismissed": ("speaker_searches",),
    "cache_put": ("search_cache",),
    "backfill_speaker_domains": ("speakers",),
    "reseed_mishmar_tasks": ("tasks",),
    "close_past_mishmar_tasks": ("tasks", "app_meta"),
    # a reset touches nearly every table — «not sure» is the honest answer
    "reset_mishmar": _ALL, "apply_trainee_roster": _ALL,
    "backfill_task_metadata": _ALL, "seed_from_markdown": _ALL,
}

_cached_fns: list = []          # (wrapped, tables)


def _cached(fn, tables):
    if os.environ.get("MISHMAR_NO_CACHE"):
        return fn
    try:
        import streamlit as st
        wrapped = st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)(fn)
    except Exception:            # no Streamlit — scripts, tests
        return fn
    _cached_fns.append((wrapped, frozenset(tables)))
    return wrapped


def _invalidate(tables=None) -> None:
    """Forget the cached reads that depend on `tables` (None = all). Called
    after every write, and by recompute_lesson_times before it reads."""
    hit = None if tables is None else frozenset(tables)
    for f, deps in _cached_fns:
        if hit is None or deps & hit:
            try:
                f.clear()
            except Exception:
                pass


def _invalidating(fn, tables):
    @_functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        finally:
            _invalidate(tables)
    return wrapper


for _name, _tables in _READS.items():
    globals()[_name] = _cached(globals()[_name], _tables)
for _name, _tables in _WRITES.items():
    globals()[_name] = _invalidating(globals()[_name], _tables)
