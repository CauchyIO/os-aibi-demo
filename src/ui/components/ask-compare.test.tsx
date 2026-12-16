// @vitest-environment jsdom
/**
 * Book Desk beside Genie One in the Ask panel (CAU-2219), over the real shell with a stubbed API: the seven states of the
 * issue's decisions (both answered; Genie running, then answered by poll; Genie failed; timed out; sign-in needed;
 * Genie's guard failed; the switch off), the poll's 404, and the vote (its trace id, a changed vote, none without a trace).
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "@/app";
import type { BankApp } from "@/bank";
import { plainAnswer } from "@/components/ask-compare";
import { AskPanelProvider } from "@/hooks/use-ask-panel";
import { BankProvider } from "@/hooks/use-bank";
import type { AskStepEvent, ComparedAnswer, ComparedSide, GenieAnswer, GenieAnswerState, Health, VoteRequest, WhoAmI } from "@/types/api-types";

// the kit's barrel pulls in the chart engine, which the test runtime cannot load: its parts render as plain elements
vi.mock("@databricks/appkit-ui/react", async () => {
  const { createElement } = await import("react");
  type Props = Record<string, unknown> & { children?: unknown };
  const kept = (props: Props) =>
    Object.fromEntries(
      Object.entries(props).filter(
        ([k]) => k.startsWith("aria-") || k.startsWith("on") || ["id", "type", "disabled", "value", "rows", "placeholder", "ref", "role"].includes(k),
      ),
    );
  const part =
    (tag: string) =>
    ({ children, ...props }: Props) =>
      createElement(tag, kept(props), children as never);
  const tags: Record<string, string> = { Button: "button", SidebarTrigger: "button", Textarea: "textarea", SheetTitle: "h2", SheetDescription: "p" };
  const names = [
    "Badge",
    "Card",
    "CardContent",
    "CardHeader",
    "Empty",
    "EmptyDescription",
    "EmptyHeader",
    "EmptyTitle",
    "Skeleton",
    "Alert",
    "AlertDescription",
    "AlertTitle",
    "Breadcrumb",
    "BreadcrumbItem",
    "BreadcrumbLink",
    "BreadcrumbList",
    "BreadcrumbPage",
    "BreadcrumbSeparator",
    "Sidebar",
    "SidebarContent",
    "SidebarFooter",
    "SidebarGroup",
    "SidebarGroupContent",
    "SidebarGroupLabel",
    "SidebarHeader",
    "SidebarInset",
    "SidebarMenu",
    "SidebarMenuButton",
    "SidebarMenuItem",
    "SidebarProvider",
  ];
  const Sheet = ({ open, children }: { open: boolean; children?: unknown }) => (open ? createElement("div", { "data-kit": "sheet" }, children as never) : null);
  const SheetContent = ({ children, ...props }: Props) => createElement("div", { ...kept(props), role: "dialog" }, children as never);
  // the fold (CAU-2219) is the kit's Collapsible over Radix's: the real primitive, so a closed fold mounts nothing
  const fold = await import("@radix-ui/react-collapsible");
  const folds = { Collapsible: fold.Root, CollapsibleTrigger: fold.CollapsibleTrigger, CollapsibleContent: fold.CollapsibleContent };
  return { ...Object.fromEntries([...names, ...Object.keys(tags)].map((n) => [n, part(tags[n] ?? "div")])), Sheet, SheetContent, ...folds };
});

const APP: BankApp = {
  profile: {
    key: "demo",
    bankName: "Demo Bank",
    shortName: "Demo",
    country: "NL",
    currency: "EUR",
    locale: "nl-NL",
    headline: "",
    window: { from: "2024-10", to: "2026-09" },
    searchExample: "",
    devPort: 0,
    brand: { appName: "Book Desk", tagline: "", display: "", text: "", primary: "#000000", secondary: "#ffffff" },
  },
  sidebarOnDark: false,
  Logo: () => null,
  nav: [],
  routes: [{ path: "/", element: <h1>First page</h1> }],
};

const QUESTION = "How many customers do we have?";
const OURS: GenieAnswer = {
  question: QUESTION,
  sql: "SELECT COUNT(*) AS customers FROM customers",
  summary: "We have 10.000 customers.",
  rows: [{ customers: 10000 }],
  provider: "model",
  model: "claude-sonnet-5-5",
  matchedQuestion: null,
  note: "Read as every customer on the book.",
  suggestions: [],
};
const INSIDE = { status: "inside", bankCatalog: "book_desk_demo", catalogs: ["book_desk_demo"], outside: [], unresolved: [] } as const;
const BOOK_DESK: ComparedSide = {
  answerer: "book_desk",
  status: "answered",
  reason: null,
  summary: OURS.summary,
  sql: OURS.sql,
  rows: OURS.rows,
  seconds: 12.4,
  numberGuard: { passed: true, invented: [], fromPage: [] },
  catalogCheck: { ...INSIDE, catalogs: [...INSIDE.catalogs], outside: [], unresolved: [] },
  deepLink: null,
  recorded: false,
  answerSqlMissing: false,
};
const GENIE_ANSWERED: ComparedSide = {
  answerer: "genie_one",
  status: "answered",
  reason: null,
  summary: "There are **10,000** customers. [Query Result](https://example.invalid/q)",
  sql: "SELECT COUNT(*) AS n FROM book_desk_demo.demo.customers",
  rows: [{ n: 10000 }],
  seconds: 74,
  numberGuard: { passed: true, invented: [], fromPage: [] },
  catalogCheck: { ...INSIDE, catalogs: [...INSIDE.catalogs], outside: [], unresolved: [] },
  deepLink: "https://example.invalid/genie/conv-1",
  recorded: false,
  answerSqlMissing: false,
};
const RUNNING: ComparedSide = {
  ...GENIE_ANSWERED,
  status: "running",
  summary: "",
  sql: "",
  rows: [],
  seconds: 0.4,
  numberGuard: null,
  catalogCheck: null,
  deepLink: null,
};
const TRACE = "tr-0123456789abcdef";

function compared(genie: ComparedSide, traceId: string | null = TRACE): ComparedAnswer {
  return { ...OURS, comparison: { traceId, genieMode: "preamble", bookDesk: BOOK_DESK, genie, genieAnswerId: "ans-1" } };
}
const state = (side: ComparedSide): GenieAnswerState => ({ ...side, genieAnswerId: "ans-1", traceId: TRACE });

const LOCAL: WhoAmI = { user: "dev", email: "dev@local", executionIdentity: "local developer, read-only DuckDB", source: "local" };
const HEALTH: Health = {
  ok: true,
  queries: 1,
  source: "duckdb",
  profile: null,
  model: { provider: "anthropic", model: "claude-sonnet-5-5" },
  identity: { email: null, user: null, onBehalfOf: false },
  askReplay: false,
};

let answer: GenieAnswer | ComparedAnswer = OURS;
/** The screen's width; the demo MacBook's by default. */
let width = 1512;
/** What each `GET /api/genie/answers/{id}` returns, in turn; a number is that HTTP status. */
let polls: (GenieAnswerState | number)[] = [];
let polled: string[] = [];
/** While set, every read of Genie's side waits for it; `release` lets them through. */
let held: Promise<void> | null = null;
let release: () => void = () => {};
function hold() {
  held = new Promise((r) => {
    release = () => {
      held = null;
      r();
    };
  });
}

/** One step of our Ask's run, the answer step carrying the answer (CAU-2224). */
function step(name: "reading" | "answer", answer: GenieAnswer | ComparedAnswer | null = null): AskStepEvent {
  return { step: name, seconds: 0, sql: null, note: null, rows: null, rowCount: null, answer, error: null };
}
let votes: VoteRequest[] = [];

function stubApi() {
  polled = [];
  held = null;
  votes = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const reply = (status: number, body: unknown) => ({ ok: status < 400, status, statusText: String(status), json: async () => body });
      if (url === "/api/whoami") return reply(200, LOCAL);
      if (url === "/api/health") return reply(200, HEALTH);
      if (url === "/api/genie/suggestions") return reply(200, { suggestions: [QUESTION] });
      // the panel starts its question and reads its steps (CAU-2224): the first read has our answer
      if (url === "/api/genie/asks") return reply(202, { askId: "q-1", status: "running", steps: [step("reading")] });
      if (url === "/api/genie/asks/q-1") return reply(200, { askId: "q-1", status: "answered", steps: [step("reading"), step("answer", answer)] });
      if (url.startsWith("/api/genie/answers/")) {
        // a test that looks at Genie still running holds its reads until it has looked (the "still answering" race)
        if (held) await held;
        polled.push(url);
        const next = polls.length > 1 ? polls.shift() : polls[0];
        if (typeof next === "number") return reply(next, { error: "No such Genie One answer" });
        return reply(200, next);
      }
      if (url === "/api/genie/vote") {
        const sent = JSON.parse(String(init?.body)) as VoteRequest;
        votes.push(sent);
        return reply(200, sent);
      }
      throw new Error(`unexpected ${url}`);
    }),
  );
}

function desktop() {
  vi.stubGlobal(
    "matchMedia",
    vi.fn((query: string) => {
      const min = Number(/min-width:\s*(\d+)px/.exec(query)?.[1] ?? 0);
      return { matches: width >= min, media: query, addEventListener: () => {}, removeEventListener: () => {} };
    }),
  );
}

function shell() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/"]}>
        <BankProvider app={APP}>
          <AskPanelProvider geniePollMs={5} askPollMs={5}>
            <App />
          </AskPanelProvider>
        </BankProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const panel = () => screen.getByRole("complementary", { name: "Ask the book" });
const side = (name: "Book Desk" | "Genie") => within(panel()).getByRole("region", { name: `${name}'s answer` });

async function ask() {
  const box = within(panel()).getByRole("textbox", { name: "Your question" });
  fireEvent.change(box, { target: { value: QUESTION } });
  fireEvent.keyDown(box, { key: "Enter" });
  await within(panel()).findByRole("region", { name: "Book Desk's answer" });
}

beforeEach(() => {
  window.localStorage.clear();
  answer = OURS;
  width = 1512;
  polls = [];
  desktop();
  stubApi();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Book Desk and Genie side by side (CAU-2219)", () => {
  it("both answered: each side's summary, time, checks and rows, the SQL folded, the panel widened", async () => {
    answer = compared(GENIE_ANSWERED);
    shell();
    expect(panel().className).toContain("w-96");
    await ask();
    const ours = side("Book Desk");
    expect(within(ours).getByText(OURS.summary)).toBeTruthy();
    expect(within(ours).getByText("12 s")).toBeTruthy();
    expect(within(ours).getByText("Every figure is in its rows")).toBeTruthy();
    expect(within(ours).getByText("Reads only book_desk_demo")).toBeTruthy();
    // the rows folded until opened (Victor, 2026-10-22, CAU-2248)
    expect(within(ours).queryByText("10.000")).toBeNull();
    fireEvent.click(within(ours).getByRole("button", { name: /^Show the (row|\d+ rows)$/ }));
    expect(within(ours).getByText("10.000")).toBeTruthy();
    // the SQL folded until opened (Victor, 2026-10-21)
    expect(within(ours).queryByText(OURS.sql)).toBeNull();
    fireEvent.click(within(ours).getByRole("button", { name: "Show the SQL that ran" }));
    expect(within(ours).getByText(OURS.sql)).toBeTruthy();
    const genie = side("Genie");
    // Genie's markdown as plain text: no bold markers, no citation link
    expect(within(genie).getByText("There are 10,000 customers.")).toBeTruthy();
    expect(within(genie).getByText("74 s")).toBeTruthy();
    expect(within(genie).getByText("Every figure is in its rows")).toBeTruthy();
    expect(within(genie).queryAllByText("10.000")).toHaveLength(0);
    fireEvent.click(within(genie).getByRole("button", { name: /^Show the (row|\d+ rows)$/ }));
    expect(within(genie).getAllByText("10.000").length).toBeGreaterThan(0);
    expect(within(genie).queryByText(GENIE_ANSWERED.sql)).toBeNull();
    fireEvent.click(within(genie).getByRole("button", { name: "Show the SQL Genie returned" }));
    expect(within(genie).getByText(GENIE_ANSWERED.sql)).toBeTruthy();
    expect(
      within(genie)
        .getByRole("link", { name: /Open the conversation in Databricks/ })
        .getAttribute("href"),
    ).toBe(GENIE_ANSWERED.deepLink);
    // 48rem, capped by the width the page keeps, never below 24rem (Victor, 2026-10-21)
    expect(panel().className).toContain("w-[max(24rem,min(48rem,calc(100vw_-_var(--sidebar-width,16rem)_-_560px)))]");
    expect(panel().className).not.toContain("w-96");
    expect(within(panel()).getByRole("group", { name: "Which answer is better?" })).toBeTruthy();
    expect(polled).toEqual([]); // ended in the first response: nothing to poll
  });

  it("goes on polling Genie while the panel is hidden, and shows the answer when it is shown again (CAU-2225)", async () => {
    answer = compared(RUNNING);
    polls = [state({ ...RUNNING, seconds: 30 }), state({ ...RUNNING, seconds: 60 }), state(GENIE_ANSWERED)];
    hold();
    shell();
    await ask();
    expect(within(side("Genie")).getByText(/still answering/)).toBeTruthy();
    fireEvent.click(within(panel()).getByRole("button", { name: "Hide Ask the book" }));
    expect(screen.queryByRole("complementary", { name: "Ask the book" })).toBeNull();
    release();
    // hidden: the polls run on until Genie's side ends
    await act(async () => {
      for (let i = 0; i < 40 && polled.length < 3; i++) await new Promise((r) => setTimeout(r, 10));
    });
    expect(polled.length).toBe(3);
    fireEvent.click(screen.getByRole("button", { name: "Ask the book panel" }));
    expect(within(side("Genie")).getByText("There are 10,000 customers.")).toBeTruthy();
    expect(within(panel()).getByRole("group", { name: "Which answer is better?" })).toBeTruthy();
  });

  it("docks from 1024 px, below which the panel is a sheet (Victor, 2026-10-21)", () => {
    width = 1024;
    shell();
    expect(panel().tagName).toBe("ASIDE");
    cleanup();
    width = 1000;
    shell();
    expect(screen.queryByRole("complementary", { name: "Ask the book" })).toBeNull();
  });

  it("Genie running, then answered by poll, with the composer free as soon as our answer is in", async () => {
    answer = compared(RUNNING);
    polls = [state({ ...RUNNING, seconds: 30 }), state(GENIE_ANSWERED)];
    hold();
    shell();
    await ask();
    expect(within(side("Genie")).getByText(/still answering/)).toBeTruthy();
    expect(within(panel()).queryByRole("group", { name: "Which answer is better?" })).toBeNull();
    // the composer is free while Genie thinks
    const box = within(panel()).getByRole("textbox", { name: "Your question" });
    fireEvent.change(box, { target: { value: "And last year?" } });
    expect((within(panel()).getByRole("button", { name: "Ask" }) as HTMLButtonElement).disabled).toBe(false);
    release();
    expect(await within(panel()).findByText("There are 10,000 customers.")).toBeTruthy();
    expect(polled.length).toBeGreaterThanOrEqual(2);
    expect(polled.every((u) => u === "/api/genie/answers/ans-1")).toBe(true);
    expect(within(panel()).getByRole("group", { name: "Which answer is better?" })).toBeTruthy();
  });

  it.each([
    ["failed", "Genie failed", "Genie One refused the call (MCP error -32600): bad request"],
    ["timeout", "Genie timed out", "Genie One gave no answer within 300 s; the question was cancelled."],
    ["login_required", "Genie asks you to sign in again", "Genie One asks you to sign in again before it answers (MCP error -32042)"],
  ] as const)("Genie %s: its side says why, and our answer stands alone", async (status, title, reason) => {
    answer = compared({ ...RUNNING, status, reason, seconds: 3 });
    shell();
    await ask();
    const genie = side("Genie");
    expect(within(genie).getByText(title)).toBeTruthy();
    expect(within(genie).getByText(reason)).toBeTruthy();
    expect(within(genie).getByText("The Book Desk's answer stands on its own.")).toBeTruthy();
    expect(within(side("Book Desk")).getByText(OURS.summary)).toBeTruthy();
  });

  it("Genie's guard failed: the figures not in its rows are named, and its catalog outside the bank's", async () => {
    answer = compared({
      ...GENIE_ANSWERED,
      summary: "There are 12,4 thousand customers.",
      numberGuard: { passed: false, invented: ["12,4"], fromPage: [] },
      catalogCheck: { status: "outside", bankCatalog: "book_desk_demo", catalogs: ["book_desk_other"], outside: ["book_desk_other"], unresolved: [] },
    });
    shell();
    await ask();
    const genie = side("Genie");
    expect(within(genie).getByText("Not in its rows, even rounded: 12,4")).toBeTruthy();
    expect(within(genie).getByText("Outside this bank's data: book_desk_other")).toBeTruthy();
    expect(within(side("Book Desk")).getByText("Every figure is in its rows")).toBeTruthy();
  });

  it("a figure from the page is named apart, and Genie without SQL says its catalog was not checked", async () => {
    answer = compared({
      ...GENIE_ANSWERED,
      sql: "",
      summary: "There are 10,000 customers, below the page's 10,3 mln.",
      numberGuard: { passed: true, invented: [], fromPage: ["10,3"] },
      catalogCheck: { status: "unknown", bankCatalog: "book_desk_demo", catalogs: [], outside: [], unresolved: [] },
    });
    shell();
    await ask();
    const genie = side("Genie");
    expect(within(genie).getByText("Every other figure is in its rows")).toBeTruthy();
    expect(within(genie).getByText("From the page it was asked on, not its rows: 10,3")).toBeTruthy();
    expect(within(genie).getByText("Catalog not checked: Genie did not return the query behind its answer")).toBeTruthy();
    expect(within(genie).queryByRole("button", { name: /^Show the (SQL|check query)/ })).toBeNull();
  });

  it("the switch off: today's answer, no pair, no vote, the panel at its own width", async () => {
    answer = OURS;
    shell();
    const box = within(panel()).getByRole("textbox", { name: "Your question" });
    fireEvent.change(box, { target: { value: QUESTION } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await within(panel()).findByText(OURS.summary)).toBeTruthy();
    expect(within(panel()).queryByRole("region", { name: "Book Desk's answer" })).toBeNull();
    expect(within(panel()).queryByRole("group", { name: "Which answer is better?" })).toBeNull();
    expect(panel().className).toContain("w-96");
    expect(polled).toEqual([]);
  });

  it("a poll answered 404 shows on Genie's side and stops", async () => {
    answer = compared(RUNNING);
    polls = [404];
    shell();
    await ask();
    expect(await within(side("Genie")).findByText("Genie's answer is no longer on the server, so it cannot be shown.")).toBeTruthy();
    const count = polled.length;
    await act(async () => {
      await new Promise((r) => setTimeout(r, 40));
    });
    expect(polled.length).toBe(count);
  });

  it("the vote posts the trace id; a changed vote posts again and the latest is shown", async () => {
    answer = compared(GENIE_ANSWERED);
    shell();
    await ask();
    const vote = within(panel()).getByRole("group", { name: "Which answer is better?" });
    fireEvent.click(within(vote).getByRole("button", { name: "Genie" }));
    expect(await within(panel()).findByText("Saved: Genie. You can change it.")).toBeTruthy();
    expect(within(vote).getByRole("button", { name: "Genie" }).getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(within(vote).getByRole("button", { name: "Same" }));
    expect(await within(panel()).findByText("Saved: both the same. You can change it.")).toBeTruthy();
    expect(votes).toEqual([
      { traceId: TRACE, choice: "Genie" },
      { traceId: TRACE, choice: "Same" },
    ]);
    expect(within(vote).getByRole("button", { name: "Genie" }).getAttribute("aria-pressed")).toBe("false");
  });

  it("a vote that was not saved says so as an alert, without the server's words", async () => {
    answer = compared(GENIE_ANSWERED);
    shell();
    await ask();
    vi.mocked(fetch).mockImplementationOnce(
      async () => ({ ok: false, status: 502, statusText: "502", json: async () => ({ error: "Trace with ID 'tr-1' not found" }) }) as Response,
    );
    fireEvent.click(within(within(panel()).getByRole("group", { name: "Which answer is better?" })).getByRole("button", { name: "Book Desk" }));
    expect((await within(panel()).findByRole("alert")).textContent).toBe("The vote was not saved. Try again.");
    expect(within(panel()).queryByText(/tr-1/)).toBeNull();
  });

  it("two failed reads of Genie's side in a row show on its side", async () => {
    answer = compared(RUNNING);
    polls = [500];
    shell();
    await ask();
    expect(await within(side("Genie")).findByText(/^Genie's answer could not be read: /)).toBeTruthy();
    expect(polled.length).toBe(2); // one retry, then the error
  });

  it("a replayed pair marks both times as recorded, and Genie's missing query in its checks and fold", async () => {
    const replayed = compared({ ...GENIE_ANSWERED, recorded: true, answerSqlMissing: true, sql: "SELECT 1 AS checked" });
    answer = { ...replayed, model: "claude-sonnet-5-5, replayed", comparison: { ...replayed.comparison, bookDesk: { ...BOOK_DESK, recorded: true } } };
    shell();
    await ask();
    expect(within(side("Book Desk")).getByText("12 s, recorded")).toBeTruthy();
    expect(within(side("Genie")).getByText("74 s, recorded")).toBeTruthy();
    expect(within(side("Genie")).getByText("Catalog not checked: Genie did not return the query behind its answer")).toBeTruthy();
    expect(within(side("Genie")).queryByText("Reads only book_desk_demo")).toBeNull();
    expect(within(side("Genie")).getByRole("button", { name: "Show the check query Genie returned" })).toBeTruthy();
    expect(within(panel()).getByText(/a time marked recorded is the one measured live/)).toBeTruthy();
  });

  it("the vote is hidden without a trace id", async () => {
    answer = compared(GENIE_ANSWERED, null);
    shell();
    await ask();
    expect(within(side("Genie")).getByText("74 s")).toBeTruthy();
    expect(within(panel()).queryByRole("group", { name: "Which answer is better?" })).toBeNull();
    expect(within(panel()).queryByRole("button", { name: "Same" })).toBeNull();
  });
});

describe("Genie's markdown as plain text", () => {
  it("keeps the words, drops the headings' marks, bold markers, citation links and tables", () => {
    const md =
      "## About 41% paid no interest\n\nIn September, **41.3%** was noninterest-bearing. [Query Result](https://x/q)\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n\nThe rest earned interest.";
    expect(plainAnswer(md)).toBe("About 41% paid no interest\n\nIn September, 41.3% was noninterest-bearing.\n\nThe rest earned interest.");
  });
});
