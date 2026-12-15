"""The v2 prototype in a real browser — two builds, every screen, one JSON line.

    python3 web/check_ui.py [--shots DIR] [--under PATH]

Needs `npm install` done in web/ and the harness's Python Playwright (the same
pre-installed Chromium as scripts/harness/). Builds the app twice:

  demo  no Supabase configured → the bundled demo data (names replaced)
  auth  pointed at a MOCK Supabase host that does not exist; every request the
        browser sends it is answered here (route interception), so the
        signed-in code path runs for real with no account and no network

and checks, at 390px and 1500px:

  demo  Hebrew + RTL, no sideways scroll, the hero and its four-step stepper,
        a ✓ redrawn within a frame, no markdown markers on screen
  auth  signed out → «כניסה עם Google» asks for provider=google with PKCE,
        and «מדיניות פרטיות» opens privacy.html — static, nothing from elsewhere;
        a stored session → exactly ONE rpc/v2_my_home, carrying the user's
        token; ✓ redrawn within a frame, then ONE v2_set_task_status naming
        that task, and undo saves «IN PROGRESS»; a failed save puts the task
        back and says so; late tasks (made late against today) folded one
        <details> per Mishmar in date order, phases inside, the hero's own late
        task kept out; not_linked / wrong_provider / error screens, not_linked
        with a working link to the demo; «התנתקות» → back to the sign-in
        screen; the instructor → every evening (a door to each workfile) and
        «🔗 שיוך חשבונות», the trainees to choose from, ONE rpc/v2_home_as for
        the one picked, that trainee's home under the instructor's note, a ✓
        redrawn with NO save sent, a workfile opened from there view-only, and
        back to the list; the instructor's own workfile editable, a ✓ saved;
        the accounts screen (#/accounts): a pending sign-in linked, a taken
        address refused and said, an unlink asked first, the instructor's own
        row not editable; an older database (v2 below the build's, or a
        missing door) → «run v2.sql again», never a broken screen; coming back
        to the tab reads the home and the workfile again; stage 3 of leaving
        Streamlit — the instructor's dashboard (four tiles, «מה דורש התערבות»
        in each of its four cases, late tasks per evening with ONE save per ✓
        and «פתח ↗» landing on the task's tab, a card per evening, the budget,
        ONE v2_set_start_time with the evenings and the hour asked), the
        speaker index (#/speakers: ONE v2_speakers, 24 cards and «הצג עוד»,
        domains, search, a card's contact / taught / feedback / journal, two
        records under one name warned, no «javascript:» link; the demo from
        its own file) and «⚠️ איפוס המשמר» (locked until ticked, ONE
        v2_reset_evening, the screen redrawn from the answer; none in a
        trainee's view; the demo on the screen only)

Every build is served under a sub-path — /mishmar/, as GitHub Pages serves it
(--under to change) — so every link, icon and the manifest must be relative to pass. Three more builds check the settings as a
person pastes them: with quotes, a space and «/rest/v1/» they still sign in;
a URL that is not one gets a screen naming the setting (never a blank page)
with the demo one tap away; and a secret key — a service_role JWT or
sb_secret_ — fails the build itself.

Exit 1 on any failed check. Screenshots land in --shots (default: a temp dir)."""
import base64
import functools
import http.server
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

WEB = Path(__file__).resolve().parent
def _find_chrome() -> str:
    """The pre-installed Chromium, whatever its build number this container has
    (chromium-1194/chrome-linux in one, chromium-1243/chrome-linux64 in the next)."""
    import glob
    found = sorted(glob.glob("/opt/pw-browsers/chromium-*/chrome-linux*/chrome"),
                   key=lambda p: int(re.search(r"chromium-(\d+)", p).group(1)))
    return found[-1] if found else "/opt/pw-browsers/chromium/chrome-linux/chrome"


CHROME = os.environ.get("MISHMAR_CHROME") or _find_chrome()
# the v2.sql version this build expects (web/src/version.ts) — a mocked home
# carries it unless a check plants an older one
EXPECTED_V2 = int(re.search(r"EXPECTED_V2 = (\d+)", (WEB / "src/version.ts").read_text(encoding="utf-8")).group(1))
MOCK = "https://mock-project.supabase.invalid"
ANON = "sb_publishable_mock_key_for_tests"
WIDTHS = (390, 1500)


def build(out: Path, url: str, key: str, must_fail: bool = False) -> str:
    """Build with these two settings. Returns the build's error text when it
    failed and was expected to; a surprise either way stops the run."""
    env = dict(os.environ, VITE_SUPABASE_URL=url, VITE_SUPABASE_ANON_KEY=key)
    r = subprocess.run(["npx", "vite", "build", "--outDir", str(out), "--emptyOutDir"],
                       cwd=WEB, env=env, capture_output=True, text=True)
    if bool(r.returncode) != must_fail:
        raise SystemExit(json.dumps({"ok": False, "build": (r.stdout + r.stderr)[-800:],
                                     "expected_failure": must_fail}))
    return r.stdout + r.stderr if must_fail else ""


def serve(root: Path, under: str = "mishmar") -> str:
    """Serve the build under a sub-path (http://…/v2), the harder case: every
    link, asset and icon must be relative for it to work, and then the site's
    root works too."""
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    www = Path(tempfile.mkdtemp(prefix="v2www-"))
    (www / under).symlink_to(root, target_is_directory=True)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(www)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}/{under}"


def b64(obj) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()


def session() -> dict:
    now = int(time.time())
    user = {"id": "00000000-0000-4000-8000-000000000001", "aud": "authenticated",
            "role": "authenticated", "email": "trainee.test@example.org",
            "app_metadata": {"provider": "google"}, "user_metadata": {},
            "created_at": "2026-10-01T00:00:00Z"}
    token = ".".join([b64({"alg": "HS256", "typ": "JWT"}),
                      b64({"sub": user["id"], "email": user["email"], "role": "authenticated",
                           "aud": "authenticated", "exp": now + 3600, "iat": now,
                           "app_metadata": user["app_metadata"]}), "c2ln"])
    return {"access_token": token, "token_type": "bearer", "expires_in": 3600,
            "expires_at": now + 3600, "refresh_token": "mock-refresh", "user": user}


# ---------------------------------------------------------------- the demo build

FACTS = """() => {
  const q = (s, r = document) => [...r.querySelectorAll(s)];
  const late = q('details').filter(d => d.querySelector('summary')?.textContent.includes('באיחור'));
  const hero = q('section').find(s => s.querySelector('ol[aria-label="שלבי הבנייה"]'));
  const loaded = fam => [...document.fonts].filter(f => f.family.replace(/["']/g, '') === fam && f.status === 'loaded').length;
  const taps = q('button[aria-label]').map(b => b.getBoundingClientRect()).filter(r => r.width > 0);
  return {
    dir: document.documentElement.dir, lang: document.documentElement.lang,
    bodyDirection: getComputedStyle(document.body).direction,
    overflowX: document.documentElement.scrollWidth - window.innerWidth,
    h1: document.querySelector('h1')?.textContent,
    h2: q('h2').map(e => e.textContent.trim()),
    banner: q('[role=note]').some(n => n.textContent.includes('מצב הדגמה')),
    lateGroups: late.map(d => ({
      summary: d.querySelector('summary').textContent.replace(/\\s+/g, ' ').trim(),
      open: d.open,
      phases: q(':scope > div > div > p.mb-2', d).map(p => p.textContent.replace(/\\s+/g, ' ').trim()),
    })),
    hero: hero ? hero.querySelector('span')?.textContent : null,
    stepper: hero ? q('ol[aria-label="שלבי הבנייה"] > li', hero).length : 0,
    heroRight: hero ? Math.round(window.innerWidth - hero.getBoundingClientRect().right) : null,
    fontsLoaded: {Assistant: loaded('Assistant'), Rubik: loaded('Rubik')},
    h1Font: getComputedStyle(document.querySelector('h1')).fontFamily.split(',')[0],
    minTap: taps.length ? Math.round(Math.min(...taps.map(r => Math.min(r.width, r.height)))) : null,
    rawMarkdown: /\\*\\(|\\)\\*|`/.test(document.body.innerText),
  };
}"""

TICK = """async () => {
  const hero = [...document.querySelectorAll('section')].find(s => s.querySelector('ol[aria-label="שלבי הבנייה"]'));
  const heading = () => ([...hero.querySelectorAll('p')].find(p => p.textContent.startsWith('המשימות של שלב'))?.textContent ?? '');
  const doneHead = () => ([...document.querySelectorAll('summary')].find(s => s.textContent.includes('הושלמו'))?.textContent ?? '');
  const btn = hero.querySelector('button[aria-label^="סמן שבוצע"]:not([disabled])');
  if (!btn) return null;
  const label = btn.getAttribute('aria-label');
  const before = {heading: heading(), done: doneHead()};
  const t0 = performance.now();
  btn.click();
  await new Promise(r => requestAnimationFrame(() => r()));
  const ms = performance.now() - t0;
  return {before, after: {heading: heading(), done: doneHead()}, ms: Math.round(ms),
          gone: ![...hero.querySelectorAll('button')].some(b => b.getAttribute('aria-label') === label),
          label, hero: hero.querySelector('span').textContent};
}"""


def check_demo(browser, base: str, shots: Path, checks: dict, facts: dict) -> None:
    for w in WIDTHS:
        ctx = browser.new_context(viewport={"width": w, "height": 900}, locale="he-IL")
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        page.goto(f"{base}/?demo")
        page.wait_for_selector("h1")
        page.evaluate("document.fonts.ready.then(() => true)")
        f = page.evaluate(FACTS)
        page.screenshot(path=str(shots / f"v2-demo-{w}.png"), full_page=True)
        tick = page.evaluate(TICK)
        # a folded late group opens on a tap
        toggled = page.evaluate("""() => {
          const d = [...document.querySelectorAll('details')].find(d => !d.open && d.textContent.includes('באיחור'));
          if (!d) return null;
          d.querySelector('summary').click();
          return d.open;
        }""")
        # the install pieces, fetched the way the browser resolves them: the
        # manifest relative to the page, its icons relative to the manifest
        pwa = page.evaluate("""async () => {
          const href = document.querySelector('link[rel=manifest]').href;
          const r = await fetch(href);
          if (!r.ok) return {manifest: r.status};
          const m = await r.json();
          const icons = await Promise.all(m.icons.map(async i =>
            (await fetch(new URL(i.src, href))).status));
          const start = (await fetch(new URL(m.start_url, href))).status;
          return {manifest: r.status, icons, start};
        }""")
        f.update(tick=tick, lateToggle=toggled, errors=errors, pwa=pwa)
        facts[f"demo@{w}"] = f
        checks[f"demo@{w}: manifest, icons and start page load under a sub-path"] = \
            pwa.get("manifest") == 200 and pwa.get("start") == 200 \
            and bool(pwa.get("icons")) and all(s == 200 for s in pwa["icons"])
        k = f"demo@{w}: "
        checks[k + "Hebrew, RTL"] = f["dir"] == "rtl" and f["lang"] == "he" and f["bodyDirection"] == "rtl"
        checks[k + "no sideways scroll"] = f["overflowX"] <= 0
        checks[k + "demo banner"] = f["banner"]
        checks[k + "hero + 4-step stepper"] = bool(f["hero"]) and f["stepper"] == 4
        # the demo's own data may have nothing late on its as_of date — then the
        # section must be absent, not an empty heading (the grouping itself is
        # checked on the auth build, with tasks made late against today)
        checks[k + "late section only when something is late"] = \
            bool(f["lateGroups"]) == any("עבר התאריך" in h for h in f["h2"])
        checks[k + "✓ redrawn within a frame"] = bool(tick) and tick["gone"] \
            and tick["after"]["heading"] != tick["before"]["heading"] \
            and tick["after"]["done"] != tick["before"]["done"] and tick["ms"] < 100
        checks[k + "no markdown markers on screen"] = not f["rawMarkdown"]
        checks[k + "no page errors"] = not errors
        ctx.close()


# ---------------------------------------------------------------- the auth build

class MockSupabase:
    """Answers the browser's calls to the mock host; records what it was asked."""

    def __init__(self, rpc_status: int = 200, rpc_body: dict | None = None, save_status: int = 200,
                 as_body: dict | None = None, wf_body: dict | None = None):
        self.rpc_status, self.rpc_body = rpc_status, rpc_body or {}
        self.save_status = save_status
        self.as_body = as_body or {"status": "forbidden"}
        self.wf_body = wf_body
        self.calls: list[dict] = []

    def __call__(self, route, request):
        u = urlparse(request.url)
        try:
            body = json.loads(request.post_data or "null")
        except ValueError:
            body = request.post_data
        self.calls.append({"path": u.path, "query": u.query, "method": request.method,
                           "auth": request.headers.get("authorization"),
                           "apikey": request.headers.get("apikey"), "body": body})
        if u.path == "/auth/v1/authorize":
            return route.fulfill(status=200, content_type="text/html", body="<p>mock Google</p>")
        if u.path == "/rest/v1/rpc/v2_my_home":
            home = self.rpc_body
            # the database this build expects, unless a check says otherwise
            if isinstance(home, dict) and home.get("status") in ("ok", "instructor") and "v2" not in home:
                home = {**home, "v2": EXPECTED_V2}
            return route.fulfill(status=self.rpc_status, content_type="application/json",
                                 body=json.dumps(home, ensure_ascii=False))
        if u.path == "/rest/v1/rpc/v2_home_as":
            return route.fulfill(status=200, content_type="application/json",
                                 body=json.dumps(self.as_body, ensure_ascii=False))
        # the workfile's doors answer like v2.sql does: the evening asked for,
        # and the task as the database would store it
        b = body if isinstance(body, dict) else {}
        answer = None
        if u.path == "/rest/v1/rpc/v2_workfile":
            answer = json.loads(json.dumps(self.wf_body)) if self.wf_body else {"status": "forbidden"}
            if self.wf_body:
                answer["mishmar"]["id"] = b.get("p_mishmar_id")
        elif u.path == "/rest/v1/rpc/v2_add_task":
            answer = {"status": "ok", "task": {
                "id": 9999, "mishmar_id": b.get("p_mishmar_id"), "task_description": b.get("p_text"),
                "details": None, "status": "TO DO", "category": b.get("p_category") or "תוכן",
                "due_date": None, "lesson_id": None}}
        elif u.path == "/rest/v1/rpc/v2_edit_task":
            base = next((t for t in (self.wf_body or {}).get("tasks", []) if t["id"] == b.get("p_task_id")), {})
            answer = {"status": "ok", "task": {
                **base, "task_description": b.get("p_text") or base.get("task_description"),
                "details": b.get("p_details") or None, "due_date": b.get("p_due_date") or base.get("due_date"),
                "lesson_id": b.get("p_lesson_id")}}
        elif u.path == "/rest/v1/rpc/v2_delete_task":
            answer = {"status": "ok", "task": {"id": b.get("p_task_id")}}
        if answer is not None:
            return route.fulfill(status=200, content_type="application/json",
                                 body=json.dumps(answer, ensure_ascii=False))
        if u.path == "/rest/v1/rpc/v2_set_task_status":
            ok = self.save_status == 200
            answer = ({"status": "ok", "task": {"id": (body or {}).get("p_task_id"),
                                                "status": (body or {}).get("p_status")}}
                      if ok else {"code": "XX000", "message": "boom", "details": None, "hint": None})
            return route.fulfill(status=self.save_status, content_type="application/json",
                                 body=json.dumps(answer))
        if u.path == "/auth/v1/logout":
            return route.fulfill(status=204, body="")
        return route.fulfill(status=404, content_type="application/json", body="{}")

    def count(self, path: str) -> int:
        return sum(1 for c in self.calls if c["path"] == path)


def _dmy(s: str) -> date:
    d, m, y = (int(x) for x in s.split("."))
    return date(y, m, d)


def late_home(demo: dict) -> tuple[dict, list[tuple[int, int, int]]]:
    """The demo home with tasks made late against the browser's real today
    (signed in, «today» is the clock, not as_of): two evenings that are not the
    hero — the earlier one late in two phases, the later in one — plus one late
    task of the hero itself, which belongs in the hero, never in the section.
    Returns the home and the expected groups: (mishmar id, tasks, phases)."""
    home = json.loads(json.dumps(demo))
    today = date.today()
    # nothing late but what is made late here: the demo's own open tasks fall
    # behind as the real calendar passes them (#05's feedback, from 25.10.2026)
    for t in home["tasks"]:
        if t["status"] != "DONE" and t.get("due_date") and t["due_date"] < today.isoformat():
            t["due_date"] = (today + timedelta(days=30)).isoformat()
    ms = sorted(home["mishmarim"], key=lambda m: _dmy(m["gregorian_date"]))
    upcoming = [m for m in ms if _dmy(m["gregorian_date"]) >= today]
    hero = upcoming[0] if upcoming else ms[-1]
    a, b = [m for m in ms if m["id"] != hero["id"]][-2:]
    overdue = (today - timedelta(days=3)).isoformat()
    picked: set[int] = set()

    def make_late(mid: int, categories: tuple[str, ...]) -> None:
        for cat in categories:
            t = next(t for t in home["tasks"] if t["mishmar_id"] == mid and t["category"] == cat
                     and t["id"] not in picked)
            picked.add(t["id"])
            t.update(status="TO DO", due_date=overdue)
    make_late(a["id"], ("נושא", "כיבוד"))
    make_late(b["id"], ("כיבוד",))
    hero_cat = next(t["category"] for t in home["tasks"] if t["mishmar_id"] == hero["id"] and t["category"])
    make_late(hero["id"], (hero_cat,))
    return home, [(a["id"], 2, 2), (b["id"], 1, 1)]


def auth_page(browser, base: str, mock: MockSupabase, width: int, signed_in: bool):
    ctx = browser.new_context(viewport={"width": width, "height": 900}, locale="he-IL")
    ctx.route(f"{MOCK}/**", mock)
    if signed_in:
        key = f"sb-{urlparse(MOCK).hostname.split('.')[0]}-auth-token"
        ctx.add_init_script(f"localStorage.setItem({json.dumps(key)}, {json.dumps(json.dumps(session()))})")
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base + "/")
    return ctx, page, errors


def check_auth(browser, base: str, shots: Path, checks: dict, facts: dict) -> None:
    demo = json.loads((WEB / "src/demo.json").read_text(encoding="utf-8"))

    # signed out → the Google door, with PKCE
    mock = MockSupabase()
    ctx, page, errors = auth_page(browser, base, mock, 390, signed_in=False)
    page.get_by_role("button", name="כניסה עם Google").wait_for()
    page.screenshot(path=str(shots / "v2-signin-390.png"), full_page=True)

    # the privacy policy Google's consent screen links to: linked under the
    # button, relative (so it resolves under the sub-path), and the page itself
    # static — no script, nothing fetched from anywhere else
    href = page.get_by_role("link", name="מדיניות פרטיות").get_attribute("href")
    checks["auth: the sign-in screen links the privacy page, relative to the site"] = href == "privacy.html"
    pctx = browser.new_context(viewport={"width": 390, "height": 900}, locale="he-IL")
    ppage = pctx.new_page()
    fetched: list[str] = []
    ppage.on("request", lambda r: fetched.append(r.url))
    resp = ppage.goto(f"{base}/{href}")
    pf = ppage.evaluate("""() => ({
      dir: document.documentElement.dir, lang: document.documentElement.lang,
      h1: document.querySelector('h1')?.textContent, scripts: document.scripts.length,
      overflowX: document.documentElement.scrollWidth - window.innerWidth,
      home: document.querySelector('a[href="./"]')?.href,
    })""")
    ppage.screenshot(path=str(shots / "v2-privacy-390.png"), full_page=True)
    pctx.close()
    facts["privacy"] = {**pf, "fetched": fetched}
    checks["privacy: served under the sub-path, Hebrew RTL, no script, nothing from elsewhere"] = (
        bool(resp) and resp.status == 200 and pf["dir"] == "rtl" and pf["lang"] == "he"
        and pf["h1"] == "מדיניות פרטיות" and pf["scripts"] == 0 and pf["overflowX"] <= 0
        and pf["home"] == base + "/" and all(u.startswith(base + "/") for u in fetched))

    page.get_by_role("button", name="כניסה עם Google").click()
    page.wait_for_url(f"{MOCK}/auth/v1/authorize**")
    q = parse_qs(next(c["query"] for c in mock.calls if c["path"] == "/auth/v1/authorize"))
    facts["signin.authorize"] = {k: v[0] for k, v in q.items() if k != "code_challenge"}
    checks["auth: the Google button asks for provider=google with PKCE, back to this site"] = (
        q.get("provider") == ["google"] and q.get("redirect_to") == [base + "/"]
        and bool(q.get("code_challenge")) and q.get("code_challenge_method", [""])[0].lower() == "s256")
    checks["auth: the sign-in screen raised no page error"] = not errors
    ctx.close()

    # a stored session → one call, the user's token; ✓ saves; sign-out works
    token = session()["access_token"].split(".")[0]
    for w in WIDTHS:
        mock = MockSupabase(rpc_body=demo)
        ctx, page, errors = auth_page(browser, base, mock, w, signed_in=True)
        page.wait_for_selector("h1")
        page.wait_for_timeout(1200)                       # let any second fetch show itself
        f = page.evaluate("""() => ({
          ticks: [...document.querySelectorAll('button[aria-label]')].length,
          enabledTicks: [...document.querySelectorAll('button[aria-label]:not([disabled])')].length,
          banner: [...document.querySelectorAll('[role=note]')].some(n => n.textContent.includes('מצב הדגמה')),
          overflowX: document.documentElement.scrollWidth - window.innerWidth,
        })""")
        page.screenshot(path=str(shots / f"v2-signedin-{w}.png"), full_page=True)
        rpc = [c for c in mock.calls if c["path"] == "/rest/v1/rpc/v2_my_home"]
        k = f"auth@{w}: "
        checks[k + "exactly one rpc/v2_my_home on load"] = len(rpc) == 1
        checks[k + "the call carries the user's token and the anon key"] = bool(rpc) and \
            (rpc[0]["auth"] or "").startswith("Bearer " + token) and rpc[0]["apikey"] == ANON
        checks[k + "every ✓ is live"] = f["ticks"] > 0 and f["enabledTicks"] == f["ticks"]
        checks[k + "no demo banner, no sideways scroll"] = not f["banner"] and f["overflowX"] <= 0

        # ✓ on the hero's first open task: on screen within a frame, then ONE
        # save naming that very task; undoing it saves «in progress», as the
        # Streamlit home's «↩ החזר לתהליך» does
        tick = page.evaluate(TICK)
        page.wait_for_timeout(600)
        hero_mid = int(re.search(r"#(\d+)", tick["hero"]).group(1)) if tick else None
        desc = tick["label"].split(": ", 1)[1] if tick else None
        task = next((t for t in demo["tasks"] if t["mishmar_id"] == hero_mid
                     and t["task_description"].replace("*", "").replace("`", "").strip() == desc), None)
        saves = [c for c in mock.calls if c["path"] == "/rest/v1/rpc/v2_set_task_status"]
        page.locator("summary", has_text="הושלמו").click()          # the done list starts folded
        # that very task: a past evening may have a done task of the same name
        page.locator(f"[data-task='{task['id'] if task else -1}']") \
            .get_by_role("button", name=f"החזר לתהליך: {desc}", exact=True).click()
        page.wait_for_timeout(600)
        undo = [c for c in mock.calls if c["path"] == "/rest/v1/rpc/v2_set_task_status"][len(saves):]
        facts[f"signedin@{w}"] = {**f, "rpc_calls": len(rpc), "tick": tick,
                                  "saves": [c["body"] for c in saves], "undo": [c["body"] for c in undo],
                                  "errors": errors}
        checks[k + "✓ on screen within a frame, then one save of that task"] = bool(tick) and bool(task) \
            and tick["gone"] and tick["ms"] < 100 and len(saves) == 1 \
            and saves[0]["body"] == {"p_task_id": task["id"], "p_status": "DONE"} \
            and (saves[0]["auth"] or "").startswith("Bearer " + token)
        checks[k + "undo saves «IN PROGRESS»"] = len(undo) == 1 and bool(task) \
            and undo[0]["body"] == {"p_task_id": task["id"], "p_status": "IN PROGRESS"}
        if w == WIDTHS[0]:
            page.get_by_role("button", name="התנתקות").click()
            page.get_by_role("button", name="כניסה עם Google").wait_for(timeout=5000)
            checks[k + "«התנתקות» → logout call, back to sign-in"] = mock.count("/auth/v1/logout") == 1
        checks[k + "no page errors"] = not errors
        ctx.close()

    # a save that fails: the task goes back to where it was, and the screen says so
    mock = MockSupabase(rpc_body=demo, save_status=500)
    ctx, page, errors = auth_page(browser, base, mock, 390, signed_in=True)
    page.wait_for_selector("h1")
    tick = page.evaluate(TICK)
    try:
        page.get_by_role("alert").wait_for(timeout=5000)
        alert = page.get_by_role("alert").inner_text()
    except Exception:
        alert = ""
    back = bool(tick) and page.evaluate(
        "(label) => [...document.querySelectorAll('button')].some(b => b.getAttribute('aria-label') === label)",
        tick["label"])
    page.screenshot(path=str(shots / "v2-save-failed-390.png"))
    saves = [c for c in mock.calls if c["path"] == "/rest/v1/rpc/v2_set_task_status"]
    facts["save-failed"] = {"alert": alert, "back": back, "saves": len(saves), "errors": errors}
    # not tick["gone"]: the mock fails at once, so the task may already be back
    # by the next frame — what matters is one save tried, the task back, the alert
    checks["auth: a failed save puts the task back and says so"] = \
        bool(tick) and len(saves) == 1 and back and "לא נשמר" in alert and not errors
    ctx.close()

    # late tasks: one folding row per Mishmar, in date order, phases inside
    home, expected = late_home(demo)
    for w in WIDTHS:
        mock = MockSupabase(rpc_body=home)
        ctx, page, errors = auth_page(browser, base, mock, w, signed_in=True)
        page.wait_for_selector("h1")
        groups = page.evaluate("""() => [...document.querySelectorAll('details')]
          .filter(d => d.querySelector('summary').textContent.includes('באיחור'))
          .map(d => ({summary: d.querySelector('summary').textContent.replace(/\\s+/g, ' ').trim(),
                      open: d.open,
                      phases: [...d.querySelectorAll('p.mb-2')].map(p => p.textContent.replace(/\\s+/g, ' ').trim()),
                      rows: d.querySelectorAll('li').length}))""")
        heading = page.evaluate("[...document.querySelectorAll('h2')].map(h => h.textContent).find(t => t.includes('עבר התאריך')) || ''")
        page.screenshot(path=str(shots / f"v2-late-{w}.png"), full_page=True)
        page.locator("details summary", has_text="באיחור").first.click()
        opened = page.evaluate("[...document.querySelectorAll('details')].find(d => d.textContent.includes('באיחור')).open")
        if w == WIDTHS[0]:
            page.locator("details", has_text="באיחור").first.screenshot(path=str(shots / f"v2-late-open-{w}.png"))
        facts[f"late@{w}"] = {"heading": heading, "groups": groups, "opened": opened}
        k = f"late@{w}: "
        checks[k + "one row per Mishmar, in date order"] = \
            [re.search(r"משמר #\d+", g["summary"]).group() for g in groups] == \
            [f"משמר #{mid:02d}" for mid, _, _ in expected]
        checks[k + "each row: its count, its phases inside"] = len(groups) == len(expected) and all(
            f"{n} באיחור" in g["summary"] and len(g["phases"]) == ph and g["rows"] == n
            for g, (_, n, ph) in zip(groups, expected))
        checks[k + "the hero's own late task stays in the hero"] = \
            f"({sum(n for _, n, _ in expected)})" in heading
        checks[k + "several rows start folded, a tap opens one"] = \
            all(not g["open"] for g in groups) and opened is True
        checks[k + "no page errors"] = not errors
        ctx.close()

    # the three answers that are not a home
    for name, status, body, expect in (
        ("not_linked", 200, {"status": "not_linked", "email": "someone@example.org"}, "someone@example.org"),
        ("wrong_provider", 200, {"status": "wrong_provider"}, "Google בלבד"),
        ("error", 500, {"code": "XX000", "message": "boom", "details": None, "hint": None}, "משהו השתבש"),
    ):
        mock = MockSupabase(rpc_status=status, rpc_body=body)
        ctx, page, errors = auth_page(browser, base, mock, 390, signed_in=True)
        try:
            page.get_by_text(expect).first.wait_for(timeout=5000)
            shown = True
        except Exception:
            shown = False
        checks[f"auth: {name} screen"] = shown and not errors
        if name == "not_linked":
            # the instructor signs in first and lands here (their row is not a
            # 'student'): the screen must hand them the demo, not read as a fault
            page.screenshot(path=str(shots / "v2-not-linked-390.png"), full_page=True)
            said = page.locator("main").inner_text()
            facts["not_linked"] = said
            checks["auth: not_linked asks the instructor to link it, and names the SQL line for the instructor's own"] = \
                "בקשו מהמדריך לשייך את הכתובת" in said and "לוח הבקרה" not in said \
                and "select v2_private.set_instructor_email('someone@example.org');" in said
            link = page.get_by_role("link", name="למסך החניך במצב הדגמה")
            try:
                href = link.get_attribute("href", timeout=3000)
                link.click()
                page.get_by_text("מצב הדגמה").first.wait_for(timeout=5000)
                landed = page.evaluate("new URLSearchParams(location.search).has('demo')") \
                    and page.locator("h1").count() == 1
            except Exception:
                href, landed = None, False
            checks["auth: not_linked → the instructor's way to the demo"] = href == "?demo" and landed
        ctx.close()

    # the instructor: every evening (each a door to its workfile), the way to
    # the accounts, the trainees to choose from, then one trainee's home as
    # that trainee will see it — read-only: a ✓ there changes the screen only,
    # and a workfile opened from there is view-only too
    trainee = demo["me"]["name"]
    evenings = json.loads(json.dumps(demo["mishmarim"]))
    roster = {"status": "instructor", "me": {"id": 100, "name": "מדריך/ה לדוגמה"},
              "trainees": [{"id": 1, "name": "חניך/ה א"}, {"id": 2, "name": trainee}], "mishmarim": evenings}
    wf = workfile_fixture()
    for w in WIDTHS:
        mock = MockSupabase(rpc_body=roster, as_body=demo, wf_body=wf)
        ctx, page, errors = auth_page(browser, base, mock, w, signed_in=True)
        k = f"instructor@{w}: "
        f: dict = {}
        try:
            page.get_by_role("heading", name="החניכים").wait_for(timeout=5000)
            f["names"] = page.locator("main [data-trainees] button").all_inner_texts()
            page.locator("[data-past] summary").click()           # the past evenings start folded
            # the pipeline: one card per evening, each a door to its workfile
            f["evenings"] = sorted(int(h.split("/")[-1]) for h in page.locator("main a[data-card]")
                                   .evaluate_all("els => els.map(e => e.getAttribute('href'))"))
            f["accounts"] = page.get_by_role("link", name="🔗 שיוך חשבונות").get_attribute("href")
            page.screenshot(path=str(shots / f"v2-instructor-{w}.png"), full_page=True)
            page.get_by_role("button", name=trainee).click()
            page.get_by_text("מצב מדריך").first.wait_for(timeout=5000)
            f["asked"] = [c["body"] for c in mock.calls if c["path"] == "/rest/v1/rpc/v2_home_as"]
            f["h1"] = page.locator("h1").inner_text()
            f["overflowX"] = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            page.screenshot(path=str(shots / f"v2-instructor-view-{w}.png"), full_page=True)
            f["tick"] = page.evaluate(TICK)
            page.wait_for_timeout(600)                     # a save, if one were sent, shows by now
            f["saves"] = mock.count("/rest/v1/rpc/v2_set_task_status")
            # a workfile from the trainee's home: their view, nothing to write with
            page.locator(f"a[href='#/m/{wf['mishmar']['id']}']").first.click()
            page.get_by_role("heading", name=re.compile(rf"משמר #{wf['mishmar']['id']:02d}")).wait_for(timeout=5000)
            f["preview_wf"] = page.evaluate("""() => ({
              add: !!document.querySelector('#new-task'),
              edits: document.querySelectorAll('button[aria-label^="עריכה"], button[aria-label^="מחיקה"]').length,
              live: [...document.querySelectorAll('button[aria-label^="סמן שבוצע"]')].filter(b => !b.disabled).length,
              note: document.body.innerText.includes('רואה את האתר'),
              reset: !!document.querySelector('[data-reset]'),
            })""")
            page.get_by_role("button", name="לרשימת החניכים").click()
            page.get_by_role("heading", name="החניכים").wait_for(timeout=5000)
            f["back"] = page.get_by_role("button", name=trainee).is_visible()
        except Exception as e:                             # a missing step fails the checks below
            f["failed_at"] = str(e).splitlines()[0]
        facts[f"instructor@{w}"] = {k2: v for k2, v in f.items() if k2 != "tick"}
        checks[k + "the trainees to choose from"] = f.get("names") == ["חניך/ה א", trainee]
        checks[k + "every evening, a door to its workfile; «🔗 שיוך חשבונות» → #/accounts"] = \
            f.get("evenings") == sorted(m["id"] for m in evenings) and f.get("accounts") == "#/accounts"
        checks[k + "one v2_home_as, for that trainee"] = f.get("asked") == [{"p_student_id": 2}]
        checks[k + "that trainee's own home, under the instructor's note"] = f.get("h1") == f"שלום, {trainee}"
        checks[k + "✓ redrawn, nothing saved"] = bool(f.get("tick")) and f["tick"]["gone"] and f.get("saves") == 0
        checks[k + "a workfile from that home is view-only, under the same note"] = f.get("preview_wf") == \
            {"add": False, "edits": 0, "live": 0, "note": True, "reset": False}
        checks[k + "back to the list"] = f.get("back") is True
        checks[k + "no sideways scroll, no page errors"] = f.get("overflowX", 1) <= 0 and not errors
        ctx.close()

    check_accounts(browser, base, shots, checks, facts)
    check_stale(browser, base, shots, checks, facts, demo)


class AccountsMock(MockSupabase):
    """The instructor's home plus the two accounts doors, answering as v2.sql
    does: the whole list after every change; «taken» for an address on another
    row, «self» for the instructor's own row."""

    def __init__(self, roster: dict):
        super().__init__(rpc_body=roster)
        self.people = [
            {"id": 100, "name": "מדריך/ה לדוגמה", "role": "instructor", "email": "guide@example.org",
             "last_sign_in": "2026-12-10T08:00:00+00:00", "me": True},
            {"id": 1, "name": "חניך/ה א", "role": "student", "email": "a@example.org",
             "last_sign_in": "2026-11-02T18:30:00+00:00", "me": False},
            {"id": 2, "name": "חניך/ה ב", "role": "student", "email": None, "last_sign_in": None, "me": False},
        ]
        self.pending = [{"email": "b.new@example.org", "last_sign_in": "2026-12-09T19:00:00+00:00"}]

    def answer(self) -> dict:
        return {"status": "ok", "people": self.people, "pending": self.pending}

    def __call__(self, route, request):
        u = urlparse(request.url)
        if u.path not in ("/rest/v1/rpc/v2_accounts", "/rest/v1/rpc/v2_link_account"):
            return super().__call__(route, request)
        b = json.loads(request.post_data or "{}") or {}
        self.calls.append({"path": u.path, "body": b, "auth": request.headers.get("authorization")})
        out = self.answer()
        if u.path.endswith("v2_link_account"):
            em = (b.get("p_email") or "").strip().lower() or None
            row = next((p for p in self.people if p["id"] == b.get("p_student_id")), None)
            if row is None:
                out = {"status": "not_found"}
            elif row["me"]:
                out = {"status": "self"}
            elif em and any(p["email"] == em and p["id"] != row["id"] for p in self.people):
                out = {"status": "taken"}
            else:
                row["email"] = em
                seen = next((x for x in self.pending if x["email"] == em), None)
                row["last_sign_in"] = seen["last_sign_in"] if seen else None
                self.pending = [x for x in self.pending if x["email"] != em]
                out = self.answer()
        return route.fulfill(status=200, content_type="application/json", body=json.dumps(out, ensure_ascii=False))

    def sent(self) -> list:
        return [c["body"] for c in self.calls if c["path"] == "/rest/v1/rpc/v2_link_account"]


class Holding:
    """Wraps a mock. A read on one of `paths` is held — answered only at
    `release()`, with what it would have said when it was asked (`snapshot`,
    for a mock whose state a change moves on) — so a check can tap something
    while an older read is still on its way. A path in `fail` answers 500."""

    def __init__(self, mock, snapshot: dict | None = None):
        self.mock, self.snapshot = mock, snapshot or {}
        self.paths: set[str] = set()
        self.fail: set[str] = set()
        self.held: list = []

    def __getattr__(self, name):
        return getattr(self.mock, name)

    def __call__(self, route, request):
        path = urlparse(request.url).path
        if path in self.fail:
            return route.fulfill(status=500, content_type="application/json",
                                 body=json.dumps({"code": "XX000", "message": "boom", "details": None, "hint": None}))
        if path in self.paths:
            take = self.snapshot.get(path)
            self.held.append((route, request, json.dumps(take(), ensure_ascii=False) if take else None))
            return None
        return self.mock(route, request)

    def release(self) -> None:
        self.paths = set()
        held, self.held = self.held, []
        for route, request, body in held:
            if body is None:
                self.mock(route, request)
            else:
                route.fulfill(status=200, content_type="application/json", body=body)


def check_accounts(browser, base: str, shots: Path, checks: dict, facts: dict) -> None:
    roster = {"status": "instructor", "me": {"id": 100, "name": "מדריך/ה לדוגמה"}, "trainees": [], "mishmarim": []}
    for w in WIDTHS:
        mock = AccountsMock(roster)
        ctx = browser.new_context(viewport={"width": w, "height": 900}, locale="he-IL")
        ctx.route(f"{MOCK}/**", mock)
        key = f"sb-{urlparse(MOCK).hostname.split('.')[0]}-auth-token"
        ctx.add_init_script(f"localStorage.setItem({json.dumps(key)}, {json.dumps(json.dumps(session()))})")
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        asked: list[str] = []
        page.on("dialog", lambda d: (asked.append(d.message), d.accept()))
        page.goto(f"{base}/#/accounts")
        k = f"accounts@{w}: "
        f: dict = {}
        try:
            page.get_by_role("heading", name="שיוך חשבונות").wait_for(timeout=5000)
            f["reads"] = mock.count("/rest/v1/rpc/v2_accounts")
            f["own_input"] = page.locator("#email-100").count()
            f["pending"] = page.get_by_text("b.new@example.org").count()
            page.screenshot(path=str(shots / f"v2-accounts-{w}.png"), full_page=True)
            # the pending sign-in → the row without an address
            page.select_option("#pick-b\\.new\\@example\\.org", "2")
            page.get_by_role("button", name="שייך", exact=True).click()
            page.get_by_role("status").wait_for(timeout=5000)
            f["linked_notice"] = page.get_by_role("status").inner_text()
            f["pending_after"] = page.get_by_text("ניסו להיכנס ולא שויכו").count()
            f["row2"] = page.locator("#email-2").input_value()
            # an address already on another row: refused, and said
            page.locator("#email-2").fill("A@example.org ")
            page.locator("form", has=page.locator("#email-2")).get_by_role("button", name="שמור").click()
            page.get_by_role("alert").wait_for(timeout=5000)
            f["taken"] = page.get_by_role("alert").inner_text()
            f["row2_kept"] = mock.people[2]["email"]
            # unlink: asked first, then one call with an empty address
            page.get_by_role("button", name="ניתוק הכתובת של חניך/ה א").click()
            page.locator("#email-1").wait_for(timeout=5000)
            page.wait_for_timeout(300)
            f["unlinked"] = page.locator("#email-1").input_value()
            f["asked"] = asked
            f["overflowX"] = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        except Exception as e:
            f["failed_at"] = str(e).splitlines()[0]
        facts[f"accounts@{w}"] = f
        checks[k + "one v2_accounts on arrival; the pending sign-in listed; no field for the instructor's own row"] = \
            f.get("reads") == 1 and f.get("pending", 0) >= 1 and f.get("own_input") == 0
        checks[k + "link → one v2_link_account(row, address), the list redrawn, said"] = \
            mock.sent()[:1] == [{"p_student_id": 2, "p_email": "b.new@example.org"}] \
            and f.get("row2") == "b.new@example.org" and f.get("pending_after") == 0 \
            and "חניך/ה ב" in f.get("linked_notice", "")
        checks[k + "an address on another row → «taken», said, nothing changed"] = \
            "כבר משויכת לשורה אחרת" in f.get("taken", "") and f.get("row2_kept") == "b.new@example.org"
        checks[k + "unlink → asked first, one call with an empty address"] = \
            len(f.get("asked", [])) == 1 and "a@example.org" in f["asked"][0] \
            and mock.sent()[-1:] == [{"p_student_id": 1, "p_email": ""}] and f.get("unlinked") == ""
        checks[k + "no sideways scroll, no page errors"] = f.get("overflowX", 1) <= 0 and not errors
        ctx.close()

    # back to the tab while the list is on screen: a read still on its way when
    # a pending sign-in is linked must not put the old list back; a read that
    # fails leaves the list where it is
    mock = AccountsMock(roster)
    hold = Holding(mock, snapshot={"/rest/v1/rpc/v2_accounts": mock.answer})
    ctx = browser.new_context(viewport={"width": 390, "height": 900}, locale="he-IL")
    ctx.route(f"{MOCK}/**", hold)
    key = f"sb-{urlparse(MOCK).hostname.split('.')[0]}-auth-token"
    ctx.add_init_script(f"localStorage.setItem({json.dumps(key)}, {json.dumps(json.dumps(session()))})")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{base}/#/accounts")
    g: dict = {}
    try:
        page.get_by_role("heading", name="שיוך חשבונות").wait_for(timeout=5000)
        hold.paths = {"/rest/v1/rpc/v2_accounts"}
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_timeout(300)
        g["held"] = len(hold.held)
        page.select_option("#pick-b\\.new\\@example\\.org", "2")
        page.get_by_role("button", name="שייך", exact=True).click()
        page.get_by_role("status").wait_for(timeout=5000)
        hold.release()
        page.wait_for_timeout(600)
        g["row2"] = page.locator("#email-2").input_value()
        g["pending"] = page.get_by_text("ניסו להיכנס ולא שויכו").count()
        hold.fail = {"/rest/v1/rpc/v2_accounts"}
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_timeout(600)
        g["kept"] = page.locator("#email-2").count() == 1 and "משהו השתבש" not in page.locator("body").inner_text()
    except Exception as e:
        g["failed_at"] = str(e).splitlines()[0]
    facts["accounts refetch"] = g
    checks["accounts: a read on its way while linking → the link stays on the screen"] = \
        g.get("held") == 1 and g.get("row2") == "b.new@example.org" and g.get("pending") == 0
    checks["accounts: back to the tab, the read fails → the list stays, no error page"] = \
        g.get("kept") is True and not errors
    ctx.close()


def check_stale(browser, base: str, shots: Path, checks: dict, facts: dict, demo: dict) -> None:
    """An older database: a home that answers with a lower v2, or a door that
    is not there (PostgREST's PGRST202) — one plain screen, never a broken one.
    And coming back to the tab reads the home again (after any ✓ on its way)."""
    for name, status, body in (
        ("older v2", 200, {**demo, "v2": EXPECTED_V2 - 1}),
        ("no v2 at all", 200, {**demo, "v2": None}),
        ("missing door", 404, {"code": "PGRST202", "message": "Could not find the function public.v2_my_home",
                               "details": None, "hint": None}),
    ):
        mock = MockSupabase(rpc_status=status, rpc_body=body)
        ctx, page, errors = auth_page(browser, base, mock, 390, signed_in=True)
        try:
            page.get_by_text("האתר מחכה לעדכון של בסיס הנתונים").wait_for(timeout=5000)
            shown = "v2.sql" in page.locator("main").inner_text()
            if name == "older v2":
                page.screenshot(path=str(shots / "v2-stale-390.png"), full_page=True)
        except Exception:
            shown = False
        checks[f"stale: {name} → «run v2.sql again», no page error"] = shown and not errors
        ctx.close()

    mock = MockSupabase(rpc_body=demo)
    ctx, page, errors = auth_page(browser, base, mock, 390, signed_in=True)
    try:
        page.wait_for_selector("h1")
        page.wait_for_timeout(600)
        before = mock.count("/rest/v1/rpc/v2_my_home")
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_timeout(600)
        after = mock.count("/rest/v1/rpc/v2_my_home")
        h1 = page.locator("h1").count()
    except Exception:
        before, after, h1 = 0, 0, 0
    facts["refetch home"] = {"before": before, "after": after}
    checks["refetch: back to the tab → one more v2_my_home, the home still drawn"] = \
        before == 1 and after == 2 and h1 == 1 and not errors
    ctx.close()

    # a read on its way while a ✓ is tapped: the ✓ stays (the read is older);
    # a read that fails behind the home leaves the home on the screen
    hold = Holding(MockSupabase(rpc_body=demo))
    ctx, page, errors = auth_page(browser, base, hold, 390, signed_in=True)
    g: dict = {}
    try:
        page.wait_for_selector("h1")
        page.wait_for_timeout(600)
        hold.paths = {"/rest/v1/rpc/v2_my_home"}
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_timeout(300)
        g["held"] = len(hold.held)
        box = page.locator("[data-task] button[aria-label^='סמן שבוצע']").filter(visible=True).first
        tid = box.evaluate("b => b.closest('[data-task]').dataset.task")
        box.click()
        page.wait_for_timeout(400)
        hold.release()
        page.wait_for_timeout(600)
        g["tid"] = tid
        g["done"] = page.locator(f"[data-task='{tid}'] button[aria-label^='החזר לתהליך']").count()
        g["open"] = page.locator(f"[data-task='{tid}'] button[aria-label^='סמן שבוצע']").count()
        hold.fail = {"/rest/v1/rpc/v2_my_home"}
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_timeout(600)
        g["kept"] = page.locator("h1").count() == 1 and "משהו השתבש" not in page.locator("body").inner_text()
    except Exception as e:
        g["failed_at"] = str(e).splitlines()[0]
    facts["home refetch held"] = g
    checks["refetch: a read on its way while ✓ is tapped → the ✓ stays"] = \
        g.get("held") == 1 and g.get("done", 0) >= 1 and g.get("open") == 0
    checks["refetch: back to the tab, the read fails → the home stays, no error page"] = \
        g.get("kept") is True and not errors
    ctx.close()


def workfile_fixture() -> dict:
    """The demo evening, made worth testing: open tasks in every phase, people
    with phones on its slots, a חבורות round with rooms — and one row with a
    «javascript:» link that must never become a link."""
    wf = json.loads((WEB / "src/demo_workfile.json").read_text(encoding="utf-8"))
    wf["viewer"] = "trainee"
    for t in wf["tasks"]:
        t["status"] = "TO DO"
    slots = [l for l in wf["lessons"] if not l["is_break"]]
    slots[0]["people"] = [{"id": 501, "name": "מועמד/ת א", "status": "📩 נשלחה פנייה", "phone": "050-111-2222",
                           "room": None, "source_url": None}]
    slots[0]["source_url"] = "javascript:alert(1)"
    rounds = [l for l in slots if "חבורות" in (l.get("lesson_role") or "")]
    if rounds:
        rounds[0]["people"] = [{"id": 502, "name": "מעביר/ה א", "status": None, "phone": None,
                                "room": "כיתת שבייד", "source_url": "https://example.org/sheet"}]
    return wf


def wf_page(browser, base: str, mock: MockSupabase, width: int, mid: int):
    ctx = browser.new_context(viewport={"width": width, "height": 900}, locale="he-IL")
    ctx.route(f"{MOCK}/**", mock)
    key = f"sb-{urlparse(MOCK).hostname.split('.')[0]}-auth-token"
    ctx.add_init_script(f"localStorage.setItem({json.dumps(key)}, {json.dumps(json.dumps(session()))})")
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: d.accept())            # «למחוק את המשימה…?» → yes
    page.goto(f"{base}/#/m/{mid}")
    return ctx, page, errors


def check_workfile(browser, demo_base: str, auth_base: str, shots: Path, checks: dict, facts: dict) -> None:
    demo_home = json.loads((WEB / "src/demo.json").read_text(encoding="utf-8"))
    wf = workfile_fixture()
    mid = wf["mishmar"]["id"]

    # the demo: a door from the home, four tabs, a local add
    for w in WIDTHS:
        ctx = browser.new_context(viewport={"width": w, "height": 900}, locale="he-IL")
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{demo_base}/?demo")
        page.get_by_role("link", name=re.compile(rf"#{mid:02d}")).first.click()
        k = f"workfile demo@{w}: "
        try:
            page.get_by_role("heading", name=re.compile(rf"משמר #{mid:02d}")).wait_for(timeout=5000)
            tabs = page.get_by_role("tab").all_inner_texts()
            page.fill("#new-task", "משימה מקומית")
            page.get_by_role("button", name="הוסף").click()
            added = page.get_by_text("משימה מקומית").count() > 0
            page.get_by_role("tab", name="הערב").click()
            times = page.locator("section[id^=slot-]").first.inner_text()
            overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            page.screenshot(path=str(shots / f"v2-workfile-demo-{w}.png"), full_page=True)
        except Exception as e:
            tabs, added, times, overflow = [], False, f"failed: {str(e).splitlines()[0]}", 1
        facts[f"workfile demo@{w}"] = {"tabs": tabs, "first_slot": times[:80]}
        checks[k + "the home's card opens it; four tabs; an add shows; slots with times"] = \
            tabs == ["המשימות", "הערב", "לוגיסטיקה", "משוב וסיכום"] and added \
            and bool(re.search(r"\d{2}:\d{2}–\d{2}:\d{2}", times))
        checks[k + "no sideways scroll, no page errors"] = overflow <= 0 and not errors
        ctx.close()

    # signed in: one read, and every write is exactly one call that says what it does
    for w in WIDTHS:
        mock = MockSupabase(rpc_body=demo_home, wf_body=wf)
        ctx, page, errors = wf_page(browser, auth_base, mock, w, mid)
        k = f"workfile@{w}: "
        f: dict = {}
        try:
            page.get_by_role("heading", name=re.compile(rf"משמר #{mid:02d}")).wait_for(timeout=5000)
            page.wait_for_timeout(800)
            f["reads"] = [c["body"] for c in mock.calls if c["path"] == "/rest/v1/rpc/v2_workfile"]
            # ✓ on the first open task of the open phase
            tid = int(page.locator("details[open] [data-task]").first.get_attribute("data-task"))
            page.locator(f"[data-task='{tid}'] button[aria-label^='סמן שבוצע']").click()
            page.wait_for_timeout(400)
            f["tick"] = [c["body"] for c in mock.calls if c["path"] == "/rest/v1/rpc/v2_set_task_status"]
            f["tid"] = tid
            # add
            page.fill("#new-task", "משימה מהבדיקה")
            page.select_option("select[aria-label='קטגוריה']", "קישוט")
            page.get_by_role("button", name="הוסף").click()
            page.locator("[data-task='9999']").wait_for(state="attached", timeout=5000)
            f["add"] = [c["body"] for c in mock.calls if c["path"] == "/rest/v1/rpc/v2_add_task"]
            # edit the ✓'d task: a new title, through the sheet
            row = page.locator("[data-task]").filter(has=page.locator("button[aria-label^='עריכה']")).first
            eid = int(row.get_attribute("data-task"))
            row.locator("button[aria-label^='עריכה']").click()
            sheet = page.get_by_role("dialog", name="עריכת משימה")
            sheet.locator("input").first.fill("כותרת שנערכה")
            sheet.get_by_role("button", name="💾 שמור").click()
            page.get_by_text("כותרת שנערכה").first.wait_for(timeout=5000)
            f["edit"] = [c["body"] for c in mock.calls if c["path"] == "/rest/v1/rpc/v2_edit_task"]
            f["eid"] = eid
            # delete the added one (the confirm is accepted by the page's dialog handler)
            page.locator("[data-task='9999'] button[aria-label^='מחיקה']").click()
            page.locator("[data-task='9999']").wait_for(state="detached", timeout=5000)
            f["delete"] = [c["body"] for c in mock.calls if c["path"] == "/rest/v1/rpc/v2_delete_task"]
            # what was done is split by phase too, like the open board
            done_box = page.locator("details", has=page.locator("summary", has_text="בוצעו"))
            done_box.locator("summary").click()
            f["done_groups"] = [t.strip() for t in done_box.locator("p.mb-1\\.5").all_inner_texts()]
            f["done_rows"] = done_box.locator("[data-task]").count()
            # the evening: a phone to tap, and no link made of a «javascript:» URL
            page.get_by_role("tab", name="הערב").click()
            f["tel"] = page.locator("a[href^='tel:']").evaluate_all("els => els.map(e => e.getAttribute('href'))")
            f["js_links"] = page.locator("a[href^='javascript']").count()
            f["https_links"] = page.locator("a[href^='https://example.org']").count()
            f["overflowX"] = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            page.screenshot(path=str(shots / f"v2-workfile-evening-{w}.png"), full_page=True)
        except Exception as e:
            f["failed_at"] = str(e).splitlines()[0]
        facts[f"workfile@{w}"] = f
        checks[k + "exactly one v2_workfile, for that evening"] = f.get("reads") == [{"p_mishmar_id": mid}]
        checks[k + "✓ → one v2_set_task_status for that task"] = \
            f.get("tick") == [{"p_task_id": f.get("tid"), "p_status": "DONE"}]
        checks[k + "add → one v2_add_task (text, category), the card appears"] = f.get("add") == [
            {"p_mishmar_id": mid, "p_text": "משימה מהבדיקה", "p_category": "קישוט"}]
        checks[k + "edit → one v2_edit_task with the new title, shown"] = bool(f.get("edit")) and len(f["edit"]) == 1 \
            and f["edit"][0].get("p_task_id") == f.get("eid") and f["edit"][0].get("p_text") == "כותרת שנערכה"
        checks[k + "delete → confirmed, one v2_delete_task, the card gone"] = f.get("delete") == [{"p_task_id": 9999}]
        phase_names = ("נושא", "מרצים ותוכן", "לוגיסטיקה", "יום המשמר עצמו", "אחרי הערב")
        checks[k + "«בוצעו» is split by phase, every done task under one heading"] = \
            bool(f.get("done_groups")) and f.get("done_rows", 0) >= 1 \
            and all(any(n in g for n in phase_names) for g in f["done_groups"])
        checks[k + "a phone is a tel: link; a «javascript:» URL never a link"] = \
            f.get("tel") == ["tel:0501112222"] and f.get("js_links") == 0 and f.get("https_links", 0) >= 1
        checks[k + "no sideways scroll, no page errors"] = f.get("overflowX", 1) <= 0 and not errors
        ctx.close()

    # the instructor: the same editors as the pair, a ✓ saved (in the
    # instructor's name — the database's business), the note says so; and
    # coming back to the tab reads the evening again
    seen = dict(wf, viewer="instructor")
    mock = MockSupabase(rpc_body={"status": "instructor", "me": {"id": 100, "name": "מדריך/ה לדוגמה"},
                                  "trainees": [], "mishmarim": []}, wf_body=seen)
    ctx, page, errors = wf_page(browser, auth_base, mock, 390, mid)
    try:
        page.get_by_role("heading", name=re.compile(rf"משמר #{mid:02d}")).wait_for(timeout=5000)
        g = page.evaluate("""() => ({
          add: !!document.querySelector('#new-task'),
          edits: document.querySelectorAll('button[aria-label^="עריכה"], button[aria-label^="מחיקה"]').length,
          live: [...document.querySelectorAll('button[aria-label^="סמן שבוצע"]')].filter(b => !b.disabled).length,
          note: document.body.innerText.includes('השינויים נשמרים בשמך'),
        })""")
        tid = int(page.locator("details[open] [data-task]").first.get_attribute("data-task"))
        page.locator(f"[data-task='{tid}'] button[aria-label^='סמן שבוצע']").click()
        page.wait_for_timeout(400)
        g["tick"] = [c["body"] for c in mock.calls if c["path"] == "/rest/v1/rpc/v2_set_task_status"]
        g["tid"] = tid
        before = mock.count("/rest/v1/rpc/v2_workfile")
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_timeout(600)
        g["reads"] = (before, mock.count("/rest/v1/rpc/v2_workfile"))
        page.screenshot(path=str(shots / "v2-workfile-instructor-390.png"), full_page=True)
    except Exception as e:
        g = {"failed_at": str(e).splitlines()[0]}
    facts["workfile instructor"] = g
    checks["workfile instructor: every editor, says the changes are saved in their name; ✓ → one save"] = \
        g.get("add") is True and g.get("edits", 0) > 0 and g.get("live", 0) > 0 and g.get("note") is True \
        and g.get("tick") == [{"p_task_id": g.get("tid"), "p_status": "DONE"}] and not errors
    checks["workfile refetch: back to the tab → one more v2_workfile"] = g.get("reads") == (1, 2)
    ctx.close()

    # a read of the evening on its way while a ✓ is tapped: the ✓ stays; a read
    # that fails behind the workfile leaves it on the screen
    hold = Holding(MockSupabase(rpc_body={"status": "instructor", "me": {"id": 100, "name": "מדריך/ה לדוגמה"},
                                          "trainees": [], "mishmarim": []}, wf_body=seen))
    ctx, page, errors = wf_page(browser, auth_base, hold, 390, mid)
    h: dict = {}
    try:
        page.get_by_role("heading", name=re.compile(rf"משמר #{mid:02d}")).wait_for(timeout=5000)
        hold.paths = {"/rest/v1/rpc/v2_workfile"}
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_timeout(300)
        h["held"] = len(hold.held)
        tid = int(page.locator("details[open] [data-task]").first.get_attribute("data-task"))
        page.locator(f"[data-task='{tid}'] button[aria-label^='סמן שבוצע']").click()
        page.wait_for_timeout(400)
        hold.release()
        page.wait_for_timeout(600)
        h["done"] = page.locator(f"[data-task='{tid}'] button[aria-label^='החזר לתהליך']").count()
        h["open"] = page.locator(f"[data-task='{tid}'] button[aria-label^='סמן שבוצע']").count()
        hold.fail = {"/rest/v1/rpc/v2_workfile"}
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_timeout(600)
        h["kept"] = page.get_by_role("heading", name=re.compile(rf"משמר #{mid:02d}")).count() == 1 \
            and "משהו השתבש" not in page.locator("body").inner_text()
    except Exception as e:
        h["failed_at"] = str(e).splitlines()[0]
    facts["workfile refetch held"] = h
    checks["workfile refetch: a read on its way while ✓ is tapped → the ✓ stays"] = \
        h.get("held") == 1 and h.get("done", 0) >= 1 and h.get("open") == 0
    checks["workfile refetch: the read fails → the workfile stays, no error page"] = \
        h.get("kept") is True and not errors
    ctx.close()


STRUCTURE_DOORS = ("v2_set_topic", "v2_add_slot", "v2_save_slot", "v2_delete_slot", "v2_reopen_slot",
                   "v2_add_person", "v2_edit_person", "v2_set_person_status", "v2_remove_person")
# stage 2ג's doors answer the same way: {status, workfile, result}
AFTER_DOORS = ("v2_add_logistics", "v2_set_logistics_done", "v2_delete_logistics", "v2_set_invitation",
               "v2_add_feedback", "v2_add_budget", "v2_delete_budget")
# stage 3 of leaving Streamlit: «⚠️ איפוס המשמר» answers the same way
RESET_DOOR = "v2_reset_evening"
# dm.DEADLINE_OFFSETS_DAYS as model.ts has it
DEADLINE_OFFSETS = {k: int(v) for k, v in re.findall(r'"([^"]+)": (-?\d+)', re.search(
    r"DEADLINE_OFFSETS: Record<string, number> = \{(.*?)\};", (WEB / "src/model.ts").read_text(encoding="utf-8"),
    re.S).group(1))}
# dm.DEFAULT_TASK_TEMPLATE as the site's demo has it (model.ts TASK_TEMPLATE;
# test_v2_structure.py holds that copy to dm's)
TEMPLATE = [tuple(m) for m in re.findall(r'\["([^"]+)", "([^"]+)"\]', re.search(
    r"TASK_TEMPLATE: \[string, string\]\[\] = \[(.*?)\];", (WEB / "src/model.ts").read_text(encoding="utf-8"),
    re.S).group(1))]
CLOSED = "✅ סגור"


class StructureMock(MockSupabase):
    """The workfile's mock, now also answering the nine structure doors the
    way v2.sql does — {status, workfile, result}, the workfile being the
    evening after the change. What a door WRITES is test_v2_structure.py's
    business; here the question is whether the screen sends the right call
    and draws the answer. `refuse` makes a door say no; `fail` makes it 500."""

    def __init__(self, wf: dict, **kw):
        super().__init__(wf_body=wf, **kw)
        self.wf = json.loads(json.dumps(wf))
        self.refuse: dict[str, str] = {}
        self.fail = False
        self.next_id = 7000

    def _id(self) -> int:
        self.next_id += 1
        return self.next_id

    def _lesson(self, lid):
        return next((l for l in self.wf["lessons"] if l["id"] == lid), None)

    def _person(self, pid):
        for l in self.wf["lessons"]:
            for p in l["people"]:
                if p["id"] == pid:
                    return l, p
        return None, None

    def _apply(self, door: str, b: dict) -> dict:
        wf, result = self.wf, {}
        if door == "v2_set_topic" or (door == "v2_add_slot" and b["p_kind"] == "skeleton"):
            if door == "v2_set_topic":
                wf["mishmar"]["topic"] = b["p_topic"].strip()
            if not wf["lessons"]:
                for n, (brk, mins, role) in enumerate([(False, 75, None), (True, 30, None), (False, 75, None),
                                                       (True, 30, None), (False, 75, None), (True, 15, None),
                                                       (False, 60, "חבורות")], 1):
                    wf["lessons"].append({"id": self._id(), "slot_order": n, "start_time": None,
                                          "duration_minutes": mins, "is_break": brk, "title": None,
                                          "description": None, "lesson_role": role, "format": None,
                                          "speaker_name": None, "source_url": None, "people": []})
        elif door == "v2_add_slot":
            k = b["p_kind"]
            wf["lessons"].append({"id": self._id(), "slot_order": len(wf["lessons"]) + 1, "start_time": "02:00",
                                  "duration_minutes": 15 if k == "break" else 60, "is_break": k == "break",
                                  "title": None, "description": None,
                                  "lesson_role": "חבורות" if k == "chavurot" else None, "format": None,
                                  "speaker_name": None, "source_url": None, "people": []})
        elif door == "v2_save_slot":
            l = self._lesson(b["p_lesson_id"])
            l["duration_minutes"] = b["p_duration"]
            if not l["is_break"]:
                l.update(title=b["p_title"], lesson_role=b["p_role"], format=b["p_format"],
                         description=b["p_description"], source_url=b["p_source_url"] or None)
        elif door == "v2_delete_slot":
            wf["lessons"] = [l for l in wf["lessons"] if l["id"] != b["p_lesson_id"]]
        elif door == "v2_reopen_slot":
            self._lesson(b["p_lesson_id"])["speaker_name"] = None
        elif door == "v2_add_person":
            l = self._lesson(b["p_lesson_id"])
            p = {"id": self._id(), "name": b["p_name"], "status": "⬜ לא פנינו", "phone": b["p_phone"] or None,
                 "room": b["p_room"] or None, "source_url": None}
            l["people"].append(p)
            result["person"] = p["id"]
            if b["p_close"]:
                result.update(closed=p["name"], removed=[x["name"] for x in l["people"] if x is not p], logged=True)
                l["people"], l["speaker_name"] = [dict(p, status=CLOSED)], p["name"]
        elif door == "v2_edit_person":
            _, p = self._person(b["p_person_id"])
            for k in ("phone", "room", "source_url"):
                if b[f"p_{k}"] is not None:
                    p[k] = b[f"p_{k}"] or None
        elif door == "v2_set_person_status":
            l, p = self._person(b["p_person_id"])
            if b["p_status"] == CLOSED and "פאנל" not in (l.get("format") or ""):
                result.update(closed=p["name"], removed=[x["name"] for x in l["people"] if x is not p], logged=True)
                l["people"], l["speaker_name"] = [dict(p, status=CLOSED)], p["name"]
            else:
                p["status"] = b["p_status"]
                result["logged"] = True
        elif door == "v2_remove_person":
            l, p = self._person(b["p_person_id"])
            l["people"] = [x for x in l["people"] if x is not p]
            result["removed"] = p["name"]
        elif door == "v2_add_logistics":
            result["id"] = self._id()
            wf["logistics"].append({"id": result["id"], "kind": "כיבוד", "label": b["p_label"].strip(),
                                    "detail": None, "done": False})
        elif door == "v2_set_logistics_done":
            next(i for i in wf["logistics"] if i["id"] == b["p_item_id"])["done"] = b["p_done"]
        elif door == "v2_delete_logistics":
            wf["logistics"] = [i for i in wf["logistics"] if i["id"] != b["p_item_id"]]
        elif door == "v2_set_invitation":
            wf["mishmar"]["invitation_url"] = b["p_url"].strip() or None
        elif door == "v2_add_feedback":
            slots = [l for l in wf["lessons"] if not l["is_break"]]
            mine = {f["lesson_title"] for f in wf["feedback"] if f["mine"]}
            n = 0
            for e in b["p_entries"]:
                i, l = next((i, l) for i, l in enumerate(slots, 1) if l["id"] == e["lesson_id"])
                name = (l.get("title") or "").strip() or ("חבורות" if "חבורות" in (l.get("lesson_role") or "")
                                                          else f"שיעור {i}")
                if e["rating"] is None or name in mine:
                    continue
                wf["feedback"].append({"id": self._id(), "lesson_id": l["id"], "lesson_title": name,
                                       "speaker_name": l.get("speaker_name"), "rating": e["rating"],
                                       "what_worked": e["what_worked"], "what_didnt": None, "mine": True})
                n += 1
            if not n:
                return {"status": "nothing"}
            for t in wf["tasks"]:
                if "משוב" in t["task_description"]:
                    t["status"] = "DONE"
            result["saved"] = n
        elif door == "v2_add_budget":
            for ln in b["p_lines"]:
                if ln["expense_type"] == "מרצה" or ln["actual_cost"] > 0:
                    wf["budget"].append({"id": self._id(), "expense_type": ln["expense_type"],
                                         "description": ln["description"].strip() if ln["expense_type"] == "מרצה"
                                         else ln["expense_type"], "actual_cost": ln["actual_cost"]})
                    result["saved"] = result.get("saved", 0) + 1
        elif door == "v2_delete_budget":
            wf["budget"] = [x for x in wf["budget"] if x["id"] != b["p_line_id"]]
        elif door == RESET_DOOR:
            result = {"lessons": len(wf["lessons"]), "tasks": len(wf["tasks"]), "budget": len(wf.get("budget", [])),
                      "feedback": len(wf.get("feedback", [])), "logistics": len(wf.get("logistics", [])),
                      "tasks_restored": len(TEMPLATE)}
            wf["lessons"], wf["logistics"], wf["feedback"], wf["budget"] = [], [], [], []
            wf["mishmar"]["topic"] = wf["mishmar"]["invitation_url"] = None
            wf["tasks"] = [{"id": self._id(), "mishmar_id": wf["mishmar"]["id"], "task_description": d,
                            "status": "TO DO", "category": c, "due_date": None, "details": None, "lesson_id": None}
                           for c, d in TEMPLATE]
        wf["mishmar"]["budget_used"] = sum(x["actual_cost"] for x in wf.get("budget", []))
        result["sync"] = {"created": 0, "removed": 0, "adopted": 0, "completed": 0, "renamed": 0}
        return {"status": "ok", "workfile": json.loads(json.dumps(wf)), "result": result}

    def __call__(self, route, request):
        u = urlparse(request.url)
        door = u.path.rsplit("/", 1)[-1]
        if u.path.startswith("/rest/v1/rpc/") and door in STRUCTURE_DOORS + AFTER_DOORS + (RESET_DOOR,):
            body = json.loads(request.post_data or "{}")
            self.calls.append({"path": u.path, "body": body})
            if self.fail:
                return route.fulfill(status=500, content_type="application/json",
                                     body=json.dumps({"code": "XX000", "message": "boom"}))
            answer = {"status": self.refuse[door]} if door in self.refuse else self._apply(door, body)
            return route.fulfill(status=200, content_type="application/json",
                                 body=json.dumps(answer, ensure_ascii=False))
        if u.path == "/rest/v1/rpc/v2_workfile":
            self.wf_body = self.wf                      # a reload reads what was written
        return super().__call__(route, request)

    def sent(self, door: str) -> list:
        return [c["body"] for c in self.calls if c["path"] == f"/rest/v1/rpc/{door}"]


def check_structure(browser, demo_base: str, auth_base: str, shots: Path, checks: dict, facts: dict) -> None:
    """Stage 2ב: every editor of the evening sends ONE call with what it says,
    and draws the evening the answer carries; a refusal and a failure say so
    and change nothing; the instructor sees no editor; the demo changes the
    screen and sends nothing."""
    demo_home = json.loads((WEB / "src/demo.json").read_text(encoding="utf-8"))
    base_wf = workfile_fixture()
    mid = base_wf["mishmar"]["id"]
    slot0 = next(l for l in base_wf["lessons"] if not l["is_break"])
    rnd = next(l for l in base_wf["lessons"] if "חבורות" in (l.get("lesson_role") or ""))

    for w in WIDTHS:
        mock = StructureMock(base_wf, rpc_body=demo_home)
        ctx, page, errors = wf_page(browser, auth_base, mock, w, mid)
        k = f"structure@{w}: "
        f: dict = {}
        notice = page.get_by_role("status")
        alert = page.get_by_role("alert")
        try:
            page.get_by_role("heading", name=re.compile(rf"משמר #{mid:02d}")).wait_for(timeout=5000)
            page.get_by_role("tab", name="הערב").click()
            card = page.locator(f"#slot-{slot0['id']}")
            # a candidate
            form = page.locator(f"[data-add='{slot0['id']}']")
            form.get_by_label("שם מרצה אפשרי").fill("מועמד/ת ב")
            form.get_by_label("טלפון").fill("052-333-4444")
            form.get_by_role("button", name="➕ מועמד").click()
            card.get_by_text("מועמד/ת ב").first.wait_for(timeout=5000)
            f["add"] = mock.sent("v2_add_person")
            f["notice"] = notice.inner_text(timeout=3000)
            new_id = f["new_id"] = mock.next_id
            # its status, its phone
            card.get_by_label("סטטוס: מועמד/ת ב").select_option("📩 נשלחה פנייה")
            page.wait_for_timeout(400)
            f["status"] = mock.sent("v2_set_person_status")
            card.get_by_role("button", name="עריכת טלפון: מועמד/ת ב").click()
            card.get_by_label("טלפון: מועמד/ת ב").fill("053-1")
            card.get_by_role("button", name="💾").click()
            card.locator("a[href='tel:0531']").wait_for(timeout=5000)
            f["phone"] = mock.sent("v2_edit_person")
            # close the first — the other goes (the confirm is accepted)
            card.get_by_role("button", name="סגירה: מועמד/ת א").click()
            card.get_by_role("button", name="🔄 החלפה").wait_for(timeout=5000)
            f["close"] = mock.sent("v2_set_person_status")[1:]
            f["closed_view"] = card.inner_text()
            card.get_by_role("button", name="🔄 החלפה").click()
            card.get_by_role("button", name="סגירה: מועמד/ת א").wait_for(timeout=5000)
            f["reopen"] = mock.sent("v2_reopen_slot")
            card.get_by_role("button", name="הסרה: מועמד/ת א").click()
            card.get_by_text("מועמד/ת א").first.wait_for(state="detached", timeout=5000)
            f["remove"] = mock.sent("v2_remove_person")
            # the slot's editor: a title, and it becomes a panel
            card.get_by_role("button", name="עריכת המקטע: שיעור 1").click()
            sheet = page.get_by_role("dialog", name="עריכת מקטע")
            sheet.get_by_label("כותרת").fill("פתיחה מהבדיקה")
            sheet.get_by_label("פורמט").select_option("פאנל")
            sheet.get_by_label("📎 קישור לדף מקורות").fill("javascript:alert(1)")
            f["bad_link_blocked"] = sheet.get_by_role("button", name="💾 שמירה").is_disabled()
            sheet.get_by_label("📎 קישור לדף מקורות").fill("https://example.org/sheet-1")
            sheet.get_by_role("button", name="💾 שמירה").click()
            card.get_by_text("פתיחה מהבדיקה").wait_for(timeout=5000)
            f["save"] = mock.sent("v2_save_slot")
            f["panel_form"] = card.get_by_role("button", name="➕ לפאנל").count()
            # a break: added at the end, its length, then gone
            breaks = page.locator("[data-break]").count()
            page.get_by_role("button", name="➕ הפסקה").click()
            page.wait_for_function(f"document.querySelectorAll('[data-break]').length > {breaks}", timeout=5000)
            brk = f["brk"] = mock.next_id
            f["add_break"] = mock.sent("v2_add_slot")
            page.locator(f"[data-break='{brk}'] select").select_option("20")
            page.wait_for_timeout(400)
            f["break_len"] = [c for c in mock.sent("v2_save_slot") if c["p_lesson_id"] == brk]
            page.locator(f"[data-break='{brk}'] button[aria-label='מחיקת ההפסקה']").click()
            page.locator(f"[data-break='{brk}']").wait_for(state="detached", timeout=5000)
            f["del_break"] = mock.sent("v2_delete_slot")
            # חבורות: a room, a presenter with a room
            rcard = page.locator(f"#slot-{rnd['id']}")
            rcard.get_by_label("חלל: מעביר/ה א").select_option("ספריית שבייד")
            page.wait_for_timeout(400)
            f["room"] = [c for c in mock.sent("v2_edit_person") if c["p_room"] is not None]
            rform = page.locator(f"[data-add='{rnd['id']}']")
            rform.get_by_label("שם המעביר").fill("מעביר/ה ב")
            rform.get_by_label("חלל", exact=True).select_option("כיתת בית מדרש")
            rform.get_by_role("button", name="➕ מעביר").click()
            rcard.get_by_text("מעביר/ה ב").first.wait_for(timeout=5000)
            f["presenter"] = mock.sent("v2_add_person")[1:]
            page.screenshot(path=str(shots / f"v2-evening-edit-{w}.png"), full_page=True)
            # a refusal: said, nothing redrawn
            mock.refuse["v2_add_person"] = "too_many"
            before_people = page.locator("[data-person]").count()
            form.get_by_label("שם מרצה לפאנל").fill("אחד יותר מדי")
            form.get_by_role("button", name="➕ לפאנל").click()
            page.wait_for_function("() => document.querySelector('[role=alert]')?.textContent.includes('המקסימום')",
                                   timeout=5000)
            f["refused"] = alert.inner_text()
            f["refused_same"] = page.locator("[data-person]").count() == before_people
            # a failure: said
            mock.refuse.clear()
            mock.fail = True
            page.get_by_role("button", name="➕ שיעור").click()
            page.wait_for_function("() => document.querySelector('[role=alert]')?.textContent.includes('לא נשמר')",
                                   timeout=5000)
            f["failed"] = alert.inner_text()
            f["overflowX"] = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        except Exception as e:
            f["failed_at"] = str(e).splitlines()[0]
            page.screenshot(path=str(shots / f"v2-evening-edit-failed-{w}.png"), full_page=True)
        facts[f"structure@{w}"] = {key: v for key, v in f.items() if key != "closed_view"}
        checks[k + "a candidate → one v2_add_person (name, phone), drawn, said"] = f.get("add") == [{
            "p_lesson_id": slot0["id"], "p_name": "מועמד/ת ב", "p_phone": "052-333-4444", "p_room": "",
            "p_close": False}] and "נוסף כמועמד" in f.get("notice", "")
        checks[k + "a status → one v2_set_person_status"] = (f.get("status") or [None])[:1] == [
            {"p_person_id": f.get("new_id"), "p_status": "📩 נשלחה פנייה"}]
        checks[k + "a phone → one v2_edit_person (phone only), drawn as tel:"] = f.get("phone") == [
            {"p_person_id": f.get("new_id"), "p_phone": "053-1", "p_room": None, "p_source_url": None}]
        checks[k + "close → confirmed, one call with ✅, the closed view with «🔄 החלפה»"] = \
            f.get("close") == [{"p_person_id": 501, "p_status": CLOSED}] and "✅ סגור" in f.get("closed_view", "")
        checks[k + "reopen / remove → one call each, drawn"] = f.get("reopen") == [{"p_lesson_id": slot0["id"]}] \
            and f.get("remove") == [{"p_person_id": 501}]
        checks[k + "the slot's editor → one v2_save_slot with every field; a javascript: link blocked; "
                   "a panel's form drawn"] = f.get("bad_link_blocked") is True and f.get("save") == [{
            "p_lesson_id": slot0["id"], "p_title": "פתיחה מהבדיקה", "p_duration": slot0["duration_minutes"],
            "p_role": "", "p_format": "פאנל", "p_description": "", "p_source_url": "https://example.org/sheet-1"}] \
            and f.get("panel_form") == 1
        checks[k + "a break: added, its length, deleted — one call each"] = \
            f.get("add_break") == [{"p_mishmar_id": mid, "p_kind": "break"}] \
            and len(f.get("break_len", [])) == 1 and f["break_len"][0]["p_duration"] == 20 \
            and f.get("del_break") == [{"p_lesson_id": f.get("brk")}]
        checks[k + "חבורות: a room → one v2_edit_person (room only); a presenter with a room"] = \
            f.get("room") == [{"p_person_id": 502, "p_phone": None, "p_room": "ספריית שבייד", "p_source_url": None}] \
            and f.get("presenter") == [{"p_lesson_id": rnd["id"], "p_name": "מעביר/ה ב", "p_phone": "",
                                        "p_room": "כיתת בית מדרש", "p_close": False}]
        checks[k + "a refusal is said, and nothing redrawn"] = "המקסימום" in f.get("refused", "") \
            and f.get("refused_same") is True
        checks[k + "a failed call is said"] = "לא נשמר" in f.get("failed", "")
        checks[k + "no sideways scroll, no page errors"] = f.get("overflowX", 1) <= 0 and not errors
        ctx.close()

    # an evening with no topic: the first step closes it; then ✏️ renames it
    blank = json.loads(json.dumps(base_wf))
    blank["mishmar"]["topic"], blank["lessons"] = None, []
    mock = StructureMock(blank, rpc_body=demo_home)
    ctx, page, errors = wf_page(browser, auth_base, mock, 390, mid)
    g: dict = {}
    try:
        page.locator("#topic-new").fill("נושא מהבדיקה")
        page.get_by_role("button", name="🎯 סגירת הנושא").click()
        page.get_by_role("button", name="עריכת הנושא").wait_for(timeout=5000)
        g["close"] = mock.sent("v2_set_topic")
        page.get_by_role("tab", name="הערב").click()
        g["slots"] = page.locator("section[id^=slot-]").count()
        page.get_by_role("button", name="עריכת הנושא").click()
        page.get_by_label("שם הנושא").fill("נושא שני")
        page.get_by_role("button", name="💾 שמירה").click()
        page.get_by_text("נושא שני").wait_for(timeout=5000)
        g["rename"] = mock.sent("v2_set_topic")[1:]
        page.screenshot(path=str(shots / "v2-topic-390.png"), full_page=True)
    except Exception as e:
        g["failed_at"] = str(e).splitlines()[0]
    facts["structure topic"] = g
    checks["structure topic: closed → one v2_set_topic, the skeleton drawn; ✏️ → one more"] = \
        g.get("close") == [{"p_mishmar_id": mid, "p_topic": "נושא מהבדיקה"}] and g.get("slots") == 4 \
        and g.get("rename") == [{"p_mishmar_id": mid, "p_topic": "נושא שני"}] and not errors
    ctx.close()

    # a topic and no structure: «✨ יצירת שלד הערב»
    bare = dict(json.loads(json.dumps(base_wf)), lessons=[])
    mock = StructureMock(bare, rpc_body=demo_home)
    ctx, page, errors = wf_page(browser, auth_base, mock, 390, mid)
    try:
        page.get_by_role("tab", name="הערב").click()
        page.get_by_role("button", name=re.compile("יצירת שלד הערב")).click()
        page.locator("section[id^=slot-]").first.wait_for(timeout=5000)
        built = mock.sent("v2_add_slot")
    except Exception as e:
        built = [str(e).splitlines()[0]]
    checks["structure skeleton: one v2_add_slot(skeleton), the slots drawn"] = \
        built == [{"p_mishmar_id": mid, "p_kind": "skeleton"}] and not errors
    ctx.close()

    # the instructor: the same evening, the pair's editors (what a door then
    # writes, in whose name, is test_v2_structure.py's business)
    mock = StructureMock(dict(base_wf, viewer="instructor"),
                         rpc_body={"status": "instructor", "me": {"id": 100, "name": "מדריך/ה לדוגמה"},
                                   "trainees": [], "mishmarim": []})
    ctx, page, errors = wf_page(browser, auth_base, mock, 390, mid)
    try:
        page.get_by_role("tab", name="הערב").click()
        page.locator("section[id^=slot-]").first.wait_for(timeout=5000)
        h = page.evaluate("""() => ({
          editors: document.querySelectorAll('[data-add], select, button[aria-label^="עריכת"], '
                   + 'button[aria-label^="סגירה"], button[aria-label^="הסרה"], button[aria-label="מחיקת ההפסקה"]').length,
          adds: [...document.querySelectorAll('button')].filter(b => b.textContent.startsWith('➕')).length,
          phones: document.querySelectorAll('a[href^="tel:"]').length,
        })""")
    except Exception as e:
        h = {"failed_at": str(e).splitlines()[0]}
    facts["structure instructor"] = h
    checks["structure instructor: phones shown, the pair's editors, nothing sent unasked"] = \
        h.get("editors", 0) > 0 and h.get("adds", 0) > 0 and h.get("phones", 0) >= 1 \
        and not any(c["path"].rsplit("/", 1)[-1] in STRUCTURE_DOORS for c in mock.calls) and not errors
    ctx.close()

    # the demo: the change on the screen, said, nothing sent anywhere
    for w in WIDTHS:
        ctx = browser.new_context(viewport={"width": w, "height": 900}, locale="he-IL")
        sent: list[str] = []
        ctx.on("request", lambda r: sent.append(r.url) if "/rpc/" in r.url else None)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())
        d: dict = {}
        try:
            page.goto(f"{demo_base}/?demo#/m/{mid}")
            page.get_by_role("tab", name="הערב").click()
            d["note"] = page.get_by_text("בהדגמה השינויים לא נשמרים").count()
            demo_slot = page.locator("section[id^=slot-]").first
            demo_form = demo_slot.locator("[data-add]")
            demo_form.get_by_label("שם מרצה אפשרי").fill("מועמד/ת בהדגמה")
            demo_form.get_by_role("button", name="➕ מועמד").click()
            demo_slot.get_by_text("מועמד/ת בהדגמה").wait_for(timeout=5000)
            demo_slot.get_by_role("button", name="סגירה: מועמד/ת בהדגמה").click()
            demo_slot.get_by_role("button", name="🔄 החלפה").wait_for(timeout=5000)
            d["closed_alone"] = demo_slot.locator("[data-person]").count() == 0 \
                and "מועמד/ת בהדגמה" in demo_slot.inner_text()
            first_times = page.locator("section[id^=slot-]").nth(1).inner_text()
            page.locator("[data-break] select").first.select_option("45")
            page.wait_for_timeout(300)
            d["reflowed"] = page.locator("section[id^=slot-]").nth(1).inner_text() != first_times
            d["overflowX"] = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            page.screenshot(path=str(shots / f"v2-evening-demo-{w}.png"), full_page=True)
        except Exception as e:
            d["failed_at"] = str(e).splitlines()[0]
        facts[f"structure demo@{w}"] = d
        checks[f"structure demo@{w}: says it saves nothing; add, close, a break's length — on the screen; "
               "no call sent"] = d.get("note") == 1 and d.get("closed_alone") is True and d.get("reflowed") is True \
            and not sent and d.get("overflowX", 1) <= 0 and not errors
        ctx.close()


TOOLS = "/functions/v1/v2-tools"


class UploadMock(StructureMock):
    """…and the v2-tools Edge Function: it reads the multipart form the browser
    sends and answers like handler.ts — {status, url, path}. What the function
    itself checks is test_v2_tools.py's; here: one call per file picked, with
    the right fields, and the link saved through the right door."""

    def __init__(self, wf: dict, **kw):
        super().__init__(wf, **kw)
        self.tool_refuse: str | None = None
        self.tool_fail = False

    def __call__(self, route, request):
        if urlparse(request.url).path != TOOLS:
            return super().__call__(route, request)
        from email.parser import BytesParser
        from email.policy import default
        raw = request.post_data_buffer or b""
        msg = BytesParser(policy=default).parsebytes(
            b"Content-Type: " + request.headers.get("content-type", "").encode() + b"\r\n\r\n" + raw)
        fields: dict = {}
        for part in msg.iter_parts():
            name = part.get_param("name", header="content-disposition")
            data = part.get_payload(decode=True) or b""
            fields[name] = {"size": len(data)} if part.get_filename() is not None else data.decode()
        self.calls.append({"path": TOOLS, "auth": request.headers.get("authorization"), "body": fields})
        if self.tool_fail:
            return route.fulfill(status=500, content_type="application/json", body='{"status":"boom"}')
        if self.tool_refuse:
            answer = {"status": self.tool_refuse}
        else:
            path = f"mishmar-{int(fields.get('mishmar', 0)):02d}/{fields.get('target')}-{fields.get('id')}-0a1b2c3d-sheet.pdf"
            answer = {"status": "ok", "path": path, "url": f"{MOCK}/storage/v1/object/public/sources/{path}"}
        return route.fulfill(status=200, content_type="application/json", body=json.dumps(answer))


def check_upload(browser, demo_base: str, auth_base: str, shots: Path, checks: dict, facts: dict) -> None:
    """A source sheet as a file: the slot's editor and a presenter of חבורות
    each send ONE call to v2-tools with the file and what it is for, then save
    the link through the door they already use; a file that cannot be a sheet
    never leaves the phone; a refusal and a failure say so and save nothing;
    the instructor gets no upload at all; the demo says it uploads nowhere."""
    demo_home = json.loads((WEB / "src/demo.json").read_text(encoding="utf-8"))
    base_wf = workfile_fixture()
    mid = base_wf["mishmar"]["id"]
    slot0 = next(l for l in base_wf["lessons"] if not l["is_break"])
    pdf = {"name": "דף מקורות.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-1.4 a sheet"}
    tool_url = lambda target, i: f"{MOCK}/storage/v1/object/public/sources/mishmar-{mid:02d}/{target}-{i}-0a1b2c3d-sheet.pdf"

    for w in WIDTHS:
        mock = UploadMock(base_wf, rpc_body=demo_home)
        ctx, page, errors = wf_page(browser, auth_base, mock, w, mid)
        k = f"upload@{w}: "
        f: dict = {}
        alert = page.get_by_role("alert")
        tools = lambda: [c for c in mock.calls if c["path"] == TOOLS]
        try:
            page.get_by_role("heading", name=re.compile(rf"משמר #{mid:02d}")).wait_for(timeout=5000)
            page.get_by_role("tab", name="הערב").click()
            card = page.locator(f"#slot-{slot0['id']}")
            # the slot's editor: the file → the link field, saved with 💾
            card.get_by_role("button", name="עריכת המקטע: שיעור 1").click()
            sheet = page.get_by_role("dialog", name="עריכת מקטע")
            sheet.locator(f"[data-upload='lesson-{slot0['id']}']").set_input_files(pdf)
            sheet.get_by_text("הועלה —").wait_for(timeout=5000)
            f["slot_call"] = [c["body"] for c in tools()]
            f["slot_auth"] = tools()[0]["auth"] if tools() else None
            f["field"] = sheet.get_by_label("📎 קישור לדף מקורות").input_value()
            f["saved_before"] = len(mock.sent("v2_save_slot"))
            page.screenshot(path=str(shots / f"v2-upload-sheet-{w}.png"))
            sheet.get_by_role("button", name="💾 שמירה").click()
            sheet.wait_for(state="detached", timeout=5000)
            f["slot_save"] = [c["p_source_url"] for c in mock.sent("v2_save_slot")]
            # a presenter: the file → saved at once, through v2_edit_person
            page.locator("[data-upload='presenter-502']").set_input_files(
                {"name": "Rav Cohen.png", "mimeType": "image/png", "buffer": b"\x89PNG\r\n\x1a\n"})
            page.wait_for_function("() => document.querySelector('[role=status]')?.textContent.includes('דף המקורות נשמר')",
                                   timeout=5000)
            f["presenter_call"] = [c["body"] for c in tools()][1:]
            f["presenter_save"] = mock.sent("v2_edit_person")
            # not a sheet / too big: said, and nothing sent
            before = len(tools())
            page.locator("[data-upload='presenter-502']").set_input_files(
                {"name": "setup.exe", "mimeType": "application/octet-stream", "buffer": b"MZ"})
            page.wait_for_function("() => document.querySelector('[role=alert]')?.textContent.includes('אפשר להעלות PDF')",
                                   timeout=5000)
            page.locator("[data-upload='presenter-502']").set_input_files(
                {"name": "big.pdf", "mimeType": "application/pdf", "buffer": b"%" * (20 * 1024 * 1024 + 1)})
            page.wait_for_function("() => document.querySelector('[role=alert]')?.textContent.includes('גדול מדי')",
                                   timeout=5000)
            f["kept_local"] = len(tools()) == before
            # the function says no / fails: said, no door called
            saves = len(mock.sent("v2_edit_person"))
            mock.tool_refuse = "storage"
            page.locator("[data-upload='presenter-502']").set_input_files(pdf)
            page.wait_for_function("() => document.querySelector('[role=alert]')?.textContent.includes('האחסון')",
                                   timeout=5000)
            f["refused"] = alert.inner_text()
            mock.tool_refuse, mock.tool_fail = None, True
            page.locator("[data-upload='presenter-502']").set_input_files(pdf)
            page.wait_for_function("() => document.querySelector('[role=alert]')?.textContent.includes('הקובץ לא הועלה')",
                                   timeout=5000)
            f["failed"] = alert.inner_text()
            f["no_save_after"] = len(mock.sent("v2_edit_person")) == saves
            f["overflowX"] = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        except Exception as e:
            f["failed_at"] = str(e).splitlines()[0]
            page.screenshot(path=str(shots / f"v2-upload-failed-{w}.png"), full_page=True)
        facts[f"upload@{w}"] = f
        checks[k + "the slot's editor: one v2-tools call (the file, lesson, its id, the evening), as the user"] = \
            f.get("slot_call") == [{"action": "upload", "mishmar": str(mid), "target": "lesson",
                                    "id": str(slot0["id"]), "file": {"size": len(pdf["buffer"])}}] \
            and (f.get("slot_auth") or "").startswith("Bearer ")
        checks[k + "…its link fills the field, and is saved by 💾 through v2_save_slot — not before"] = \
            f.get("field") == tool_url("lesson", slot0["id"]) and f.get("saved_before") == 0 \
            and f.get("slot_save") == [tool_url("lesson", slot0["id"])]
        checks[k + "a presenter: one call (presenter, 502), saved at once through v2_edit_person"] = \
            f.get("presenter_call") == [{"action": "upload", "mishmar": str(mid), "target": "presenter", "id": "502",
                                         "file": {"size": 8}}] \
            and f.get("presenter_save") == [{"p_person_id": 502, "p_phone": None, "p_room": None,
                                             "p_source_url": tool_url("presenter", 502)}]
        checks[k + "not a sheet / over 20MB → said on the phone, nothing sent"] = f.get("kept_local") is True
        checks[k + "a refusal and a failure → said, no door called"] = "האחסון" in f.get("refused", "") \
            and "הקובץ לא הועלה" in f.get("failed", "") and f.get("no_save_after") is True
        checks[k + "no sideways scroll, no page errors"] = f.get("overflowX", 1) <= 0 and not errors
        ctx.close()

    # the instructor: the pair's uploads (the function lets the instructor in)
    mock = UploadMock(dict(base_wf, viewer="instructor"),
                      rpc_body={"status": "instructor", "me": {"id": 100, "name": "מדריך/ה לדוגמה"},
                                "trainees": [], "mishmarim": []})
    ctx, page, errors = wf_page(browser, auth_base, mock, 390, mid)
    try:
        page.get_by_role("tab", name="הערב").click()
        page.locator("section[id^=slot-]").first.wait_for(timeout=5000)
        h = {"inputs": page.locator("input[type=file]").count(), "buttons": page.get_by_text("📤").count()}
    except Exception as e:
        h = {"failed_at": str(e).splitlines()[0]}
    facts["upload instructor"] = h
    checks["upload instructor: the file inputs and upload buttons are there"] = h.get("inputs", 0) > 0 \
        and h.get("buttons", 0) > 0 and not errors
    ctx.close()

    # the demo: says it uploads nowhere, and does not
    ctx = browser.new_context(viewport={"width": 390, "height": 900}, locale="he-IL")
    sent: list[str] = []
    ctx.on("request", lambda r: sent.append(r.url) if "/functions/" in r.url or "/rpc/" in r.url else None)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    d: dict = {}
    try:
        page.goto(f"{demo_base}/?demo#/m/{mid}")
        page.get_by_role("tab", name="הערב").click()
        page.locator("section[id^=slot-]").first.get_by_role("button", name=re.compile("עריכת המקטע")).click()
        d["before"] = page.get_by_label("📎 קישור לדף מקורות").input_value()
        page.locator("[data-upload^='lesson-']").set_input_files(pdf)
        page.wait_for_function("() => document.querySelector('[role=status]')?.textContent.includes('בהדגמה הקובץ')",
                               timeout=5000)
        d["after"] = page.get_by_label("📎 קישור לדף מקורות").input_value()
    except Exception as e:
        d["failed_at"] = str(e).splitlines()[0]
    facts["upload demo"] = d
    checks["upload demo: says the file goes nowhere; nothing sent, the field unchanged"] = \
        "failed_at" not in d and d.get("before") == d.get("after") and not sent and not errors
    ctx.close()


def check_after(browser, demo_base: str, auth_base: str, shots: Path, checks: dict, facts: dict) -> None:
    """Stage 2ג: the refreshments list, the invitation, feedback and the budget
    — each editor sends ONE call saying what it says and draws the evening the
    answer carries; a poster that is not an image never leaves the phone; the
    feedback waits for the evening's day; the instructor gets none of it; the
    demo changes the screen and sends nothing."""
    demo_home = json.loads((WEB / "src/demo.json").read_text(encoding="utf-8"))
    base_wf = workfile_fixture()
    mid = base_wf["mishmar"]["id"]
    base_wf["mishmar"]["gregorian_date"] = "1.10.2026"          # the evening has happened
    slots = [l for l in base_wf["lessons"] if not l["is_break"]]
    plain = [l for l in slots if "חבורות" not in (l.get("lesson_role") or "")]
    plain[1]["speaker_name"] = "מרצה/ת ב"                       # someone to pay
    fb_task = next(t for t in base_wf["tasks"] if "משוב" in t["task_description"])
    png = {"name": "הזמנה.png", "mimeType": "image/png", "buffer": b"\x89PNG\r\n\x1a\n poster"}
    status_has = "() => document.querySelector('[role=status]')?.textContent.includes(%s)"
    alert_has = "() => document.querySelector('[role=alert]')?.textContent.includes(%s)"

    for w in WIDTHS:
        mock = UploadMock(base_wf, rpc_body=demo_home)
        ctx, page, errors = wf_page(browser, auth_base, mock, w, mid)
        k = f"after@{w}: "
        f: dict = {}
        try:
            page.get_by_role("heading", name=re.compile(rf"משמר #{mid:02d}")).wait_for(timeout=5000)
            f["tabs"] = page.get_by_role("tab").all_inner_texts()
            # ---- the refreshments
            page.get_by_role("tab", name="לוגיסטיקה").click()
            page.get_by_label("פריט לכיבוד").fill("  עוגות  ")
            page.get_by_role("button", name="➕ הוסף").click()
            page.wait_for_function(status_has % json.dumps("נוסף לרשימת הכיבוד"), timeout=5000)
            f["add"] = mock.sent("v2_add_logistics")
            item = mock.wf["logistics"][-1]["id"]
            row = page.locator(f"[data-logistics='{item}']")
            row.get_by_role("button", name="סמן שנקנה: עוגות").click()
            row.get_by_role("button", name="בטל סימון: עוגות").wait_for(timeout=5000)
            f["done"] = mock.sent("v2_set_logistics_done")
            f["struck"] = "line-through" in (row.locator("span").first.get_attribute("class") or "")
            row.get_by_role("button", name="הסרה: עוגות").click()
            row.wait_for(state="detached", timeout=5000)
            f["deleted"] = mock.sent("v2_delete_logistics")
            # ---- the invitation: an image only, uploaded then saved through its door
            before = len([c for c in mock.calls if c["path"] == TOOLS])
            page.locator(f"[data-upload='invitation-{mid}']").set_input_files(
                {"name": "הזמנה.pdf", "mimeType": "application/pdf", "buffer": b"%PDF"})
            page.wait_for_function(alert_has % json.dumps("ההזמנה היא תמונה"), timeout=5000)
            f["pdf_kept"] = len([c for c in mock.calls if c["path"] == TOOLS]) == before
            page.locator(f"[data-upload='invitation-{mid}']").set_input_files(png)
            page.wait_for_function(status_has % json.dumps("ההזמנה הועלתה"), timeout=5000)
            f["inv_call"] = [c["body"] for c in mock.calls if c["path"] == TOOLS]
            f["inv_save"] = mock.sent("v2_set_invitation")
            f["inv_img"] = page.get_by_role("img", name="ההזמנה למשמר").count()
            page.screenshot(path=str(shots / f"v2-logistics-{w}.png"), full_page=True)
            page.get_by_role("button", name="🗑 הסרת ההזמנה").click()
            page.wait_for_function(status_has % json.dumps("ההזמנה הוסרה"), timeout=5000)
            f["inv_cleared"] = mock.sent("v2_set_invitation")[-1]
            # ---- feedback
            page.get_by_role("tab", name="משוב וסיכום").click()
            form = page.get_by_role("form", name="משוב על הערב")
            submit = form.get_by_role("button", name="💾 שמור משוב על הערב")
            f["submit_off_before"] = submit.is_disabled()
            first = form.locator(f"[data-feedback-slot='{slots[0]['id']}']")
            first.get_by_role("radio", name="4 כוכבים").click()
            first.get_by_role("textbox").fill("עבד טוב")
            f["checked"] = first.get_by_role("radio", name="4 כוכבים").get_attribute("aria-checked")
            submit.click()
            page.wait_for_function(status_has % json.dumps("משימת המשוב נסגרה"), timeout=5000)
            f["fb"] = mock.sent("v2_add_feedback")
            f["sent_chip"] = form.locator(f"[data-feedback-slot='{slots[0]['id']}']").get_by_text("✅ כבר נשלח").count()
            f["fb_task"] = next(t["status"] for t in mock.wf["tasks"] if t["id"] == fb_task["id"])
            # ---- the budget
            budget = page.get_by_role("form", name="הוספה לתקציב")
            budget.get_by_label("תשלום למרצה/ת ב").fill("0")
            budget.get_by_label("כיבוד (₪)").fill("120")
            budget.get_by_role("button", name="💾 שמור סיכום תקציב").click()
            page.wait_for_function(status_has % json.dumps("נשמרו 2 שורות תקציב"), timeout=5000)
            f["bud"] = mock.sent("v2_add_budget")
            lines = page.get_by_role("list", name="שורות התקציב")
            f["lines"] = lines.locator("li").all_inner_texts()
            f["total"] = page.get_by_text("סה״כ הוצאות למשמר הזה").inner_text()
            f["paid_gone"] = budget.get_by_label("תשלום למרצה/ת ב").count()
            budget.get_by_label("הוצאות אחרות (₪)").fill("-5")
            f["negative"] = [budget.get_by_role("button", name="💾 שמור סיכום תקציב").is_disabled(),
                             budget.get_by_text("סכום צריך להיות 0 ₪ או יותר").count()]
            budget.get_by_label("הוצאות אחרות (₪)").fill("")
            food_line = mock.wf["budget"][-1]["id"]
            page.locator(f"[data-budget='{food_line}']").get_by_role("button").click()
            page.wait_for_function(status_has % json.dumps("נמחקה מהתקציב"), timeout=5000)
            f["bud_del"] = mock.sent("v2_delete_budget")
            f["total_after"] = page.get_by_text("סה״כ הוצאות למשמר הזה").inner_text()
            page.screenshot(path=str(shots / f"v2-after-{w}.png"), full_page=True)
            # ---- a door that says no: said, nothing redrawn
            mock.refuse["v2_add_logistics"] = "invalid_text"
            page.get_by_role("tab", name="לוגיסטיקה").click()
            page.get_by_label("פריט לכיבוד").fill("x")
            page.get_by_role("button", name="➕ הוסף").click()
            page.wait_for_function(alert_has % json.dumps("ריק או ארוך מדי"), timeout=5000)
            f["refused_kept"] = page.get_by_label("פריט לכיבוד").input_value()
            f["overflowX"] = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        except Exception as e:
            f["failed_at"] = str(e).splitlines()[0]
            page.screenshot(path=str(shots / f"v2-after-failed-{w}.png"), full_page=True)
        facts[f"after@{w}"] = f
        checks[k + "four tabs, «משוב וסיכום» the fourth"] = f.get("tabs") == ["המשימות", "הערב", "לוגיסטיקה", "משוב וסיכום"]
        checks[k + "a refreshments row: ONE v2_add_logistics (the label as typed), ✓ (struck) and 🗑, one call each"] = \
            f.get("add") == [{"p_mishmar_id": mid, "p_label": "  עוגות  "}] \
            and len(f.get("done", [])) == 1 and f["done"][0]["p_done"] is True and f.get("struck") is True \
            and len(f.get("deleted", [])) == 1
        checks[k + "the invitation: a pdf stays on the phone; a png → one v2-tools call (invitation, the evening), "
                   "then v2_set_invitation with its link; drawn; 🗑 clears it"] = \
            f.get("pdf_kept") is True and len(f.get("inv_call", [])) == 1 \
            and {kk: v for kk, v in f["inv_call"][0].items() if kk != "file"} == \
                {"action": "upload", "mishmar": str(mid), "target": "invitation", "id": str(mid)} \
            and len(f.get("inv_save", [])) >= 1 and f["inv_save"][0]["p_url"].startswith(f"{MOCK}/storage/") \
            and f.get("inv_img") == 1 and f.get("inv_cleared") == {"p_mishmar_id": mid, "p_url": ""}
        fb = (f.get("fb") or [{}])[0]
        checks[k + "feedback: the button waits for a star; ONE v2_add_feedback, every slot, the rated one with "
                   "its words; «✅ כבר נשלח», the feedback task closed"] = \
            f.get("submit_off_before") is True and f.get("checked") == "true" and len(f.get("fb", [])) == 1 \
            and fb.get("p_mishmar_id") == mid and len(fb.get("p_entries", [])) == len(slots) \
            and fb["p_entries"][0] == {"lesson_id": slots[0]["id"], "rating": 4, "what_worked": "עבד טוב"} \
            and all(e["rating"] is None for e in fb["p_entries"][1:]) \
            and f.get("sent_chip") == 1 and f.get("fb_task") == "DONE"
        checks[k + "budget: ONE v2_add_budget (the speaker at 0, refreshments 120); «בהתנדבות», the total; "
                   "the paid speaker leaves the form; a negative sum blocks it; 🗑 → the total follows"] = \
            f.get("bud") == [{"p_mishmar_id": mid, "p_lines": [
                {"expense_type": "מרצה", "description": "מרצה/ת ב", "actual_cost": 0},
                {"expense_type": "כיבוד", "description": "", "actual_cost": 120}]}] \
            and any("בהתנדבות" in x for x in f.get("lines", [])) and any("120 ₪" in x for x in f.get("lines", [])) \
            and "120 ₪" in f.get("total", "") and f.get("paid_gone") == 0 and f.get("negative") == [True, 1] \
            and len(f.get("bud_del", [])) == 1 and "0 ₪" in f.get("total_after", "")
        checks[k + "a refusal → said, the text kept"] = f.get("refused_kept") == "x"
        checks[k + "no sideways scroll, no page errors"] = f.get("overflowX", 1) <= 0 and not errors
        ctx.close()

    # before the evening: no form, the words of the app
    early = json.loads(json.dumps(base_wf))
    early["mishmar"]["gregorian_date"] = (date.today() + timedelta(days=10)).strftime("%-d.%-m.%Y")
    mock = UploadMock(early, rpc_body=demo_home)
    ctx, page, errors = wf_page(browser, auth_base, mock, 390, mid)
    try:
        page.get_by_role("tab", name="משוב וסיכום").click()
        page.get_by_text("המשוב נפתח ביום הערב").wait_for(timeout=5000)
        e = {"form": page.get_by_role("form", name="משוב על הערב").count(),
             "budget_form": page.get_by_role("form", name="הוספה לתקציב").count()}
    except Exception as ex:
        e = {"failed_at": str(ex).splitlines()[0]}
    facts["after early"] = e
    checks["after early: before the evening's day — «המשוב נפתח ביום הערב», no feedback form (the budget stays)"] = \
        e.get("form") == 0 and e.get("budget_form") == 1 and not errors
    ctx.close()

    # the instructor: the lists and the pair's ways to change them
    seen = json.loads(json.dumps(base_wf))
    seen["viewer"] = "instructor"
    seen["logistics"] = [{"id": 1, "kind": "כיבוד", "label": "שתייה", "detail": None, "done": False}]
    seen["feedback"] = [{"id": 1, "lesson_id": slots[0]["id"], "lesson_title": "שיעור 1", "speaker_name": None,
                         "rating": 5, "what_worked": "מצוין", "what_didnt": None, "mine": False}]
    seen["budget"] = [{"id": 1, "expense_type": "כיבוד", "description": "כיבוד", "actual_cost": 80}]
    seen["mishmar"]["budget_used"] = 80
    mock = UploadMock(seen, rpc_body={"status": "instructor", "me": {"id": 100, "name": "מדריך/ה לדוגמה"},
                                      "trainees": [], "mishmarim": []})
    ctx, page, errors = wf_page(browser, auth_base, mock, 390, mid)
    try:
        page.get_by_role("tab", name="לוגיסטיקה").click()
        page.get_by_text("שתייה").wait_for(timeout=5000)
        h = {"lg_buttons": page.locator("[data-logistics] button:not([disabled])").count(),
             "add": page.get_by_label("פריט לכיבוד").count(), "upload": page.locator("input[type=file]").count()}
        page.get_by_role("tab", name="משוב וסיכום").click()
        page.get_by_text("80 ₪").first.wait_for(timeout=5000)
        h.update(budget_form=page.get_by_role("form", name="הוספה לתקציב").count(),
                 trash=page.locator("[data-budget] button").count(),
                 list=page.get_by_text("משוב שנרשם (1)").count())
    except Exception as ex:
        h = {"failed_at": str(ex).splitlines()[0]}
    facts["after instructor"] = h
    checks["after instructor: the lists and the total, with the pair's ✓, add, upload, budget form and 🗑; "
           "nothing sent unasked"] = h.get("lg_buttons", 0) > 0 and h.get("add") == 1 and h.get("upload", 0) > 0 \
        and h.get("budget_form") == 1 and h.get("trash", 0) > 0 and h.get("list") == 1 \
        and not any(c["path"].rsplit("/", 1)[-1] in AFTER_DOORS for c in mock.calls) and not errors
    ctx.close()

    # the demo: the screen changes, nothing is sent
    ctx = browser.new_context(viewport={"width": 390, "height": 900}, locale="he-IL")
    sent: list[str] = []
    ctx.on("request", lambda r: sent.append(r.url) if "/functions/" in r.url or "/rpc/" in r.url else None)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: d.accept())
    d: dict = {}
    try:
        page.goto(f"{demo_base}/?demo#/m/{mid}")
        page.get_by_role("tab", name="לוגיסטיקה").click()
        page.get_by_label("פריט לכיבוד").fill("פיצוחים")
        page.get_by_role("button", name="➕ הוסף").click()
        page.get_by_text("פיצוחים", exact=True).wait_for(timeout=5000)
        page.get_by_role("tab", name="משוב וסיכום").click()
        form = page.get_by_role("form", name="משוב על הערב")
        form.get_by_role("radio", name="5 כוכבים").first.click()
        form.get_by_role("button", name="💾 שמור משוב על הערב").click()
        page.get_by_text("✅ כבר נשלח").first.wait_for(timeout=5000)
        d["sent_chip"] = page.get_by_text("✅ כבר נשלח").count()
    except Exception as ex:
        d["failed_at"] = str(ex).splitlines()[0]
    facts["after demo"] = d
    checks["after demo: a refreshments row and a feedback on the screen — nothing sent"] = \
        "failed_at" not in d and d.get("sent_chip") == 1 and not sent and not errors
    ctx.close()


# ---------------------------------------------------------------- stage 3 of leaving Streamlit

class DashMock(MockSupabase):
    """The instructor's home and the speaker index: v2_my_home as the
    dashboard, v2_speakers, v2_set_start_time (as v2.sql answers: the stamp
    and the evenings saved); everything else as MockSupabase."""

    def __init__(self, sp_body: dict | None = None, sp_status: int = 200, **kw):
        super().__init__(**kw)
        self.sp_body, self.sp_status = sp_body, sp_status

    def __call__(self, route, request):
        u = urlparse(request.url)
        if u.path in ("/rest/v1/rpc/v2_speakers", "/rest/v1/rpc/v2_set_start_time"):
            body = json.loads(request.post_data or "{}")
            self.calls.append({"path": u.path, "body": body, "auth": request.headers.get("authorization")})
            if u.path.endswith("v2_speakers"):
                answer = self.sp_body if self.sp_status == 200 else \
                    {"code": "PGRST202", "message": "Could not find the function public.v2_speakers"}
                return route.fulfill(status=self.sp_status if self.sp_status != 200 else 200,
                                     content_type="application/json", body=json.dumps(answer, ensure_ascii=False))
            answer = {"status": "ok", "stamp": body.get("p_hhmm"), "saved": body.get("p_mishmar_ids")}
            return route.fulfill(status=200, content_type="application/json", body=json.dumps(answer))
        return super().__call__(route, request)


def dashboard_fixture() -> tuple[dict, dict]:
    """The instructor's home (test_v2.py --export-dashboard, names replaced)
    laid out around the browser's real today, so that each of the four things
    «מה דורש התערבות» knows about happens once: six evenings behind us, then
    one every week. Returns the home and what the screen must say."""
    d = json.loads((WEB / "src/demo_dashboard.json").read_text(encoding="utf-8"))
    today = date.today()
    ms = sorted(d["mishmarim"], key=lambda m: m["id"])
    for i, m in enumerate(ms):
        m["gregorian_date"] = (today + timedelta(days=(i - 6) * 7 + 3)).strftime("%-d.%-m.%Y")
        m.update(topic=f"נושא לדוגמה {m['id']}", start_time="20:00", budget_used=0)
    past, (a, b, c, e) = ms[:6], ms[6:10]
    b["topic"] = c["topic"] = None                              # +10 and +17 days, no topic
    iso = lambda n: f"{(today - timedelta(days=n)).isoformat()}T10:00:00+00:00"
    slot = lambda i, mid, brk, role, fmt, title, who: {"id": i, "mishmar_id": mid, "is_break": brk,
                                                       "lesson_role": role, "format": fmt, "title": title,
                                                       "speaker_name": who}
    d["slots"] = [slot(9001, a["id"], False, None, None, "שיעור פתיחה", "ד״ר מרצה בדיקה"),
                  slot(9002, a["id"], False, None, None, "שיעור שני", None),         # +3 days, no speaker
                  slot(9003, a["id"], False, "חבורות", None, "חבורות", None),        # not a speaker's slot
                  slot(9004, a["id"], True, None, None, None, None),
                  # the same person, under no title, inside a panel's line
                  slot(9005, e["id"], False, None, "פאנל", "פאנל הערב", "מרצה בדיקה · מרצה אחר")]
    d["journal"] = [  # newest first, as v2.sql sends it
        {"speaker_id": 2, "name": "מרצה עונה", "mishmar_id": e["id"], "status": "✅ סגור", "created_at": iso(2)},
        {"speaker_id": 3, "name": "מרצה טרי", "mishmar_id": e["id"], "status": "📩 נשלחה פנייה", "created_at": iso(3)},
        {"speaker_id": 1, "name": "מרצה ממתין", "mishmar_id": c["id"], "status": "📩 נשלחה פנייה", "created_at": iso(12)},
        {"speaker_id": 2, "name": "מרצה עונה", "mishmar_id": e["id"], "status": "📩 נשלחה פנייה", "created_at": iso(20)}]
    # every task dated from its evening's new date (dm.compute_due_date), and a
    # season on schedule: what was due before today is done — nothing late
    # but what is made late below
    when = {m["id"]: _dmy(m["gregorian_date"]) for m in ms}
    for t in d["tasks"]:
        days = DEADLINE_OFFSETS.get(t.get("category") or "")
        if days is not None and t["mishmar_id"] in when:
            t["due_date"] = (when[t["mishmar_id"]] - timedelta(days=days)).isoformat()
        if t.get("due_date") and t["due_date"] < today.isoformat():
            t["status"] = "DONE"
        # an evening behind us is closed every night but its feedback
        # (v2_private.close_past_tasks)
        if when.get(t["mishmar_id"], today) < today and "משוב" not in t["task_description"]:
            t["status"] = "DONE"
    late: list[dict] = []
    for m, cat in ((a, "כיבוד"), (a, "הזמנה"), (e, "מרצים")):
        t = next((t for t in d["tasks"] if t["mishmar_id"] == m["id"] and t["category"] == cat), None)
        if t is None:
            t = {"id": 8000 + len(late), "mishmar_id": m["id"], "task_description": f"משימת {cat}",
                 "category": cat, "lesson_id": None}
            d["tasks"].append(t)
        t.update(status="TO DO", due_date=(today - timedelta(days=3)).isoformat())
        late.append(t)
    d["budget"] = [{"id": 1, "mishmar_id": past[0]["id"], "expense_type": "מרצה", "description": "מרצה בתקציב",
                    "actual_cost": 300},
                   {"id": 2, "mishmar_id": past[0]["id"], "expense_type": "כיבוד", "description": "כיבוד",
                    "actual_cost": 150},
                   {"id": 3, "mishmar_id": past[1]["id"], "expense_type": "כיבוד", "description": "כיבוד",
                    "actual_cost": 200},
                   {"id": 4, "mishmar_id": e["id"], "expense_type": "כיבוד", "description": "כיבוד", "actual_cost": 80}]
    past[0]["budget_used"], past[1]["budget_used"], e["budget_used"] = 450, 200, 80
    e["start_time"] = "19:30"
    d["status"] = "instructor"
    return d, {"past": [m["id"] for m in past], "upcoming": [m["id"] for m in ms[6:]],
               "a": a["id"], "b": b["id"], "c": c["id"], "e": e["id"], "late": late,
               "topics": sum(1 for m in ms if m["topic"]), "n": len(ms)}


def check_dashboard(browser, base: str, shots: Path, checks: dict, facts: dict) -> None:
    """The instructor's home: the four tiles and the season's progress, «מה
    דורש התערבות» with each of its four cases, the late tasks folded per
    evening with a ✓ (ONE save) and a door to the task's place (none for the
    invitation), the pipeline — every evening a card that is a door — the
    budget of the evenings behind us, and the start hour: ONE
    v2_set_start_time with exactly the evenings and the hour asked."""
    dash, x = dashboard_fixture()
    nn = lambda i: f"{i:02d}"
    wf = workfile_fixture()
    open_task = x["late"][0]                                   # evening A's refreshments
    wf["tasks"].append({**open_task, "details": None})
    for w in WIDTHS:
        mock = DashMock(rpc_body=dash, wf_body=wf, sp_body=speakers_fixture())
        ctx, page, errors = auth_page(browser, base, mock, w, signed_in=True)
        k = f"dashboard@{w}: "
        f: dict = {}
        try:
            page.locator("[data-metrics]").wait_for(timeout=8000)
            f["metrics"] = page.locator("[data-metrics] > div").all_inner_texts()
            f["main"] = page.locator("main").inner_text()
            f["attention"] = page.locator("[data-attention] li").all_inner_texts()
            f["late"] = page.locator("[data-late] > details > summary").all_inner_texts()
            f["doors"] = page.locator("[data-late] a").evaluate_all("els => els.map(e => e.getAttribute('href'))")
            f["cards"] = page.locator("[data-pipeline] a[data-card]").evaluate_all(
                "els => els.map(e => [+e.dataset.card, e.getAttribute('href'), e.innerText])")
            page.locator("[data-past] summary").click()
            f["past"] = page.locator("[data-past] a[data-card]").evaluate_all("els => els.map(e => +e.dataset.card)")
            page.locator("[data-budget] summary").click()
            f["budget"] = page.locator("[data-budget]").inner_text()
            page.locator("[data-start] summary").click()
            f["overflowX"] = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            page.screenshot(path=str(shots / f"v2-dashboard-{w}.png"), full_page=True)
            # the start hour: one evening, then every evening still to come
            f["start_default"] = page.locator("[data-start] select").first.input_value()
            page.locator("[data-start] select").nth(1).select_option("21:15")
            page.get_by_role("button", name="💾 שמור שעה").click()
            page.locator("[data-start] [role=status]").wait_for(timeout=5000)
            f["start_one"] = page.locator("[data-start] [role=status]").inner_text()
            f["moved"] = page.locator("[data-start]").inner_text()
            page.get_by_label(re.compile("להחיל על כל המשמרים")).check()
            page.get_by_role("button", name="💾 שמור שעה").click()
            page.get_by_text(re.compile("משמרים מתחילים ב-21:15")).wait_for(timeout=5000)
            f["start_all"] = page.locator("[data-start] [role=status]").inner_text()
            f["start_sent"] = [c["body"] for c in mock.calls if c["path"] == "/rest/v1/rpc/v2_set_start_time"]
            # ✓ on evening E's late task: one save, the task off the list (two
            # evenings late: both start folded, as on the Streamlit board)
            f["folded"] = page.locator("[data-late] > details").evaluate_all("els => els.map(d => d.open)")
            t = x["late"][2]
            page.locator("[data-late] > details").nth(1).locator("summary").click()
            page.locator(f"[data-late] [data-task='{t['id']}'] button").click()
            page.locator("[role=status]").filter(has_text="הושלם").wait_for(timeout=5000)
            f["tick_notice"] = page.locator("[role=status]").filter(has_text="הושלם").inner_text()
            page.wait_for_timeout(400)
            f["tick_sent"] = [c["body"] for c in mock.calls if c["path"] == "/rest/v1/rpc/v2_set_task_status"]
            f["late_after"] = page.locator("[data-late] > details > summary").all_inner_texts()
            # «פתח ↗»: the workfile, on the tab where the refreshments are done —
            # one evening late now, so its row stands open
            f["one_open"] = page.locator("[data-late] > details").evaluate_all("els => els.map(d => d.open)")
            page.locator(f"[data-late] a[href='#/m/{x['a']}/t/{open_task['id']}']").click()
            page.get_by_role("tab", name="לוגיסטיקה").wait_for(timeout=5000)
            f["landed"] = page.evaluate("""() => ({hash: location.hash,
              tab: document.querySelector('[role=tab][aria-selected=true]')?.textContent})""")
            page.goto(base + "/#/")
            page.locator("[data-metrics]").wait_for(timeout=5000)
            page.get_by_role("link", name="👥 מאגר המרצים").click()
            page.get_by_role("heading", name="מאגר המרצים").wait_for(timeout=5000)
            f["index_calls"] = mock.count("/rest/v1/rpc/v2_speakers")
        except Exception as ex:
            f["failed_at"] = str(ex).splitlines()[0]
        facts[f"dashboard@{w}"] = {k2: v for k2, v in f.items() if k2 not in ("main", "moved", "budget")}
        main = f.get("main", "")
        checks[k + "four tiles: evenings, with a topic, spent, the average of the evenings held vs ₪500"] = \
            f.get("metrics") is not None and [m.split("\n")[0] for m in f["metrics"]] == \
            ["משמרים", "עם נושא סגור", "סה״כ הוצאות", "ממוצע הוצאות למשמר"] \
            and f["metrics"][1].endswith(f"{x['topics']} / {x['n']}") and "730 ₪" in f["metrics"][2] \
            and "108 ₪" in f["metrics"][3] and "392 ₪ מתחת לאינדיקציה" in f["metrics"][3] \
            and "הממוצע הוא על פני 6 משמרים שהתקיימו" in main and "התקדמות העונה:" in main
        att = f.get("attention") or []
        checks[k + "«מה דורש התערבות (5)»: no topic ×2, a slot with no speaker, one person on two evenings, 📩 12 days"] = \
            "מה דורש התערבות (5)" in main and len(att) == 5 \
            and f"#{nn(x['b'])}" in att[0] and "ועדיין ללא נושא" in att[0] and f"#{nn(x['c'])}" in att[1] \
            and f"#{nn(x['a'])}" in att[2] and "מקטע אחד בלי מרצה" in att[2] \
            and "ד״ר מרצה בדיקה" in att[3] and f"#{nn(x['a'])}, #{nn(x['e'])}" in att[3] \
            and "מרצה ממתין" in att[4] and "לפני 12 ימים" in att[4]
        checks[k + "late tasks folded per evening in date order; a door to each task's place, none for the invitation"] = \
            len(f.get("late") or []) == 2 and f"#{nn(x['a'])}" in f["late"][0] and "2 באיחור" in f["late"][0] \
            and f"#{nn(x['e'])}" in f["late"][1] and sorted(f.get("doors") or []) == sorted(
                [f"#/m/{x['a']}/t/{x['late'][0]['id']}", f"#/m/{x['e']}/t/{x['late'][2]['id']}"])
        cards = {c[0]: c for c in f.get("cards") or []}
        checks[k + "the pipeline: a card per evening to come, a door each; the past folded"] = \
            list(cards) == x["upcoming"] and all(c[1] == f"#/m/{i}" for i, c in cards.items()) \
            and sorted(f.get("past") or []) == sorted(x["past"])
        checks[k + "a card says the pair's speakers, the approaches waiting, the spend, the late"] = \
            bool(cards) and "🎤 1/2 מרצים סגורים" in cards[x["a"]][2] and "2 באיחור" in cards[x["a"]][2] \
            and "📩 1 ממתין לתשובה" in cards[x["c"]][2] and "ללא נושא" in cards[x["b"]][2] \
            and "🎤 1/1 מרצים סגורים" in cards[x["e"]][2] and "💰 80 ₪ עד כה" in cards[x["e"]][2] \
            and "📩 1 ממתין לתשובה" in cards[x["e"]][2]
        bud = f.get("budget", "")
        checks[k + "💰 the evenings held, each with its lines; the total and the average"] = \
            "מרצה בתקציב: 300 ₪ · כיבוד: 150 ₪" in bud and "לא נרשמו שורות" in bud \
            and "סה״כ 650 ₪ על פני 6 משמרים · ממוצע 108 ₪ מול אינדיקציה של 500 ₪." in bud
        checks[k + "🕗 the start hour: one save for the evening picked, one for every evening to come"] = \
            f.get("start_default") == str(x["a"]) and f.get("start_sent") == [
                {"p_mishmar_ids": [x["a"]], "p_hhmm": "21:15"},
                {"p_mishmar_ids": x["upcoming"], "p_hhmm": "21:15"}] \
            and f.get("start_one") == f"משמר #{nn(x['a'])} מתחיל ב-21:15" \
            and f"#{nn(x['e'])} ב-19:30" in f.get("moved", "") and f"#{nn(x['a'])} ב-21:15" in f.get("moved", "") \
            and f.get("start_all") == f"{len(x['upcoming'])} משמרים מתחילים ב-21:15 · שעות המקטעים חושבו מחדש"
        checks[k + "✓ on a late task: one save, off the list, said"] = \
            f.get("tick_sent") == [{"p_task_id": x["late"][2]["id"], "p_status": "DONE"}] \
            and len(f.get("late_after") or []) == 1 and "הושלם 🎉" in f.get("tick_notice", "") \
            and f.get("folded") == [False, False] and f.get("one_open") == [True]
        checks[k + "«פתח ↗» lands on the task's tab in its workfile; «👥 מאגר המרצים» opens the index"] = \
            f.get("landed") == {"hash": f"#/m/{x['a']}/t/{open_task['id']}", "tab": "לוגיסטיקה"} \
            and f.get("index_calls") == 1
        checks[k + "no sideways scroll, no page errors"] = f.get("overflowX", 1) <= 0 and not errors
        ctx.close()


def speakers_fixture() -> dict:
    """The index (test_v2.py --export-speakers, names and numbers replaced),
    with one person carrying everything a card opens to, an unsafe link that
    must not become one, and two records under one name."""
    sp = json.loads((WEB / "src/demo_speakers.json").read_text(encoding="utf-8"))
    rows = sp["speakers"]
    rows[0].update(title="ד״ר", contact="050-0000001", verification_url="https://example.org/person",
                   notes="הערה לדוגמה", region="ירושלים", lesson_fit="הרצאה",
                   taught=[{"mishmar_id": 5, "title": "שיעור לדוגמה"}],
                   feedback=[{"mishmar_id": 5, "lesson_title": "שיעור א׳", "rating": 4, "what_worked": "עבד יפה",
                              "what_didnt": "קצת ארוך"}],
                   journal=[{"status": "📩 נשלחה פנייה", "mishmar_id": 5, "student_name": "חניך/ה לדוגמה",
                             "note": "התקשרנו", "created_at": "2026-12-01T10:00:00+00:00"}])
    rows[1]["verification_url"] = "javascript:alert(1)"
    rows[2]["name"] = rows[3]["name"] = "מרצה כפול"
    rows[2]["title"] = rows[3]["title"] = None
    return sp


def _domain_pills(rows: list[dict]) -> list[str]:
    """model.ts domainCounts, as app.show_speaker_index orders them."""
    counts: dict[str, int] = {}
    for r in rows:
        for d in r["domains"]:
            counts[d] = counts.get(d, 0) + 1
    out = [f"{d} ({n})" for d, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    none = sum(1 for r in rows if not r["domains"])
    return out + ([f"ללא תחום ({none})"] if none else [])


def check_speakers(browser, demo_base: str, base: str, shots: Path, checks: dict, facts: dict) -> None:
    """«👥 מאגר המרצים» (#/speakers): ONE v2_speakers with the user's token;
    24 rows and «הצג עוד»; the domains with their counts, «ללא תחום» last; a
    search and a domain that narrow; a row opening — that row only, its
    neighbours keep their height — to its contact, «לימד/ה
    אצלנו», the feedback and the journal; two records under one name warned;
    a «javascript:» link never a link; the demo from its own file, sending
    nothing; an older database said plainly."""
    demo = json.loads((WEB / "src/demo.json").read_text(encoding="utf-8"))
    sp = speakers_fixture()
    rows, first = sp["speakers"], sp["speakers"][0]
    pills = _domain_pills(rows)
    token = session()["access_token"].split(".")[0]
    for w in WIDTHS:
        mock = DashMock(rpc_body=demo, sp_body=sp)
        ctx, page, errors = auth_page(browser, base, mock, w, signed_in=True)
        k = f"speakers@{w}: "
        f: dict = {}
        try:
            page.locator("h1").wait_for(timeout=8000)
            f["home_link"] = page.get_by_role("link", name="👥 מאגר המרצים").get_attribute("href")
            page.get_by_role("link", name="👥 מאגר המרצים").click()
            page.locator("[data-speakers]").wait_for(timeout=5000)
            f["calls"] = [(c["body"], (c["auth"] or "").split(".")[0].endswith(token))
                          for c in mock.calls if c["path"] == "/rest/v1/rpc/v2_speakers"]
            f["cards"] = page.locator("[data-speaker]").count()
            f["more"] = page.get_by_role("button", name=re.compile("^הצג עוד")).inner_text()
            f["count"] = page.locator("[data-count]").inner_text()
            f["pills"] = page.locator("[data-domains] button").all_inner_texts()
            f["overflowX"] = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            # the first person's card, opened: everything one needs before calling
            card = page.locator(f"[data-speaker='{first['id']}']")
            beside = ("e => [e.previousElementSibling, e.nextElementSibling].filter(Boolean)"
                      ".map(n => Math.round(n.getBoundingClientRect().height))")
            f["beside"] = [card.evaluate(beside)]
            f["grew"] = [round(card.bounding_box()["height"])]
            card.locator("summary").first.click()
            card.locator("details details summary").click()
            f["beside"].append(card.evaluate(beside))
            f["grew"].append(round(card.bounding_box()["height"]))
            f["open"] = card.inner_text()
            f["link"] = card.locator("a").evaluate_all("els => els.map(e => e.getAttribute('href'))")
            page.screenshot(path=str(shots / f"v2-speakers-{w}.png"), full_page=True)
            bad = page.locator(f"[data-speaker='{rows[1]['id']}']")
            bad.locator("summary").first.click()
            f["unsafe"] = bad.locator("a").count()
            # a domain narrows, and lets go
            page.locator("[data-domains] button").first.click()
            f["picked"] = (page.locator("[data-domains] button").first.get_attribute("aria-pressed"),
                           page.locator("[data-count]").inner_text(), page.locator("[data-speaker]").count())
            page.locator("[data-domains] button").first.click()
            f["released"] = page.locator("[data-count]").inner_text()
            # two records under one name: both marked, the card says why
            page.get_by_label("חיפוש במאגר").fill("מרצה כפול")
            page.wait_for_timeout(200)
            f["dups"] = page.locator("[data-speaker]").all_inner_texts()
            page.locator("[data-speaker]").first.locator("summary").first.click()
            f["dup_warning"] = page.locator("[data-speaker]").first.inner_text()
            page.get_by_label("חיפוש במאגר").fill("אין-כזה-שם")
            page.wait_for_timeout(200)
            f["none"] = page.locator("main").inner_text()
            page.get_by_label("חיפוש במאגר").fill("")
            page.get_by_role("button", name=re.compile("^הצג עוד")).click()
            f["more2"] = page.locator("[data-speaker]").count()
            page.get_by_role("button", name=re.compile("^הצג עוד")).click()
            f["all"] = (page.locator("[data-speaker]").count(),
                        page.get_by_role("button", name=re.compile("^הצג עוד")).count())
        except Exception as ex:
            f["failed_at"] = str(ex).splitlines()[0]
        facts[f"speakers@{w}"] = {k2: v for k2, v in f.items() if k2 not in ("open", "none", "dups", "dup_warning")}
        n = len(rows)
        checks[k + "the trainee home links the index; ONE v2_speakers, the user's token"] = \
            f.get("home_link") == "#/speakers" and f.get("calls") == [({}, True)]
        checks[k + "24 cards, «הצג עוד (N נוספים)», the count, the domains with counts, «ללא תחום» last"] = \
            f.get("cards") == 24 and f.get("more") == f"הצג עוד ({n - 24} נוספים)" \
            and (f.get("count") or "").startswith(f"{n} במאגר") and f.get("pills") == pills
        op = f.get("open", "")
        checks[k + "a card opens to its contact, institutional page, taught here, feedback and journal"] = \
            "פרטי קשר: 050-0000001" in op and "תואר: ד״ר" in op and "אזור: ירושלים" in op \
            and "לימד/ה אצלנו:" in op and "משמר #05 · שיעור לדוגמה" in op and "משוב שנרשם:" in op \
            and "⭐⭐⭐⭐ שיעור א׳" in op and "פחות: קצת ארוך" in op and "יומן פניות (1)" in op \
            and "📩 נשלחה פנייה · משמר #05 · חניך/ה לדוגמה · 1.12.2026 — התקשרנו" in op \
            and f.get("link") == ["https://example.org/person"] and f.get("unsafe") == 0
        b = f.get("beside") or [[], []]
        checks[k + "one speaker per row: opening a row grows that row only, its neighbours keep their height"] = \
            len(b) == 2 and len(b[0]) > 0 and b[0] == b[1] \
            and len(f.get("grew") or []) == 2 and f["grew"][1] > f["grew"][0] + 100
        first_pill = pills[0].rsplit(" (", 1)
        m = int(first_pill[1].rstrip(")")) if len(first_pill) == 2 else -1
        checks[k + "a domain narrows to its count, and lets go"] = \
            f.get("picked") == ("true", f"{m} במאגר", min(m, 24)) \
            and (f.get("released") or "").startswith(f"{n} במאגר")
        checks[k + "a search narrows; two records under one name, both ⚠️, the card says why; none → «אין התאמות.»"] = \
            len(f.get("dups") or []) == 2 and all("מרצה כפול ⚠️" in d for d in f["dups"]) \
            and "יש 2 רשומות בשם הזה" in f.get("dup_warning", "") and "אין התאמות." in f.get("none", "")
        checks[k + "«הצג עוד» to the end"] = f.get("more2") == min(48, n) and f.get("all") == (n, 0)
        checks[k + "no sideways scroll, no page errors"] = f.get("overflowX", 1) <= 0 and not errors
        ctx.close()

    # the demo: its own file, nothing sent anywhere
    ctx = browser.new_context(viewport={"width": 390, "height": 900}, locale="he-IL")
    page = ctx.new_page()
    sent: list[str] = []
    page.on("request", lambda r: sent.append(r.url))
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{demo_base}/?demo#/speakers")
    try:
        page.locator("[data-speakers]").wait_for(timeout=8000)
        g = {"cards": page.locator("[data-speaker]").count(), "banner": page.get_by_text("מצב הדגמה").count() > 0}
    except Exception as ex:
        g = {"failed_at": str(ex).splitlines()[0]}
    facts["speakers demo"] = g
    # the site's own files and its fonts (Google Fonts, as the privacy page says) — nothing else
    checks["speakers demo: the index from the demo's file, under the demo note, nothing sent elsewhere"] = \
        g.get("cards") == 24 and g.get("banner") and not errors and all(
            u.startswith(demo_base) or urlparse(u).hostname in ("fonts.googleapis.com", "fonts.gstatic.com")
            for u in sent)
    ctx.close()

    # a database without the door: said plainly
    mock = DashMock(rpc_body=demo, sp_body=sp, sp_status=404)
    ctx, page, errors = auth_page(browser, base, mock, 390, signed_in=True)
    page.goto(base + "/#/speakers")
    try:
        page.get_by_text(re.compile("v2.sql")).first.wait_for(timeout=5000)
        said = page.locator("main").inner_text()
    except Exception as ex:
        said = str(ex).splitlines()[0]
    checks["speakers: an older database (no v2_speakers) → «run v2.sql again»"] = \
        "להריץ שוב את v2.sql" in said
    ctx.close()


def check_reset(browser, demo_base: str, base: str, shots: Path, checks: dict, facts: dict) -> None:
    """«⚠️ איפוס המשמר…» at the foot of the workfile: locked until the box is
    ticked, then ONE v2_reset_evening for this evening, and the screen redrawn
    from the answer — the template's tasks, no topic, back on the tasks tab,
    the count said as the Streamlit toast said it. The instructor has it too;
    the demo makes the change on the screen only."""
    demo_home = json.loads((WEB / "src/demo.json").read_text(encoding="utf-8"))
    wf = workfile_fixture()
    mid = wf["mishmar"]["id"]
    for viewer in ("trainee", "instructor"):
        for w in WIDTHS if viewer == "trainee" else (390,):
            mock = StructureMock(dict(json.loads(json.dumps(wf)), viewer=viewer),
                                 rpc_body={"status": "instructor", "me": {"id": 100, "name": "מדריך/ה לדוגמה"},
                                           "trainees": [], "mishmarim": []} if viewer == "instructor" else demo_home)
            ctx, page, errors = wf_page(browser, base, mock, w, mid)
            k = f"reset {viewer}@{w}: "
            f: dict = {}
            try:
                page.locator("[data-reset]").wait_for(timeout=8000)
                page.get_by_role("tab", name="הערב").click()            # from another tab: back to the tasks
                btn = page.get_by_role("button", name="🗑 אפס את המשמר")
                page.locator("[data-reset] summary").click()
                f["locked"] = btn.is_disabled()
                page.get_by_label(re.compile(f"לאפס את משמר #{mid:02d}")).check()
                f["unlocked"] = btn.is_enabled()
                if w == 390 and viewer == "trainee":
                    page.screenshot(path=str(shots / f"v2-reset-{w}.png"), full_page=True)
                btn.click()
                page.locator("[role=status]").filter(has_text="המשמר אופס").wait_for(timeout=5000)
                f["notice"] = page.locator("[role=status]").inner_text()
                f["sent"] = mock.sent(RESET_DOOR)
                f["after"] = page.evaluate("""() => ({
                  tab: document.querySelector('[role=tab][aria-selected=true]')?.textContent,
                  tasks: [...document.querySelectorAll('[data-task]')].length,
                  topicCard: !!document.querySelector('#topic-new, input[name=topic]') ||
                             document.body.innerText.includes('עוד לא נסגר'),
                  ticked: document.querySelector('[data-reset] input[type=checkbox]')?.checked ?? null,
                  open: document.querySelector('[data-reset]')?.open ?? null,
                })""")
            except Exception as ex:
                f["failed_at"] = str(ex).splitlines()[0]
            facts[f"reset {viewer}@{w}"] = f
            res = len(wf["lessons"])
            checks[k + "locked until the box is ticked; ONE v2_reset_evening for this evening"] = \
                f.get("locked") is True and f.get("unlocked") is True and f.get("sent") == [{"p_mishmar_id": mid}]
            checks[k + "the screen is the answer: the template's tasks, no topic, the tasks tab, the panel closed"] = \
                f.get("after", {}).get("tab") == "המשימות" and f["after"]["tasks"] == len(TEMPLATE) \
                and f["after"]["topicCard"] and f["after"]["open"] is False
            checks[k + "said as the Streamlit toast said it"] = f.get("notice", "").startswith(
                f"המשמר אופס · נמחקו {res} מקטעים, {len(wf['tasks'])} משימות · הוחזרו {len(TEMPLATE)} משימות מקוריות")
            checks[k + "no page errors"] = not errors
            ctx.close()

    # the demo: the same change, on the screen only
    ctx = browser.new_context(viewport={"width": 390, "height": 900}, locale="he-IL")
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{demo_base}/?demo#/m/{mid}")
    g: dict = {}
    try:
        page.locator("[data-reset]").wait_for(timeout=8000)
        g["before"] = page.locator("[data-task]").count()
        page.locator("[data-reset] summary").click()
        page.get_by_label(re.compile("לאפס את משמר")).check()
        page.get_by_role("button", name="🗑 אפס את המשמר").click()
        page.locator("[role=status]").filter(has_text="המשמר אופס").wait_for(timeout=5000)
        # textContent: the day's own tasks sit in a folded group
        g["tasks"] = page.locator("[data-task]").evaluate_all("els => els.map(e => e.textContent)")
        page.reload()
        page.locator("[data-reset]").wait_for(timeout=5000)
        g["after_reload"] = page.locator("[data-task]").count()
    except Exception as ex:
        g["failed_at"] = str(ex).splitlines()[0]
    facts["reset demo"] = {**g, "tasks": len(g.get("tasks") or [])}
    checks["reset demo: the template on the screen, every task dated; a reload brings the evening back"] = \
        len(g.get("tasks") or []) == len(TEMPLATE) and all(d in " ".join(g["tasks"]) for _, d in TEMPLATE) \
        and all("🕒" in t for t in g["tasks"]) \
        and g.get("after_reload") == g.get("before") and g.get("before", 0) > len(TEMPLATE) and not errors
    ctx.close()


def check_settings(browser, messy: str, badurl: str, shots: Path, checks: dict, facts: dict) -> None:
    """Hand-pasted settings: cleaned when they can be, named when they cannot —
    never a blank page."""
    mock = MockSupabase()
    ctx, page, errors = auth_page(browser, messy, mock, 390, signed_in=False)
    try:
        page.get_by_role("button", name="כניסה עם Google").click(timeout=5000)
        page.wait_for_url(f"{MOCK}/auth/v1/authorize**", timeout=5000)
        cleaned = True
    except Exception:
        cleaned = False
    calls = [c for c in mock.calls if c["path"] == "/auth/v1/authorize"]
    checks["settings: quotes, spaces and /rest/v1/ are cleaned — sign-in works"] = \
        cleaned and len(calls) == 1 and not errors
    ctx.close()

    ctx, page, errors = auth_page(browser, badurl, MockSupabase(), 390, signed_in=False)
    try:
        page.get_by_role("alert").wait_for(timeout=5000)
        alert = page.get_by_role("alert").inner_text()
    except Exception:
        alert = ""
    page.screenshot(path=str(shots / "v2-bad-setting-390.png"))
    page.get_by_role("link", name="למסך החניך במצב הדגמה").click()
    try:
        page.get_by_text("מצב הדגמה").first.wait_for(timeout=5000)
        demo_ok = page.locator("h1").count() == 1
    except Exception:
        demo_ok = False
    facts["settings.bad_url"] = {"alert": alert, "demo_after": demo_ok, "errors": errors}
    checks["settings: a URL that is not one names the setting, no blank page; the demo still opens"] = \
        "כתובת הפרויקט" in alert and demo_ok and not errors
    ctx.close()


def main(argv: list[str]) -> int:
    from playwright.sync_api import sync_playwright
    shots = Path(argv[argv.index("--shots") + 1]) if "--shots" in argv else Path(tempfile.mkdtemp(prefix="v2shots-"))
    shots.mkdir(parents=True, exist_ok=True)
    # the path the site lives under — GitHub Pages serves it at /mishmar/
    under = argv[argv.index("--under") + 1] if "--under" in argv else "mishmar"
    r = subprocess.run(["npx", "tsc", "--noEmit"], cwd=WEB, capture_output=True, text=True)
    if r.returncode:
        print(json.dumps({"ok": False, "tsc": (r.stdout + r.stderr)[-800:]}))
        return 1
    checks: dict[str, bool] = {}
    facts: dict = {}
    tmp = Path(tempfile.mkdtemp(prefix="v2build-"))
    build(tmp / "demo", "", "")
    build(tmp / "auth", MOCK, ANON)
    # the settings as a person pastes them: quotes, a space, the REST path
    build(tmp / "messy", f' "{MOCK}/rest/v1/" ', f'"{ANON}"')
    build(tmp / "badurl", "mock-project", ANON)
    # a secret key must never reach a page: the build itself refuses it
    secret_jwt = ".".join([b64({"alg": "HS256", "typ": "JWT"}),
                           b64({"role": "service_role", "iss": "supabase"}), "c2ln"])
    refused = [build(tmp / "secret", MOCK, k, must_fail=True) for k in (secret_jwt, "sb_secret_mock")]
    checks["build: a secret key (service_role JWT, sb_secret_) fails the build"] = \
        all("SECRET Supabase key" in out for out in refused)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
        demo_base, auth_base = serve(tmp / "demo", under), serve(tmp / "auth", under)
        check_demo(browser, demo_base, shots, checks, facts)
        check_auth(browser, auth_base, shots, checks, facts)
        check_workfile(browser, demo_base, auth_base, shots, checks, facts)
        check_structure(browser, demo_base, auth_base, shots, checks, facts)
        check_upload(browser, demo_base, auth_base, shots, checks, facts)
        check_after(browser, demo_base, auth_base, shots, checks, facts)
        check_dashboard(browser, auth_base, shots, checks, facts)
        check_speakers(browser, demo_base, auth_base, shots, checks, facts)
        check_reset(browser, demo_base, auth_base, shots, checks, facts)
        check_settings(browser, serve(tmp / "messy", under), serve(tmp / "badurl", under),
                       shots, checks, facts)
        browser.close()
    ok = all(checks.values())
    print(json.dumps({"ok": ok, "checks": checks, "facts": facts, "shots": str(shots)}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
