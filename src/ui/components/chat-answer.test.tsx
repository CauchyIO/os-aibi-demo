// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { BankApp } from "@/bank";
import { BankProvider } from "@/hooks/use-bank";
import type { GenieAnswer, WhoAmI } from "@/types/api-types";
import type { ChatAnswerView } from "@/types/dashboard-types";
import { AnswerBody, aiNote, answerFailed, ChatAnswerPanel, identityLine } from "./chat-answer";

// the kit's barrel pulls in the chart engine, which the test runtime cannot load: its parts render as plain
// elements here (a button as a button), so the test reads what the reply says and does
vi.mock("@databricks/appkit-ui/react", async () => {
  const { createElement } = await import("react");
  const part =
    (tag: string) =>
    ({ children, onClick, disabled }: { children?: unknown; onClick?: () => void; disabled?: boolean }) =>
      createElement(tag, { onClick, disabled }, children as never);
  const tags: Record<string, string> = {
    Button: "button",
    Table: "table",
    TableHeader: "thead",
    TableBody: "tbody",
    TableRow: "tr",
    TableHead: "th",
    TableCell: "td",
  };
  const names = [
    "Alert",
    "AlertDescription",
    "AlertTitle",
    "Badge",
    "Card",
    "CardContent",
    "CardHeader",
    "Empty",
    "EmptyDescription",
    "EmptyHeader",
    "EmptyTitle",
    "Skeleton",
  ];
  // the fold (CAU-2219) is the kit's Collapsible over Radix's: the real primitive, so a closed fold mounts nothing
  const fold = await import("@radix-ui/react-collapsible");
  const folds = { Collapsible: fold.Root, CollapsibleTrigger: fold.CollapsibleTrigger, CollapsibleContent: fold.CollapsibleContent };
  return { ...Object.fromEntries([...names, ...Object.keys(tags)].map((n) => [n, part(tags[n] ?? "div")])), ...folds };
});

/** A bank of the test's own: the shared UI names no real bank. */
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
  routes: [],
};

const ANSWER: GenieAnswer = {
  question: "How many customers do we have?",
  sql: "SELECT COUNT(*) AS customers FROM customers",
  summary: "We have 10.000 customers.",
  rows: [{ customers: 10000 }],
  provider: "model",
  model: "claude-sonnet-5-5",
  matchedQuestion: null,
  note: "Read as every customer on the book.",
  suggestions: [],
};
const LOCAL: WhoAmI = { user: "dev", email: "dev@local", executionIdentity: "local developer, read-only DuckDB", source: "local" };

function view(answer: Partial<GenieAnswer> = {}, failed = false): ChatAnswerView {
  return { answer: { ...ANSWER, ...answer }, reason: "One figure answers it.", seconds: 8.4, buildId: "b1", failed };
}

function shown(v: ChatAnswerView, who: WhoAmI | undefined = LOCAL, onMakeDashboard = () => {}) {
  render(
    <BankProvider app={APP}>
      <ChatAnswerPanel view={v} who={who} onMakeDashboard={onMakeDashboard} busy={false} />
    </BankProvider>,
  );
}

afterEach(cleanup);

describe("ChatAnswerPanel", () => {
  it("shows the summary, the AI note, the identity, the reason and the rows, the reading and the SQL folded until opened", () => {
    const make = vi.fn();
    shown(view(), LOCAL, make);
    expect(screen.getByRole("heading", { name: "We have 10.000 customers." })).toBeTruthy();
    expect(screen.getByText(/^AI-generated: the model wrote the SQL/)).toBeTruthy();
    expect(screen.getByText("Answers use the local developer's read-only copy of the book")).toBeTruthy();
    expect(screen.getByText(/in 8 seconds, not as a dashboard: One figure answers it\./)).toBeTruthy();
    // Victor, 2026-10-21 (CAU-2219): the SQL and how the question was read are folded until the reader opens them
    const fold = screen.getByRole("button", { name: "Show the SQL that ran" });
    expect(fold.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByText(ANSWER.sql)).toBeNull();
    expect(screen.queryByText(/^How the question was read/)).toBeNull();
    fold.focus();
    expect(document.activeElement).toBe(fold); // a button the keyboard reaches
    fireEvent.click(fold);
    expect(fold.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByText("How the question was read: Read as every customer on the book.")).toBeTruthy();
    expect(screen.getByText(ANSWER.sql)).toBeTruthy();
    expect(screen.getAllByRole("table").length).toBe(1);
    // the phone's list labels a figure that comes first, as the table's header does
    expect(screen.getAllByText("Customers").length).toBe(2);
    fireEvent.click(screen.getByRole("button", { name: "Make this a dashboard" }));
    expect(make).toHaveBeenCalledOnce();
  });

  it("shows a failed query as an error, not as a headline", () => {
    shown(view({ rows: [], summary: "The query failed: Binder Error: column branch_id not found" }, true));
    expect(screen.getByRole("heading", { name: "The query failed, so there is no answer" })).toBeTruthy();
    expect(screen.getByText("The query failed: Binder Error: column branch_id not found")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Show the SQL that failed" })).toBeTruthy();
    expect(screen.getByText(/^Sent to Ask, not built as a dashboard/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Make this a dashboard" })).toBeTruthy();
  });

  it("shows a retry the model's reply could not be read as a failure, never as no rows", () => {
    shown(view({ rows: [], summary: "The model's answer could not be read. Ask again, or ask it in smaller steps." }, true));
    expect(screen.getByRole("button", { name: "Show the SQL that failed" })).toBeTruthy();
    expect(screen.queryByText("The query returned no rows")).toBeNull();
  });

  it("says when no query ran and when the query returned no rows", () => {
    shown(view({ sql: "", rows: [], summary: "The model's answer could not be read." }));
    expect(screen.getByText(/No query ran/)).toBeTruthy();
    cleanup();
    shown(view({ rows: [], summary: "The query returned no rows." }));
    expect(screen.getByText("The query returned no rows", { selector: "*" })).toBeTruthy();
  });
});

describe("ChatAnswerPanel over many rows", () => {
  it("says how many rows it lists, and claims no more than the table shows", () => {
    const rows = Array.from({ length: 45 }, (_, i) => ({ region: `Region ${i + 1}`, customers: i }));
    shown(view({ rows }));
    // the phone's list and the wide screen's table say the same: 30 of 45, nothing more
    expect(screen.getAllByText("The first 30 of 45 rows.").length).toBe(2);
    expect(screen.queryByText(/wider screen/)).toBeNull();
  });
});

describe("identityLine", () => {
  it("says who the queries ran as, as Ask does on Databricks, and the developer's copy locally", () => {
    expect(identityLine({ ...LOCAL, source: "databricks", executionIdentity: "on behalf of a@b.example" })).toBe("Answers use your Databricks permissions");
    expect(identityLine({ ...LOCAL, source: "databricks", executionIdentity: "app service principal" })).toBe("Answers use the app's Databricks permissions");
    expect(identityLine(LOCAL)).toBe("Answers use the local developer's read-only copy of the book");
    expect(identityLine(undefined)).toBeNull();
  });
});

describe("an answer straight from Ask (the Ask panel, CAU-2213)", () => {
  it("is failed when its query ran and left nothing but a message, as the server rules for the team's answers", () => {
    expect(answerFailed(ANSWER)).toBe(false);
    expect(answerFailed({ ...ANSWER, rows: [], summary: "The query returned no rows." })).toBe(false);
    expect(answerFailed({ ...ANSWER, rows: [], summary: "The query failed: Binder Error" })).toBe(true);
    expect(answerFailed({ ...ANSWER, sql: "", rows: [], summary: "This question cannot be answered from the tables the desk holds." })).toBe(false);
    // a curated query ran as saved: no rows is an empty result, whatever its summary says
    expect(answerFailed({ ...ANSWER, provider: "curated-local", rows: [], summary: "0 customers." })).toBe(false);
  });

  it("says a curated answer came from the list, not from a model", () => {
    const curated: GenieAnswer = { ...ANSWER, provider: "curated-local", model: null, matchedQuestion: "How many customers do we have?" };
    expect(aiNote(curated, false)).toBe('Answered from the curated question list as "How many customers do we have?"; the SQL below is what ran.');
    expect(aiNote(ANSWER, false)).toMatch(/^AI-generated: the model wrote the SQL and the summary/);
    // a recorded answer the laptop replays (CAU-2215) says so
    expect(aiNote({ ...ANSWER, model: "claude-sonnet-5-5, replayed" }, false)).toMatch(/^AI-generated, replayed from a recording: /);
    // no AI note names Genie, which the desk does not run (Victor, 2026-10-20)
    expect(aiNote({ ...ANSWER, provider: "genie" }, false)).not.toMatch(/Genie/);
  });

  it("folds the rows when narrow, listed with no table once opened (CAU-2248)", () => {
    render(
      <BankProvider app={APP}>
        <AnswerBody answer={ANSWER} failed={false} narrow emptyHint="Ask it for a wider period." />
      </BankProvider>,
    );
    expect(screen.queryByText("Customers")).toBeNull(); // folded
    fireEvent.click(screen.getByRole("button", { name: /^Show the (row|\d+ rows)$/ }));
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByText("Customers")).toBeTruthy();
    expect(screen.queryByText(ANSWER.sql)).toBeNull(); // folded
    expect(screen.getByRole("button", { name: "Show the SQL that ran" })).toBeTruthy();
  });
});
