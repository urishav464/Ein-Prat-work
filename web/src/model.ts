// The trainee home's rules — a port of data_manager.py, so v2 and the Streamlit
// app answer the same questions the same way: dm.PHASES, dm.mishmar_progress,
// dm.annotate_deadline, the hero choice in app._student_body, and the late
// tasks folded per Mishmar (app._late_by_mishmar). Pure functions, no I/O.

export type Status = "TO DO" | "IN PROGRESS" | "DONE";

export interface Task {
  id: number;
  mishmar_id: number;
  task_description: string;
  status: Status;
  category: string | null;
  due_date: string | null; // ISO yyyy-mm-dd
  // the workfile's only (v2_workfile): the free text and the slot it is about
  details?: string | null;
  lesson_id?: number | null;
}

export interface Mishmar {
  id: number;
  gregorian_date: string; // d.m.yyyy — the repo's convention
  hebrew_date: string;
  mishmar_type: string | null;
  topic: string | null;
  is_staff_built: boolean;
  owners: string[];
}

export interface Home {
  status: "ok";
  as_of: string;
  me: { id: number; name: string };
  mishmarim: Mishmar[];
  tasks: Task[];
  v2?: number;              // the database's v2.sql version (version.ts)
}

// v2_accounts(): every row's linked Google address and last sign-in, and the
// Google sign-ins that are on no row — the instructor's only
export interface AccountRow {
  id: number;
  name: string;
  role: string;
  email: string | null;
  last_sign_in: string | null;
  me: boolean;
}
export interface Accounts {
  status: "ok";
  people: AccountRow[];
  pending: { email: string; last_sign_in: string | null }[];
}

export type PhaseKey = "topic" | "content" | "logistics" | "after";

export interface PhaseSpec {
  key: PhaseKey;
  label: string;
  icon: string;
  categories: string[];
}

// dm.PHASES — the four build phases and the task categories each one owns
export const PHASES: PhaseSpec[] = [
  { key: "topic", label: "נושא", icon: "🎯", categories: ["נושא"] },
  { key: "content", label: "מרצים ותוכן", icon: "🎤", categories: ["מרצים", "תוכן"] },
  { key: "logistics", label: "לוגיסטיקה", icon: "📦", categories: ["הזמנה", "כיבוד", "קישוט", "לוגיסטיקה", "יום המשמר"] },
  { key: "after", label: "אחרי הערב", icon: "🌙", categories: ["אחרי"] },
];

const PHASE_OF_CATEGORY: Record<string, PhaseKey> = Object.fromEntries(
  PHASES.flatMap((p) => p.categories.map((c) => [c, p.key])),
);

// A task with no category counts as content — the middle of the build — so an
// unclassified task can never silently vanish from every phase.
export function phaseOf(t: Task): PhaseKey {
  return PHASE_OF_CATEGORY[t.category ?? "תוכן"] ?? "content";
}

// app._clean — task text is written as markdown («…והמרצים *(אחרי)*»); outside
// a markdown renderer the markers would show literally. React escapes the rest.
export function clean(text: string | null | undefined): string {
  return (text ?? "").replace(/[`*]/g, "").trim();
}

// ---- dates: d.m.yyyy (mishmarim) and ISO (tasks), both to a UTC midnight

export function parseDate(s: string | null | undefined): Date | null {
  if (!s) return null;
  const dmy = /^\s*(\d{1,2})\.(\d{1,2})\.(\d{4})\s*$/.exec(s);
  if (dmy) return new Date(Date.UTC(+dmy[3], +dmy[2] - 1, +dmy[1]));
  const iso = /^(\d{4})-(\d{2})-(\d{2})/.exec(s);
  if (iso) return new Date(Date.UTC(+iso[1], +iso[2] - 1, +iso[3]));
  return null;
}

export function daysBetween(from: Date, to: Date): number {
  return Math.round((to.getTime() - from.getTime()) / 86_400_000);
}

export function fmtDate(s: string | null | undefined): string {
  const d = parseDate(s);
  return d ? `${d.getUTCDate()}.${d.getUTCMonth() + 1}.${d.getUTCFullYear()}` : (s ?? "");
}

// '1 ימים' reads as broken Hebrew to every trainee
export function heDays(n: number): string {
  return n === 1 ? "יום" : n === 2 ? "יומיים" : `${n} ימים`;
}

// and so does «1 משימות»
export function heTasks(n: number): string {
  return n === 1 ? "משימה אחת" : `${n} משימות`;
}

export interface Deadline {
  daysLeft: number | null;
  overdue: boolean;
  nudge: string;
}

// dm.annotate_deadline — the deck calls these dates a recommendation, so the
// wording stays soft and a DONE task never nags
export function deadline(t: Task, today: Date): Deadline {
  const out: Deadline = { daysLeft: null, overdue: false, nudge: "" };
  if (t.status === "DONE" || !t.due_date) return out;
  const due = parseDate(t.due_date);
  if (!due) return out;
  const days = daysBetween(today, due);
  out.daysLeft = days;
  if (days < 0) {
    out.overdue = true;
    out.nudge = `מומלץ היה לסגור ${heDays(-days)} קודם`;
  } else if (days === 0) {
    out.nudge = "מומלץ לסגור היום";
  } else if (days <= 3) {
    out.nudge = `מומלץ לסגור בעוד ${heDays(days)}`;
  }
  return out;
}

export interface Phase extends PhaseSpec {
  tasks: Task[];
  done: number;
  total: number;
  complete: boolean;
}

export interface Progress {
  phases: Phase[];
  current: number;
  done: number;
  total: number;
  pct: number;
  nextTask: Task | null;
}

const byDue = (a: Task, b: Task) => (a.due_date ?? "9999").localeCompare(b.due_date ?? "9999");

// dm.mishmar_progress — phase 1 completes when the topic is SET; an empty
// phase counts as complete only once it has been reached
export function progress(m: Mishmar, tasks: Task[]): Progress {
  const phases: Phase[] = [];
  for (const spec of PHASES) {
    const ts = tasks.filter((t) => phaseOf(t) === spec.key);
    const done = ts.filter((t) => t.status === "DONE").length;
    const reached = phases.every((p) => p.complete);
    let complete = ts.length ? done === ts.length : reached;
    if (spec.key === "topic") complete = Boolean(m.topic) || (ts.length > 0 && done === ts.length);
    phases.push({ ...spec, tasks: ts, done, total: ts.length, complete });
  }
  const firstOpen = phases.findIndex((p) => !p.complete);
  const current = firstOpen === -1 ? phases.length - 1 : firstOpen;
  const total = tasks.length;
  const done = tasks.filter((t) => t.status === "DONE").length;
  const openCurrent = phases[current].tasks.filter((t) => t.status !== "DONE").sort(byDue);
  return { phases, current, done, total, pct: total ? done / total : 0, nextTask: openCurrent[0] ?? null };
}

// the hero: the next evening on the calendar; past ones fall to the strip.
// Sorted by the PARSED date — d.m.Y text puts 15.10 before 8.10.
export function heroOf(mishmarim: Mishmar[], today: Date): Mishmar | null {
  if (!mishmarim.length) return null;
  const upcoming = mishmarim.filter((m) => (parseDate(m.gregorian_date) ?? today) >= today);
  if (!upcoming.length) return mishmarim[mishmarim.length - 1];
  return upcoming.reduce((a, b) =>
    (parseDate(a.gregorian_date)?.getTime() ?? 0) <= (parseDate(b.gregorian_date)?.getTime() ?? 0) ? a : b,
  );
}

export interface Countdown {
  text: string;
  kind: "red" | "yellow" | "green" | "gray";
}

export function countdown(m: Mishmar, today: Date): Countdown | null {
  const d = parseDate(m.gregorian_date);
  if (!d) return null;
  const days = daysBetween(today, d);
  if (days < 0) return { text: "התקיים", kind: "gray" };
  if (days === 0) return { text: "הערב!", kind: "red" };
  return { text: `בעוד ${heDays(days)}`, kind: days <= 7 ? "red" : days <= 14 ? "yellow" : "green" };
}

export interface LateGroup {
  mishmar: Mishmar;
  phases: { phase: PhaseSpec; tasks: Task[] }[];
  count: number;
}

// app._late_by_mishmar — one group per Mishmar, in date order, its phases inside
export function lateByMishmar(late: Task[], mishmarim: Mishmar[]): LateGroup[] {
  const byId = new Map(mishmarim.map((m) => [m.id, m]));
  const groups = new Map<number, Task[]>();
  for (const t of late) groups.set(t.mishmar_id, [...(groups.get(t.mishmar_id) ?? []), t]);
  const far = Number.MAX_SAFE_INTEGER;
  return [...groups.entries()]
    .filter(([mid]) => byId.has(mid))
    .sort(([a], [b]) =>
      (parseDate(byId.get(a)!.gregorian_date)?.getTime() ?? far) -
        (parseDate(byId.get(b)!.gregorian_date)?.getTime() ?? far) || a - b)
    .map(([mid, ts]) => ({
      mishmar: byId.get(mid)!,
      count: ts.length,
      phases: PHASES.map((phase) => ({
        phase,
        tasks: ts.filter((t) => phaseOf(t) === phase.key).sort(byDue),
      })).filter((p) => p.tasks.length > 0),
    }));
}

// the phase's own deadline: the earliest due date among its tasks
export function phaseDue(ph: Phase): Date | null {
  const ds = ph.tasks.map((t) => parseDate(t.due_date)).filter((d): d is Date => d !== null);
  return ds.length ? new Date(Math.min(...ds.map((d) => d.getTime()))) : null;
}

// ---- the workfile (v2_workfile): one evening whole

// someone on a slot: a candidate, a closed speaker, a panelist or a חבורות presenter
export interface Person {
  id: number;
  name: string;
  status: string | null;
  phone: string | null;
  room: string | null;
  source_url: string | null;
}

export interface Lesson {
  id: number;
  slot_order: number;
  start_time: string | null;
  duration_minutes: number | null;
  is_break: boolean;
  title: string | null;
  description: string | null;
  lesson_role: string | null;
  format: string | null;
  speaker_name: string | null;
  source_url: string | null;
  people: Person[];
}

export interface LogisticsItem {
  id: number;
  kind: string;
  label: string;
  detail: string | null;
  done: boolean;
}

// one rating of one slot — never who wrote it, only whether the caller did
export interface FeedbackRow {
  id: number;
  lesson_id: number | null;
  lesson_title: string | null;
  speaker_name: string | null;
  rating: number | null;
  what_worked: string | null;
  what_didnt: string | null;
  mine: boolean;
}

export interface BudgetLine {
  id: number;
  expense_type: string;          // «מרצה» / «כיבוד» / «אחר»
  description: string | null;
  actual_cost: number;
}

export interface Workfile {
  status: "ok";
  as_of: string;
  viewer: "trainee" | "instructor";
  mishmar: Mishmar & {
    note: string | null; start_time: string; invitation_url: string | null; budget_used: number;
  };
  lessons: Lesson[];
  logistics: LogisticsItem[];
  feedback: FeedbackRow[];
  budget: BudgetLine[];
  tasks: Task[];
}

// dm.PER_MISHMAR_BUDGET_NIS — an indication, never a ceiling
export const PER_MISHMAR_BUDGET_NIS = 500;

// app._fmt_nis — «1,250 ₪»
export function fmtNis(x: number): string {
  return `${Math.round(x).toLocaleString("en-US")} ₪`;
}

// app._after_tab's speakers: everyone who taught the evening (a panel paid
// person by person), then the names already on its budget lines
// (dm.get_budget_speaker_names) — the people the budget asks about
export function budgetSpeakers(wf: Workfile): string[] {
  const out: string[] = [];
  for (const l of wf.lessons) {
    if (l.is_break || !l.speaker_name) continue;
    for (const n of isPanel(l) ? l.speaker_name.split(PANEL_SEP) : [l.speaker_name]) out.push(n);
  }
  for (const b of wf.budget) {
    const n = (b.description ?? "").trim();
    if (b.expense_type === "מרצה" && n && !out.includes(n)) out.push(n);
  }
  return out;
}

// dm.TASK_CATEGORIES — the add form's choices
export const TASK_CATEGORIES = ["נושא", "מרצים", "הזמנה", "כיבוד", "קישוט", "תוכן", "לוגיסטיקה", "יום המשמר", "אחרי"];

// dm.is_chavurot — role OR format OR title
export function isChavurot(l: Lesson): boolean {
  return [l.lesson_role, l.format, l.title].some((v) => (v ?? "").includes("חבורות"))
    || (l.title ?? "").includes("חברותות");
}

// dm.is_panel — several speakers at once; a חבורות slot never is
export function isPanel(l: Lesson): boolean {
  return !isChavurot(l) && [l.format, l.lesson_role, l.title].some((v) => (v ?? "").includes("פאנל"));
}

// dm.is_feedback_task
export function isFeedbackTask(t: Task): boolean {
  return t.task_description.includes("משוב");
}

// app._slot_times — «20:00–21:15»
export function slotTimes(l: Lesson): string {
  const start = l.start_time ?? "--:--";
  const m = /^(\d{1,2}):(\d{2})$/.exec(start);
  if (!m || !l.duration_minutes) return start;
  const end = (+m[1] * 60 + +m[2] + l.duration_minutes) % (24 * 60);
  return `${start}–${String(Math.floor(end / 60)).padStart(2, "0")}:${String(end % 60).padStart(2, "0")}`;
}

const ROUND_ORDINALS = ["א׳", "ב׳", "ג׳", "ד׳"];

// app._slot_names — one name per slot, unique: «שיעור N» counts every
// non-break slot (as dm._slot_tasks numbers «סגירת מרצה — שיעור N»), a round
// of חבורות says which round when the evening holds several, and two slots
// with the same title are told apart by their start time
export function slotNames(lessons: Lesson[]): Map<number, string> {
  const slots = lessons.filter((l) => !l.is_break);
  const rounds = slots.filter(isChavurot).map((l) => l.id);
  const names = new Map<number, string>();
  slots.forEach((l, i) => {
    const title = (l.title ?? "").trim();
    if (isChavurot(l)) {
      const r = rounds.indexOf(l.id);
      const suffix = rounds.length >= 2 && r < ROUND_ORDINALS.length ? ` — סבב ${ROUND_ORDINALS[r]}` : "";
      names.set(l.id, (title || "חבורות") + suffix);
    } else {
      names.set(l.id, title || `שיעור ${i + 1}`);
    }
  });
  const seen = new Map<string, number>();
  for (const n of names.values()) seen.set(n, (seen.get(n) ?? 0) + 1);
  for (const l of slots) {
    const n = names.get(l.id)!;
    if ((seen.get(n) ?? 0) > 1 && l.start_time) names.set(l.id, `${n} (${l.start_time})`);
  }
  return names;
}

// app._slot_label — a slot in a task's «שייך למקטע» line
export function slotLabel(l: Lesson, index: number): string {
  let title = (l.title ?? "").trim();
  if (!title && isChavurot(l)) title = "חבורות";
  return `${l.start_time ?? "--:--"} · ${title || `מקטע ${index}`}`;
}

export function localToday(): Date {
  const n = new Date();
  return new Date(Date.UTC(n.getFullYear(), n.getMonth(), n.getDate()));
}

// ---- the evening's structure (stage 2ב): the lists the editors offer — the
// Streamlit slot editor's (app.LESSON_ROLES / LESSON_FORMATS / DURATION_OPTIONS)
// and data_manager's (CHAVUROT_ROOMS, SPEAKER_STATUSES, PANEL_SEP). The doors
// in v2.sql check the rooms and the statuses against the same lists.
export const LESSON_ROLES = ["יסודות", "ערעור", "טוויסט", "נחיתה", "טקס", "מעגל שירה", "חבורות", "אחר"];
export const LESSON_FORMATS = ["הרצאה", "חבורות", "פאנל", "דיבייט", "כתיבה", "טד", "ניגון", "טקס", "אחר"];
export const DURATION_OPTIONS: [number, string][] = [[60, "שעה"], [75, "שעה ורבע"], [90, "שעה וחצי"]];
export const CHAVUROT_ROOMS = ["בית מדרש", "כיתת בית מדרש", "כיתת שבייד", "ספריית שבייד"];
export const DEFAULT_ROOM = CHAVUROT_ROOMS[0];
export const CLOSED = "✅ סגור";
export const SPEAKER_STATUSES = ["⬜ לא פנינו", "📩 נשלחה פנייה", CLOSED, "❌ לא יכול/ה", "⚠️ בתנאי"];
export const PANEL_SEP = " · ";

// dm.recompute_lesson_times — each slot starts at the evening's start plus the
// durations before it (unset: a break 30, a lesson 75), and slot_order closes
// its gaps. The site's clock comes from the database; the demo needs this.
export function recomputeTimes(lessons: Lesson[], start: string): Lesson[] {
  const m = /^\s*(\d+)\s*:\s*(\d+)\s*$/.exec(start || "20:00");
  let minutes = m ? +m[1] * 60 + +m[2] : 20 * 60;
  return [...lessons].sort((a, b) => a.slot_order - b.slot_order || a.id - b.id).map((l, i) => {
    const stamp = `${String(Math.floor(minutes / 60) % 24).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
    minutes += l.duration_minutes || (l.is_break ? 30 : 75);
    return { ...l, start_time: stamp, slot_order: i + 1 };
  });
}
