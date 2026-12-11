import { useEffect, useMemo, useRef, useState } from "react";
import demoData from "./demo.json";
import { askedForDemo, configProblem, demoMode, signOut, supabase, type ConfigProblem } from "./supabase";
import { Card, Centered, CheckButton, Chip, H2, Shell, Stepper, type Preview } from "./ui";
import WorkfileScreen from "./Workfile";
import AccountsScreen from "./Accounts";
import {
  clean, countdown, deadline, fmtDate, heTasks, heroOf, lateByMishmar, localToday, parseDate, phaseDue, progress,
  type Home, type LateGroup, type Mishmar, type Progress, type Status, type Task,
} from "./model";
import { isStale, missingDoor } from "./version";

type Trainee = { id: number; name: string };

type Load =
  | { kind: "loading" }
  | { kind: "signed_out" }
  | { kind: "not_linked"; email: string }
  | { kind: "wrong_provider" }
  | { kind: "error"; message: string }
  // the database holds an older v2.sql than this build needs (version.ts)
  | { kind: "stale" }
  // the instructor's row: no evenings of their own — the trainees to view,
  // and every evening of the season, each a workfile they may write in
  | { kind: "instructor"; me: Trainee; trainees: Trainee[]; mishmarim: Mishmar[] }
  | { kind: "ok"; home: Home };

// #/m/8 — evening 8's workfile; #/accounts — the instructor's linking of
// Google addresses; anything else — the home. A hash route needs nothing from
// the host: GitHub Pages serves the one index.html either way.
type Route = number | "accounts" | null;

function readRoute(): Route {
  if (window.location.hash === "#/accounts") return "accounts";
  const m = /^#\/m\/(\d+)$/.exec(window.location.hash);
  return m ? Number(m[1]) : null;
}

function useRoute(): Route {
  const [mid, setMid] = useState(readRoute);
  useEffect(() => {
    const onHash = () => { setMid(readRoute()); window.scrollTo(0, 0); };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  return mid;
}

// ---------------------------------------------------------------- data

function useHome(): [Load, (fn: (h: Home) => Home) => void, () => void] {
  const [load, setLoad] = useState<Load>(
    demoMode ? { kind: "ok", home: demoData as Home } : { kind: "loading" },
  );
  const refetch = useRef<() => void>(() => {});
  // Every read and every local change takes a number; a read answers only if
  // nothing came after it — a slow read must not undo a ✓ tapped meanwhile.
  const asked = useRef(0);
  useEffect(() => {
    if (demoMode || !supabase) return;
    const sb = supabase;
    // quiet: a read behind a screen already shown (back to the tab, a token
    // refresh) — if it fails, that screen stays rather than an error page
    const fetchHome = async (signedIn: boolean, quiet = false) => {
      const n = ++asked.current;
      if (!signedIn) return setLoad({ kind: "signed_out" });
      const { data, error } = await sb.rpc("v2_my_home");
      if (n !== asked.current) return;
      if (missingDoor(error)) return setLoad({ kind: "stale" });
      if (error) return quiet ? undefined : setLoad({ kind: "error", message: error.message });
      const status = (data as { status?: string })?.status;
      const v2 = (data as { v2?: unknown })?.v2;
      if ((status === "ok" || status === "instructor") && isStale(v2)) return setLoad({ kind: "stale" });
      if (status === "ok") return setLoad({ kind: "ok", home: data as Home });
      if (status === "not_linked") return setLoad({ kind: "not_linked", email: (data as { email: string }).email });
      if (status === "instructor") {
        const { me, trainees, mishmarim } = data as { me: Trainee; trainees: Trainee[]; mishmarim: Mishmar[] };
        return setLoad({ kind: "instructor", me, trainees, mishmarim: mishmarim ?? [] });
      }
      if (status === "wrong_provider") return setLoad({ kind: "wrong_provider" });
      setLoad({ kind: "signed_out" });
    };
    // One fetch per session. INITIAL_SESSION arrives as soon as the stored
    // session is read (so there is no separate first fetch), often right after a
    // SIGNED_IN that carries the very same token — that one is skipped. A token
    // refresh (hourly) does refetch. Deferred: a Supabase call made inside this
    // callback can deadlock the auth lock.
    let last: string | null | undefined;
    refetch.current = () => { if (last) void fetchHome(true, true); };
    const { data: sub } = sb.auth.onAuthStateChange((_event, session) => {
      const token = session?.access_token ?? null;
      if (token === last) return;
      const refreshed = Boolean(last) && token !== null;   // the same person, a new token
      last = token;
      setTimeout(() => fetchHome(token !== null, refreshed), 0);
    });
    return () => sub.subscription.unsubscribe();
  }, []);
  const update = (fn: (h: Home) => Home) => {
    asked.current++;                                    // a read already on its way is older than this
    setLoad((l) => (l.kind === "ok" ? { kind: "ok", home: fn(l.home) } : l));
  };
  return [load, update, () => refetch.current()];
}

const signIn = () =>
  // back to this very page — the site may live under a path, not at the root
  supabase?.auth.signInWithOAuth({
    provider: "google",
    options: { redirectTo: window.location.origin + window.location.pathname },
  });

// ---------------------------------------------------------------- pieces

function TaskCard({ t, today, onToggle }: { t: Task; today: Date; onToggle?: (t: Task) => void }) {
  const dl = deadline(t, today);
  const soon = dl.daysLeft !== null && dl.daysLeft >= 0 && dl.daysLeft <= 7;
  return (
    <div className="flex items-start gap-3 rounded-xl border border-line bg-white p-3" data-task={t.id}>
      <div className="min-w-0 flex-1">
        <p className="font-semibold leading-snug">{clean(t.task_description)}</p>
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          {t.category && <Chip kind="gold">{t.category}</Chip>}
          {dl.overdue && <Chip kind="red">באיחור</Chip>}
          {!dl.overdue && soon && <Chip kind="yellow">השבוע</Chip>}
        </div>
        {(dl.nudge || t.due_date) && (
          <p className={`mt-1 text-sm ${dl.overdue ? "text-late" : "text-muted"}`}>
            🕒 {dl.nudge || `מומלץ עד ${fmtDate(t.due_date)}`}
          </p>
        )}
      </div>
      <CheckButton task={t} onToggle={onToggle} />
    </div>
  );
}

function Hero({ m, prog, me, today, onToggle }: {
  m: Mishmar; prog: Progress; me: string; today: Date; onToggle?: (t: Task) => void;
}) {
  const cd = countdown(m, today);
  const partners = m.owners.filter((n) => n !== me);
  const cur = prog.phases[prog.current];
  const open = cur.tasks.filter((t) => t.status !== "DONE")
    .sort((a, b) => (a.due_date ?? "9999").localeCompare(b.due_date ?? "9999"));
  const next = prog.phases[prog.current + 1];
  return (
    <Card>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="font-display text-2xl font-extrabold text-navy">🕯️ משמר #{String(m.id).padStart(2, "0")}</span>
        <span className="text-muted">{m.gregorian_date} · {m.hebrew_date}</span>
      </div>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {cd && <Chip kind={cd.kind}>{cd.text}</Chip>}
        {!m.is_staff_built && <Chip kind="blue">👥 {partners.length ? `עם ${partners.join(" · ")}` : "צוות"}</Chip>}
        {m.mishmar_type && <Chip kind="gold">{m.mishmar_type}</Chip>}
      </div>
      <p className="mt-3"><span className="font-bold">הנושא:</span> {m.topic ?? <span className="text-muted">עוד לא נסגר</span>}</p>

      <Stepper prog={prog} />
      {prog.total > 0 && (
        <div>
          <div className="h-2 overflow-hidden rounded-full bg-line" role="progressbar"
               aria-valuenow={Math.round(prog.pct * 100)} aria-valuemin={0} aria-valuemax={100}>
            <div className="h-full rounded-full bg-navy transition-all" style={{ width: `${prog.pct * 100}%` }} />
          </div>
          <p className="mt-1 text-sm text-muted">{prog.done}/{prog.total} משימות הושלמו</p>
        </div>
      )}

      {prog.nextTask && (
        <div className="mt-4 rounded-xl bg-navy-soft px-4 py-3">
          ⭐ <span className="font-bold">הצעד הבא:</span> {clean(prog.nextTask.task_description)}
          {prog.nextTask.due_date && (
            <span className="ms-2 text-sm text-muted">מומלץ עד {fmtDate(prog.nextTask.due_date)}</span>
          )}
        </div>
      )}

      {open.length > 0 ? (
        <>
          <p className="mt-5 mb-2 font-bold">המשימות של שלב «{cur.label}» ({open.length}):</p>
          <div className="grid gap-2 sm:grid-cols-2">
            {open.map((t) => <TaskCard key={t.id} t={t} today={today} onToggle={onToggle} />)}
          </div>
          {next && next.total > 0 && (
            <p className="mt-3 text-sm text-muted">
              🔒 אחרי שלב «{cur.label}» ייפתח שלב «{next.label}» — {heTasks(next.total)}{" "}
              {next.total === 1 ? "מחכה" : "מחכות"} שם בשקט.
            </p>
          )}
        </>
      ) : prog.total > 0 && (
        <p className="mt-4 rounded-xl bg-[#e6f4ea] px-4 py-3 text-[#137333]">כל המשימות של השלב הנוכחי סגורות. 🎉</p>
      )}
      <a href={`#/m/${m.id}`} className="mt-4 inline-block rounded-xl bg-navy px-4 py-2 font-bold text-white hover:bg-navy/90">
        לתיק המשמר ←
      </a>
    </Card>
  );
}

function LateSection({ groups, today, onToggle }: {
  groups: LateGroup[]; today: Date; onToggle?: (t: Task) => void;
}) {
  const n = groups.reduce((s, g) => s + g.count, 0);
  return (
    <>
      <H2>עבר התאריך המומלץ במשמרים אחרים ({n})</H2>
      <p className="mb-3 text-sm text-muted">המלצה — לא חוק. אבל אלה קודמים לכל השאר.</p>
      <div className="space-y-2">
        {groups.map((g) => {
          const m = g.mishmar;
          return (
            <details key={m.id} open={groups.length === 1} className="rounded-2xl border border-line bg-white">
              <summary className="flex items-center gap-2 px-4 py-3">
                <span className="chev text-muted" aria-hidden>‹</span>
                <span className="min-w-0 flex-1">
                  <span className="font-bold">משמר #{String(m.id).padStart(2, "0")}</span>
                  <span className="text-muted"> · {fmtDate(m.gregorian_date)} · {m.topic ?? "בלי נושא"}</span>
                </span>
                <Chip kind="red">{g.count} באיחור</Chip>
              </summary>
              <div className="space-y-4 px-4 pb-4">
                {g.phases.map(({ phase, tasks }) => (
                  <div key={phase.key}>
                    <p className="mb-2 font-bold">{phase.icon} {phase.label} <span className="text-muted">({tasks.length})</span></p>
                    <ul className="space-y-2">
                      {tasks.map((t) => (
                        <li key={t.id} className="flex items-center gap-3 rounded-xl border border-line px-3 py-2">
                          <div className="min-w-0 flex-1">
                            <p>⏰ <span className="font-bold">{clean(t.task_description)}</span></p>
                            <p className="text-sm text-late">{deadline(t, today).nudge}</p>
                          </div>
                          <CheckButton task={t} onToggle={onToggle} />
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            </details>
          );
        })}
      </div>
    </>
  );
}

function MiniCard({ m, prog, today }: { m: Mishmar; prog: Progress; today: Date }) {
  const cd = countdown(m, today);
  return (
    <Card className="!p-4">
      <a href={`#/m/${m.id}`} className="font-bold text-navy underline-offset-2 hover:underline">
        #{String(m.id).padStart(2, "0")} · {fmtDate(m.gregorian_date)} <span className="text-sm">· לתיק ←</span>
      </a>
      <div className="mt-1.5 flex flex-wrap gap-1.5">
        {cd && <Chip kind={cd.kind}>{cd.text}</Chip>}
        {m.owners.length ? <Chip kind="blue">👥 {m.owners.join(" · ")}</Chip> : <Chip kind="gray">צוות</Chip>}
      </div>
      <ol className="mt-3 flex items-start" aria-label="שלבים ותאריכים">
        {prog.phases.map((ph, i) => {
          const due = phaseDue(ph);
          const late = Boolean(due && !ph.complete && due < today);
          return (
            <li key={ph.key} className="flex flex-1 items-start">
              <div className="flex w-full flex-col items-center text-center">
                <span aria-hidden className={`grid h-7 w-7 place-items-center rounded-full border text-xs
                  ${ph.complete ? "border-navy bg-navy text-white" : i === prog.current ? "border-navy bg-navy-soft" : "border-line"}`}>
                  {ph.complete ? "✓" : ph.icon}
                </span>
                <span className="mt-0.5 text-[11px] text-muted">{ph.label}</span>
                <span className={`text-[11px] ${late ? "font-bold text-late" : "text-muted"}`}>
                  {due ? `${due.getUTCDate()}.${due.getUTCMonth() + 1}` : "—"}
                </span>
              </div>
              {i < prog.phases.length - 1 && <span aria-hidden className={`mt-3.5 h-px flex-1 ${ph.complete ? "bg-navy" : "bg-line"}`} />}
            </li>
          );
        })}
      </ol>
    </Card>
  );
}

// ---------------------------------------------------------------- screens

function HomeScreen({ home, today, onToggle, alert, preview }: {
  home: Home; today: Date; onToggle?: (t: Task) => void; alert?: string | null; preview?: Preview;
}) {
  const data = useMemo(() => {
    const byMid = new Map<number, Task[]>();
    for (const t of home.tasks) byMid.set(t.mishmar_id, [...(byMid.get(t.mishmar_id) ?? []), t]);
    const prog = new Map(home.mishmarim.map((m) => [m.id, progress(m, byMid.get(m.id) ?? [])]));
    const hero = heroOf(home.mishmarim, today);
    // overdue anywhere is the one thing allowed to jump the phase queue
    const late = home.tasks.filter((t) => t.mishmar_id !== hero?.id && deadline(t, today).overdue);
    const others = home.mishmarim.filter((m) => m.id !== hero?.id)
      .sort((a, b) => (parseDate(a.gregorian_date)?.getTime() ?? 0) - (parseDate(b.gregorian_date)?.getTime() ?? 0));
    const done = home.tasks.filter((t) => t.status === "DONE");
    return { prog, hero, late: lateByMishmar(late, home.mishmarim), others, done };
  }, [home, today]);

  return (
    <Shell name={home.me.name} alert={alert} preview={preview}>
      <h1 className="font-display text-3xl font-extrabold text-navy">שלום, {home.me.name}</h1>
      {data.late.length > 0 && <LateSection groups={data.late} today={today} onToggle={onToggle} />}
      {data.hero && (
        <>
          <H2>המשמר הבא שלי</H2>
          <Hero m={data.hero} prog={data.prog.get(data.hero.id)!} me={home.me.name} today={today} onToggle={onToggle} />
        </>
      )}
      {data.others.length > 0 && (
        <>
          <H2>שאר המשמרים שלי</H2>
          <p className="mb-3 text-sm text-muted">הם מחכים בתור — כל אחד ייפתח כשיגיע זמנו.</p>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {data.others.map((m) => <MiniCard key={m.id} m={m} prog={data.prog.get(m.id)!} today={today} />)}
          </div>
        </>
      )}
      {data.done.length > 0 && (
        <details className="mt-8 rounded-2xl border border-line bg-white">
          <summary className="flex items-center gap-2 px-4 py-3">
            <span className="chev text-muted" aria-hidden>‹</span>
            <span className="font-bold">✅ הושלמו ({data.done.length})</span>
          </summary>
          <div className="grid gap-2 px-4 pb-4 sm:grid-cols-2">
            {data.done.map((t) => <TaskCard key={t.id} t={t} today={today} onToggle={onToggle} />)}
          </div>
        </details>
      )}
    </Shell>
  );
}

// one evening on the instructor's list: a door to its workfile
function EveningLink({ m, today }: { m: Mishmar; today: Date }) {
  const cd = countdown(m, today);
  return (
    <a href={`#/m/${m.id}`} className="block rounded-xl border border-line bg-white px-4 py-3 hover:border-navy">
      <span className="font-bold text-navy">#{String(m.id).padStart(2, "0")} · {fmtDate(m.gregorian_date)}</span>
      <span className="mt-0.5 block text-sm">
        {m.topic ? clean(m.topic) : <span className="text-muted">הנושא עוד לא נסגר</span>}
      </span>
      <span className="mt-1.5 flex flex-wrap gap-1.5">
        {cd && <Chip kind={cd.kind}>{cd.text}</Chip>}
        {m.owners.length ? <Chip kind="blue">👥 {m.owners.join(" · ")}</Chip> : <Chip kind="gray">צוות</Chip>}
      </span>
    </a>
  );
}

// The instructor's way in: every evening of the season, each a workfile to
// work on as a pair does (saved in the instructor's name); every trainee, one
// tap to see that trainee's home exactly as they will; and the linking of
// Google addresses.
function InstructorScreen({ me, trainees, mishmarim, today, opening, onPick, alert }: {
  me: Trainee; trainees: Trainee[]; mishmarim: Mishmar[]; today: Date;
  opening: number | null; onPick: (t: Trainee) => void; alert?: string | null;
}) {
  const [coming, past] = useMemo(() => {
    const at = (m: Mishmar) => parseDate(m.gregorian_date)?.getTime() ?? Number.POSITIVE_INFINITY;
    const sorted = [...mishmarim].sort((a, b) => at(a) - at(b) || a.id - b.id);
    const now = today.getTime();
    return [sorted.filter((m) => at(m) >= now), sorted.filter((m) => at(m) < now).reverse()];
  }, [mishmarim, today]);
  return (
    <Shell name={me.name} alert={alert}>
      <h1 className="font-display text-3xl font-extrabold text-navy">שלום, {me.name}</h1>
      <p className="mt-2 text-muted">
        כל תיק משמר פתוח כאן לעבודה, כמו אצל הזוג — מה שמשנים בו נשמר בשמך.
      </p>
      <a href="#/accounts"
         className="mt-4 inline-block rounded-xl border border-navy px-4 py-2 font-bold text-navy hover:bg-navy-soft">
        🔗 שיוך חשבונות
      </a>
      <H2>המשמרים הבאים</H2>
      {coming.length === 0 ? (
        <p className="text-muted">אין משמרים נוספים העונה.</p>
      ) : (
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {coming.map((m) => <EveningLink key={m.id} m={m} today={today} />)}
        </div>
      )}
      {past.length > 0 && (
        <details className="mt-6 rounded-2xl border border-line bg-white">
          <summary className="flex items-center gap-2 px-4 py-3">
            <span className="chev text-muted" aria-hidden>‹</span>
            <span className="font-bold">משמרים שעברו ({past.length})</span>
          </summary>
          <div className="grid gap-2 px-4 pb-4 sm:grid-cols-2 lg:grid-cols-3">
            {past.map((m) => <EveningLink key={m.id} m={m} today={today} />)}
          </div>
        </details>
      )}
      <H2>החניכים</H2>
      <p className="mb-3 text-sm text-muted">
        המסך של כל חניך, בדיוק כפי שהוא רואה אותו — לבדוק לפני ששולחים את הקישור. סימון ✓ במצב הזה לא נשמר.
      </p>
      {trainees.length === 0 ? (
        <p className="text-muted">אין עדיין חניכים במערכת.</p>
      ) : (
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {trainees.map((t) => (
            <button key={t.id} type="button" onClick={() => onPick(t)} disabled={opening !== null}
                    className="rounded-xl border border-line bg-white px-4 py-3 text-start font-bold text-navy hover:border-navy disabled:opacity-60">
              {opening === t.id ? "טוען…" : t.name}
            </button>
          ))}
        </div>
      )}
    </Shell>
  );
}

// A build setting that cannot work: say which one and where it is fixed — a
// blank page tells nobody anything. The demo stays one tap away.
const CONFIG_HELP: Record<ConfigProblem, { title: string; body: string }> = {
  url: {
    title: "כתובת הפרויקט בהגדרות האתר לא תקינה",
    body: "ההגדרה VITE_SUPABASE_URL צריכה להיות כתובת הפרויקט ב-Supabase, בצורה https://abcd.supabase.co — " +
      "בלי מירכאות ובלי שום דבר אחרי ‎.co. מתקנים בריפו mishmar ב-GitHub: Settings ← Secrets and variables ← " +
      "Actions ← Variables, ומריצים שוב את «Publish the site».",
  },
  key: {
    title: "המפתח בהגדרות האתר לא מזוהה",
    body: "ההגדרה VITE_SUPABASE_ANON_KEY צריכה להיות המפתח הציבורי של Supabase: Project Settings ← API Keys ← " +
      "Publishable key (מתחיל ב-sb_publishable_), או המפתח anon. מתקנים ב-Variables של הריפו mishmar " +
      "ומריצים שוב את «Publish the site».",
  },
  secret_key: {
    title: "⚠️ בהגדרות האתר הוזן המפתח הסודי",
    body: "בהגדרה VITE_SUPABASE_ANON_KEY נמצא מפתח סודי של Supabase. צריך להחליף אותו מיד במפתח הציבורי " +
      "(Publishable key), ולהחליף ב-Supabase את המפתח הסודי עצמו.",
  },
};

function ConfigScreen({ problem }: { problem: ConfigProblem }) {
  const help = CONFIG_HELP[problem];
  return (
    <Centered>
      <p className="font-display text-lg font-extrabold text-late" role="alert">{help.title}</p>
      <p className="mt-2 text-sm text-muted">{help.body}</p>
      <a href="?demo" className="mt-4 inline-block text-sm font-bold text-navy underline underline-offset-2">
        למסך החניך במצב הדגמה ←
      </a>
    </Centered>
  );
}

export default function App() {
  const route = useRoute();
  const [load, update, reloadHome] = useHome();
  // back on the home from a workfile: what was ticked there shows here too
  const from = useRef(route);
  useEffect(() => {
    if (from.current !== null && route === null) reloadHome();
    from.current = route;
  }, [route]);
  const today = useMemo(
    () => (demoMode && load.kind === "ok" ? parseDate(load.home.as_of) ?? localToday() : localToday()),
    [load],
  );
  const [saveError, setSaveError] = useState<string | null>(null);
  useEffect(() => {
    if (!saveError) return;
    const timer = setTimeout(() => setSaveError(null), 6000);
    return () => clearTimeout(timer);
  }, [saveError]);
  // one save at a time per task, in tap order: two quick taps must reach the
  // database in the order they were made
  const queue = useRef(new Map<number, Promise<void>>());
  // back to the tab (a phone woken, another app left): read the home again —
  // after any ✓ still on its way — so what the partner or the instructor
  // changed meanwhile shows. Quietly: the screen stays until the answer.
  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState !== "visible") return;
      void Promise.all([...queue.current.values()]).then(() => reloadHome());
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, []);

  const setStatus = (id: number, status: Status, onlyIf?: Status) =>
    update((h) => ({
      ...h,
      tasks: h.tasks.map((x) =>
        x.id === id && (onlyIf === undefined || x.status === onlyIf) ? { ...x, status } : x),
    }));

  // ✓ marks DONE; undoing returns the task to «in progress», as the Streamlit
  // home's «↩ החזר לתהליך» does. The screen changes first and the save follows,
  // so a tap never waits on the network. The demo sends nothing anywhere.
  const onToggle = (t: Task) => {
    const next: Status = t.status === "DONE" ? "IN PROGRESS" : "DONE";
    setSaveError(null);
    setStatus(t.id, next);
    if (demoMode || !supabase) return;
    const sb = supabase;
    const job = (queue.current.get(t.id) ?? Promise.resolve()).then(async () => {
      const { data, error } = await sb.rpc("v2_set_task_status", { p_task_id: t.id, p_status: next });
      if (error || (data as { status?: string } | null)?.status !== "ok") {
        setStatus(t.id, t.status, next);   // back as it was, unless tapped again since
        setSaveError("הסימון לא נשמר. בדקו את החיבור ונסו שוב.");
      }
    });
    queue.current.set(t.id, job);
  };

  // The instructor's view of one trainee: the trainee's own answer, read-only.
  // A ✓ changes this screen and nothing else — the door would refuse it anyway.
  const [preview, setPreview] = useState<{ name: string; home: Home } | null>(null);
  const [opening, setOpening] = useState<number | null>(null);
  useEffect(() => {
    if (load.kind !== "instructor") setPreview(null);     // signed out: no view to come back to
  }, [load.kind]);
  const openPreview = async (t: Trainee) => {
    if (!supabase) return;
    setSaveError(null);
    setOpening(t.id);
    const { data, error } = await supabase.rpc("v2_home_as", { p_student_id: t.id });
    setOpening(null);
    if (error || (data as { status?: string } | null)?.status !== "ok") {
      setSaveError(`המסך של ${t.name} לא נפתח. נסו שוב.`);
      return;
    }
    setPreview({ name: t.name, home: data as Home });
  };
  const togglePreview = (t: Task) => {
    const next: Status = t.status === "DONE" ? "IN PROGRESS" : "DONE";
    setPreview((p) => p && {
      ...p, home: { ...p.home, tasks: p.home.tasks.map((x) => (x.id === t.id ? { ...x, status: next } : x)) },
    });
  };

  if (configProblem && !askedForDemo) return <ConfigScreen problem={configProblem} />;

  switch (load.kind) {
    case "loading":
      return <Centered><p className="text-muted">טוען…</p></Centered>;
    case "signed_out":
      return (
        <Centered>
          <p className="font-display text-xl font-extrabold text-navy">משמרים · מדרשת עין פרת</p>
          <p className="mt-2 text-sm text-muted">היכנסו עם חשבון הגוגל שאיתו נרשמתם אצל המדריך.</p>
          <button type="button" onClick={signIn}
                  className="mt-5 w-full rounded-xl bg-navy px-4 py-3 font-bold text-white hover:bg-navy/90">
            כניסה עם Google
          </button>
          {/* Google's consent screen links the same page (Branding → privacy
              policy); relative, so it lives under /mishmar/ too */}
          <a href="privacy.html" className="mt-4 inline-block text-xs text-muted underline underline-offset-2">
            מדיניות פרטיות
          </a>
        </Centered>
      );
    case "not_linked":
      return (
        <Centered>
          <p>התחברת בתור <span dir="ltr" className="font-bold">{load.email}</span>, אבל הכתובת הזו עדיין לא משויכת לאף חניך.</p>
          <p className="mt-2 text-sm text-muted">
            בקשו מהמדריך לשייך את הכתובת. היא כבר מופיעה אצלו באתר, ברשימת «ניסו להיכנס», ואחרי השיוך מרעננים את הדף.
          </p>
          {/* an instructor whose address is not on the instructor's row yet
              lands here too — it must not read as a fault */}
          <div className="mt-5 rounded-xl bg-navy-soft px-4 py-3 text-sm">
            <p>
              <span className="font-bold">חשבון של המדריך?</span> את הכתובת של המדריך משייכים פעם אחת ב-SQL Editor
              של Supabase:
            </p>
            <code dir="ltr" className="mt-1 block break-all rounded bg-white px-2 py-1 text-start text-xs">
              select v2_private.set_instructor_email('{load.email}');
            </code>
            <a href="?demo" className="mt-2 inline-block font-bold text-navy underline underline-offset-2">
              למסך החניך במצב הדגמה ←
            </a>
          </div>
          <button type="button" onClick={signOut} className="mt-4 text-sm underline">התנתקות</button>
        </Centered>
      );
    case "wrong_provider":
      return (
        <Centered>
          <p>הכניסה היא עם חשבון Google בלבד.</p>
          <button type="button" onClick={signOut} className="mt-4 text-sm underline">התנתקות</button>
        </Centered>
      );
    case "error":
      return <Centered><p className="text-late">משהו השתבש: {load.message}</p></Centered>;
    case "stale":
      // the site was published before the database caught up (v2.sql not run
      // again yet): say so plainly, not as a broken button
      return (
        <Centered>
          <p className="font-display text-lg font-extrabold text-navy" role="alert">האתר מחכה לעדכון של בסיס הנתונים</p>
          <p className="mt-2 text-sm text-muted">
            האתר התעדכן, אבל בסיס הנתונים עוד לא. המדריך צריך להריץ שוב את הקובץ v2.sql ב-SQL Editor של Supabase.
            אחרי זה מרעננים את הדף.
          </p>
          <button type="button" onClick={signOut} className="mt-4 text-sm underline">התנתקות</button>
        </Centered>
      );
    case "instructor": {
      const exit = { name: preview?.name ?? "", onExit: () => { setPreview(null); window.location.hash = "#/"; } };
      if (typeof route === "number") {
        // from a trainee's home as they see it: their view, nothing saved;
        // from the list of evenings: the workfile to work on
        return <WorkfileScreen key={route} mid={route} preview={preview ? exit : undefined} />;
      }
      if (route === "accounts") return <AccountsScreen me={load.me.name} />;
      return preview ? (
        <HomeScreen home={preview.home} today={today} onToggle={togglePreview} alert={saveError} preview={exit} />
      ) : (
        <InstructorScreen me={load.me} trainees={load.trainees} mishmarim={load.mishmarim} today={today}
                          opening={opening} onPick={openPreview} alert={saveError} />
      );
    }
    case "ok":
      if (typeof route === "number") return <WorkfileScreen key={route} mid={route} />;
      return <HomeScreen home={load.home} today={today} onToggle={onToggle} alert={saveError} />;
  }
}
