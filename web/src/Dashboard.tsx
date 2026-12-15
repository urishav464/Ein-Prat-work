// The instructor's home — the Streamlit dashboard (app._dashboard_body), moved
// here in stage 3 of leaving Streamlit. One read (v2_my_home with
// v2_private.dashboard_of): every evening, task, slot, journal line and budget
// line of the season; everything below is derived from it on the screen. The
// writes are a ✓ on a late task (v2_set_task_status, as on any home) and the
// evening's start hour (v2_set_start_time, the instructor's only). The pairs
// are changed by scripts/assign_trainees.py and its migration, not here.
import { useMemo, useState, type FormEvent } from "react";
import {
  EVENING_START, PER_MISHMAR_BUDGET_NIS, START_TIMES, budgetSummary, clean, countdown, deadline, fmtDate, fmtNis,
  heDays, lateByMishmar, needsAttention, parseDate, progress, speakerSlot, waitingByMishmar,
  type DashMishmar, type Dashboard, type LateGroup, type Mishmar, type Task,
} from "./model";
import { supabase } from "./supabase";
import { Card, CheckButton, Chip, H2, PhaseAxis, Shell } from "./ui";

type Trainee = { id: number; name: string };

const nn = (id: number) => String(id).padStart(2, "0");
// app._he_count
const count = (n: number, one: string, many: string) => (n === 1 ? one : `${n} ${many}`);
const pairOf = (m: Mishmar) => (!m.is_staff_built && m.owners.length ? m.owners.join(" · ") : "צוות");

export default function DashboardScreen({ dash, today, onToggle, opening, onPick, alert, notice, onStartTime }: {
  dash: Dashboard; today: Date; onToggle?: (t: Task) => void;
  opening: number | null; onPick: (t: Trainee) => void;
  alert?: string | null; notice?: string | null;
  // the hour saved: the screen takes it at once
  onStartTime: (ids: number[], stamp: string) => void;
}) {
  const data = useMemo(() => {
    const tasksBy = new Map<number, Task[]>();
    for (const t of dash.tasks) tasksBy.set(t.mishmar_id, [...(tasksBy.get(t.mishmar_id) ?? []), t]);
    const prog = new Map(dash.mishmarim.map((m) => [m.id, progress(m, tasksBy.get(m.id) ?? [])]));
    const at = (m: Mishmar) => parseDate(m.gregorian_date)?.getTime() ?? Number.POSITIVE_INFINITY;
    const sorted = [...dash.mishmarim].sort((a, b) => at(a) - at(b) || a.id - b.id);
    // app._dashboard_body: an evening with no readable date counts as coming
    const upcoming = sorted.filter((m) => (parseDate(m.gregorian_date) ?? today) >= today);
    const past = sorted.filter((m) => !upcoming.includes(m)).reverse();
    const overdue = dash.tasks.filter((t) => deadline(t, today).overdue);
    const overBy = new Map<number, number>();
    for (const t of overdue) overBy.set(t.mishmar_id, (overBy.get(t.mishmar_id) ?? 0) + 1);
    const slotsBy = new Map<number, typeof dash.slots>();
    for (const l of dash.slots) slotsBy.set(l.mishmar_id, [...(slotsBy.get(l.mishmar_id) ?? []), l]);
    return {
      prog, upcoming, past, overdue, overBy, slotsBy,
      late: lateByMishmar(overdue, dash.mishmarim),
      waiting: waitingByMishmar(dash.journal),
      attention: needsAttention(dash.mishmarim, dash.slots, dash.journal, today),
      budget: budgetSummary(dash.mishmarim, today),
      done: dash.tasks.filter((t) => t.status === "DONE").length,
    };
  }, [dash, today]);

  const withTopic = dash.mishmarim.filter((m) => m.topic).length;
  const avg = data.budget.avgPerPast;
  const total = dash.tasks.length;

  return (
    <Shell name={dash.me.name} alert={alert} notice={notice}>
      <h1 className="font-display text-3xl font-extrabold text-navy">שלום, {dash.me.name}</h1>
      <nav className="mt-4 flex flex-wrap gap-2" aria-label="עוד במערכת">
        <a href="#/speakers" className="rounded-xl border border-navy px-4 py-2 font-bold text-navy hover:bg-navy-soft">
          👥 מאגר המרצים
        </a>
        <a href="#/accounts" className="rounded-xl border border-navy px-4 py-2 font-bold text-navy hover:bg-navy-soft">
          🔗 שיוך חשבונות
        </a>
      </nav>

      {/* four tiles: two across on a phone, four on a desktop */}
      <div className="mt-6 grid grid-cols-2 gap-2 sm:grid-cols-4" data-metrics>
        <Metric label="משמרים" value={String(dash.mishmarim.length)} />
        <Metric label="עם נושא סגור" value={`${withTopic} / ${dash.mishmarim.length}`} />
        <Metric label="סה״כ הוצאות" value={fmtNis(data.budget.totalSpent)} />
        <Metric label="ממוצע הוצאות למשמר" value={avg === null ? "—" : fmtNis(avg)}
                delta={avg === null ? null : avg === PER_MISHMAR_BUDGET_NIS ? "בדיוק כאינדיקציה"
                  : `${fmtNis(Math.abs(avg - PER_MISHMAR_BUDGET_NIS))} ${avg > PER_MISHMAR_BUDGET_NIS ? "מעל לאינדיקציה" : "מתחת לאינדיקציה"}`} />
      </div>
      <p className="mt-2 text-sm text-muted">
        {avg === null ? "עוד לא התקיים משמר"
          : `הממוצע הוא על פני ${count(data.budget.pastCount, "משמר אחד שהתקיים", "משמרים שהתקיימו")} · `
            + `מול אינדיקציה של ${fmtNis(PER_MISHMAR_BUDGET_NIS)} למשמר`}
      </p>
      {total > 0 && (
        <div className="mt-4">
          <div className="h-2 overflow-hidden rounded-full bg-line" role="progressbar"
               aria-valuenow={Math.round((data.done / total) * 100)} aria-valuemin={0} aria-valuemax={100}>
            <div className="h-full rounded-full bg-navy" style={{ width: `${(data.done / total) * 100}%` }} />
          </div>
          <p className="mt-1 text-sm text-muted">התקדמות העונה: {data.done}/{total} משימות הושלמו</p>
        </div>
      )}

      <Attention a={data.attention} />

      <H2>עבר את התאריך המומלץ</H2>
      {data.overdue.length === 0 ? (
        <p className="rounded-xl bg-[#e6f4ea] px-4 py-3 text-[#137333]">שום משימה לא עברה את התאריך המומלץ שלה.</p>
      ) : (
        <>
          <p className="mb-3 text-sm text-muted">
            {count(data.overdue.length, "משימה אחת פתוחה", "משימות פתוחות")}{" "}
            {data.overBy.size === 1 ? "במשמר אחד" : `ב-${data.overBy.size} משמרים`}{" "}
            {data.overdue.length === 1 ? "עברה" : "עברו"} את התאריך המומלץ. לחניכים זה מוצג כתזכורת רכה — כאן זה מוצג
            כדי שתדע איפה להתערב.
          </p>
          <LateGroups groups={data.late} today={today} onToggle={onToggle} />
        </>
      )}

      <H2>צינור המשמרים</H2>
      <p className="mb-3 text-sm text-muted">
        כל משמר, איפה הוא עומד בבנייה, ומי מחזיק אותו. לפי סדר הערבים — כל כרטיס פותח את תיק המשמר, לעבודה כמו אצל
        הזוג: מה שמשנים בו נשמר בשמך.
      </p>
      {data.upcoming.length === 0 ? (
        <p className="text-muted">אין משמרים נוספים העונה.</p>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" data-pipeline>
          {data.upcoming.map((m) => (
            <PipelineCard key={m.id} m={m} today={today} data={data} />
          ))}
        </div>
      )}
      {data.past.length > 0 && (
        <details className="mt-4 rounded-2xl border border-line bg-white" data-past>
          <summary className="flex items-center gap-2 px-4 py-3">
            <span className="chev text-muted" aria-hidden>‹</span>
            <span className="font-bold">🌙 משמרים שהתקיימו ({data.past.length})</span>
          </summary>
          <div className="grid gap-3 px-4 pb-4 sm:grid-cols-2 lg:grid-cols-3">
            {data.past.map((m) => <PipelineCard key={m.id} m={m} today={today} data={data} />)}
          </div>
        </details>
      )}

      <div className="mt-8 space-y-3">
        <BudgetDetails dash={dash} summary={data.budget} />
        <StartTime dash={dash} upcoming={data.upcoming} onSaved={onStartTime} />
      </div>

      <H2>החניכים</H2>
      <p className="mb-3 text-sm text-muted">
        המסך של כל חניך, בדיוק כפי שהוא רואה אותו — לבדוק לפני ששולחים את הקישור. סימון ✓ במצב הזה לא נשמר. הזוגות
        מופיעים על כרטיסי המשמרים; משנים אותם בקובץ השיבוץ, לא כאן.
      </p>
      {dash.trainees.length === 0 ? (
        <p className="text-muted">אין עדיין חניכים במערכת.</p>
      ) : (
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3" data-trainees>
          {dash.trainees.map((t) => (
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

function Metric({ label, value, delta }: { label: string; value: string; delta?: string | null }) {
  return (
    <div className="rounded-2xl border border-line bg-white px-4 py-3">
      <p className="text-sm text-muted">{label}</p>
      <p className="font-display text-2xl font-extrabold text-navy" dir="auto">{value}</p>
      {delta && <p className="text-xs text-muted">{delta}</p>}
    </div>
  );
}

// app._needs_attention — shown only when there is something in it
function Attention({ a }: { a: ReturnType<typeof needsAttention> }) {
  if (!a.total) return null;
  return (
    <>
      <H2>מה דורש התערבות ({a.total})</H2>
      <p className="mb-3 text-sm text-muted">ארבעה דברים שמעכבים ערב ואף לוח משימות לא מראה.</p>
      <Card>
        <ul className="space-y-2" data-attention>
          {a.noTopic.map(({ m, days }) => (
            <li key={`t${m.id}`}>
              🎯 <a href={`#/m/${m.id}`} className="font-bold text-navy underline-offset-2 hover:underline">#{nn(m.id)}</a>{" "}
              בעוד {heDays(days)} ועדיין ללא נושא — {pairOf(m)}
            </li>
          ))}
          {a.openSlots.map(({ m, days, n }) => (
            <li key={`s${m.id}`}>
              🎤 <a href={`#/m/${m.id}`} className="font-bold text-navy underline-offset-2 hover:underline">#{nn(m.id)}</a>{" "}
              בעוד {heDays(days)} · {count(n, "מקטע אחד", "מקטעים")} בלי מרצה — {pairOf(m)}
            </li>
          ))}
          {a.collisions.map(({ name, ids }) => (
            <li key={`c${name}`}>
              ⚠️ <span className="font-bold">{clean(name)}</span> מופיע/ה בשני משמרים:{" "}
              {ids.map((i, k) => (
                <span key={i}>{k > 0 && ", "}
                  <a href={`#/m/${i}`} className="text-navy underline underline-offset-2">#{nn(i)}</a>
                </span>
              ))}{" "}
              — ודאו שזה מכוון, ושלא שני זוגות פונים לאותו אדם.
            </li>
          ))}
          {a.waiting.map(({ name, days }) => (
            <li key={`w${name}`}>
              📩 <span className="font-bold">{clean(name)}</span> — נשלחה פנייה לפני {heDays(days)} ואין תשובה.
            </li>
          ))}
        </ul>
      </Card>
    </>
  );
}

// app._late_by_mishmar on the dashboard: one folding row per evening, its
// phases inside, a ✓ and a door on every task — but the invitation, which is
// designed and sent outside the app: there is nowhere for a door to lead
function LateGroups({ groups, today, onToggle }: { groups: LateGroup[]; today: Date; onToggle?: (t: Task) => void }) {
  return (
    <div className="space-y-2" data-late>
      {groups.map((g) => {
        const m = g.mishmar;
        const topic = clean(m.topic ?? "בלי נושא");
        const who = [...m.owners].sort().join(" + ") || "צוות";
        return (
          <details key={m.id} open={groups.length === 1} className="rounded-2xl border border-line bg-white">
            <summary className="flex items-center gap-2 px-4 py-3">
              <span className="chev text-muted" aria-hidden>‹</span>
              <span className="min-w-0 flex-1">
                <span className="font-bold">משמר #{nn(m.id)}</span>
                <span className="text-muted"> · {fmtDate(m.gregorian_date)} · {topic.length > 48 ? `${topic.slice(0, 47)}…` : topic} · 👥 {who}</span>
              </span>
              <Chip kind="red">{g.count} באיחור</Chip>
            </summary>
            <div className="space-y-4 px-4 pb-4">
              {g.phases.map(({ phase, tasks }) => (
                <div key={phase.key}>
                  <p className="mb-2 font-bold">{phase.icon} {phase.label} <span className="text-muted">({tasks.length})</span></p>
                  <ul className="space-y-2">
                    {tasks.map((t) => (
                      <li key={t.id} className="flex items-center gap-2 rounded-xl border border-line px-3 py-2" data-task={t.id}>
                        <div className="min-w-0 flex-1">
                          <p>⏰ <span className="font-bold">{clean(t.task_description)}</span></p>
                          <p className="text-sm text-late">{deadline(t, today).nudge}</p>
                        </div>
                        {t.category !== "הזמנה" && (
                          <a href={`#/m/${m.id}/t/${t.id}`} title="פותח את המשמר הזה, במקום שבו סוגרים את המשימה"
                             className="shrink-0 rounded-lg px-2 py-1 text-sm font-bold text-navy hover:bg-navy-soft">
                            פתח ↗
                          </a>
                        )}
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
  );
}

// app._mishmar_card — the whole card is the door to the evening's workfile
function PipelineCard({ m, today, data }: {
  m: DashMishmar; today: Date;
  data: { prog: Map<number, ReturnType<typeof progress>>; overBy: Map<number, number>;
          slotsBy: Map<number, Dashboard["slots"]>; waiting: Map<number, number> };
}) {
  const cd = countdown(m, today);
  const over = data.overBy.get(m.id) ?? 0;
  const slots = (data.slotsBy.get(m.id) ?? []).filter(speakerSlot);
  const closed = slots.filter((l) => l.speaker_name).length;
  const waiting = data.waiting.get(m.id) ?? 0;
  const spent = Number(m.budget_used || 0);
  const bits: string[] = [];
  if (slots.length) bits.push(`🎤 ${closed}/${slots.length} מרצים סגורים`);
  else if (m.topic) bits.push("🎤 אין עדיין מבנה ערב");
  if (waiting) bits.push(`📩 ${waiting} ${waiting === 1 ? "ממתין" : "ממתינים"} לתשובה`);
  if (spent) bits.push(`💰 ${fmtNis(spent)} עד כה`);
  return (
    <a href={`#/m/${m.id}`} className="block rounded-2xl border border-line bg-white p-4 hover:border-navy" data-card={m.id}>
      <span className="block font-bold text-navy">
        #{nn(m.id)} · {fmtDate(m.gregorian_date)} · {m.topic ? clean(m.topic) : <span className="text-muted">ללא נושא</span>}
      </span>
      <span className="mt-1.5 flex flex-wrap gap-1.5">
        {cd && <Chip kind={cd.kind}>{cd.text}</Chip>}
        {pairOf(m) === "צוות" ? <Chip kind="gray">צוות</Chip> : <Chip kind="blue">👥 {pairOf(m)}</Chip>}
        {over > 0 && <Chip kind="red">{over} באיחור</Chip>}
      </span>
      <PhaseAxis prog={data.prog.get(m.id)!} today={today} />
      {bits.length > 0 && <span className="mt-2 block text-sm text-muted">{bits.join(" · ")}</span>}
    </a>
  );
}

// «💰 תקציב — מה עלו המשמרים שכבר התקיימו»: no seasonal ceiling — a running
// record; one evening over the indication is not an error
function BudgetDetails({ dash, summary }: { dash: Dashboard; summary: ReturnType<typeof budgetSummary> }) {
  const past = summary.per.filter((r) => r.past);
  return (
    <details className="rounded-2xl border border-line bg-white" data-budget>
      <summary className="flex items-center gap-2 px-4 py-3">
        <span className="chev text-muted" aria-hidden>‹</span>
        <span className="font-bold">💰 תקציב — מה עלו המשמרים שכבר התקיימו</span>
      </summary>
      <div className="px-4 pb-4">
        <p className="text-sm text-muted">
          אין תקרה עונתית — זהו מעקב הוצאות מצטבר. חריגה במשמר בודד <strong>אינה שגיאה</strong>: היא נמשכת מהסעיף
          התקציבי הכולל, ומשמרים זולים מאזנים אותה.
        </p>
        {past.length === 0 ? (
          <p className="mt-3 text-muted">עוד לא התקיים משמר. הרשימה תתמלא אחרי הערב הראשון.</p>
        ) : (
          <>
            <ul className="mt-3 divide-y divide-line">
              {past.map(({ m, spent }) => {
                const lines = dash.budget.filter((b) => b.mishmar_id === m.id);
                return (
                  <li key={m.id} className="py-2">
                    <p className="flex flex-wrap items-baseline justify-between gap-x-3">
                      <span>
                        <a href={`#/m/${m.id}`} className="font-bold text-navy underline-offset-2 hover:underline">#{nn(m.id)}</a>
                        <span className="text-muted"> · {fmtDate(m.gregorian_date)} · {m.topic ? clean(m.topic) : "—"}</span>
                      </span>
                      <span className="font-bold" dir="ltr">{fmtNis(spent)}</span>
                    </p>
                    <p className="text-sm text-muted">
                      {lines.length
                        ? lines.map((b) => `${clean(b.description || b.expense_type)}: ${fmtNis(Number(b.actual_cost || 0))}`).join(" · ")
                        : "לא נרשמו שורות"}
                    </p>
                  </li>
                );
              })}
            </ul>
            <p className="mt-2 text-sm text-muted">
              סה״כ {fmtNis(summary.pastSpent)} על פני {count(summary.pastCount, "משמר אחד", "משמרים")} · ממוצע{" "}
              {fmtNis(summary.avgPerPast ?? 0)} מול אינדיקציה של {fmtNis(PER_MISHMAR_BUDGET_NIS)}.
            </p>
          </>
        )}
      </div>
    </details>
  );
}

type StartAnswer = { status?: string; stamp?: string; saved?: number[] };

// «🕗 שעת ההתחלה של הערב» — the whole clock of an evening derives from it, so
// it is the instructor's call (app._save_start_time_clicked)
function StartTime({ dash, upcoming, onSaved }: {
  dash: Dashboard; upcoming: DashMishmar[]; onSaved: (ids: number[], stamp: string) => void;
}) {
  const first = upcoming[0] ?? dash.mishmarim[0];
  const hourOf = (m: DashMishmar | undefined) => {
    const h = m?.start_time || EVENING_START;
    return START_TIMES.includes(h) ? h : EVENING_START;
  };
  const [mid, setMid] = useState<number | null>(first?.id ?? null);
  const [hhmm, setHhmm] = useState(hourOf(first));
  const [all, setAll] = useState(false);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<{ ok: boolean; text: string } | null>(null);
  const moved = dash.mishmarim.filter((m) => (m.start_time || EVENING_START) !== EVENING_START);

  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (busy || mid === null || !supabase) return;
    const targets = all ? upcoming.map((m) => m.id) : [mid];
    if (!targets.length) return;
    setBusy(true);
    setSaid(null);
    let answer: StartAnswer | null = null;
    try {
      const { data, error } = await supabase.rpc("v2_set_start_time", { p_mishmar_ids: targets, p_hhmm: hhmm });
      answer = error ? null : (data as StartAnswer | null);
    } catch {
      answer = null;
    } finally {
      setBusy(false);
    }
    if (!answer) return setSaid({ ok: false, text: "השעה לא נשמרה. בדקו את החיבור ונסו שוב." });
    if (answer.status === "forbidden") return setSaid({ ok: false, text: "רק המדריך קובע את שעת ההתחלה." });
    const saved = answer.saved ?? [];
    if (answer.status !== "ok" || !saved.length || !answer.stamp) {
      return setSaid({ ok: false, text: "השעה לא נשמרה — פורמט לא תקין" });
    }
    onSaved(saved, answer.stamp);
    setSaid({
      ok: true,
      text: saved.length > 1 ? `${saved.length} משמרים מתחילים ב-${answer.stamp} · שעות המקטעים חושבו מחדש`
        : `משמר #${nn(saved[0])} מתחיל ב-${answer.stamp}`,
    });
  };

  return (
    <details className="rounded-2xl border border-line bg-white" data-start>
      <summary className="flex items-center gap-2 px-4 py-3">
        <span className="chev text-muted" aria-hidden>‹</span>
        <span className="font-bold">🕗 שעת ההתחלה של הערב</span>
      </summary>
      <form onSubmit={save} className="px-4 pb-4">
        <p className="text-sm text-muted">
          כל שעות המקטעים נגזרות מהשעה הזו ומהמשכים — שינוי כאן מזרים מחדש את כל הערב. ברירת המחדל של העונה היא{" "}
          {EVENING_START}.
        </p>
        <p className="mt-1 text-sm text-muted">
          {moved.length ? `משמרים בשעה אחרת: ${moved.map((m) => `#${nn(m.id)} ב-${m.start_time}`).join(" · ")}`
            : `כל המשמרים מתחילים ב-${EVENING_START}.`}
        </p>
        <div className="mt-3 grid gap-3 sm:grid-cols-[1.4fr_1fr]">
          <label className="block text-sm font-bold">
            איזה משמר?
            <select value={mid ?? ""} disabled={all}
                    onChange={(e) => {
                      const id = Number(e.target.value);
                      setMid(id);
                      setHhmm(hourOf(dash.mishmarim.find((m) => m.id === id)));
                    }}
                    className="mt-1 block w-full rounded-xl border border-line bg-white px-3 py-2 font-normal">
              {dash.mishmarim.map((m) => (
                <option key={m.id} value={m.id}>#{nn(m.id)} · {fmtDate(m.gregorian_date)}</option>
              ))}
            </select>
          </label>
          <label className="block text-sm font-bold">
            שעת ההתחלה
            <select value={hhmm} onChange={(e) => setHhmm(e.target.value)} dir="ltr"
                    className="mt-1 block w-full rounded-xl border border-line bg-white px-3 py-2 text-end font-normal">
              {START_TIMES.map((h) => <option key={h} value={h}>{h}</option>)}
            </select>
          </label>
        </div>
        <label className="mt-3 flex items-center gap-2">
          <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} className="h-4 w-4 accent-navy" />
          להחיל על כל המשמרים שטרם התקיימו ({upcoming.length})
        </label>
        <button type="submit" disabled={busy || mid === null || (all && !upcoming.length)}
                className="mt-3 rounded-xl bg-navy px-4 py-2 font-bold text-white hover:bg-navy/90 disabled:opacity-50">
          {busy ? "שומר…" : "💾 שמור שעה"}
        </button>
        {said && (
          <p role={said.ok ? "status" : "alert"} className={`mt-2 text-sm font-semibold ${said.ok ? "text-[#137333]" : "text-late"}`}>
            {said.text}
          </p>
        )}
      </form>
    </details>
  );
}
