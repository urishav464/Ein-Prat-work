---
paths:
  - "app.py"
---

# Streamlit UI — RTL, reruns, and the design system

> **Frozen since stage 4 of leaving Streamlit (15.12.2026)** — the app is off; `app.py` stays only as the reference the twin tests call (`_save_feedback_clicked`, `_save_budget_clicked`, `_save_start_time_clicked`, the logistics panel). The site's UI rules are in `web/README.md` and are checked by `web/check_ui.py`.

**`app.py` renders only** — all data access through `data_manager`. **The UI is phase-driven:** `dm.mishmar_progress()` derives the 4-phase build state, and every screen shows the current phase first. The student home shows ONLY the current phase's tasks (progressive disclosure — 1 card on day one, not 40); the workfile tasks tab is an accordion opened on the current phase. The chat is a global panel beside every page, not a page; a completed chat turn ends with `st.rerun()` so writes appear on the screen the trainee is looking at.

## Navigation — deep links are STAGED

`_goto(nav, mishmar_id, section, lesson_focus)` deep-links any screen/section. **Writing a widget's session key after that widget was drawn in the same run raises StreamlitAPIException** — and the sidebar nav always draws before any button — so `_goto` parks the request under `_goto_req` and `_apply_goto()` lands it at the top of `main()` before a single widget exists. The workfile uses a keyed `wf_section` radio (constants `WF_SECTIONS`) because `st.tabs` cannot be selected programmatically; `wf_focus_lesson` accepts a lesson id or the sentinel `"first_open_speaker"`; `task_focus=<task id>` (staged as `wf_focus_task`) lets the instructor's dashboard open a task's slot WITHOUT loading 21 timelines — the landing page resolves it (`tasks.lesson_id`, else `suggest_lesson_for_task`) and highlights that slot with «⤴ כאן סוגרים את המשימה». The tasks board pins an always-open «⏰ עברו את התאריך המומלץ» group above the phase accordion (spanning `after` and `יום המשמר`, which the accordion routes elsewhere) — a late task can never sit folded inside a shut phase while the dashboard shouts about it.

**Clicks cost one run, not two, and reruns are partial.** Measured with a 150 ms simulated Supabase round-trip: opening a task editor was 2 runs / 16 queries / 2.8 s and a section switch 1.9 s; after the fix, 2–34 ms and zero queries, a ✓ on a task ~400–650 ms with exactly `[update tasks, select v_tasks_full]`. Two rules made it so and must hold: (1) a button that writes or toggles state uses `on_click=` (`_set_status`, `_set_state`, or the `dm` write itself) — the callback runs BEFORE the run that follows the click, so `write(); st.rerun()` is a duplicate full run; selectboxes and number inputs use `on_change=`. (2) The workfile body under the picker (`_workfile_body`) and the chat panel are `@st.fragment`s — a click inside reruns only them, over cached reads. `_goto` and the chat turn's final rerun are `st.rerun(scope="app")` because they must restart the page from the top. The stale-element dimming users called «the slow animation» is Streamlit's `opacity 1s ease-in 0.5s` on runs longer than half a second — it vanishes when runs are fast; do not hide it with CSS, it is the regression alarm. Harness: `scripts/harness/` (committed — it used to be a scratch `run_app_perf.py` that vanished with every container, so no later session could measure anything); the tracer wraps the shim's `execute` with `time.sleep(RTT)` and guards every patch in `tracer.install()` — the script re-executes per rerun and a naive patch re-wrapped itself 14 deep the first time.

**The workfile is two columns, not tabs.** Under RTL `st.columns` mirrors, so declaring `[evening, tasks]` puts the evening on the RIGHT (verified: x=626 vs x=80) and Streamlit stacks them on a phone. The evening column is three expanders (`WF_STRUCTURE` / `WF_LOGISTICS` / `WF_AFTER`); the tasks column is the ONLY task board, so `_tasks_tab` now renders every phase including «אחרי» — routing a phase elsewhere would make it disappear. A deep link opens a panel by setting `wf_panel` **and bumping `wf_panel_nonce`**, which is part of the expander's `key`: an expander remembers its open state client-side, so remounting is the only reliable way to force one open. A Mishmar with no topic skips the columns entirely — there is one thing to do and two columns of empty panels would hide it.

**The chat is off behind `CHAT_ENABLED = False`** — panel not rendered, content full width. The panel UI lives in `chat_panel.py`, imported lazily only when the flag is on (moved out of `app.py` so 170 dormant lines stop costing every reader); `chat_agent.py` keeps the tool loop and the `chat_messages` rows stay. The scout behind «חיפוש מרצים» is a separate, button-triggered model call and is unaffected.

**A `st.rerun()` after `form_submit_button` is a duplicate run** — the submit already reruns. It is tolerated only because reads are cached (≈100 ms, 0 queries); do not add new ones, and convert a form to keyed widgets + `on_click` when you touch it.

**Probe trap: a `st.selectbox`'s current value is in `input.value`, not `inner_text`** — reading the element's text shows only the label, which looks exactly like an empty control.

**Editors are session-state toggles, not expanders** (`editing_lesson`, `editing_task`): expanders remember their open state client-side, so a form inside one never collapses after saving.

## RTL — no native mode; `direction: rtl` is injected CSS

- `st.columns` **does** mirror under RTL: declaring `[main, chat]` renders main on the RIGHT. Declaring `[TO DO, IN PROGRESS, DONE]` puts TO DO on the right — correct Hebrew reading order.
- `st.dataframe` **does NOT** mirror. Columns lay out left-to-right in insertion order, so dict keys are written in reverse to put the first column on the right.
- The sidebar lands on the RIGHT under the RTL CSS — desired for Hebrew.
- Anything inside a raw-HTML block needs `html.escape` plus markdown stripping (`_clean()`), or backticks and `**` render literally.
- Never start a Hebrew title with a leading digit (bidi misplaces it — "כל 21 המשמרים", not "21 המשמרים").
- A count before a Hebrew noun goes through `_he_count(n, one, many)` — days through `dm._he_days` — because «1 משימות» and «בעוד 1 ימים» read as broken Hebrew. `one` is the whole phrase, so a word that must agree rides inside it («משימה אחת מחכה» / «משימות מחכות»); a verb BEFORE the count agrees by its own conditional («נמחקה» / «נמחקו»). Fractions («3/7 משימות הושלמו») stay as they are.

## The deployed bundle is pinned, because the CSS is measured against one

- **`requirements.txt` pins `streamlit>=1.63,<1.65`.** It said `>=1.40`, so Streamlit Cloud installed
  1.64.0 the day it shipped (2026-09-15, on that day's pushes) — and 1.64 moved the radio's DOM, which
  silently unstyled the sidebar nav on every device while the local 1.63 harness kept passing.
  Widen the pin only after `pip install` locally, `scripts/streamlit_dom_context.py`, and a re-measure.
  The sidebar caption shows `st.__version__` beside the build stamp, so a drift is visible from a phone.
- **The nav cards hang on anchors both bundles carry** (`.claude/rules/streamlit-dom.md` has the two
  trees): `label[data-testid="stRadioOption"]`, `[data-testid="stRadioGroup"] > *`, react-aria's
  `data-selected` / `data-focus-visible` on the label, and the circle by its emotion target class per
  version plus `div:has(> div:only-child:empty)`. Never `div[role="radiogroup"] > label` again — a
  role selector is invisible to a testid-only audit.
- **Material icons are `<span translate="no">` with the icon NAME as text.** The status widget's tick
  is `stExpanderIconCheck`, not `stIconMaterial`; the old `@import` + `!important` Hebrew font
  override reached it and painted «chec», and needed a carve-out that broke whenever the bundle
  renamed an icon. **The fonts are now `theme.font` / `theme.headingFont` in `config.toml`** and
  Streamlit keeps them off its icons itself — never put a `font-family … !important` on
  `[class^="st-"]` again.

## What Streamlit portals to `<body>` never inherits the app's RTL

`st.dialog`, popovers, toasts and the selectbox's dropdown are rendered **outside
`[data-testid="stAppViewContainer"]`** (measured: the dialog's `parentElement` is `BODY`). Every
rule scoped to that container therefore stops at their edge, and they render **LTR**: the slot
editor's title hugged the left, its field pair read «כותרת | משך» left-to-right, and its button
row put «💾 שמור» leftmost with «🗑 מחק מקטע» where the eye lands first. Element- and class-scoped
rules (`h1..h6`, `.stButton button`) still reach inside, which is what made the bug look partial
and survive two design passes. The four portal roots are named explicitly in the base RTL rule —
`stDialog`, `stPopoverBody`, `stToastContainer`, `stSelectboxVirtualDropdown`. **Add any new
portaled primitive to that list**; measure with `!!el.closest('[data-testid=stAppViewContainer]')`,
never by eye.

## The design system (config.toml theme + one injected CSS layer)

- **Base colors AND the type live in `.streamlit/config.toml`** (Ein-Prat brand: navy `#1d3e7d` primary on parchment `#f2eee3`) so Streamlit's own primitives — primary buttons, progress bars, focus rings — follow without CSS fights. Type: `font = "Assistant:<Google Fonts css url>"`, `headingFont = "Rubik:<url>"`, `headingFontWeights = [800, 800, 800, 800]`; the sidebar's warm ground is `[theme.sidebar] backgroundColor`. Streamlit loads the fonts itself (measured: Assistant 400/600/700 and Rubik 800 `loaded`, Material Symbols untouched — an expander arrow is a 16px glyph, not a word) and replaces any fallback list with its own «Source Sans»; every computed size, weight and colour stayed identical when the CSS moved here. The CSS layer adds the heading colour and tracking (no theme option), a 4/8px spacing scale (`--sp-1..6`), hairline card borders instead of shadows, and ghost secondary buttons.
- **Headings carry a navy accent bar instead of emojis — as a physical `border-right`, never a `::before`**: Streamlit headings are flex containers, and an inline pseudo-box drifts to the line's END under RTL (three attempts to learn this). Emojis live only in nav labels, chips, stepper dots, and true icon buttons.
- **The sidebar collapse fix must stay, and it is a `transform: none`, not a `display: none`.** Streamlit 1.62 styles the panel `transform: isCollapsed ? translateX(-<width>px) : none` (bundle `index.*.js`, emotion target `eelgd2m0`) — correct for its native LEFT sidebar, wrong for ours on the RIGHT: it slid ACROSS the content. The CSS kills the transform and lets Streamlit's own 300ms width transition do the collapse (measured: right edge pinned at the viewport, left edge 1200→1500, transform `none` throughout); the content keeps `min-width: 244px` + `overflow: hidden` on the section so it is clipped, not reflowed into stacked letters. The old `[aria-expanded=false] * { display: none }` sledgehammer is gone — reopening via `stExpandSidebarButton` restores 300px.
- **Sidebar drag-resize exists but is unreachable**: the `re-resizable` handle IS in the DOM (`cursor: col-resize`, 8px wide) but Streamlit places it at `right: -6px` — the panel's physical right edge, which under RTL is the viewport edge (measured at x=1498 of 1500). Don't promise it; don't claim it isn't there.
- **Full-width sidebar controls need `align-self: stretch` AND the element container**: the nav radio's `stElementContainer` is sized to its content (137px in a 239px block), and the label's inner wrappers are RTL flex rows that pack RIGHT — so `width: 100%` on the label and `text-align: center` on the `<p>` changed nothing. The rules that work: stretch `stElementContainer`/`stRadio`/`radiogroup`, and `justify-content: center` on the label's inner `div`s (verified: left gap == right gap on all four cards).
- **`st.caption` renders `data-testid="stCaptionContainer"`, NOT `stMarkdownContainer`** (`StreamlitMarkdown.*.js`, chosen by the `isCaption` prop). It must be in the RTL selector list explicitly — until it was, no caption in the app was ever right-aligned.
- `build_stamp()` shows the deployed short SHA + commit time in the sidebar — the answer to "did the deploy update?".
- Card primitive = `st.container(border=True, key="card-…")`. **In Streamlit 1.62 the border lives on the `stVerticalBlock` itself** — `stVerticalBlockBorderWrapper` is gone from the bundle, and the white/rounded/hairline card rule was silently dead for a whole release because it still named it. **`data-test-scroll-behavior` is NOT a card discriminator either**: it sits on width-only, keyed and fragment wrappers too, and a rule anchored on it painted the whole workfile and the metric column white. The card rule is therefore **opt-in by key**: `[class*="st-key-card-"]` (white, hairline, 12px radius, `padding: var(--sp-4)`, inner `gap: var(--sp-2)`); every `st.container(border=True)` that is a card carries a `card-` key, and a bordered container without one is deliberately unstyled. **Audit every `data-testid` in `RTL_CSS` against `streamlit/static/static/js/*.js` after any Streamlit upgrade** (the `design-review` agent does exactly this; zero hits = dead rule). Tags = `.chip .chip-{red,yellow,green,gray,gold,blue}`. Phases = `.stepper/.step/.step-bar`. Chat bubbles style `[data-testid="stChatMessage"]`; avatars hidden via `[data-testid^="stChatMessageAvatar"]`.
- The sidebar nav is `st.radio` restyled: the label IS the card; the radio mark is drawn twice in the DOM (hidden input wrapper `label > span:first-child` AND a 16px circle at `label > div > div > div:first-child`) — both must stay hidden.
- No data dumps: prefer cards/grids/steppers over giant tables; long grids fold into expanders (open only when nothing urgent).

## Pipeline cards are doors, at every width

- **The whole card is clickable** (`_card_door`, used by the instructor's `pc-` card and the trainee's
  `mc-` card): the tertiary title button is the card's FIRST child, CSS lays its container over the
  card (`position: relative` on `st-key-card-pc-/-mc-`, `inset: 0; z-index: 1` on the button's
  `st-key-pc-/-mc-` container, every wrapper down to the button `height: 100%`, the button
  `opacity: 0`) and the visible title is a markdown line. The label stays for screen readers and the
  tab order; the card shows a hover border and a `:has(button:focus-visible)` ring. Measured: the
  overlay is the card's full box at 1500px and 390px, and a click on the axis lands on the Mishmar.
- **The trainee's strip is a wrapping flex row** (`my-grid`), sorted by `_parse_date`. It was
  `st.columns(3)` dealt round-robin — on a phone the columns STACK, so column 0 (#07, #21) rendered
  before column 1 (#09): February before November. A flex row keeps DOM order at any width.

## One naming for the evening's slots (`dm.slot_names`)

- Three screens used to name the slots themselves, and each got it wrong differently. `dm.slot_names(lessons)` is now the only namer (`app._slot_names` is an alias of it): the structure panel's head, the feedback form and the rooms panel all read it. It lives in `data_manager` because the v2 site's feedback door names slots with its SQL twin (`v2_private.slot_names`) — the name is the feedback's key in both apps.
- **`dm.is_chavurot` — role OR format OR title.** The feedback form asked `lesson_role == "חבורות"`, so a round the pair marked in the FORMAT field was listed as «שיעור 2» (`#01`, reported live).
- **Names must be UNIQUE.** `feedback.lesson_title` is the key behind «one submission per slot per trainee», so when #01's two rounds both read «חבורות», rating the first silently locked the second. A round says which round it is when the evening holds several (`dm.round_suffix`), and two slots the pair gave the same title get their start time appended.
- **The lesson numbering counts every non-break slot**, exactly as `dm._slot_tasks` numbers «סגירת מרצה — שיעור N». If one of them ever changes, both must.

## Reruns and cost

- **Streamlit reruns the whole script on every interaction.** Anything expensive or side-effecting sits behind an explicit button and is cached in `session_state` — calling it at render time re-fires it on every unrelated click (this shipped a live bug: `verify_speaker` firing per rerun).
- **Three screens are fragments**: `_workfile_body`, `_dashboard_body`, `_student_body` — everything
  under the screen's title. A widget inside one reruns that body only: no login gate, no CSS, no
  sidebar. A door to another screen (`_goto`) restarts the app on purpose (`scope="app"`).
- **Every form submits through `on_click`, never `if submit: write(); st.rerun()`.** Seven of them,
  «שיוך חשבונות» included — inside a fragment even `st.rerun(scope="fragment")` after a submit is a
  needless SECOND run of the whole body. `st.rerun()` with no
  scope inside a fragment is a WHOLE-APP run — six forms did exactly that (add task, close/update
  topic, add logistics row, feedback, budget). The callback reads the inputs by key from
  `session_state` and writes; the one fragment run that follows already shows the result.
  `clear_on_submit=True` empties the field; the callback still sees the submitted values.
- **List views load their rows in one or two queries and group in Python.** A query per row was 47 HTTPS round-trips per rerun on the speaker index — the whole reason it felt slow. See `dm.get_all_tasks()`, `dm.get_all_outreach()`.
- The chat's live history holds API content *blocks*; a renderer that only displays `str` silently drops every assistant reply — use `_message_text()`.

## Dates

`mishmarim.gregorian_date` is **TEXT in d.m.Y** (`15.10.2026`), by repo convention; `tasks.due_date` is a real DATE (ISO). `_parse_date()` handles both — an ISO-only parser silently kills every countdown chip. Display through `_fmt_date()`. Hebrew dates via `pyluach` (`GregorianDate(...).to_heb().hebrew_date_string()`).

## Auth modes

No `[auth]` in secrets → name-only login, development only. `[auth]` present → Google OIDC **and the name box is removed entirely** — leaving it would keep the "type Uri" bypass open beside real authentication.

**The live deployment runs name-only** — no `[auth]` block was ever set (learned 2026-10-19, setting up v2). So the dashboard's «🔗 שיוך חשבונות» form is on in **both** modes: it is where the trainees' Google addresses are typed for v2's sign-in (`web/`), whose «not linked» screen sends them there; only the caption differs. Its last row is the instructor's own («Uri (מדריך)», `role='instructor'`): on v2 that address opens every trainee's screen, view-only — and `dm.get_student_by_email` matches trainees only, so under Google sign-in it never logs the instructor in as a trainee. Under name-only login anyone who types «Uri» sees those addresses — the same exposure as the rest of the dashboard. A save writes only the addresses that changed (`_save_emails_clicked` gets the drawn values): it wrote all eight rows per save — one update instead of eight, 1.9 s → 0.8 s on the harness.

## Verifying the UI actually renders

**The harness is committed: `scripts/harness/`.** `db.py up` builds a local PostgreSQL 16 fixture
(the schema twice, the app's own seed, two evenings with a timeline); `harness.py serve [--root DIR]`
runs `app.py` — or a scratch copy carrying a candidate fix — over it, **traced**; `harness.py
scenario FILE.json` replays steps in Chromium and prints, per step, the runs it caused
(`app` / `fragment` / `dialog`), **what caused each** (the callback and its widget's line, an
`if st.button` line, a widget whose value changed without a callback, an `st.rerun(scope=…)` line,
a page load), the tables its writes invalidated, and the real round-trips by table;
`harness.py sweep` runs `sweep.json` — every screen cold plus one click per kind, each with this
file's contract as its `expect`. Measured on it (150 ms simulated round-trip): ✓ on a task = one
fragment run, `[update tasks, select v_tasks_full]`; the task-editor popover = no run at all; the
slot dialog's «ביטול» = a dialog run, then `st.rerun(scope="app")` at the dialog, then a full app
run. After the reviewer's first full audit (cached season lists instead of per-id reads, TTL 900 s,
the dashboard's overdue list derived, one `assignments` and one `students` read, no feedback read
before the evening): **a cold workfile 10 → 5 queries (1.7 → 0.9 s); the home's cold load
including login 9 (4 of them the once-per-process bootstrap); ✓ anywhere = 2 queries.** The `app-reviewer` agent drives all of this; `deploy-check` runs the sweep as its click
budget.

`curl` proves nothing — Streamlit executes the script only when a browser session connects. Run headless and drive with the pre-installed Chromium (`/opt/pw-browsers/chromium-1194/chrome-linux/chrome`, `--no-sandbox`). **Streamlit renders tracebacks into the DOM** — check `inner_text` for "Traceback"/"AttributeError", a `pageerror` listener won't catch them. `st.dataframe` draws to canvas, so its cells never appear in `inner_text`. A running Streamlit process caches imported modules — after editing `data_manager.py`, restart the process, or you are testing stale code.

More probe traps that produced false test results here: **input placeholders never appear in `inner_text`** — assert with element locators, not body text; `st.pills` renders as `[data-testid="stButtonGroup"]`; and **kill test Streamlit processes only by matching `/proc/<pid>/exe` to python** — `pkill -f`/cmdline matching kills your own shell, whose command line contains the pattern (exit 144, repeatedly).

**Subagent files and hot-reload.** The docs say `.claude/agents/` is watched and a change serves within seconds on the CLI. In this remote/SDK session a diagnostic asked the agent to quote its own instructions and it quoted the PRE-rewrite file — so after editing an agent here, verify with that same diagnostic before trusting a round-trip, and treat a new session as the reliable reload.

## Micro-interactions in use (Streamlit 1.62) and their probe facts

- **Reset is a `@st.dialog`** (`_reset_dialog`), opened from `_reset_panel`'s button with a plain
  `if st.button(...)` — opening a dialog IS a rerun, so `on_click` buys nothing there. Inside the
  dialog `st.rerun()` closes it and restarts the page; this works from within the `_workfile_body`
  fragment. Probe: `[role=dialog]`; the confirm button is disabled until the checkbox is ticked.
- **The search narrates through `st.status`**: `scout_speakers(..., progress=fn)` threads a
  callback down to `search_candidates`, which reports each round; the scout adds a line per
  enriched name and one before curation. `status.update(label=…)` + one `st.empty()` list. A
  callback that raises would abort the search — keep `_stage` trivial.
- **Per-slot ratings are `st.feedback("stars")`**: returns `0–4` or `None`; the form maps to
  `1–5` and **skips unrated slots** (an unrated slot is not a 4). Probe: `[data-testid=stFeedback]`
  → `[data-testid=stFeedbackButton]`; the icons' `inner_text` is the literal word `star`.
- **The search screen is a two-step form: «בנה מפה» → editable map cards → «סרוק»** (`_map_step`,
  keyed `card-map-{angle}-{nonce}`; the nonce bumps per map so the term inputs and checkboxes
  remount with fresh defaults; `_edited_map` reads them back by key). The map is a cheap
  model call; «סרוק» is the sanctioned `page` site (long-running, non-fragment screen); the
  results under it are the `_results_panel` fragment; «מפה מחדש» / «נסו שוב» are `on_click=_clear_map`, never `pop(); st.rerun()`. Every run
  is saved and listed ABOVE the form, unfolded, for all of the pair's Mishmarim (`_search_history`);
  the instructor's dashboard has the season's table with «פתח» (`_goto(NAV_SEARCH)`) and «🗑».
  Probe trap: a Streamlit checkbox's `<input>` sits behind the styled box — click its `label`.
  **Round 3 adds two controls.** The form's «מרצים בסגנון של… (רשות)» (comma-separated, ≤ 3,
  `ca._clean_names`) rides in `held["examples"]` and is part of `_prior_search`'s key — other
  examples are another search. Each card in `_results_panel` carries «👎 לא מתאים?» — a
  `width=220` selectbox, `index=None` + placeholder, `on_change=_dismiss_changed` →
  `dm.mark_search_dismissed` and the shown result's `dismissed` list, so the card's «👎 <reason>»
  chip appears in the same fragment run (measured: 0 app runs, 1 fragment run, 2 queries). No
  `help=` on it: a collapsed-label widget's help icon carries `aria-label="Help for <label>"`
  and catches every `[aria-label*=…]` locator first. The card leads with what the person
  teaches («🎤 …») and a lecture link before the other pages. Harness trap: the FIRST click on a
  react-aria select after a long page run can be swallowed (the next one opens it) — the
  harness's `select` step clicks once more when no option shows within 3 s.
- **The angle picker is `st.segmented_control`** with short labels (`LESSON_ANGLES`) and the
  explanations in `help` (`ANGLE_HINTS`). Probe: `[data-testid=stButtonGroup]`; it returns `None`
  when nothing is selected, so the code falls back to «בלי המלצה».
- **Project hooks**: `.claude/settings.json` runs `.claude/hooks/guard-bash.sh` before every Bash
  call. It matches the secrets file as a *path token* (start / whitespace / quote / `=` / redirect /
  paren before it), so writing docs that mention the file in backticks passes; a quote-preceded
  prose mention is blocked on purpose. The push check needs an actual invocation (`git push` followed by whitespace) and inspects only that line's arguments, so a commit message describing the rule still commits; every invocation in a command is judged on its own. `main` is allowed only for `urishav464/mishmar` (the site's deploy repo publishes from it): the repository is read from `git -C <dir>` or the hook input's `cwd` and its `origin` must be exactly that repo — a `cd` inside the command, a look-alike name or a folder that is no repo stays blocked. Tests live outside the repo (15 cases, the scratchpad's `hooktest/hooktest.py` — written with the file tool, since a test that names the secrets file trips the hook),
  because the command strings they feed would trip the hook if typed into a live Bash call.

## Layout that adapts without a rerun (the flex rule)

- **`st.columns` is for forms only.** It stacks below ~640px and squeezes above it — on a phone a
  task card's four controls became four lines. A row of controls is
  `st.container(horizontal=True, wrap=False, gap="small", vertical_alignment="center")` and the
  widgets are called on that container (`row.button(...)`); text takes `width="stretch"`, inputs a
  px width. The browser lays it out; nothing reruns on resize.
- **Grids are wrapping flex rows of fixed-width cards**: `st.container(horizontal=True, wrap=True)`
  around `st.container(border=True, width=300)` — the dashboard's `_mishmar_card`s wrap
  4 / 2 / 1 across. Below 740px the CSS forces those cards to 100% (keyed containers
  `pipeline-grid` / `pipeline-past` → `.st-key-…`).
- **The two workfile columns are the one media query**: `st.container(key="wf-cols").columns(...)`
  and `@media (max-width: 1100px) .st-key-wf-cols …` stacks them, evening first. The speaker
  index's `sp-row-{i}` rows share that breakpoint: `st.columns(3)` never reflows, and with the
  sidebar open at 900px three columns left ~140px per card and wrapped every name — below 1100px
  they wrap to two at `flex: 0 1 calc(50% - var(--sp-2))` (**no grow**, or the third card of a
  row spans the whole line and the grid reads as 2-then-1). Streamlit stacks columns natively
  below ~640px.
- **The dev-login placeholder is read from the database**, not typed: it named «חניך 3» until the
  trainee migration deleted that row, and a name that does not exist logs in and shows an empty
  home. It is now `student_names[0]`.
- **The dashboard card's title is a tertiary button** inside a plain `if` — a deep link is a rerun
  anyway (`_goto`), so `on_click` buys nothing there. The trainee's «שאר המשמרים שלי» mini-cards
  (`_mini_mishmar_card`, key `mc-…`) open the workfile the same way; `[class*="st-key-pc-"] button,
  [class*="st-key-mc-"] button { justify-content: flex-end; text-align: right }` keeps a
  `width="stretch"` label at the right edge with the chips under RTL instead of centred.
- The pinned «עברו את התאריך המומלץ» block is gone from the workfile board by request: the five
  groups (four phases + יום המשמר) are the board, and a folded phase declares its own lateness in
  its header badge.

## The evening panel after the slot↔task round

- **A panel slot renders `_panel_rows`** (format «פאנל» in the slot editor): one row per
  speaker — name, editable phone, status, «✅ סגור» until closed, 🗑 — and an add form with
  «➕ לפאנל» / «✅ הוסף וסגור» (`pn-`/`pp-` keys). Every callback re-derives the slot's speaker
  line and runs the sync; measured on the harness: each add and each close is one fragment
  run, 8–12 queries, and the four closes on #05's slot left four rows and a DONE «סגירת מרצה».
- **A חבורות slot renders `_chavurot_rows`, not `_candidate_rows`.** It is a LIST of presenters,
  not a competition: no «סגרנו», each row carries a room picker (`dm.CHAVUROT_ROOMS`) and its own
  source-sheet field, and a room used twice shows ⚠️ on both rows.
- **«📎 דף מקורות» opens the slot editor** (`_set_state("editing_lesson", …)`), where the uploader
  and the link field live. It used to create a task and `_goto` back to the same panel — which is
  why it read as a dead button.
- **The invitation task is done-or-not**: a task whose category is `הזמנה` shows no «פתח» in the
  workfile card nor on the late rows of the dashboard and the home. It is designed and sent outside the app.
- **The rooms panel in לוגיסטיקה is derived**, not typed: it reads the חבורות presenters. The
  candidates are fetched ONCE in `_workfile_columns` and passed to both the structure panel and the
  rooms panel — calling `get_lesson_speakers` twice with different argument lists misses the memo
  and costs a second query (measured: 10 → 9 on a cold workfile).
- **Cards fill their row**: `flex: 1 1 240px` on `.st-key-pipeline-grid` / `.st-key-pipeline-past`
  children, capped (`max-width`) only above 1101px so a lone card does not sit in a stripe, and
  forced to 100% below 740px. Measured 4 / 1 / 1 across at 1500 / 900 / 390 with no h-overflow.
- **The slot editor saves by the slot's id** (`dm.update_lesson`), not by `slot_order`: the v2 site
  renumbers an evening's slots while this app may show a card up to 15 minutes old. Measured on
  the harness: a 💾 in the dialog wrote lesson 8, #05's first slot, and no other row.
- **Closing a speaker happens next to the candidate** («✅ סגור מרצה» on each candidate row); there
  is no slot-level «סגירת מרצה» button — it only ever created a task the sync had already made,
  and a pair typed a name into the add form and pressed it. The add form is one flex row under the
  list (the old `st.columns` split truncated its submit to «+ מו…»). The חבורות add form takes a
  room (default בית מדרש), not a phone.
- **A slot's open tasks are full-width rows** (`st.container(border=True, key="lt-…")`, one per
  task, text `width="stretch"` on the right, the `ib-lt-` ✓ box in the same left column on every
  row, lateness as red ⏰ text). They were content-width chips first — by request — and read as
  a staircase: different widths right-aligned, a ✓ on every step, long text pushing the box
  around. Decided back to rows after seeing both. Measured: 42px tall, one shared left edge, the
  ✓ at one x on every row.
- **The slot footer is one height**: «📎 דף מקורות» carries an `ibw-` key («icon box, wide» —
  2rem tall, hairline, a word inside) so it matches the 2rem ✏️ `ib-` box beside it; a 40px
  button next to a 32px box read as two different apps.
- **The candidate add form has two submits**: «➕ מועמד» adds to the list, «✅ סגור מרצה» adds AND
  closes in one click — with a single option there was no door until the person had first been a
  candidate. Each candidate row carries an editable phone field (`cph-…`, `on_change` →
  `dm.set_candidate_phone`), which used to be a label once typed. **Every phone box is
  `max_chars=40`** (`cph-`, `cp-`, `pp-`), the limit v2's doors already had: a pasted stretch
  of the workfile page once filled two closed speakers' phones and, through the index's
  learn-the-phone rule, their contacts (#04, #09 — v2 drew it as one giant 📞 link;
  `migrations/2026-12-pasted-phones.sql`). Measured on 1.64: typing stops at 40, a longer
  paste is refused whole (the box stays as it was), no `maxlength` attribute is rendered,
  and a stored value longer than the cap still draws in full without an error.
- **Adds are callbacks, never `st.rerun()`**: both add forms (`_add_candidate_clicked`,
  `_add_presenter_clicked`) and the two «➕ הוסף» slot buttons (`_add_slot_clicked`, which also
  syncs the new slot's tasks) read their keyed inputs from `session_state`, write, and reset the
  keys to `""` / `DEFAULT_ROOM` — a widget's key may be written inside a callback because no
  widget has been drawn yet. Measured: 0 app reruns, the fragment alone, the boxes empty after.
  The old `if form_submit_button(): write; st.rerun()` restarted the whole page and left the
  previous name in the box.
- **A door that stays on the screen stays in the fragment.** `_goto_local(section, …)` is what
  the workfile's task cards use: it sets `wf_panel` (+ nonce), the focus keys and `_scroll_req`,
  then `st.rerun(scope="fragment")` — the app used to restart for «פתח ↗» on a task of the very
  evening on screen. `_scroll_after_nav()` is therefore also called at the END of
  `_workfile_body`: on a fragment rerun `main()` does not run, so the landing scroll must be
  issued from inside the fragment; on a full run `main()`'s call finds the request consumed.
  Measured: 0 app reruns for «פתח ↗» and for 🗑 on a task card, the highlighted slot at the top.
- **Icon-box glyphs**: the emoji sits in a `<p>` with the body line-height; inside a 2rem box it
  overflowed and was clipped top and bottom. `[class*="st-key-ib-"] button p { margin: 0;
  line-height: 1 }` plus `overflow: visible` on the button — measured 19×20 inside 32×32.
- **Pipeline titles are bold through the `<p>`**: `font-weight` on the button did nothing, the
  label is a paragraph with the body weight — `[class*="st-key-pc-"] button p { font-weight: 700 }`.
- **Deep links land where they point.** Streamlit keeps the scroll position across a rerun, so a
  pipeline card pressed mid-dashboard opened the workfile mid-page. `_apply_goto` stages
  `_scroll_req`; `_scroll_after_nav()` at the end of `main()` renders ONE 0-height
  `components.html` on that landing run only — `scrollIntoView` on `.st-key-card-l-{id}` when
  the workfile resolved a focused slot (`_scroll_target_lesson`), otherwise `stMain` to 0. No
  query, no extra run; measured y=0 after the card click.
- **The invitation is one image**: `_logistics_panel` has a keyed `st.file_uploader` in a form
  whose submit `on_click` (`_upload_invitation_clicked`) reads the file from `session_state`,
  uploads through `dm.upload_invitation` and stores the URL; `st.image` shows it with an
  `ib-inv-` 🗑. The text area and link field are gone by request; `invitation_text` stays in the
  schema, unwritten.
- **Feedback stars + text are one flex row** (`fr.feedback` + `fr.text_input(width="stretch")`);
  two `st.columns` in the half-width panel overlapped.

## Design pass (the Twitter-prompt comparison) — what was taken, what was not

- **Taken**: metric tiles (`[data-testid="stMetric"]` styled with the card grammar); a reading
  width (`stMainBlockContainer` max 1320px); solid muted ink `#5c6577` for `.card-meta`, `.step`
  and captions instead of `opacity` (0.65 of the text colour on parchment measured 4.0:1, under
  4.5:1) — **and the same for inline `style='opacity:…'` on raw HTML**: seven such spans survived
  the first pass at .5–.7 (2.78:1 to 4.72:1 composited) and are now `color:#5c6577` too; the
  struck-through «done» logistics line keeps the strike and drops the dimming; icon-only buttons (✏️ 🗑 ✕ ✓) were briefly `type="tertiary"` and then, by decision
  («כולם בקופסאות קטנות ואחידות»), became **uniform 32×32 boxes**: every icon-only button has a
  key prefixed `ib-` (`ib-dn-` ✓ · `ib-ed-` ✏️ · `ib-rm-`/`ib-rmc-`/`ib-rmch-` 🗑 · `ib-brx-`/`ib-lgx-`
  ✕ · `ib-lt-` chip ✓) and one rule `[class*="st-key-ib-"] button { width/height: 2rem; padding: 0;
  border: 1px solid var(--line) }`, navy border for `ib-dn-`/`ib-lt-` (the affirmative one); one voice for «nothing yet» via `_empty(text, hint)` (dashed hairline,
  muted), replacing the mix of `st.info` / `st.caption`.
- **Fields must be bounded on both surfaces**: `secondaryBackgroundColor = #ffffff` makes every
  input wrapper white with a **white 1px border**, invisible on a white card. The field rule
  (`stTextInputRootElement`, `stNumberInputContainer`, `stTextArea textarea`, the selectbox's
  control, `stFileUploaderDropzone`) paints `#fbfaf6` with a `var(--line)` border, 8px radius.
- **The selectbox is react-aria in 1.62, not BaseWeb.** `[data-baseweb="select"]` matches **zero
  nodes** (measured); the control is `[data-testid="stSelectbox"] div[role="group"]` and the value
  sits in its `input`. Two rules named the BaseWeb selector — the field background and the RTL
  rule — so every dropdown in the app stayed white-on-white while the text inputs went cream.
  **A dead-selector audit that only checks `data-testid` misses this**: `data-baseweb` and
  `role` selectors need checking too.
- **Streamlit's `stMarkdownContainer` carries `margin-bottom: -16px`** to cancel the bottom margin
  of a trailing `<p>`. Our raw-HTML blocks end in a `<div>`, so the negative margin ate 16px of
  real content: the overdue card's action row started **11px above the end of its `.card-meta`
  line** and drew on top of it. The rule
  `[data-testid="stMarkdownContainer"]:has(> :last-child:not(p)) { margin-bottom: 0 }` gives the
  space back wherever the last child is not a paragraph, and leaves Streamlit's own text alone.
- **Equal heights are opt-in, per row.** `st.columns` leaves its row `align-items: start`, so the
  speaker index's three cards ended at three different heights (93 / 122 / 173px) and the «פרטים»
  doors never lined up. Each row is wrapped in a keyed container (`sp-row-{i}`); the CSS stretches
  the row, gives the column's block `height: 100%`, makes the card's `stLayoutWrapper` a growing
  flex item (`flex: 1 1 auto` — it is a flex ITEM in a column and stays content-tall otherwise),
  and pushes the card's last child down with `margin-top: auto`. Measured after: 189 / 189 / 189.
  The four dashboard metric tiles use the same grammar (`metric-row`), all at `width=190`; the
  fourth tile's explanatory caption moved OUT of the row, where it has room to be a sentence.
- **Gaps are on the scale, not Streamlit's default**: `stHorizontalBlock { gap: var(--sp-2) }`
  (rows of controls were 16px apart) and the card's inner gap is 8px through the `card-` rule.
- **Chips pad the keyed block, not its wrapper**: `[class*="st-key-ltc-"] { padding: 2px 8px }`
  — the earlier `:has()` rule padded the `stLayoutWrapper`, so each chip kept the bordered block's
  15px padding and stood 63px tall, one per row. Measured after: 32px tall, two per row at 1500.
- **Not taken, by decision**: any palette change (navy/parchment is the brand), Inter/Geist
  (Hebrew: Rubik/Assistant), dark mode (locked light), sticky headers, third-party component
  libraries. A design finding that proposes any of these is out of scope.
- `.claude/agents/design-review.md` audits screens against this section by measuring: dead
  selectors against the installed bundle, WCAG contrast of the colours actually set, off-scale
  spacing, RTL misses, button noise. Read-only; JSON findings with a measured value each.

## Editors: a popover for the task, a dialog for the slot; every click has a known cost

- **Closing a `st.dialog` IS `st.rerun()` — a whole-app run.** A dialog is its own fragment;
  `st.rerun(scope="fragment")` inside it reruns the dialog and leaves it open, and nothing reruns
  the enclosing fragment. So a dialog is worth it only when the close can afford a page restart:
  the slot editor (`_lesson_edit_dialog`, eleven fields), the roster apply, the reset.
- **The task editor is a `st.popover`** (`_task_editor`), opened from the card's ✏️ and saved
  through `on_click=_save_task_edit` — it never leaves the workfile fragment (measured: 0 app runs
  for open, save, close). The popover's key and every input key carry a nonce (`edit-nonce-{tid}`)
  the save bumps, so the run after the save draws a fresh, CLOSED editor with the new values;
  without the nonce the popover stays open and the keyed inputs keep the old text. The save also
  pops the previous nonce's four input keys, so editing a task repeatedly does not accumulate dead
  `session_state` entries for the life of the browser session. The trigger
  keeps the `ib-` icon-box grammar (its chevron is hidden by CSS); `stPopoverBody` is portaled and
  as narrow as its trigger, hence `min-width: min(24rem, 92vw)`. A `None` option in a selectbox
  shows the widget's `placeholder`, not `format_func(None)` — set both.
- **`scripts/rerun_audit.py` is the click-cost contract**: one row per widget site — `callback`
  (on_click/on_change), `fragment`, `page`, `nav` (body calls `_goto`/`logout`/opens a dialog),
  `form-submit`, `rerun` (legitimate only after a submit, to close a dialog, or for nav/auth).
  `bare` (no callback, outside a form — changing it reruns its scope; the sidebar nav radio is
  one). Exit 1 only on a `DOUBLE RUN`; `page` sites are listed for review. It is the static map —
  `app-reviewer` pairs it with the harness trace, which sees the runtime causes the AST cannot. The search screen's «סרוק את הרשת» is the one
  sanctioned `page` site (it changes what the results panel receives, and its own model call
  dwarfs a boundary). **Everything under the results is the `_results_panel` fragment** — the
  cards, «➕ הוסף כמועמד», «🏛️ עמוד המוסד» (a `link_button` — no run at all; it replaced «אמת»).
  The card names its place by what decided the distance flag (`dm.region_match` → «🟡 בר-אילן»,
  never «מיקום לא ידוע» beside a 🟡), labels links «title — domain», picks the slot by the
  evening's own names (`_slot_names`) with the one matching the lesson topic preselected, and says
  «⚠️ לאמת» once above the list. «סרוק» warns when the same Mishmar + topic was already scanned
  with results (`_prior_search`, read from the history's own cached call). Found by `app-reviewer` on the harness: adding a candidate was a
  whole-app run (sidebar, login gate, map, every card — the page dimmed) for a three-row write;
  scoped, the run after the callback is 12 ms instead of 229, and 5 queries instead of 6. What is
  left (~0.8 s) is the callback's own five round-trips. The history list above the form does not
  redraw after an add — the toast confirms it and the next full run catches up.
- **Late tasks are folded per Mishmar, on both screens** (`_late_by_mishmar`): the dashboard's
  «עבר את התאריך המומלץ» and the trainee home's «…במשמרים אחרים» were a flat wall of cards, a
  «משמר #NN» chip each, and neither the instructor nor the trainees could tell whose a card was.
  Now one `st.expander` per Mishmar (date order; label = number · date · topic · pair · «N באיחור»;
  opens by itself only when it is the only one), the four `dm.PHASES` as headings inside
  (`dm.phase_of`), and under each one `lt-`-grammar row per task: «⏰ **text**» in ink with the
  nudge in red on the line under it (an all-red small line read oddly — the instructor; beside the
  name it broke mid-phrase on a phone), the label's «**משמר #NN**» in bold, «פתח ↗»
  (an `ibw-` door, `task_focus` → the slot; none for `הזמנה`) and the ✓ box (`ib-ov-`). Headings,
  not expanders in an expander — the instructor's choice and Streamlit's advice (1.64 allows the
  nesting; its docs say don't). **The expander is KEYED** (`ovx-{screen}-{mid}`): its label's count
  drops with every ✓, and the key is what keeps it open across that fragment run (measured at 390px:
  open before, open after). «▶ בתהליך» is gone from these rows — it never took a task off the list.
  Probe trap: each `ib-ov-` key matched two `button` nodes, one of them 0×0 — locate with
  `filter(visible=True)` (the harness does), never a bare `.first`.
- **Dashboard ✓ / ▶ and the trainee home's ✓ / ▶ / ↩ are fragment runs** (`_dashboard_body`,
  `_student_body`): the pipeline chips, the metrics and the hero's stepper read the same task list
  as the cards, and they all sit inside the same fragment, so one body run keeps them in step.
  Measured after the change: every task action on all three screens = 0 app runs, 2–4 queries.
- **Focus is visible**: a 2px navy `outline` on `:focus-visible` for buttons, inputs, selects and
  the nav card (`label:has(input:focus-visible)` — its radio input is hidden). `help=` renders a
  tooltip, NOT an `aria-label`; Streamlit gives no way to name an icon button in Hebrew for a
  screen reader — a known limitation, not something `help=` covers.
- **`.claude/rules/streamlit-dom.md` is generated** (`scripts/streamlit_dom_context.py`) from the
  installed bundle: every `data-testid` + the measured structural facts. Regenerate after any
  Streamlit upgrade; `design-review` and `app-reviewer` read it instead of remembering.
- Sanctioned off-scale values: the sidebar nav card padding (`0.6rem 0.9rem`) and the phone
  button paddings (`.25rem .55rem`) are deliberate fine-tuning — an audit may list them, not fail
  on them.
- **`[data-testid="stButtonGroup"]` is the WHOLE widget, and it is `display: block`.**
  (`segmented_control`, `st.pills`.) Its labels go through `DynamicButtonLabel`, not markdown, so
  it needs its own RTL rule, like `stCaptionContainer` — but the buttons live one level down, in
  the group's child `div`, and that is where every layout rule belongs: `justify-content` on the
  group itself was a no-op for three releases. The children have no `data-testid` of their own
  (the bundle builds them as `stBaseButton-${kind}`), which is why they are invisible to a
  testid-only audit — the same blind spot as `data-baseweb` and `role`.
  **Three things measured on 1.64 broke the angle picker under RTL** (reported from a phone):
  the row is `flex; nowrap; overflow: auto hidden` with no gap, so four Hebrew labels adding up to
  408px inside a 404px row simply scrolled out of sight — 76px of it clipped away at 390px;
  Streamlit rounds the END corners by DOM order, so «בלי המלצה» carried the LEFT radii while
  sitting at the RIGHT edge; and every button but the last carries
  `margin-inline-start: -1px` to collapse adjacent borders, which under RTL is the right side and
  pushed the first button 1px PAST the row — the «box sitting on the border» in the report.
  The fix refuses to mirror any of it: `flex-wrap: wrap` + `gap: var(--sp-1)` + `overflow: visible`
  on the row, and `border-radius: 8px; margin: 0` on the buttons, which turns joined segments into
  pills and retires the whole first/last-child question. Measured after, at 1500px and 390px:
  every button inside the row, symmetric corners, two lines on a phone, no scroll anywhere.
