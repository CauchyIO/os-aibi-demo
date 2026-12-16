/**
 * Visual smoke run: opens every page of both bank apps in the installed Chrome, fails on console
 * errors, page errors and horizontal overflow, and writes full-page screenshots to
 * data/out/screenshots/ (gitignored). Needs both dev servers (`npm run dev` in src/) and Google Chrome.
 * The dashboard views (CAU-2163) write to the dev state: before them the run builds, keeps and schedules
 * one dashboard per bank through /api/dashboards, as the developer (DEVELOPER_EMAIL in .env); My
 * dashboards is shot once before that, so a fresh state file shows its empty state.
 * The dashboard team's states (CAU-2184) need a server that replays the recorded team builds
 * (`DASHBOARD_TEAM_REPLAY=tests/fixtures/dashboard_team npm run dev`, no model called): the run then
 * shoots the clarifying questions, the running timeline, a send-back, the final state and the build with
 * the assumptions, for each bank with recordings, instead of the prepared dashboards; and a small question
 * answered in the chat (CAU-2210): one recorded answer per bank while it runs and when it is done, and a
 * query that fails (the derived recordings under `screens/`), on desktop and phone.
 * The route pass (CAU-2213) shoots every route each bank's `bank.tsx` declares, read from the file, at 1440 px with
 * the Ask panel docked (always open on a desktop) and at 390 px, plus overview, deposits, okr and findings at 1280 and
 * with the sheet open on a phone; on deposits it asks the panel's first suggested question and then opens Overview with
 * the conversation still there. A route it cannot fill fails the run, and so does any box of a page beside the docked
 * panel that scrolls sideways (the SQL excepted).
 * The page as the panel's context (CAU-2215), at the demo MacBook's 1512×860 (`demo`): the chip on deposits, "Ask about
 * this" on the net-flow chart filling and focusing the composer, and each recorded Ask answer of the bank
 * (tests/fixtures/ask_panel, `kind` "ask") asked on its page, which needs a server that replays them
 * (`ASK_REPLAY=tests/fixtures/ask_panel`); an answer that is not the replay is a problem.
 * Book Desk beside Genie One (CAU-2219), at `demo` and `mac` (1264×800): each bank's recorded pair (tests/fixtures/genie_one, recorded live on
 * acc) asked on its page, with Genie still answering, then answered by the poll, then with both disclosures open and a
 * vote saved; it needs the comparison on and the pairs replayed (`GENIE_ONE_COMPARE=on
 * ASK_REPLAY=tests/fixtures/ask_panel:tests/fixtures/genie_one`); a response without the comparison is a problem.
 *
 * The panel's steps (CAU-2224), at `mac` and `demo`: each recorded question of the bank (both folders) asked on its page,
 * shot while the summary is being written (the steps, the rows, no summary) and once answered; the panel reads its Ask
 * through `POST /api/genie/asks` and `GET /api/genie/asks/{id}`, and the replay's one-second turns leave the step on
 * screen long enough to shoot.
 *
 * Pages without the panel and hiding it (CAU-2225), at `mac` and `demo`: New dashboard with no panel and no header
 * button, its page column as wide as the window beside the sidebar; Deposits with the panel docked and its hide button;
 * Deposits with it hidden, still hidden after a reload. The route pass checks that the routes of pages that are already
 * a conversation (`NO_PANEL`) carry no panel, no header button and no "Ask about this", at 1440 and 390 px.
 *
 *   npm --prefix src run screenshots -- [--cauchy http://localhost:5176]
 *                                       [--only cauchy] [--out data/out/screenshots]
 */
import { existsSync, mkdirSync, readdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

// playwright-core is a dev dependency of the client tooling in src/, not of the repo root
const { chromium } = createRequire(new URL("../src/package.json", import.meta.url))("playwright-core");
const REPO = fileURLToPath(new URL("..", import.meta.url));

const arg = (name, fallback) => {
  const i = process.argv.indexOf(name);
  return i === -1 ? fallback : process.argv[i + 1];
};
const BASES = { cauchy: arg("--cauchy", "http://localhost:5176") };
const only = arg("--only", null);
const out = resolve(REPO, arg("--out", "data/out/screenshots"));
mkdirSync(out, { recursive: true });

const PAGES = {
  cauchy: ["", "overview", "deposits", "loans", "primary-bank", "mortgages", "fraud", "customers", "findings", "ask", "okr"],
};
// the OKR view per domain each bank carries; the tiles open the "How this is measured" folds first
const OKR_DOMAINS = {
  cauchy: ["deposits", "loans", "primary-bank", "mortgages", "fraud", "customers"],
};
// the recorded chat answer each bank shows (tests/fixtures/dashboard_team/routing, CAU-2210), and its failed twin
const ANSWERS = { cauchy: "routing/cauchy_fraud_cost_september" };
const recordedQuestion = (name) => JSON.parse(readFileSync(resolve(REPO, "tests/fixtures/dashboard_team", `${name}.json`), "utf8")).question;
// every route a bank's app declares (`app.routes`): its own in `bank.tsx`, the shared dashboard routes when it spreads them
const ROUTE_RE = /path:\s*"(\/[^"]*)"/g;
function routesOf(bank) {
  const read = (f) => readFileSync(resolve(REPO, f), "utf8");
  const own = read(`src/apps/${bank}/ui/bank.tsx`);
  const text = own.includes("...DASHBOARD_ROUTES") ? own + read("src/ui/pages/dashboards.tsx") : own;
  return [...new Set([...text.matchAll(ROUTE_RE)].map((m) => m[1]))];
}
// the routes shot at 1280 too, and with the sheet open on a phone (CAU-2213); on a desktop the panel is always docked
const PANEL_OPEN = new Set(["/overview", "/deposits", "/okr", "/findings"]);
// the routes of the pages that are already a conversation, which call `useNoAskPanel()` (CAU-2225): no panel at any width
const NO_PANEL = new Set(["/ask", "/new-dashboard", "/dashboards/:dashboardId/edit"]);
// the 1280 px desktop the route pass shoots beside 1440 (CAU-2213); the panel docks from 1024 (`DOCKED_QUERY`, CAU-2219)
const DOCKED_MIN = { width: 1280, height: 800 };
// `demo`: the 14" MacBook the demo runs on, in Chrome (CAU-2215)
// `mac`: the same MacBook's Chrome window as Victor keeps it, about 1,260 px wide (CAU-2219: the panel docks from 1024)
const VIEWPORTS = { desktop: { width: 1440, height: 900 }, demo: { width: 1512, height: 860 }, mac: { width: 1264, height: 800 }, tablet: { width: 1024, height: 768 }, phone: { width: 390, height: 844 } };
// the recorded Ask answers asked from a page (CAU-2215), per bank
const ASK_FIXTURES = resolve(REPO, "tests/fixtures/ask_panel");
function askRecordings(bank) {
  if (!existsSync(ASK_FIXTURES)) return [];
  return readdirSync(ASK_FIXTURES)
    .filter((f) => f.endsWith(".json"))
    .map((f) => ({ name: f.slice(0, -5), ...JSON.parse(readFileSync(resolve(ASK_FIXTURES, f), "utf8")) }))
    .filter((r) => r.kind === "ask" && r.bank === bank && r.context?.path);
}

// the recorded Book Desk and Genie One pairs (CAU-2219), per bank
const PAIR_FIXTURES = resolve(REPO, "tests/fixtures/genie_one");
function pairRecordings(bank) {
  if (!existsSync(PAIR_FIXTURES)) return [];
  return readdirSync(PAIR_FIXTURES)
    .filter((f) => f.endsWith(".json"))
    .map((f) => ({ name: f.slice(0, -5), ...JSON.parse(readFileSync(resolve(PAIR_FIXTURES, f), "utf8")) }))
    .filter((r) => r.kind === "ask" && r.bank === bank && r.comparison && r.context?.path);
}

async function customerId(bank) {
  const res = await fetch(`${BASES[bank]}/api/analytics/query/customer_search`, {
    method: "POST",
    headers: { "content-type": "application/json", "x-bank-profile": bank },
    body: JSON.stringify({ parameters: { q: "", limit: 25 } }),
  });
  const { rows } = await res.json();
  return rows.sort((a, b) => b.distinct_products - a.distinct_products)[0]?.customer_id;
}

const browser = await chromium.launch({ channel: "chrome", headless: true });
const problems = [];
const notes = [];
// the narrowest desktop the demo is judged on (CAU-2219): Victor's Chrome window on the 14" MacBook, about 1,260 px
const DESKTOP_MIN = 1264;
let shots = 0;

async function api(bank, method, path, body) {
  const res = await fetch(`${BASES[bank]}${path}`, {
    method,
    headers: { "content-type": "application/json", "x-bank-profile": bank },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const json = await res.json();
  if (!res.ok) throw new Error(`${method} ${path}: ${res.status} ${json.error ?? ""}`);
  return json;
}

/** One kept and scheduled dashboard and two conversations left at their proposals: every prepared dashboard is seen. */
async function dashboardViews(bank) {
  const setup = await api(bank, "GET", "/api/dashboards/setup");
  const built = await api(bank, "POST", "/api/dashboards/build", { question: setup.suggestions[0] });
  const kept = await api(bank, "POST", "/api/dashboards", { conversationId: built.conversationId });
  await api(bank, "PUT", `/api/dashboards/${kept.dashboardId}/schedule`, {
    frequency: "weekly",
    weekday: 1,
    dayOfMonth: null,
    timeOfDay: "07:30",
    timezone: setup.defaultTimezone,
    recipients: [setup.me],
  });
  const proposal = await api(bank, "POST", "/api/dashboards/build", { question: setup.suggestions[1] });
  const third = await api(bank, "POST", "/api/dashboards/build", { question: setup.suggestions[2] });
  return { dashboardId: kept.dashboardId, conversationId: proposal.conversationId, thirdId: third.conversationId };
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** Polls a background build until `done(view)` holds; the build's lines are the server's, never made up here. */
async function waitForBuild(bank, buildId, done, label) {
  for (let i = 0; i < 600; i++) {
    const view = await api(bank, "GET", `/api/dashboards/builds/${buildId}`);
    if (done(view)) return view;
    if (view.status !== "running" && !done(view)) throw new Error(`${label}: the build ended ${view.status} (${view.error ?? ""})`);
    await sleep(250);
  }
  throw new Error(`${label}: the build did not reach its state`);
}

/** A replayed build from its first lines to its end: running, a send-back while it runs, the final state. */
async function shootBuild(bank, built, prefix) {
  const path = `new-dashboard?c=${built.conversationId}`;
  // the page finds the running build through the conversation, as after a reload
  const running = await waitForBuild(bank, built.buildId, (v) => v.status !== "running" || v.events.length >= 3, `${prefix} running`);
  if (running.status === "running") {
    await shoot(bank, path, `${prefix}-running`, VIEWPORTS.desktop);
    await shoot(bank, path, `${prefix}-running-phone`, VIEWPORTS.phone);
    const back = await waitForBuild(bank, built.buildId, (v) => v.status !== "running" || v.events.some((e) => e.kind === "send_back"), `${prefix} send-back`);
    if (back.status === "running") await shoot(bank, path, `${prefix}-send-back`, VIEWPORTS.desktop);
  }
  await waitForBuild(bank, built.buildId, (v) => v.status !== "running", `${prefix} final`);
  await shoot(bank, path, `${prefix}-final`, VIEWPORTS.desktop);
  await shoot(bank, path, `${prefix}-final-tablet`, VIEWPORTS.tablet);
  await shoot(bank, path, `${prefix}-final-phone`, VIEWPORTS.phone);
}

/** A small question answered in the chat (CAU-2210): while Ask works, the answer, and a query that fails. */
async function answerViews(bank) {
  const started = await api(bank, "POST", "/api/dashboards/builds", { question: recordedQuestion(ANSWERS[bank]) });
  const path = `new-dashboard?c=${started.conversationId}`;
  const asking = await waitForBuild(bank, started.buildId, (v) => v.status !== "running" || v.agent === "ask", `${bank} answer running`);
  if (asking.status === "running") {
    // Ask's two replayed turns last about four seconds: both shots at once, without the charts' settling time
    await Promise.all([
      shoot(bank, path, `${bank}-answer-running`, VIEWPORTS.desktop, { settle: 600 }),
      shoot(bank, path, `${bank}-answer-running-phone`, VIEWPORTS.phone, { settle: 600 }),
    ]);
  } else problems.push(`${bank} answer: the running state ended before it was shot`);
  const done = await waitForBuild(bank, started.buildId, (v) => v.status !== "running", `${bank} answer`);
  if (done.status !== "succeeded") problems.push(`${bank} answer: the build ended ${done.status}`);
  await shoot(bank, path, `${bank}-answer`, VIEWPORTS.desktop);
  await shoot(bank, path, `${bank}-answer-phone`, VIEWPORTS.phone);
  const failed = await api(bank, "POST", "/api/dashboards/builds", { question: recordedQuestion(`screens/${bank}_answer_error`) });
  await waitForBuild(bank, failed.buildId, (v) => v.status !== "running", `${bank} answer error`);
  await shoot(bank, `new-dashboard?c=${failed.conversationId}`, `${bank}-answer-error`, VIEWPORTS.desktop);
  await shoot(bank, `new-dashboard?c=${failed.conversationId}`, `${bank}-answer-error-phone`, VIEWPORTS.phone);
}

/** The team's states over the recorded builds the server replays: questions, running, send-back, final, assumed. */
async function teamViews(bank, setup) {
  for (const [i, question] of setup.suggestions.entries()) {
    const prefix = `${bank}-team-${i + 1}`;
    const started = await api(bank, "POST", "/api/dashboards/builds", { question });
    const first = await waitForBuild(bank, started.buildId, (v) => v.status !== "running" || v.events.length >= 3, `${prefix} start`);
    if (first.status === "clarifying") {
      await shoot(bank, `new-dashboard?c=${started.conversationId}`, `${prefix}-questions`, VIEWPORTS.desktop);
      await shoot(bank, `new-dashboard?c=${started.conversationId}`, `${prefix}-questions-phone`, VIEWPORTS.phone);
      const assumed = await api(bank, "POST", "/api/dashboards/builds", { conversationId: started.conversationId, assume: true });
      await shootBuild(bank, assumed, `${prefix}-assumed`);
    } else {
      await shootBuild(bank, started, prefix);
    }
  }
  // a cancelled build: the timeline stops and the conversation says so
  const cancelled = await api(bank, "POST", "/api/dashboards/builds", { question: setup.suggestions.at(-1) });
  await api(bank, "POST", `/api/dashboards/builds/${cancelled.buildId}/cancel`);
  await shoot(bank, `new-dashboard?c=${cancelled.conversationId}`, `${bank}-team-cancelled`, VIEWPORTS.desktop);
  // a question no recording answers: the builder's refusal in its own words
  await shoot(bank, "new-dashboard?q=What%20is%20the%20weather%20in%20Delft%3F", `${bank}-team-refused`, VIEWPORTS.desktop);
}

/**
 * Opens the Ask panel where it is a sheet or a hidden dock (docked, it is open by default; CAU-2213, CAU-2225), never
 * closing one already open, and waits for its suggestions, past the sheet's slide-in.
 */
async function openPanel(page) {
  const toggle = page.getByRole("button", { name: "Ask the book panel" });
  if ((await toggle.count()) && (await toggle.getAttribute("aria-expanded")) === "false") await toggle.click();
  await page.locator("#ask-panel").getByText("Try one of these").waitFor();
  await page.waitForTimeout(700);
}

/** A page that is already a conversation (CAU-2225): no panel, no header button, no "Ask about this". */
const noPanel = (name) => async (page) => {
  const found = await page.evaluate(() => ({
    panel: document.querySelectorAll("#ask-panel").length,
    button: [...document.querySelectorAll("button")].filter((b) => b.getAttribute("aria-label") === "Ask the book panel").length,
    askAbout: [...document.querySelectorAll("button")].filter((b) => (b.getAttribute("aria-label") ?? "").startsWith("Ask about this")).length,
  }));
  if (found.panel || found.button || found.askAbout) problems.push(`${name}: a page without the panel shows ${JSON.stringify(found)}`);
};

/** The page column's right edge against the window's, and the docked panel's left edge, in px. */
const edges = (page) =>
  page.evaluate(() => ({
    inset: Math.round(document.querySelector("[data-slot='sidebar-inset']").getBoundingClientRect().right),
    window: document.documentElement.clientWidth,
    dock: document.querySelector("aside#ask-panel")?.getBoundingClientRect().left ?? null,
  }));

/**
 * Pages without the panel and hiding it (CAU-2225), at `mac` and `demo`: New dashboard at the full width with no panel;
 * Deposits with the panel docked; Deposits with it hidden from its header, then reloaded, still hidden, with the shell's
 * button that shows it again.
 */
async function hideViews(bank) {
  for (const vp of ["mac", "demo"]) {
    const fullWidth = (name) => async (page) => {
      await noPanel(name)(page);
      const e = await edges(page);
      if (Math.abs(e.inset - e.window) > 1) problems.push(`${name}: the page column ends at ${e.inset}px in a ${e.window}px window`);
    };
    const builder = `${bank}-hide-new-dashboard-${vp}`;
    await shoot(bank, "new-dashboard", builder, VIEWPORTS[vp], { before: fullWidth(builder), fullPage: false });
    const open = `${bank}-hide-deposits-open-${vp}`;
    await shoot(bank, "deposits", open, VIEWPORTS[vp], {
      fullPage: false,
      before: async (page) => {
        await openPanel(page);
        const hide = page.locator("#ask-panel").getByRole("button", { name: "Hide Ask the book" });
        if ((await hide.getAttribute("aria-expanded")) !== "true") problems.push(`${open}: the hide button is not aria-expanded`);
        const e = await edges(page);
        if (e.dock === null || Math.abs(e.inset - e.dock) > 1) problems.push(`${open}: the panel is not docked beside the page (${JSON.stringify(e)})`);
      },
    });
    const hidden = `${bank}-hide-deposits-hidden-${vp}`;
    await shoot(bank, "deposits", hidden, VIEWPORTS[vp], {
      fullPage: false,
      before: async (page) => {
        await page.locator("#ask-panel").getByRole("button", { name: "Hide Ask the book" }).click();
        await page.reload({ waitUntil: "networkidle" });
        await page.waitForTimeout(3500); // the charts, as on the first load
        const show = page.getByRole("button", { name: "Ask the book panel" });
        if ((await page.locator("#ask-panel").count()) || (await show.getAttribute("aria-expanded")) !== "false")
          problems.push(`${hidden}: after a reload the panel is not hidden with the button that shows it`);
        const e = await edges(page);
        if (Math.abs(e.inset - e.window) > 1) problems.push(`${hidden}: the page column ends at ${e.inset}px in a ${e.window}px window`);
      },
    });
  }
}

/**
 * The answer of the panel's next question (CAU-2224): the panel starts it (`POST /api/genie/asks`) and polls its steps
 * (`GET /api/genie/asks/{id}`); the read that ended it carries the answer, as `/api/genie/ask` would return it.
 */
const panelAnswer = (page) =>
  page
    .waitForResponse(
      async (res) => {
        if (!/\/api\/genie\/asks\/[^/]+$/.test(new URL(res.url()).pathname)) return false;
        const body = await res.json().catch(() => null);
        return body !== null && body.status !== "running";
      },
      { timeout: 60_000 },
    )
    .then(async (res) => (await res.json()).steps.at(-1)?.answer ?? {});

/**
 * The panel's latest answer is on screen: the fold of its SQL (closed by default, Victor 2026-10-21, CAU-2219), or, with
 * the comparison on, the Book Desk's side of the pair.
 */
const panelAnswered = (page) =>
  page
    .locator("#ask-panel article")
    .getByRole("button", { name: /^Show the SQL that (ran|failed)$/ })
    .or(page.locator("#ask-panel").getByRole("region", { name: "Book Desk's answer" }))
    .first()
    .waitFor({ timeout: 30_000 });

/** Opens the panel and asks its first suggested question, until the answer's SQL is on screen. */
async function askInPanel(page) {
  await openPanel(page);
  await page.locator("#ask-panel li button").first().click();
  await panelAnswered(page);
  await page.waitForTimeout(300);
}

/**
 * The page as the context of the panel's questions (CAU-2215), at the demo viewport: the chip naming the page; "Ask about
 * this" on the net-flow chart, which fills the composer and focuses it; each recorded question asked on its page, until
 * the replayed answer is on screen with the chip still there.
 */
async function contextViews(bank) {
  const chip = (title) => async (page) => {
    await page.locator("#ask-panel").getByText(`About: ${title}`).waitFor({ timeout: 5000 }).catch(() => problems.push(`${bank} context: no chip "About: ${title}"`));
  };
  await shoot(bank, "deposits", `${bank}-context-chip`, VIEWPORTS.demo, { before: chip("Deposits and margin"), fullPage: false });
  const askAbout = async (page) => {
    await chip("Deposits and margin")(page);
    await page.getByRole("button", { name: /^Ask about this: Largest monthly outflow/ }).click();
    const box = page.locator("#ask-panel").getByRole("textbox", { name: "Your question" });
    const [value, focused] = await box.evaluate((el) => [el.value, document.activeElement === el]);
    if (!value.startsWith("What explains “Largest monthly outflow")) problems.push(`${bank} ask about this: the composer holds "${value.slice(0, 80)}"`);
    if (!focused) problems.push(`${bank} ask about this: the composer does not have the focus`);
    await page.waitForTimeout(300);
  };
  await shoot(bank, "deposits", `${bank}-context-ask-about`, VIEWPORTS.demo, { before: askAbout, fullPage: false });
  // the chip cleared: the next question goes without the page, and the way back names it
  const cleared = async (page) => {
    await chip("Deposits and margin")(page);
    await page.locator("#ask-panel").getByRole("button", { name: /^Ask without the page/ }).click();
    await page.locator("#ask-panel").getByRole("button", { name: "Include Deposits and margin again" }).waitFor({ timeout: 5000 }).catch(() => problems.push(`${bank} context: no way back after clearing`));
  };
  await shoot(bank, "deposits", `${bank}-context-cleared`, VIEWPORTS.demo, { before: cleared, fullPage: false });
  for (const r of askRecordings(bank)) {
    const asked = async (page) => {
      await chip(r.context.title)(page);
      const answered = panelAnswer(page);
      const box = page.locator("#ask-panel").getByRole("textbox", { name: "Your question" });
      await box.fill(r.question);
      await box.press("Enter");
      const body = await answered;
      if (!String(body.model ?? "").endsWith(", replayed")) problems.push(`${bank} ${r.name}: not the replay (start the API with ASK_REPLAY=tests/fixtures/ask_panel); model ${body.model}`);
      await panelAnswered(page);
      await page.waitForTimeout(500);
    };
    await shoot(bank, r.context.path.slice(1), `${bank}-context-answer-${r.name}`, VIEWPORTS.demo, { before: asked, fullPage: false });
  }
}

/**
 * Book Desk beside Genie One (CAU-2219), at the demo viewport and at 1264×800: each recorded pair asked on its page; the
 * panel docked and widened to min(48rem, window − sidebar − 560 px), never below 24rem (Victor, 2026-10-21), the sides
 * side by side at 1512 and stacked at 1264; Genie's side still answering, then answered by the poll, then the SQL folds
 * open and a vote saved.
 */
async function compareViews(bank) {
  for (const r of pairRecordings(bank)) {
    const panel = (page) => page.locator("#ask-panel");
    const asked = async (page) => {
      const answered = panelAnswer(page);
      await panel(page).getByRole("textbox", { name: "Your question" }).fill(r.question);
      // the button, not Enter: it waits until the composer is ready to send
      await panel(page).getByRole("button", { name: "Ask", exact: true }).click();
      const body = await answered;
      if (!body.comparison) problems.push(`${bank} ${r.name}: no comparison (start the API with GENIE_ONE_COMPARE=on)`);
      else if (!String(body.model ?? "").endsWith(", replayed")) problems.push(`${bank} ${r.name}: our side is not the replay; model ${body.model}`);
      await panel(page).getByRole("region", { name: "Book Desk's answer" }).waitFor({ timeout: 30_000 });
      const dock = await panel(page).evaluate((el) => {
        const sides = [...el.querySelectorAll("section[aria-label$=\"'s answer\"]")].map((x) => x.getBoundingClientRect().top);
        return { docked: el.tagName === "ASIDE", width: el.getBoundingClientRect().width, inner: window.innerWidth, sideBySide: sides.length === 2 && sides[0] === sides[1] };
      });
      const expected = Math.max(384, Math.min(768, dock.inner - 256 - 560));
      if (!dock.docked) problems.push(`${bank} ${r.name}: the panel is not docked at ${dock.inner}px`);
      if (Math.abs(dock.width - expected) > 1) problems.push(`${bank} ${r.name}: the panel is ${dock.width}px wide at ${dock.inner}px, not ${expected}`);
      if (dock.sideBySide !== dock.inner >= 1392) problems.push(`${bank} ${r.name}: the sides are ${dock.sideBySide ? "side by side" : "stacked"} at ${dock.inner}px`);
    };
    const running = async (page) => {
      await asked(page);
      await panel(page).getByText(/Genie is still answering/).waitFor({ timeout: 5000 }).catch(() => problems.push(`${bank} ${r.name}: Genie's side was not running`));
      await page.waitForTimeout(300);
    };
    const genieDone = async (page) => {
      await asked(page);
      await panel(page).getByRole("group", { name: "Which answer is better?" }).waitFor({ timeout: 30_000 });
      const reason = await panel(page).getByRole("region", { name: "Genie's answer" }).innerText();
      if (!reason.includes("Replayed from Genie's answer recorded live on Databricks")) problems.push(`${bank} ${r.name}: Genie's side is not the recorded one`);
      await page.waitForTimeout(500);
    };
    const opened = async (page) => {
      await genieDone(page);
      for (const fold of await panel(page).getByRole("button", { name: /^Show the SQL/ }).all()) await fold.click();
      const saved = page.waitForResponse((res) => res.url().endsWith("/api/genie/vote"), { timeout: 10_000 });
      // "Same": a shot must not read as the app's verdict on the two (round 1, treasury persona)
      await panel(page).getByRole("group", { name: "Which answer is better?" }).getByRole("button", { name: "Same" }).click();
      if (!(await saved).ok()) problems.push(`${bank} ${r.name}: the vote was not saved`);
      await panel(page).getByText("Saved: both the same. You can change it.").waitFor({ timeout: 5000 });
      await page.waitForTimeout(300);
    };
    const path = r.context.path.slice(1);
    for (const vp of ["demo", "mac"]) {
      await shoot(bank, path, `${bank}-compare-running-${r.name}-${vp}`, VIEWPORTS[vp], { before: running, fullPage: false });
      await shoot(bank, path, `${bank}-compare-answered-${r.name}-${vp}`, VIEWPORTS[vp], { before: genieDone, fullPage: false });
      await shoot(bank, path, `${bank}-compare-opened-${r.name}-${vp}`, VIEWPORTS[vp], { before: opened, fullPage: false });
    }
  }
}

/** Every route of the bank's app at 1440 (the panel docked) and 390 px (the sheet open where PANEL_OPEN says), the PANEL_OPEN routes at 1280 too; then a conversation kept across pages. */
async function routeViews(bank, ids) {
  const fill = { ":customerId": ids.customerId, ":domain": OKR_DOMAINS[bank][0], ":dashboardId": ids.dashboardId };
  for (const route of routesOf(bank)) {
    const missing = Object.keys(fill).filter((k) => route.includes(k) && !fill[k]);
    if (missing.length) {
      problems.push(`${bank} ${route}: no value for ${missing.join(", ")}, so the route was not shot`);
      continue;
    }
    const path = Object.entries(fill).reduce((p, [k, v]) => p.replace(k, v ?? ""), route).slice(1);
    const slug = route === "/" ? "home" : route.slice(1).replaceAll(":", "").replaceAll("/", "-");
    const open = PANEL_OPEN.has(route);
    const name = `${bank}-route-${slug}`;
    if (NO_PANEL.has(route)) {
      // already a conversation: no panel at any width (CAU-2225)
      await shoot(bank, path, name, VIEWPORTS.desktop, { before: noPanel(name) });
      await shoot(bank, path, `${name}-phone`, VIEWPORTS.phone, { before: noPanel(`${name}-phone`) });
      continue;
    }
    // on a desktop the panel is docked beside every page, open unless the user hid it (CAU-2213, CAU-2225)
    await shoot(bank, path, name, VIEWPORTS.desktop, { before: openPanel });
    if (open) await shoot(bank, path, `${name}-1280`, DOCKED_MIN, { before: openPanel });
    // a sheet covers the screen, not the page: the open panel on a phone is shot as the phone shows it
    await shoot(bank, path, `${name}${open ? "-panel" : ""}-phone`, VIEWPORTS.phone, open ? { before: openPanel, fullPage: false } : {});
  }
  await shoot(bank, "deposits", `${bank}-panel-answer`, VIEWPORTS.desktop, { before: askInPanel });
  await shoot(bank, "deposits", `${bank}-panel-answer-phone`, VIEWPORTS.phone, { before: askInPanel, fullPage: false });
  // the conversation stays while the user moves on: Overview from the sidebar's open section (the book's, on
  // deposits; CAU-2212 folds the others), the panel and its answer still there
  const moveOn = async (page) => {
    await askInPanel(page);
    await page.getByRole("link", { name: "Overview", exact: true }).first().click();
    await page.waitForURL(/\/overview$/);
    await page.waitForTimeout(3500);
    if (!(await page.locator("#ask-panel article").count())) problems.push(`${bank}-panel-kept: the conversation did not stay`);
  };
  await shoot(bank, "deposits", `${bank}-panel-kept`, VIEWPORTS.desktop, { before: moveOn });
  // the page whose tables give way to lists on a narrow page column: a dashboard beside the open panel; the Ask page has
  // no panel since CAU-2225, at its full width
  if (ids.dashboardId) await shoot(bank, `dashboards/${ids.dashboardId}`, `${bank}-panel-dashboard`, VIEWPORTS.desktop, { before: openPanel });
  await shoot(bank, "ask", `${bank}-panel-ask-page`, VIEWPORTS.desktop, { before: noPanel(`${bank}-panel-ask-page`) });
}

/**
 * The panel's steps (CAU-2224), at `mac` and `demo`: each recorded question of the bank (its Ask answers and its pairs)
 * asked on its page, shot while the summary is written and checked (the earlier phases done, the rows on screen, the SQL
 * in its fold, no summary anywhere in the panel), then once answered (the steps gone, the summary in). The replay's
 * model turns take a second each, so the step is on screen for about a second.
 */
async function stepViews(bank) {
  for (const r of [...askRecordings(bank), ...pairRecordings(bank)]) {
    const panel = (page) => page.locator("#ask-panel");
    const summary = String(r.answer?.summary ?? "");
    const send = async (page) => {
      await panel(page).getByRole("textbox", { name: "Your question" }).fill(r.question);
      await panel(page).getByRole("button", { name: "Ask", exact: true }).click();
    };
    const summarising = async (page) => {
      await send(page);
      const now = panel(page).locator('[aria-current="step"]', { hasText: "Writing the summary" });
      await now.waitFor({ timeout: 20_000 }).catch(() => problems.push(`${bank} steps ${r.name}: the summary step was not seen`));
      const seen = await panel(page).evaluate(
        (el, text) => ({
          phases: [...el.querySelectorAll('ol[aria-label="What Ask is doing"] > li')].map((li) => li.firstElementChild?.textContent.trim()),
          fold: [...el.querySelectorAll("button")].some((b) => b.textContent.includes("Show the SQL that ran")),
          rows: el.querySelectorAll("article li dl").length,
          summary: text !== "" && el.textContent.includes(text),
        }),
        summary,
      );
      if (seen.phases.join("|") !== "Query ready|Ran the query|Writing the summary") problems.push(`${bank} steps ${r.name}: phases ${seen.phases.join("|")}`);
      if (!seen.fold) problems.push(`${bank} steps ${r.name}: no SQL fold while the summary is written`);
      if (!seen.rows) problems.push(`${bank} steps ${r.name}: no rows while the summary is written`);
      if (seen.summary) problems.push(`${bank} steps ${r.name}: the summary is on screen before the answer`);
    };
    const answered = async (page) => {
      const done = panelAnswer(page);
      await send(page);
      const body = await done;
      if (!String(body.model ?? "").endsWith(", replayed")) problems.push(`${bank} steps ${r.name}: not the replay; model ${body.model}`);
      await panelAnswered(page);
      if (await panel(page).locator('ol[aria-label="What Ask is doing"]').count()) problems.push(`${bank} steps ${r.name}: the steps stay after the answer`);
      await page.waitForTimeout(500);
    };
    const path = r.context.path.slice(1);
    for (const vp of ["mac", "demo"]) {
      await shoot(bank, path, `${bank}-steps-summarising-${r.name}-${vp}`, VIEWPORTS[vp], { before: summarising, fullPage: false });
      await shoot(bank, path, `${bank}-steps-answered-${r.name}-${vp}`, VIEWPORTS[vp], { before: answered, fullPage: false });
    }
  }
}

async function shoot(bank, path, name, viewport, { openDetails = false, before = null, settle = 3500, element = null, fullPage = true, reducedMotion = "no-preference" } = {}) {
  const ctx = await browser.newContext({ viewport, deviceScaleFactor: 1, reducedMotion });
  const page = await ctx.newPage();
  page.on("console", (m) => {
    if (m.type() === "error" && !m.text().includes("favicon")) problems.push(`${name}: console ${m.text().slice(0, 200)}`);
  });
  page.on("pageerror", (e) => problems.push(`${name}: pageerror ${e.message.slice(0, 200)}`));
  await page.goto(`${BASES[bank]}/${path}`, { waitUntil: "networkidle" });
  await page.waitForTimeout(settle); // chart animation: long enough for the last month of a stacked area to be drawn
  if (before) await before(page);
  if (openDetails) {
    await page.evaluate(() => {
      for (const d of document.querySelectorAll("details")) d.setAttribute("open", "");
    });
  }
  const [scrollW, clientW] = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]);
  if (scrollW > clientW + 1) problems.push(`${name}: horizontal overflow ${scrollW}px in a ${clientW}px viewport`);
  // overflow inside the chat answer's or the Ask panel's own scroll boxes hides a column the page-level check cannot see
  // (CAU-2210, CAU-2213); a screen-reader-only line is one pixel wide by design
  const hidden = await page.evaluate(() =>
    [...document.querySelectorAll('[aria-label="The answer in the chat"] *, #ask-panel *')].filter((e) => e.scrollWidth > e.clientWidth + 1 && e.clientWidth > 1 && e.tagName !== "PRE").length,
  );
  if (hidden) problems.push(`${name}: ${hidden} element(s) in the chat answer or the Ask panel scroll sideways`);
  // beside the docked panel the page has less room than its viewport says (CAU-2213): no box of the page may scroll
  // sideways, a table's included (one wider than its column becomes a list), the SQL excepted
  const squeezed = await page.evaluate(() =>
    document.querySelector("aside#ask-panel")
      ? [...document.querySelectorAll("main *")].filter((e) => e.scrollWidth > e.clientWidth + 1 && e.clientWidth > 1 && e.tagName !== "PRE").length
      : 0,
  );
  // the demo is desktop only (Victor, 2026-10-20): from 1264 px (his MacBook's Chrome window) a squeezed page fails the
  // run; from 1024 to 1263 px, where the panel now docks too (CAU-2219), it is a note for the open action, not a failure
  if (squeezed && viewport.width >= DESKTOP_MIN) problems.push(`${name}: ${squeezed} element(s) of the page beside the Ask panel scroll sideways`);
  else if (squeezed) notes.push(`${name}: ${squeezed} element(s) of the page beside the docked Ask panel scroll sideways (below ${DESKTOP_MIN} px)`);
  if (element) await page.locator(element).screenshot({ path: `${out}/${name}.png` });
  else await page.screenshot({ path: `${out}/${name}.png`, fullPage });
  shots += 1;
  await ctx.close();
}

/**
 * The sidebar's sections (CAU-2212, CAU-2220): of the two folding ones, The book and Objectives, exactly
 * one open, the route's; Agents and Mine always open, plain labels with no fold control and their entries
 * shown; the route's entry active; the breadcrumb names the section and the entry; the two pages link to
 * each other. A wrong state is a problem.
 */
function sidebarCheck(name, { section, active, crumb, link }) {
  return async (page) => {
    const state = await page.evaluate(() => ({
      open: [...document.querySelectorAll('[data-sidebar="group-label"][aria-expanded="true"]')].map((t) => t.textContent.trim()),
      folded: [...document.querySelectorAll('[data-sidebar="group-label"][aria-expanded="false"]')].map((t) => t.textContent.trim()),
      active: [...document.querySelectorAll('[data-sidebar="menu-button"][aria-current="page"]')].map((a) => a.textContent.trim()),
      crumb: document.querySelector('nav[aria-label="breadcrumb"]')?.textContent ?? "",
      links: [...document.querySelectorAll("main a, [data-slot='sidebar-inset'] a")].map((a) => [a.textContent.trim(), a.getAttribute("href")]),
      // a label that is not a fold control, with the entries of its group that are on screen
      always: [...document.querySelectorAll('[data-sidebar="group-label"]:not([aria-expanded])')].map((l) => {
        const entries = [...l.closest('[data-sidebar="group"]').querySelectorAll('[data-sidebar="menu-button"]')];
        return [l.textContent.trim(), l.tagName, entries.length, entries.filter((e) => e.checkVisibility()).length];
      }),
    }));
    if (state.open.join() !== section || state.folded.length !== 1) problems.push(`${name}: open ${state.open.join("+") || "none"}, folded ${state.folded.join("+")}; expected ${section} alone of two`);
    const always = state.always.filter(([, tag, n, shown]) => tag !== "BUTTON" && n > 0 && shown === n).map(([label]) => label);
    if (always.join() !== "Agents,Mine") problems.push(`${name}: always open ${JSON.stringify(state.always)}, expected Agents and Mine as plain labels with every entry shown`);
    if (state.active.join() !== active) problems.push(`${name}: active entry ${state.active.join("+") || "none"}, expected ${active}`);
    if (!state.crumb.includes(crumb)) problems.push(`${name}: breadcrumb "${state.crumb}", expected "${crumb}"`);
    if (!state.links.some(([text, href]) => text === link[0] && href === link[1])) problems.push(`${name}: no link "${link[0]}" to ${link[1]}`);
  };
}

/** On a phone the sidebar is a sheet: open it first, then check it. */
const inSheet = (check) => async (page) => {
  await page.getByRole("button", { name: "Toggle Sidebar" }).click();
  await page.getByRole("dialog").waitFor();
  await page.waitForTimeout(600); // the sheet's slide-in
  await check(page);
};

/**
 * By keyboard: Enter on the folded section's header opens it and folds the other; the arrows move between
 * the two folding headers only and wrap, never onto Agents or Mine (CAU-2220).
 */
function keyboardCheck(name) {
  return async (page) => {
    const expanded = () => page.evaluate(() => [...document.querySelectorAll('[data-sidebar="group-label"][aria-expanded="true"]')].map((t) => t.textContent.trim()).join("+"));
    const focused = () => page.evaluate(() => document.activeElement?.textContent.trim() ?? "");
    await page.getByRole("button", { name: "Objectives" }).focus();
    // the focused header's ring must differ from the sidebar behind it, or focus cannot be seen
    const ring = await page.evaluate(() => {
      const box = getComputedStyle(document.activeElement).boxShadow;
      const behind = getComputedStyle(document.querySelector('[data-sidebar="sidebar"]')).backgroundColor;
      // the shadow lists every layer, the empty ones transparent; a ring of the sidebar's own hue, at any alpha, is unseen,
      // and a mixed colour Chrome reports as oklab (the old navy-at-50% ring) is not read, so it fails
      const rgb = (c) => c.match(/[\d.]+/g).slice(0, 3).join(",");
      const colors = (box.match(/rgba?\([^)]*\)/g) ?? []).filter((c) => !/,\s*0\)$/.test(c));
      return { colors, behind, seen: colors.some((c) => rgb(c) !== rgb(behind)) };
    });
    if (!ring.seen) problems.push(`${name}: focus ring ${ring.colors.join(" ") || "none"} on the sidebar's ${ring.behind}`);
    await page.keyboard.press("Enter");
    if ((await expanded()) !== "Objectives") problems.push(`${name}: Enter on Objectives left ${await expanded()} open`);
    await page.keyboard.press("ArrowUp");
    await page.keyboard.press("Space");
    if ((await expanded()) !== "The book") problems.push(`${name}: ArrowUp and Space left ${await expanded()} open`);
    const stops = [];
    for (let i = 0; i < 3; i += 1) {
      await page.keyboard.press("ArrowDown");
      stops.push(await focused());
    }
    if (stops.join() !== "Objectives,The book,Objectives") problems.push(`${name}: ArrowDown from The book went to ${stops.join(", ")}`);
    await page.keyboard.press("Enter");
    if ((await expanded()) !== "Objectives") problems.push(`${name}: three ArrowDown and Enter left ${await expanded()} open`);
    await page.waitForTimeout(400); // the fold's 200 ms animation, before the shot
  };
}

/** With reduced motion the fold does not animate: the folded section is hidden at once and no section has an animation. */
function reducedMotionCheck(name) {
  return async (page) => {
    await page.getByRole("button", { name: "Objectives" }).click();
    const state = await page.evaluate(() => {
      const contents = [...document.querySelectorAll('[data-slot="accordion-content"]')];
      return { count: contents.length, shown: contents.filter((c) => !c.hidden).length, animations: contents.map((c) => getComputedStyle(c).animationName) };
    });
    // the two folding sections are the accordion's only contents (CAU-2220): one shown, none animating
    if (state.count !== 2 || state.shown !== 1 || state.animations.some((a) => a !== "none"))
      problems.push(`${name}: ${state.shown} of ${state.count} folding sections shown, animations ${state.animations.join("+")}`);
  };
}

for (const bank of Object.keys(PAGES)) {
  if (only && only !== bank) continue;
  const cid = await customerId(bank);
  for (const p of PAGES[bank]) await shoot(bank, p, `${bank}-${p || "home"}`, VIEWPORTS.desktop);
  for (const d of OKR_DOMAINS[bank]) await shoot(bank, `okr/${d}`, `${bank}-okr-${d}`, VIEWPORTS.desktop, { openDetails: true });
  await shoot(bank, `okr/${OKR_DOMAINS[bank][0]}`, `${bank}-okr-${OKR_DOMAINS[bank][0]}-phone`, VIEWPORTS.phone);
  if (cid) await shoot(bank, `customers/${cid}`, `${bank}-customer-360`, VIEWPORTS.desktop);
  await contextViews(bank);
  await compareViews(bank);
  await stepViews(bank);
  await hideViews(bank);
  // the sidebar's sections (CAU-2212): the book's page and its objectives, desktop and the phone's sheet; a
  // section opened by hand is shot in the viewport, since Chrome's full-page capture remounts AppKit's sidebar
  const book = { section: "The book", active: "Deposits and margin", crumb: "The book›Deposits and margin", link: ["Objectives and key results", "/okr/deposits"] };
  const objectives = { section: "Objectives", active: "Deposits and margin", crumb: "Objectives›Deposits and margin", link: ["Back to Deposits and margin", "/deposits"] };
  await shoot(bank, "deposits", `${bank}-sidebar-deposits`, VIEWPORTS.desktop, { before: sidebarCheck(`${bank}-sidebar-deposits`, book) });
  await shoot(bank, "okr/deposits", `${bank}-sidebar-okr-deposits`, VIEWPORTS.desktop, { before: sidebarCheck(`${bank}-sidebar-okr-deposits`, objectives) });
  await shoot(bank, "deposits", `${bank}-sidebar-deposits-phone`, VIEWPORTS.phone, { before: inSheet(sidebarCheck(`${bank}-sidebar-deposits-phone`, book)), fullPage: false });
  await shoot(bank, "okr/deposits", `${bank}-sidebar-okr-deposits-phone`, VIEWPORTS.phone, { before: inSheet(sidebarCheck(`${bank}-sidebar-okr-deposits-phone`, objectives)), fullPage: false });
  await shoot(bank, "deposits", `${bank}-sidebar-keyboard`, VIEWPORTS.desktop, { before: keyboardCheck(`${bank}-sidebar-keyboard`), fullPage: false });
  await shoot(bank, "deposits", `${bank}-sidebar-reduced-motion`, VIEWPORTS.desktop, { before: reducedMotionCheck(`${bank}-sidebar-reduced-motion`), fullPage: false, reducedMotion: "reduce" });
  // the sidebar header with the bank's official logo (CAU-2216): on desktop, and on the phone with its sheet open
  const HEADER = '[data-slot="sidebar"] [data-sidebar="header"]';
  const openSheet = async (page) => {
    await page.locator('[data-sidebar="trigger"]').click();
    await page.locator(`[data-mobile="true"] [data-sidebar="header"] img`).waitFor();
    await page.waitForTimeout(600); // the sheet's slide-in
  };
  await shoot(bank, "", `${bank}-header-desktop`, VIEWPORTS.desktop, { element: HEADER });
  await shoot(bank, "", `${bank}-header-phone`, VIEWPORTS.phone, { before: openSheet, element: `[data-mobile="true"] [data-sidebar="header"]` });
  await shoot(bank, "", `${bank}-sidebar-phone`, VIEWPORTS.phone, { before: openSheet, fullPage: false });
  for (const [vp, size] of Object.entries(VIEWPORTS)) {
    if (vp === "desktop") continue;
    await shoot(bank, "", `${bank}-home-${vp}`, size);
    await shoot(bank, "overview", `${bank}-overview-${vp}`, size);
    await shoot(bank, "findings", `${bank}-findings-${vp}`, size);
  }
  // the threads the agents resolved (CAU-2195): the Resolved view with its first thread opened
  const resolvedView = async (page) => {
    await page.getByRole("tab", { name: /^Resolved/ }).click();
    const first = page.locator("li > button[aria-expanded]").first();
    if (await first.count()) await first.click();
    await page.waitForTimeout(300);
  };
  await shoot(bank, "findings", `${bank}-findings-resolved`, VIEWPORTS.desktop, { before: resolvedView });
  await shoot(bank, "findings", `${bank}-findings-resolved-phone`, VIEWPORTS.phone, { before: resolvedView });
  // Mine (CAU-2163): My dashboards before and after one is kept, the conversation, the dashboard and its forms
  await shoot(bank, "dashboards", `${bank}-dashboards-first`, VIEWPORTS.desktop);
  const setup = await api(bank, "GET", "/api/dashboards/setup");
  if (setup.builder === "replay") {
    // the dashboard team (CAU-2184), replayed: its states in place of the prepared dashboards
    await shoot(bank, "new-dashboard", `${bank}-new-dashboard-team`, VIEWPORTS.desktop);
    await answerViews(bank);
    await teamViews(bank, setup);
    const kept = await api(bank, "GET", "/api/dashboards");
    await routeViews(bank, { customerId: cid, dashboardId: kept[0]?.dashboardId });
    continue;
  }
  const views = await dashboardViews(bank);
  const schedule = async (page) => {
    await page.getByRole("button", { name: "Email a summary" }).click();
    await page.getByRole("dialog").waitFor();
    await page.waitForTimeout(600); // the dialog's fade-in
  };
  const share = async (page) => {
    await page.getByRole("button", { name: "Share", exact: true }).click();
    await page.getByRole("dialog").waitFor();
    await page.waitForTimeout(600); // the dialog's fade-in
  };
  await shoot(bank, "new-dashboard", `${bank}-new-dashboard`, VIEWPORTS.desktop);
  await shoot(bank, "new-dashboard?q=What%20is%20the%20weather%20in%20Delft%3F", `${bank}-new-dashboard-refused`, VIEWPORTS.desktop);
  await shoot(bank, `dashboards/${views.dashboardId}`, `${bank}-dashboard-sql`, VIEWPORTS.desktop, { openDetails: true });
  await shoot(bank, `dashboards/${views.dashboardId}`, `${bank}-dashboard-schedule`, VIEWPORTS.desktop, { before: schedule });
  await shoot(bank, `dashboards/${views.dashboardId}`, `${bank}-dashboard-share`, VIEWPORTS.desktop, { before: share });
  await shoot(bank, `dashboards/${views.dashboardId}/edit`, `${bank}-dashboard-edit`, VIEWPORTS.desktop);
  for (const [vp, size] of Object.entries(VIEWPORTS)) {
    await shoot(bank, "dashboards", `${bank}-dashboards-${vp}`, size);
    await shoot(bank, `new-dashboard?c=${views.conversationId}`, `${bank}-conversation-${vp}`, size);
    await shoot(bank, `dashboards/${views.dashboardId}`, `${bank}-dashboard-${vp}`, size);
  }
  await shoot(bank, `dashboards/${views.dashboardId}`, `${bank}-dashboard-schedule-phone`, VIEWPORTS.phone, { before: schedule });
  await shoot(bank, `new-dashboard?c=${views.thirdId}`, `${bank}-conversation-third`, VIEWPORTS.desktop);
  await shoot(bank, `new-dashboard?c=${views.thirdId}`, `${bank}-conversation-third-phone`, VIEWPORTS.phone);
  await routeViews(bank, { customerId: cid, dashboardId: views.dashboardId });
}
await browser.close();
console.log(`${shots} screenshots in ${out}`);
if (notes.length) console.log(`notes (not failures):\n${notes.join("\n")}`);
if (problems.length) {
  console.error(problems.join("\n"));
  process.exit(1);
}
console.log("no console errors, page errors or horizontal overflow");
