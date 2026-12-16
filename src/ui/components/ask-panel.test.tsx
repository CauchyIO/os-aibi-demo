// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { Link, MemoryRouter } from "react-router";
import { CircleDollarSign, Users } from "lucide-react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "@/app";
import type { BankApp } from "@/bank";
import { AskPanelProvider, hiddenStorageKey } from "@/hooks/use-ask-panel";
import { pageTitle } from "@/hooks/use-page-context";
import { AskPage } from "@/pages/ask";
import { NewDashboardPage } from "@/pages/new-dashboard";
import { Page } from "@/components/page";
import { Panel } from "@/components/panel";
import { BankProvider } from "@/hooks/use-bank";
import type { AskRequest, AskRunState, AskStepEvent, GenieAnswer, Health, WhoAmI } from "@/types/api-types";

// the kit's barrel pulls in the chart engine, which the test runtime cannot load: its parts render as plain elements
// here, keeping the attributes a reader and a test go by; the sheet is a dialog that exists only while open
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
    "Accordion",
    "AccordionContent",
    "AccordionItem",
    "AccordionTrigger",
    "Breadcrumb",
    "BreadcrumbItem",
    "BreadcrumbLink",
    "BreadcrumbList",
    "BreadcrumbPage",
    "BreadcrumbSeparator",
    "Alert",
    "AlertDescription",
    "AlertTitle",
    "Badge",
    "Card",
    "CardContent",
    "CardHeader",
    "Empty",
    "EmptyDescription",
    "Input",
    "Label",
    "EmptyHeader",
    "EmptyTitle",
    "Skeleton",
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

/** A bank of the test's own, with two pages to move between: the shared UI names no real bank. */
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
  routes: [
    {
      path: "/",
      element: (
        <div>
          <h1>First page</h1>
          <Link to="/second">To the second page</Link>
        </div>
      ),
    },
    { path: "/second", element: <h1>Second page</h1> },
  ],
};

const SUGGESTIONS = ["How many customers do we have?", "What was the savings outflow in January?"];
const ANSWER: GenieAnswer = {
  question: SUGGESTIONS[0] as string,
  sql: "SELECT COUNT(*) AS customers FROM customers",
  summary: "We have 10.000 customers.",
  rows: [{ customers: 10000 }],
  provider: "model",
  model: "claude-sonnet-5-5",
  matchedQuestion: null,
  note: "Read as every customer on the book.",
  suggestions: SUGGESTIONS,
};
/** Without a model, a question the prepared list does not hold: the server's one line and the prepared questions. */
const MISS: GenieAnswer = {
  question: "What is the weather in Delft?",
  sql: "",
  summary: "No model is configured on this server, so only the prepared questions below can be answered.",
  rows: [],
  provider: "curated-local",
  model: null,
  matchedQuestion: null,
  note: null,
  suggestions: SUGGESTIONS,
};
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

let who: WhoAmI | null = LOCAL;
let asked: AskRequest[] = [];
/** The answer each started question ends with, by its id. */
const runs = new Map<string, GenieAnswer>();
/** When set, what each read of a question's steps returns (the steps test, CAU-2224); a number is that HTTP status. */
let steps: ((id: string) => AskRunState | { status: number; body: unknown } | Promise<AskRunState>) | null = null;

/** One step of a question's run, with nothing but what the test gives it. */
function step(name: AskStepEvent["step"], fields: Partial<AskStepEvent> = {}): AskStepEvent {
  return { step: name, seconds: 0, sql: null, note: null, rows: null, rowCount: null, answer: null, error: null, ...fields };
}

/** The API as the panel and the shell call it; `/api/genie/ask` answers with ANSWER. */
function stubApi() {
  asked = [];
  runs.clear();
  steps = null;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const body = await (async () => {
        if (url === "/api/whoami") {
          if (who === null) return { status: 500, body: { error: "whoami failed" } };
          return who;
        }
        if (url === "/api/health") return HEALTH;
        if (url === "/api/genie/suggestions") return { suggestions: SUGGESTIONS };
        // the dashboard builder's calls (New dashboard, CAU-2225): not this test's subject, so they fail plainly
        if (url.startsWith("/api/dashboards")) return { status: 404, body: { error: "No such dashboard" } };
        // the panel starts its question and polls its steps (CAU-2224): the first read has the answer
        if (url === "/api/genie/asks") {
          const sent = JSON.parse(String(init?.body)) as AskRequest;
          asked.push(sent);
          const id = `ask-${asked.length}`;
          runs.set(id, sent.question === MISS.question ? MISS : ANSWER);
          return { askId: id, status: "running", steps: [step("reading")] };
        }
        if (url.startsWith("/api/genie/asks/")) {
          const id = url.slice("/api/genie/asks/".length);
          if (steps !== null) return steps(id);
          const answer = runs.get(id);
          if (!answer) return { status: 404, body: { error: "No such question" } };
          return { askId: id, status: "answered", steps: [step("reading"), step("answer", { answer })] };
        }
        throw new Error(`unexpected ${url}`);
      })();
      if (body && typeof body === "object" && "status" in body && typeof body.status === "number") {
        return { ok: false, status: body.status, statusText: "Server Error", json: async () => (body as { body: unknown }).body };
      }
      return { ok: true, status: 200, statusText: "OK", json: async () => body };
    }),
  );
}

/** A screen as wide as `width`: the panel docks from 1024 px (Victor, 2026-10-21, CAU-2219). */
function screenWidth(width: number) {
  vi.stubGlobal(
    "matchMedia",
    vi.fn((query: string) => {
      const min = Number(/min-width:\s*(\d+)px/.exec(query)?.[1] ?? 0);
      return { matches: width >= min, media: query, addEventListener: () => {}, removeEventListener: () => {} };
    }),
  );
}

function shell(app: BankApp = APP, at = "/") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[at]}>
        <BankProvider app={app}>
          <AskPanelProvider askPollMs={5}>
            <App />
          </AskPanelProvider>
        </BankProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const toggle = () => screen.getByRole("button", { name: "Ask the book panel" });

beforeEach(() => {
  who = LOCAL;
  window.localStorage.clear();
  stubApi();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("the Ask panel", () => {
  it("is docked and open beside every page on a desktop from the first load, with a hide button and no header toggle", async () => {
    screenWidth(1440);
    shell();
    const panel = screen.getByRole("complementary", { name: "Ask the book" });
    expect(panel.tagName).toBe("ASIDE");
    expect(within(panel).getByRole("heading", { name: "Ask the Demo Bank book" })).toBeTruthy();
    // docked, not a sheet: no dialog, the page beside it, no header toggle while it shows; its own hide button (CAU-2225)
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("heading", { name: "First page" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Ask the book panel" })).toBeNull();
    expect(within(panel).getByRole("button", { name: "Hide Ask the book" })).toBeTruthy();
    await act(async () => {
      fireEvent.click(screen.getByRole("link", { name: "To the second page" }));
    });
    expect(screen.getByRole("complementary", { name: "Ask the book" })).toBeTruthy();
  });

  it("opens as a sheet at phone width", async () => {
    screenWidth(390);
    shell();
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(toggle());
    const sheet = screen.getByRole("dialog", { name: "Ask the book" });
    expect(sheet.closest("[data-kit='sheet']")).toBeTruthy();
    expect(screen.queryByRole("complementary")).toBeNull();
    expect(within(sheet).getByRole("heading", { name: "Ask the Demo Bank book" })).toBeTruthy();
  });

  it("shows the bank's suggested questions while the conversation is empty", async () => {
    screenWidth(1440);
    shell();
    const panel = screen.getByRole("complementary", { name: "Ask the book" });
    expect(await within(panel).findByText("Try one of these")).toBeTruthy();
    for (const q of SUGGESTIONS) expect(within(panel).getByRole("button", { name: q })).toBeTruthy();
    expect(within(panel).queryByRole("article")).toBeNull();
  });

  it("says on whose permissions the answers run", async () => {
    screenWidth(1440);
    shell();
    expect(await screen.findByText("Answers use the local developer's read-only copy of the book")).toBeTruthy();
    cleanup();
    who = { ...LOCAL, source: "databricks", executionIdentity: "on behalf of a@b.example" };
    shell();
    expect(await screen.findByText("Answers use your Databricks permissions")).toBeTruthy();
    cleanup();
    // when the app cannot say, the panel says so rather than dropping the badge
    who = null;
    shell();
    expect(await screen.findByText("Could not confirm whose permissions the answers use")).toBeTruthy();
  });

  it("keeps the conversation while the user moves to another page", async () => {
    screenWidth(1440);
    shell();
    const box = screen.getByRole("textbox", { name: "Your question" });
    fireEvent.change(box, { target: { value: `  ${ANSWER.question} ` } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(asked).toEqual([{ question: ANSWER.question }]);
    expect(await screen.findByText(ANSWER.summary)).toBeTruthy();
    // the SQL and the reading are folded until opened (Victor, 2026-10-21, CAU-2219)
    expect(screen.queryByText(ANSWER.sql)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show the SQL that ran" }));
    expect(screen.getByText(ANSWER.sql)).toBeTruthy();
    expect(screen.getByText("How the question was read: Read as every customer on the book.")).toBeTruthy();
    expect(screen.getByText("Data to September 2026, synthetic")).toBeTruthy();
    // the suggestions give way to the conversation
    expect(screen.queryByText("Try one of these")).toBeNull();

    await act(async () => {
      fireEvent.click(screen.getByRole("link", { name: "To the second page" }));
    });
    expect(screen.getByRole("heading", { name: "Second page" })).toBeTruthy();
    const panel = screen.getByRole("complementary", { name: "Ask the book" });
    const turn = within(panel).getByRole("article", { name: `Asked: ${ANSWER.question}` });
    expect(within(turn).getByText(ANSWER.summary)).toBeTruthy();
    expect(within(turn).getByText(ANSWER.sql)).toBeTruthy();
  });

  it("answers a question the prepared list does not hold in one line, with the prepared questions and no other note", async () => {
    screenWidth(1440);
    shell();
    const box = screen.getByRole("textbox", { name: "Your question" });
    fireEvent.change(box, { target: { value: MISS.question } });
    fireEvent.keyDown(box, { key: "Enter" });
    const turn = await screen.findByRole("article", { name: `Asked: ${MISS.question}` });
    expect(await within(turn).findByText(MISS.summary)).toBeTruthy();
    expect(within(turn).getByText("Try one of these instead")).toBeTruthy();
    expect(within(turn).queryByText(/No query ran|curated question list|Genie/)).toBeNull();
  });
});

/** A bank page with three sourced panels, one of them inside a component of the page, and one panel without a source. */
const OUTFLOW = "Largest monthly outflow: € 10,3 mln. from savings in Nov 2025";
function OwnPanel() {
  return (
    <Panel message="The gap to the market opened in Nov 2025" subject="Savings net flow and the two rates" source="market_gap_by_month">
      <p>chart</p>
    </Panel>
  );
}
const DEPOSITS_PAGE = (
  <Page question="Did the savings rate cut earn its margin?" asOf="2026-09">
    <Panel message="€ 485,8 mln. on deposit at Sep 2026" subject="Month-end balance, EUR" source="deposits_by_product_month">
      <p>kpis</p>
    </Panel>
    <Panel message={OUTFLOW} subject="Net flow per month by product, EUR" source="deposit_net_flow_by_product_month">
      <p>chart</p>
    </Panel>
    <OwnPanel />
    <Panel message="A note without a query">
      <p>text</p>
    </Panel>
    <Link to="/customers">To customers</Link>
  </Page>
);
const PAGES: BankApp = {
  ...APP,
  nav: [
    {
      label: "The book",
      items: [
        { to: "/deposits", label: "Deposits and margin", icon: CircleDollarSign, blurb: "" },
        { to: "/customers", label: "Customers", icon: Users, blurb: "" },
      ],
    },
  ],
  routes: [
    { path: "/deposits", element: DEPOSITS_PAGE },
    {
      path: "/customers",
      element: (
        <Page question="Find a customer">
          <Link to="/deposits">Back to deposits</Link>
        </Page>
      ),
    },
  ],
};

const send = (text: string) => {
  const box = screen.getByRole("textbox", { name: "Your question" });
  fireEvent.change(box, { target: { value: text } });
  fireEvent.keyDown(box, { key: "Enter" });
};

describe("the page as the context of the panel's questions (CAU-2215)", () => {
  it("sends the page with every question: its title, question, month and every panel with a source", async () => {
    screenWidth(1440);
    shell(PAGES, "/deposits");
    send("Why did savings drop in November 2025?");
    expect(asked).toEqual([
      {
        question: "Why did savings drop in November 2025?",
        context: {
          path: "/deposits",
          title: "Deposits and margin",
          question: "Did the savings rate cut earn its margin?",
          asOf: "2026-09",
          panels: [
            { message: "€ 485,8 mln. on deposit at Sep 2026", subject: "Month-end balance, EUR", source: "deposits_by_product_month" },
            { message: OUTFLOW, subject: "Net flow per month by product, EUR", source: "deposit_net_flow_by_product_month" },
            { message: "The gap to the market opened in Nov 2025", subject: "Savings net flow and the two rates", source: "market_gap_by_month" },
          ],
        },
      },
    ]);
    const turn = await screen.findByRole("article", { name: "Asked: Why did savings drop in November 2025?" });
    expect(within(turn).getByText("About: Deposits and margin")).toBeTruthy();
  });

  it("offers Ask about this on each panel with a source, which fills and focuses the docked composer", () => {
    screenWidth(1440);
    shell(PAGES, "/deposits");
    expect(screen.getAllByRole("button", { name: /^Ask about this: / })).toHaveLength(3);
    expect(screen.queryByRole("button", { name: "Ask about this: A note without a query" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: `Ask about this: ${OUTFLOW}` }));
    const box = screen.getByRole("textbox", { name: "Your question" }) as HTMLTextAreaElement;
    expect(box.value).toBe(`What explains “${OUTFLOW}”?`);
    expect(document.activeElement).toBe(box);
    expect(asked).toEqual([]); // filled, not sent: the user reads it and sends it
    fireEvent.keyDown(box, { key: "Enter" });
    expect(asked[0]?.question).toBe(`What explains “${OUTFLOW}”?`);
    expect(asked[0]?.context?.title).toBe("Deposits and margin");
  });

  it("opens the sheet below 1024 px with the question filled and the composer focused", () => {
    screenWidth(1000);
    shell(PAGES, "/deposits");
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: `Ask about this: ${OUTFLOW}` }));
    const sheet = screen.getByRole("dialog", { name: "Ask the book" });
    const box = within(sheet).getByRole("textbox", { name: "Your question" }) as HTMLTextAreaElement;
    expect(box.value).toBe(`What explains “${OUTFLOW}”?`);
    expect(document.activeElement).toBe(box);
  });

  it("names the page in a chip that follows the route; cleared, the question goes without it until the page changes", async () => {
    screenWidth(1440);
    shell(PAGES, "/deposits");
    const panel = screen.getByRole("complementary", { name: "Ask the book" });
    expect(within(panel).getByText("About: Deposits and margin")).toBeTruthy();
    fireEvent.click(within(panel).getByRole("button", { name: 'Ask without the page: clear "About: Deposits and margin"' }));
    expect(within(panel).queryByText("About: Deposits and margin")).toBeNull();
    expect(within(panel).getByText(/Asking without this page/)).toBeTruthy();
    send("How many savings accounts are there?");
    expect(asked).toEqual([{ question: "How many savings accounts are there?" }]);
    // another page: its own chip
    await act(async () => {
      fireEvent.click(screen.getByRole("link", { name: "To customers" }));
    });
    expect(within(panel).getByText("About: Customers")).toBeTruthy();
    // and back: the context is there again
    await act(async () => {
      fireEvent.click(screen.getByRole("link", { name: "Back to deposits" }));
    });
    expect(within(panel).getByText("About: Deposits and margin")).toBeTruthy();
    send("And in December?");
    expect(asked[1]?.context?.path).toBe("/deposits");
  });

  it("brings the context back when the user asks for it again on the same page", () => {
    screenWidth(1440);
    shell(PAGES, "/deposits");
    const panel = screen.getByRole("complementary", { name: "Ask the book" });
    fireEvent.click(within(panel).getByRole("button", { name: /^Ask without the page/ }));
    fireEvent.click(within(panel).getByRole("button", { name: "Include Deposits and margin again" }));
    expect(within(panel).getByText("About: Deposits and margin")).toBeTruthy();
  });

  it("clips a long page to the server's caps rather than have the question refused", () => {
    screenWidth(1440);
    const long = "x".repeat(500);
    shell(
      {
        ...PAGES,
        routes: [
          {
            path: "/deposits",
            element: (
              <Page question={long}>
                {Array.from({ length: 20 }, (_, i) => (
                  // biome-ignore lint/suspicious/noArrayIndexKey: a fixed list of test panels
                  <Panel key={i} message={`${i} ${long}`} subject={long} source="interest_rates">
                    <p>chart</p>
                  </Panel>
                ))}
              </Page>
            ),
          },
        ],
      },
      "/deposits",
    );
    send("What is this?");
    const context = asked[0]?.context;
    expect(context?.question?.length).toBe(300);
    expect(context?.panels).toHaveLength(16);
    expect(context?.panels.every((p) => p.message.length === 300 && (p.subject?.length ?? 0) === 400)).toBe(true);
  });

  it("names the page itself: the entry on its own route, the page's question below it, the group where a name repeats", () => {
    const nav = [
      ...(PAGES.nav ?? []),
      { label: "Objectives", items: [{ to: "/okr/deposits", label: "Deposits and margin", icon: CircleDollarSign, blurb: "" }] },
    ];
    expect(pageTitle(nav, "/deposits", "Did the savings rate cut earn its margin?")).toBe("Deposits and margin");
    expect(pageTitle(nav, "/okr/deposits", "Deposits and margin: where does the bank stand?")).toBe("Deposits and margin (Objectives)");
    // a customer's page is about the customer, not the Customers entry it sits under
    expect(pageTitle(nav, "/customers/C-000001", "Giovanni Aalts")).toBe("Giovanni Aalts");
    expect(pageTitle(nav, "/customers/C-000001", undefined)).toBe("Customers");
    expect(pageTitle(nav, "/", undefined)).toBeNull();
  });

  it("sends no context from a page that opts out, and Ask about this brings a cleared page back", async () => {
    screenWidth(1440);
    shell(
      {
        ...PAGES,
        routes: [
          ...PAGES.routes,
          {
            path: "/own",
            element: (
              <Page question="Ask the book" askContext={false}>
                <Link to="/deposits">Back to deposits</Link>
              </Page>
            ),
          },
        ],
      },
      "/own",
    );
    const panel = screen.getByRole("complementary", { name: "Ask the book" });
    expect(within(panel).queryByText(/^About: /)).toBeNull();
    send("How many customers do we have?");
    expect(asked).toEqual([{ question: "How many customers do we have?" }]);
    await act(async () => {
      fireEvent.click(screen.getByRole("link", { name: "Back to deposits" }));
    });
    fireEvent.click(within(panel).getByRole("button", { name: /^Ask without the page/ }));
    expect(within(panel).queryByText("About: Deposits and margin")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: `Ask about this: ${OUTFLOW}` }));
    expect(within(panel).getByText("About: Deposits and margin")).toBeTruthy();
  });
});

/** The bank's pages as the opt-out test needs them: the real Ask and New dashboard pages beside Deposits (CAU-2225). */
const WITH_CONVERSATIONS: BankApp = {
  ...PAGES,
  routes: [
    ...PAGES.routes,
    { path: "/ask", element: <AskPage /> },
    { path: "/new-dashboard", element: <NewDashboardPage /> },
    { path: "/dashboards/:dashboardId/edit", element: <NewDashboardPage /> },
  ],
};
const dock = () => screen.queryByRole("complementary", { name: "Ask the book" });
const hideButton = () => screen.getByRole("button", { name: "Hide Ask the book" });

describe("pages without the panel, and hiding it (CAU-2225)", () => {
  it("leaves the panel, its header button and Ask about this off New dashboard, its edit view and the Ask page, at every width", async () => {
    for (const width of [1440, 1264, 1000]) {
      for (const at of ["/new-dashboard", "/dashboards/d1/edit", "/ask"]) {
        screenWidth(width);
        shell(WITH_CONVERSATIONS, at);
        // the page itself is there, in its own words
        const title = {
          "/new-dashboard": "Build a dashboard from a question",
          "/dashboards/d1/edit": "Change “this dashboard”",
          "/ask": "Ask the Demo Bank book",
        }[at];
        expect(await screen.findByRole("heading", { level: 1, name: title })).toBeTruthy();
        expect(dock()).toBeNull();
        expect(screen.queryByRole("dialog")).toBeNull();
        expect(screen.queryByRole("button", { name: "Ask the book panel" })).toBeNull();
        expect(screen.queryByRole("button", { name: /^Ask about this/ })).toBeNull();
        cleanup();
      }
    }
  });

  it("keeps the panel on Deposits, and brings it back on Deposits after an opt-out page", async () => {
    screenWidth(1440);
    shell(WITH_CONVERSATIONS, "/deposits");
    expect(dock()).toBeTruthy();
    expect(screen.getAllByRole("button", { name: /^Ask about this: / })).toHaveLength(3);
    cleanup();
    shell(
      {
        ...WITH_CONVERSATIONS,
        routes: [
          ...WITH_CONVERSATIONS.routes,
          {
            path: "/builder",
            element: (
              <div>
                <NewDashboardPage />
                <Link to="/deposits">Leave the builder</Link>
              </div>
            ),
          },
        ],
      },
      "/builder",
    );
    expect(dock()).toBeNull();
    await act(async () => {
      fireEvent.click(screen.getByRole("link", { name: "Leave the builder" }));
    });
    expect(dock()).toBeTruthy();
  });

  it("hides from its header and from Escape, stays hidden across pages, and shows again with the conversation", async () => {
    screenWidth(1440);
    shell(PAGES, "/deposits");
    send("How many customers do we have?");
    await screen.findByText(ANSWER.summary);
    const hide = hideButton();
    expect(hide.getAttribute("aria-expanded")).toBe("true");
    expect(hide.getAttribute("aria-controls")).toBe("ask-panel");
    fireEvent.click(hide);
    expect(dock()).toBeNull();
    const showButton = screen.getByRole("button", { name: "Ask the book panel" });
    expect(showButton.getAttribute("aria-expanded")).toBe("false");
    expect(document.activeElement).toBe(showButton); // the focus kept its place
    // another page: still hidden
    await act(async () => {
      fireEvent.click(screen.getByRole("link", { name: "To customers" }));
    });
    expect(screen.getByRole("heading", { name: "Find a customer" })).toBeTruthy();
    expect(dock()).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Ask the book panel" }));
    const panel = dock();
    expect(panel).toBeTruthy();
    expect(within(panel as HTMLElement).getByRole("article", { name: "Asked: How many customers do we have?" })).toBeTruthy();
    expect(within(panel as HTMLElement).getByText(ANSWER.summary)).toBeTruthy();
    expect(document.activeElement).toBe(within(panel as HTMLElement).getByRole("textbox", { name: "Your question" }));
    expect(screen.queryByRole("button", { name: "Ask the book panel" })).toBeNull();
    // Escape inside the panel hides it too
    fireEvent.keyDown(within(panel as HTMLElement).getByRole("textbox", { name: "Your question" }), { key: "Escape" });
    expect(dock()).toBeNull();
  });

  it("keeps the choice across a reload, per bank", () => {
    screenWidth(1440);
    shell(PAGES, "/deposits");
    fireEvent.click(hideButton());
    expect(window.localStorage.getItem(hiddenStorageKey("demo"))).toBe("hidden");
    cleanup();
    // the reload: a new shell over the same storage
    shell(PAGES, "/deposits");
    expect(dock()).toBeNull();
    expect(screen.getByRole("button", { name: "Ask the book panel" })).toBeTruthy();
    cleanup();
    // another bank's choice is its own
    shell({ ...PAGES, profile: { ...PAGES.profile, key: "other" } }, "/deposits");
    expect(dock()).toBeTruthy();
    fireEvent.click(hideButton());
    fireEvent.click(screen.getByRole("button", { name: "Ask the book panel" }));
    expect(window.localStorage.getItem(hiddenStorageKey("other"))).toBeNull();
    expect(window.localStorage.getItem(hiddenStorageKey("demo"))).toBe("hidden");
  });

  it("shows a hidden panel when the user asks about a panel, with the question filled and focused", () => {
    screenWidth(1440);
    shell(PAGES, "/deposits");
    fireEvent.click(hideButton());
    expect(dock()).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: `Ask about this: ${OUTFLOW}` }));
    const panel = dock() as HTMLElement;
    expect(panel).toBeTruthy();
    const box = within(panel).getByRole("textbox", { name: "Your question" }) as HTMLTextAreaElement;
    expect(box.value).toBe(`What explains “${OUTFLOW}”?`);
    expect(document.activeElement).toBe(box);
    expect(window.localStorage.getItem(hiddenStorageKey("demo"))).toBeNull();
  });

  it("leaves the sheet below 1024 px as it was: its toggle, its open state not stored, a hidden dock's choice not applied", () => {
    window.localStorage.setItem(hiddenStorageKey("demo"), "hidden");
    screenWidth(1000);
    shell(PAGES, "/deposits");
    const button = toggle();
    expect(button.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(button);
    expect(screen.getByRole("dialog", { name: "Ask the book" })).toBeTruthy();
    expect(toggle().getAttribute("aria-expanded")).toBe("true");
    expect(window.localStorage.getItem(hiddenStorageKey("demo"))).toBe("hidden"); // untouched by the sheet
  });
});

describe("the steps while Ask answers (CAU-2224)", () => {
  const SQL = "SELECT * FROM (SELECT product, COUNT(*) AS accounts FROM accounts GROUP BY 1) AS q LIMIT 200";
  const ROWS = [{ product: "savings", accounts: 1234 }];
  const SUMMARY = "There are 1.234 savings accounts.";
  const FINAL: GenieAnswer = {
    ...ANSWER,
    question: "How many accounts per product?",
    sql: SQL,
    rows: ROWS,
    summary: SUMMARY,
    note: "Read as accounts per product.",
  };
  const reading = step("reading");
  const sql = step("sql", { seconds: 4.2, sql: SQL, note: "Read as accounts per product." });
  const running = step("running", { seconds: 4.2 });
  const rows = step("rows", { seconds: 5.1, rows: ROWS, rowCount: 1 });
  const summarising = step("summarising", { seconds: 5.1 });
  const answered = step("answer", { seconds: 8.9, answer: FINAL });
  /** What the server has reached, as each poll reads it: the test moves it on. */
  const STAGES: AskStepEvent[][] = [
    [reading],
    [reading, sql],
    [reading, sql, running],
    [reading, sql, running, rows],
    [reading, sql, running, rows, summarising],
    [reading, sql, running, rows, summarising, answered],
  ];
  let stage = 0;
  let reads = 0;
  const serve = () => {
    stage = 0;
    reads = 0;
    steps = (id) => {
      reads += 1;
      const now = STAGES[stage] ?? [];
      return { askId: id, status: now.at(-1)?.step === "answer" ? "answered" : "running", steps: now };
    };
  };
  /** The turn's phase under way, by its label; null when none is. */
  const current = (turn: HTMLElement) => turn.querySelector('[aria-current="step"]')?.firstElementChild?.textContent ?? null;
  const turnOf = () => screen.getByRole("article", { name: `Asked: ${FINAL.question}` });
  /** Moves the server on and waits for the panel to have read it. */
  const reach = async (n: number) => {
    stage = n;
    const seen = reads;
    await act(async () => {
      for (let i = 0; i < 200 && reads < seen + 2; i++) await new Promise((r) => setTimeout(r, 5));
    });
  };

  it("shows each step, then the SQL and the rows before the summary, and frees the composer with the answer", async () => {
    screenWidth(1440);
    serve();
    shell();
    send(FINAL.question);
    const turn = await screen.findByRole("article", { name: `Asked: ${FINAL.question}` });
    expect(within(turn).getByRole("list", { name: "What Ask is doing" })).toBeTruthy();
    expect(current(turn)).toBe("Turning the question into a query");
    expect((screen.getByRole("button", { name: "Asking…" }) as HTMLButtonElement).disabled).toBe(true);

    // the SQL is written: the query runs, its SQL and the reading in the closed fold, no rows and no summary yet
    await reach(1);
    expect(current(turnOf())).toBe("Running it on Demo Bank's book");
    expect(within(turnOf()).getByText("Query ready")).toBeTruthy();
    expect(within(turnOf()).getByText("at 4 s")).toBeTruthy();
    expect(within(turnOf()).queryByText(SQL)).toBeNull();
    fireEvent.click(within(turnOf()).getByRole("button", { name: "Show the SQL that is running" }));
    expect(within(turnOf()).getByText(SQL)).toBeTruthy();
    expect(within(turnOf()).getByText("How the question was read: Read as accounts per product.")).toBeTruthy();
    expect(within(turnOf()).queryByText("1.234")).toBeNull();
    await reach(2);
    expect(current(turnOf())).toBe("Running it on Demo Bank's book");

    // the rows are in: folded until opened (CAU-2248), the SQL still open, the summary still not
    await reach(3);
    expect(within(turnOf()).getByText("Ran the query")).toBeTruthy();
    expect(within(turnOf()).getByText("1 row, at 5 s")).toBeTruthy();
    expect(within(turnOf()).getByText(/^What the query returned\./)).toBeTruthy();
    expect(within(turnOf()).queryByText("1.234")).toBeNull();
    fireEvent.click(within(turnOf()).getByRole("button", { name: "Show the row" }));
    expect(within(turnOf()).getByText("1.234")).toBeTruthy();
    expect(within(turnOf()).getByText(SQL)).toBeTruthy();
    expect(within(turnOf()).getByRole("button", { name: "Show the SQL that ran" })).toBeTruthy();
    expect(screen.queryByText(SUMMARY)).toBeNull();

    // the summary is written and checked: still not shown
    await reach(4);
    expect(current(turnOf())).toBe("Writing the summary");
    expect(screen.queryByText(SUMMARY)).toBeNull();
    expect((screen.getByRole("button", { name: "Asking…" }) as HTMLButtonElement).disabled).toBe(true);

    // the answer: the summary, the steps gone, the composer free
    await reach(5);
    expect(within(turnOf()).getByText(SUMMARY)).toBeTruthy();
    expect(within(turnOf()).queryByRole("list", { name: "What Ask is doing" })).toBeNull();
    const box = screen.getByRole("textbox", { name: "Your question" });
    fireEvent.change(box, { target: { value: "And per region?" } });
    expect((screen.getByRole("button", { name: "Ask" }) as HTMLButtonElement).disabled).toBe(false);
    const polls = reads;
    await act(async () => {
      await new Promise((r) => setTimeout(r, 60));
    });
    expect(reads).toBe(polls); // the polls stopped with the answer
  });

  it("goes on reading the steps while the panel is hidden, and shows the answer when it is shown again", async () => {
    screenWidth(1440);
    serve();
    shell();
    send(FINAL.question);
    await reach(1);
    fireEvent.click(hideButton());
    expect(dock()).toBeNull();
    await reach(5);
    fireEvent.click(toggle());
    expect(within(turnOf()).getByText(SUMMARY)).toBeTruthy();
  });

  it("says the query failed and is written again, never that a failed query is running", async () => {
    screenWidth(1440);
    serve();
    shell();
    send(FINAL.question);
    await reach(3);
    // the first query failed: the server reads the question again, with the reason, before the new SQL
    const failed = step("sql", { seconds: 4.2, sql: "SELECT broken FROM accounts", note: "first try" });
    stage = STAGES.length;
    STAGES.push([reading, failed, step("running", { seconds: 4.2 }), step("reading", { seconds: 4.3, error: "no such column: broken" })]);
    await reach(STAGES.length - 1);
    expect(current(turnOf())).toBe("The query failed; writing it again");
    expect(within(turnOf()).queryByText(/^Running it on/)).toBeNull();
    expect(within(turnOf()).queryByText("1.234")).toBeNull();
    expect(within(turnOf()).getByText(/^no such column: broken/)).toBeTruthy();
    fireEvent.click(within(turnOf()).getByRole("button", { name: "Show the SQL that failed" }));
    expect(within(turnOf()).getByText("SELECT broken FROM accounts")).toBeTruthy();
    STAGES.pop();
  });

  it("says a query the SQL guard refused was refused, not failed, with no SQL to show", async () => {
    screenWidth(1440);
    serve();
    shell();
    send(FINAL.question);
    // the guard refused the first SQL before it ran: no `sql` step, only the reason
    stage = STAGES.length;
    STAGES.push([reading, step("reading", { seconds: 3.1, error: "Only one read-only SELECT is allowed" })]);
    await reach(STAGES.length - 1);
    expect(current(turnOf())).toBe("The query was refused; writing it again");
    expect(within(turnOf()).getByText(/^Only one read-only SELECT is allowed/)).toBeTruthy();
    expect(within(turnOf()).queryByRole("button", { name: /^Show the SQL/ })).toBeNull();
    expect(within(turnOf()).queryByText(/failed/)).toBeNull();
    STAGES.pop();
  });

  it("ends the turn with an error when the server no longer has the question, and offers to ask again", async () => {
    screenWidth(1440);
    shell();
    steps = () => ({ status: 404, body: { error: "No such question" } });
    send(FINAL.question);
    const turn = await screen.findByRole("article", { name: `Asked: ${FINAL.question}` });
    expect(await within(turn).findByText("The question is no longer on the server, so its answer cannot be shown. Ask it again.")).toBeTruthy();
    expect(within(turn).getByRole("button", { name: "Ask again" })).toBeTruthy();
  });

  it("shows the error that ended the steps", async () => {
    screenWidth(1440);
    shell();
    steps = (id) => ({
      askId: id,
      status: "failed",
      steps: [reading, sql, running, step("error", { error: "Ask could not answer this question; the details are in the app log." })],
    });
    send(FINAL.question);
    const turn = await screen.findByRole("article", { name: `Asked: ${FINAL.question}` });
    expect(await within(turn).findByText("Ask could not answer this question; the details are in the app log.")).toBeTruthy();
  });
});
