// «👥 מאגר המרצים» (#/speakers) — the shared index, the Streamlit page
// app.show_speaker_index moved here in stage 3 of leaving Streamlit. The
// memory of every pair: who exists, what they bring, what happened with them.
// One read (v2_speakers), for every linked trainee and the instructor; the
// contact details on it are shown to all of them, as the Streamlit index
// always did (the instructor's decision, 14.12.2026). Placing a speaker and
// approaching one happen in the workfile; here one remembers.
import { useEffect, useMemo, useState } from "react";
import {
  clean, displayName, domainCounts, filterSpeakers, fmtDate,
  type IndexSpeaker, type SpeakerIndex,
} from "./model";
import { demoMode, supabase } from "./supabase";
import { Centered, Chip, Shell, safeUrl } from "./ui";
import { missingDoor } from "./version";

type Load =
  | { kind: "loading" }
  | { kind: "ok"; data: SpeakerIndex }
  | { kind: "refused"; text: string };

const PAGE = 24;
const nn = (id: number) => String(id).padStart(2, "0");
// app._he_count
const count = (n: number, one: string, many: string) => (n === 1 ? one : `${n} ${many}`);

export default function SpeakersScreen({ me }: { me: string }) {
  const [load, setLoad] = useState<Load>({ kind: "loading" });
  useEffect(() => {
    let alive = true;
    if (demoMode || !supabase) {
      // the demo's index, names and numbers replaced — loaded only here
      void import("./demo_speakers.json").then((m) => {
        if (alive) setLoad({ kind: "ok", data: m.default as unknown as SpeakerIndex });
      });
      return () => { alive = false; };
    }
    void supabase.rpc("v2_speakers").then(({ data, error }) => {
      if (!alive) return;
      if (missingDoor(error)) return setLoad({ kind: "refused", text: "המאגר מחכה לעדכון של בסיס הנתונים: המדריך צריך להריץ שוב את v2.sql ב-SQL Editor של Supabase." });
      if (error) return setLoad({ kind: "refused", text: `משהו השתבש: ${error.message}` });
      if ((data as { status?: string } | null)?.status !== "ok") {
        return setLoad({ kind: "refused", text: "המאגר פתוח לחניכים ולמדריך בלבד. היכנסו שוב עם החשבון המשויך." });
      }
      setLoad({ kind: "ok", data: data as SpeakerIndex });
    });
    return () => { alive = false; };
  }, []);

  if (load.kind === "loading") return <Centered><p className="text-muted">טוען…</p></Centered>;
  if (load.kind === "refused") {
    return (
      <Centered>
        <p>{load.text}</p>
        <a href="#/" className="mt-4 inline-block font-bold text-navy underline underline-offset-2">למסך הבית ←</a>
      </Centered>
    );
  }
  return <Index me={me} rows={load.data.speakers} />;
}

function Index({ me, rows }: { me: string; rows: IndexSpeaker[] }) {
  const [query, setQuery] = useState("");
  const [domain, setDomain] = useState<string | null>(null);
  const [shown, setShown] = useState(PAGE);
  const domains = useMemo(() => domainCounts(rows), [rows]);
  const unclassified = useMemo(() => rows.filter((r) => !r.domains.length).length, [rows]);
  const hits = useMemo(() => filterSpeakers(rows, query, domain), [rows, query, domain]);
  // two records under one name: most likely two people — never merged here
  const dup = useMemo(() => {
    const seen = new Map<string, number>();
    for (const r of hits) seen.set(r.name, (seen.get(r.name) ?? 0) + 1);
    return seen;
  }, [hits]);
  useEffect(() => setShown(PAGE), [query, domain]);

  return (
    <Shell name={me}>
      <a href="#/" className="text-sm font-bold text-navy underline underline-offset-2">→ למסך הבית</a>
      <h1 className="mt-3 font-display text-3xl font-extrabold text-navy">מאגר המרצים</h1>
      <p className="mt-1 text-muted">
        הזיכרון המשותף של כל הצוותים: מי קיים, מה הם מביאים, ומה קרה איתם. שיבוץ ופניות נעשים בבניית הערב — כאן נזכרים.
      </p>

      <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="חיפוש במאגר"
             placeholder="שם · תחום · הערה — למשל: תשובה"
             className="mt-4 block w-full rounded-xl border border-line bg-white px-4 py-2.5" />
      {domains.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-1.5" role="group" aria-label="תחומים" data-domains>
          {domains.map(({ domain: d, n }) => (
            <button key={d} type="button" aria-pressed={domain === d} onClick={() => setDomain(domain === d ? null : d)}
                    className={`rounded-full border px-3 py-1 text-sm ${domain === d
                      ? "border-navy bg-navy text-white" : "border-line bg-white text-ink hover:border-navy"}`}>
              {d} ({n})
            </button>
          ))}
        </div>
      )}
      <p className="mt-3 text-sm text-muted" data-count>
        {hits.length} במאגר
        {unclassified > 0 && !domain && ` · ${unclassified} עדיין בלי תחום רשום — נסווגו רק כשיש מה לסווג לפיו`}
      </p>

      {hits.length === 0 ? (
        <div className="mt-4 rounded-2xl border border-dashed border-line bg-white px-4 py-6 text-center">
          <p className="font-bold">אין התאמות.</p>
          <p className="text-sm text-muted">נסו תחום אחר, או חיפוש חופשי.</p>
        </div>
      ) : (
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3" data-speakers>
          {hits.slice(0, shown).map((r) => <SpeakerCard key={r.id} r={r} dup={dup.get(r.name) ?? 1} />)}
        </div>
      )}
      {hits.length > shown && (
        <button type="button" onClick={() => setShown(shown + PAGE)}
                className="mt-4 w-full rounded-xl border border-navy px-4 py-2 font-bold text-navy hover:bg-navy-soft">
          הצג עוד ({count(hits.length - shown, "אחד נוסף", "נוספים")})
        </button>
      )}
    </Shell>
  );
}

// app._speaker_index_card: the face is who they are and what they bring;
// «פרטים» is what one needs before calling — where they are, how to reach
// them, whether they taught here and how it landed, and who asked them when
function SpeakerCard({ r, dup }: { r: IndexSpeaker; dup: number }) {
  const topics = (r.expertise_topics ?? "").trim();
  const link = safeUrl(r.verification_url);
  return (
    <section className="flex flex-col rounded-2xl border border-line bg-white p-4" data-speaker={r.id}>
      <p className="font-bold">{clean(displayName(r))}{dup > 1 && " ⚠️"}</p>
      <div className="mt-1.5 flex flex-wrap gap-1.5">
        {r.domains.slice(0, 3).map((d) => <Chip key={d} kind="blue">{d}</Chip>)}
        {r.taught.length > 0 && <Chip kind="green">לימד/ה {r.taught.length}×</Chip>}
      </div>
      {topics && topics !== "TBD" ? (
        <p className="mt-1.5 text-sm text-muted">{clean(topics).slice(0, 80)}</p>
      ) : r.notes ? (
        <p className="mt-1.5 text-sm text-muted">📝 {clean(r.notes).slice(0, 80)}</p>
      ) : null}

      <details className="mt-auto pt-3">
        <summary className="flex items-center gap-2 text-sm font-bold text-navy">
          <span className="chev text-muted" aria-hidden>‹</span>פרטים
        </summary>
        <div className="mt-2 space-y-2 text-sm">
          {dup > 1 && (
            <p className="rounded-lg bg-[#fff4d6] px-3 py-2 text-[#8a5a00]">
              יש {dup} רשומות בשם הזה — ככל הנראה אנשים שונים. לא מאחדים אותם על דעתנו; ודאו שזה האדם הנכון.
            </p>
          )}
          <dl className="space-y-0.5">
            <Field label="תואר" value={r.title || "—"} />
            <Field label="תחומים" value={r.domains.join(", ") || "לא סווג"} />
            <Field label="נושאים כפי שנרשמו" value={topics || "TBD"} />
            <Field label="אזור" value={r.region || "⚪ לא ידוע"} />
            <Field label="מתאים לשיעור" value={r.lesson_fit || "TBD"} />
            <Field label="פרטי קשר" value={r.contact || "TBD"} contact />
          </dl>
          {link && (
            <p>🔗 <a href={link} target="_blank" rel="noopener noreferrer" className="text-navy underline underline-offset-2">
              עמוד מוסדי / אימות
            </a></p>
          )}
          {r.notes && <p className="text-muted">📝 {clean(r.notes)}</p>}

          {r.taught.length > 0 ? (
            <div>
              <p className="font-bold">לימד/ה אצלנו:</p>
              <ul className="list-disc ps-5">
                {r.taught.slice(0, 6).map((l, i) => (
                  <li key={i}>משמר #{nn(l.mishmar_id)}{l.title && ` · ${clean(l.title)}`}</li>
                ))}
              </ul>
            </div>
          ) : (
            <p className="text-muted">עוד לא לימד/ה אצלנו — לפי מה שרשום במערכת.</p>
          )}

          {r.feedback.length > 0 && (
            <div>
              <p className="font-bold">משוב שנרשם:</p>
              <ul className="space-y-1">
                {r.feedback.slice(0, 5).map((f, i) => (
                  <li key={i}>
                    <span aria-label={f.rating ? `${f.rating} כוכבים` : undefined}>{"⭐".repeat(f.rating ?? 0)}</span>{" "}
                    {clean(f.lesson_title ?? "")}
                    {f.what_worked && <span className="block text-muted">{clean(f.what_worked).slice(0, 160)}</span>}
                    {f.what_didnt && <span className="block text-muted">פחות: {clean(f.what_didnt).slice(0, 160)}</span>}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {r.journal.length > 0 && (
            <details className="rounded-lg bg-parchment px-3 py-2">
              <summary className="flex items-center gap-2 font-bold">
                <span className="chev text-muted" aria-hidden>‹</span>יומן פניות ({r.journal.length})
              </summary>
              <ul className="mt-1 space-y-1">
                {r.journal.slice(0, 8).map((o, i) => (
                  <li key={i}>
                    {o.status} · {o.mishmar_id ? `משמר #${nn(o.mishmar_id)}` : "—"} · {o.student_name || "צוות"} ·{" "}
                    {fmtDate(o.created_at.slice(0, 10))}
                    {o.note && ` — ${clean(o.note)}`}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
      </details>
    </section>
  );
}

function Field({ label, value, contact }: { label: string; value: string; contact?: boolean }) {
  return (
    <div>
      <dt className="inline font-bold">{label}: </dt>
      <dd className="inline">{contact ? <bdi>{clean(value)}</bdi> : clean(value)}</dd>
    </div>
  );
}
