// The instructor's linking of Google addresses (#/accounts) — the Streamlit
// dashboard's «🔗 שיוך חשבונות», moved here. Every row with its address and
// last sign-in, and the Google sign-ins that matched no row, each one tap from
// the row it belongs to. Through two doors: v2_accounts (read) and
// v2_link_account (write) — the instructor's only, and the one place a door
// answers with e-mail addresses.
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { fmtDate, type AccountRow, type Accounts } from "./model";
import { demoMode, supabase } from "./supabase";
import { Card, Centered, Chip, H2, Shell } from "./ui";
import { missingDoor } from "./version";

type Load =
  | { kind: "loading" }
  | { kind: "ok"; data: Accounts }
  | { kind: "refused"; text: string };

const REFUSED: Record<string, string> = {
  taken: "הכתובת הזו כבר משויכת לשורה אחרת. קודם מנתקים אותה שם.",
  self: "את השורה שלך משנים רק ב-SQL Editor של Supabase.",
  invalid_email: "זו לא כתובת מייל תקינה.",
  not_found: "השורה הזו כבר לא קיימת. רעננו את הדף.",
  forbidden: "רק המדריך יכול לשייך חשבונות.",
  signed_out: "החיבור פג. רעננו את הדף והיכנסו שוב.",
};
const NOT_SAVED = "השינוי לא נשמר. בדקו את החיבור ונסו שוב.";

const seen = (at: string | null) => (at ? `כניסה אחרונה: ${fmtDate(at)}` : "עדיין לא הייתה כניסה");

export default function AccountsScreen({ me }: { me: string }) {
  const [load, setLoad] = useState<Load>({ kind: "loading" });
  const [alert, setAlert] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!alert && !notice) return;
    const timer = setTimeout(() => { setAlert(null); setNotice(null); }, 6000);
    return () => clearTimeout(timer);
  }, [alert, notice]);

  // Every read and every change takes a number; a read answers only if nothing
  // came after it, so a slow read never puts back an address just unlinked.
  const asked = useRef(0);
  const linking = useRef(false);

  // read on arrival, and again on coming back to the tab: someone may have
  // just tried to sign in, and their address should be here to link
  useEffect(() => {
    if (demoMode || !supabase) return;
    const sb = supabase;
    let alive = true;
    // quiet: the list is already on the screen — a failed read leaves it there
    const read = async (quiet: boolean) => {
      const n = ++asked.current;
      const { data, error } = await sb.rpc("v2_accounts");
      if (!alive || n !== asked.current) return;
      if (missingDoor(error)) return setLoad({ kind: "refused", text: "צריך להריץ שוב את v2.sql ב-SQL Editor של Supabase." });
      if (error) return quiet ? undefined : setLoad({ kind: "refused", text: `משהו השתבש: ${error.message}` });
      const status = (data as { status?: string } | null)?.status ?? "";
      if (status === "ok") return setLoad({ kind: "ok", data: data as Accounts });
      setLoad({ kind: "refused", text: REFUSED[status] ?? NOT_SAVED });
    };
    void read(false);
    const onVisible = () => {
      if (document.visibilityState === "visible" && !linking.current) void read(true);
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => { alive = false; document.removeEventListener("visibilitychange", onVisible); };
  }, []);

  // one change at a time; the answer is the whole list, already changed
  const link = async (row: AccountRow, email: string): Promise<boolean> => {
    if (busy || !supabase) return false;
    setAlert(null);
    setNotice(null);
    setBusy(true);
    linking.current = true;
    asked.current++;                              // a read on its way is older than this change
    let answer: { status?: string } | null = null;
    try {
      const { data, error } = await supabase.rpc("v2_link_account", { p_student_id: row.id, p_email: email });
      answer = error ? null : (data as { status?: string } | null);
    } catch {
      answer = null;
    } finally {
      asked.current++;
      linking.current = false;
      setBusy(false);
    }
    if (!answer) {
      setAlert(NOT_SAVED);
      return false;
    }
    if (answer.status !== "ok") {
      setAlert(REFUSED[answer.status ?? ""] ?? NOT_SAVED);
      return false;
    }
    setLoad({ kind: "ok", data: answer as Accounts });
    setNotice(email.trim()
      ? `נשמר. מעכשיו הכתובת הזו נכנסת לשורה של ${row.name}.`
      : `הכתובת נותקה מהשורה של ${row.name}.`);
    return true;
  };

  if (demoMode || !supabase) {
    return (
      <Centered>
        <p>במצב הדגמה אין שיוך חשבונות.</p>
        <a href="#/" className="mt-4 inline-block font-bold text-navy underline underline-offset-2">למסך הבית ←</a>
      </Centered>
    );
  }
  if (load.kind === "loading") return <Centered><p className="text-muted">טוען…</p></Centered>;
  if (load.kind === "refused") {
    return (
      <Centered>
        <p>{load.text}</p>
        <a href="#/" className="mt-4 inline-block font-bold text-navy underline underline-offset-2">למסך הבית ←</a>
      </Centered>
    );
  }
  return (
    <Shell name={me} alert={alert} notice={notice}>
      <a href="#/" className="text-sm font-bold text-navy underline underline-offset-2">→ למסך הבית</a>
      <h1 className="mt-3 font-display text-3xl font-extrabold text-navy">שיוך חשבונות</h1>
      <p className="mt-2 text-muted">
        כל חניך נכנס לאתר עם חשבון Google. כאן משייכים את הכתובת שלו לשורה שלו, ומאותו רגע הוא רואה את המשמרים שלו.
        כתובת אחת שייכת לשורה אחת בלבד.
      </p>
      <Pending data={load.data} busy={busy} link={link} />
      <H2>החניכים</H2>
      <div className="grid gap-2">
        {load.data.people.map((row) => (
          <PersonRow key={`${row.id}:${row.email ?? ""}`} row={row} busy={busy} link={link} />
        ))}
      </div>
    </Shell>
  );
}

// Google sign-ins that are on no row: each with a picker of the row it belongs
// to. A row that already has an address asks before it is replaced.
function Pending({ data, busy, link }: {
  data: Accounts; busy: boolean; link: (row: AccountRow, email: string) => Promise<boolean>;
}) {
  const choices = useMemo(
    () => data.people.filter((p) => !p.me)
      .sort((a, b) => Number(Boolean(a.email)) - Number(Boolean(b.email)) || a.name.localeCompare(b.name, "he")),
    [data.people],
  );
  const [picked, setPicked] = useState<Record<string, string>>({});
  if (data.pending.length === 0) return null;
  const submit = async (e: FormEvent, email: string) => {
    e.preventDefault();
    const row = choices.find((p) => String(p.id) === picked[email]);
    if (!row) return;
    if (row.email && !window.confirm(`לשורה של ${row.name} כבר משויכת הכתובת ${row.email}. להחליף אותה ב-${email}?`)) return;
    await link(row, email);
  };
  return (
    <>
      <H2>ניסו להיכנס ולא שויכו</H2>
      <p className="mb-3 text-sm text-muted">כתובות שנכנסו עם Google ואינן משויכות לאף שורה. בוחרים למי הכתובת שייכת.</p>
      <div className="grid gap-2">
        {data.pending.map((p) => (
          <Card key={p.email} className="!p-4">
            <form onSubmit={(e) => submit(e, p.email)} className="flex flex-wrap items-center gap-x-3 gap-y-2">
              <span className="w-full min-w-0 sm:w-auto sm:flex-1">
                <span dir="ltr" className="block break-all text-start font-bold">{p.email}</span>
                <span className="block text-xs text-muted">{seen(p.last_sign_in)}</span>
              </span>
              <label className="sr-only" htmlFor={`pick-${p.email}`}>שייך ל…</label>
              <select id={`pick-${p.email}`} value={picked[p.email] ?? ""}
                      onChange={(e) => setPicked((x) => ({ ...x, [p.email]: e.target.value }))}
                      className="min-w-0 flex-1 rounded-lg border border-line bg-white px-3 py-2 text-sm sm:flex-none">
                <option value="">שייך ל…</option>
                {choices.map((c) => (
                  <option key={c.id} value={c.id}>{c.name}{c.email ? " (יש כתובת)" : ""}</option>
                ))}
              </select>
              <button type="submit" disabled={busy || !picked[p.email]}
                      className="rounded-lg bg-navy px-4 py-2 text-sm font-bold text-white disabled:opacity-50">
                שייך
              </button>
            </form>
          </Card>
        ))}
      </div>
    </>
  );
}

// One row: its address to change, save or unlink. The instructor's own row is
// shown and not changed here — a typo would lock them out.
function PersonRow({ row, busy, link }: {
  row: AccountRow; busy: boolean; link: (row: AccountRow, email: string) => Promise<boolean>;
}) {
  const [draft, setDraft] = useState(row.email ?? "");
  const changed = draft.trim().toLowerCase() !== (row.email ?? "");
  const unlink = async () => {
    if (!row.email || !window.confirm(`לנתק את הכתובת ${row.email} מהשורה של ${row.name}?`)) return;
    await link(row, "");
  };
  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (!changed) return;
    if (!draft.trim()) return unlink();          // an emptied field is an unlink: asked first
    await link(row, draft);
  };
  return (
    <Card className="!p-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-bold text-navy">{row.name}</span>
        {row.role === "instructor" && <Chip kind="blue">מדריך</Chip>}
        {!row.email && <Chip kind="gray">לא משויך</Chip>}
        {row.email && <span className="text-xs text-muted">{seen(row.last_sign_in)}</span>}
      </div>
      {row.me ? (
        <p className="mt-2 text-sm">
          <span dir="ltr" className="break-all">{row.email}</span>
          <span className="block text-xs text-muted">השורה שלך. משנים אותה רק ב-SQL Editor של Supabase.</span>
        </p>
      ) : (
        <form onSubmit={save} className="mt-2 flex flex-wrap items-center gap-2">
          <label className="sr-only" htmlFor={`email-${row.id}`}>הכתובת של {row.name}</label>
          <input id={`email-${row.id}`} type="email" dir="ltr" value={draft} placeholder="name@gmail.com"
                 autoComplete="off" spellCheck={false} onChange={(e) => setDraft(e.target.value)}
                 className="min-w-0 flex-1 rounded-lg border border-line px-3 py-2 text-sm" />
          <button type="submit" disabled={busy || !changed}
                  className="rounded-lg bg-navy px-4 py-2 text-sm font-bold text-white disabled:opacity-50">
            שמור
          </button>
          {row.email && (
            <button type="button" onClick={unlink} disabled={busy} aria-label={`ניתוק הכתובת של ${row.name}`}
                    className="rounded-lg border border-line px-3 py-2 text-sm disabled:opacity-50">
              🗑 ניתוק
            </button>
          )}
        </form>
      )}
    </Card>
  );
}
