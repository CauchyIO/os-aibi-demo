/**
 * The Ask panel's state, in one place above the routes (CAU-2213): whether the sheet is open (a wide screen keeps the
 * panel docked), the composer's draft, and the conversation, kept while the user moves between pages and gone on a
 * reload; of all this only the docked panel's hidden choice is stored (CAU-2225, below). The question goes to the same
 * Ask the Ask page asks (through the steps' route since CAU-2224, below), with the page the user is looking at as its
 * context (CAU-2215, `use-page-context.tsx`) unless the user cleared the chip on this page; `askBody` is the one place
 * the two meet.
 *
 * With the bank's comparison on (CAU-2218, CAU-2219) the answer carries `comparison`: our side at once and Genie One's
 * still running, which this provider polls (`GET /api/genie/answers/{id}`) until it ends, the composer free meanwhile;
 * and the user's vote on the pair (`POST /api/genie/vote`), which can be changed, the latest counting.
 *
 * Since CAU-2224 the question is started (`POST /api/genie/asks`) and its steps are polled (`GET /api/genie/asks/{id}`,
 * every `ASK_POLL_MS`) until the answer is in: the turn holds the steps so far (the SQL and the rows as they arrive) and
 * the answer only once its number guard has run; the polls live here, so they go on while the dock is hidden.
 *
 * Since CAU-2225 a page that is already a conversation (New dashboard and its edit view, the Ask page) calls
 * `useNoAskPanel()`, and the panel is `absent` there at every width; and from 1024 px the user can hide the docked
 * panel and show it again, the one choice stored (per bank, in `localStorage`). Hiding unmounts the view only: the
 * conversation, the draft and Genie's polls live here and go on.
 */

import { createContext, type ReactNode, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type {
  AskRequest,
  AskRunState,
  AskStepEvent,
  ComparedAnswer,
  ComparedSide,
  Comparison,
  GenieAnswer,
  GenieAnswerState,
  PageContext,
  VoteChoice,
  VoteRecorded,
} from "@/types/api-types";
import { postJson } from "./use-analytics-query";
import { useBank } from "./use-bank";
import { PageContextProvider, usePageContext } from "./use-page-context";

export interface AskTurn {
  id: number;
  question: string;
  /** The page the question was asked about, when it went with its context. */
  about?: string;
  /** Ask's steps so far while it runs (CAU-2224): the SQL and the rows as they arrive; never a summary. */
  steps?: AskStepEvent[];
  /** Ask's answer once it came back; undefined while it runs or when the request failed. With the comparison on, it
   * carries `comparison` (CAU-2219). */
  answer?: GenieAnswer | ComparedAnswer;
  /** Why the request failed: the server's message, or the network's. */
  error?: string;
  /** Genie One's side as last read: the first response's, then each poll's, until it leaves `running`. */
  genie?: ComparedSide;
  /** Why Genie One's side could not be read: gone from the server (404), or the network failing. */
  genieError?: string;
  /** The vote the server recorded last, and the one on its way. */
  vote?: VoteChoice;
  voting?: VoteChoice;
  voteError?: string;
}

/** How often Genie One's running side is read (a turn takes one to five minutes). */
export const GENIE_POLL_MS = 2000;

/** How often our own Ask's steps are read while it answers (CAU-2224: the issue's 500 ms). */
export const ASK_POLL_MS = 500;

/** An answer with the bank's comparison on: today's answer and both sides. */
export function isCompared(answer: GenieAnswer | ComparedAnswer | undefined): answer is ComparedAnswer {
  return answer !== undefined && "comparison" in answer;
}

/** The comparison an answer carries when the bank's switch is on; null when it is off (today's answer). */
export function comparisonOf(answer: GenieAnswer | ComparedAnswer | undefined): Comparison | null {
  return isCompared(answer) ? answer.comparison : null;
}

interface AskPanelValue {
  /** The sheet below 1024 px is open; never stored. */
  open: boolean;
  setOpen: (open: boolean) => void;
  toggle: () => void;
  /** The page asked for no panel (`useNoAskPanel`): no panel, no header button and no "Ask about this", at every width. */
  absent: boolean;
  /** The user hid the docked panel (from 1024 px); stored per bank, so it holds across pages and a reload. */
  hidden: boolean;
  /** Hides the docked panel and hands the focus to the shell's button that shows it again. */
  hide: () => void;
  /** Shows the docked panel again, the focus in its composer. */
  show: () => void;
  /** The shell's button should take the focus once (the panel was just hidden); `buttonFocused` says it did. */
  buttonWantsFocus: boolean;
  buttonFocused: () => void;
  /** Registers a page that wants no panel; returns its unregistering. `useNoAskPanel` is the way to call it. */
  optOut: () => () => void;
  /** The conversation, oldest first. */
  turns: AskTurn[];
  /** A question is out and our answer not back yet (Genie One's side may still be running: the composer is free). */
  pending: boolean;
  /** The conversation holds a compared answer: the docked panel widens for its two columns (CAU-2219). */
  comparing: boolean;
  /** Records which answer of a compared turn was better; a changed vote is recorded again. */
  vote: (turnId: number, choice: VoteChoice) => void;
  /** Sends a question, trimmed; fewer than two characters is ignored. A failed turn is asked again as a new one. */
  ask: (question: string) => void;
  /** The composer's text, here so a panel on the page can fill it. */
  draft: string;
  setDraft: (text: string) => void;
  /** "Ask about this" on a panel: fills the composer with a question about its message, opens the sheet (or shows a hidden
   * dock), asks for focus. */
  askAbout: (message: string) => void;
  /** The composer should take the focus once; `focused` says it did. */
  wantsFocus: boolean;
  focused: () => void;
  /** What the chip names: the page the next question goes with, or null when it goes without one. */
  about: string | null;
  /** The page has a context the user cleared; it comes back when the page changes. */
  cleared: boolean;
  /** The page's title whether or not it was cleared (the way back names it). */
  pageTitle: string | null;
  clearAbout: () => void;
  restoreAbout: () => void;
}

/** The question "Ask about this" puts in the composer for a panel's message (the issue's generic "What explains …?"). */
export function aboutQuestion(message: string): string {
  const text = message
    .replace(/\s+/g, " ")
    .trim()
    .replace(/[.?!]+$/, "");
  return `What explains “${text.length > 460 ? `${text.slice(0, 459)}…` : text}”?`;
}

/** The request Ask takes for a question: the page's context beside it when there is one. */
export function askBody(question: string, context: PageContext | null): AskRequest {
  return context ? { question, context } : { question };
}

const AskPanelContext = createContext<AskPanelValue | null>(null);

/** Where the hidden choice is kept: one entry per bank, so the apps on one origin (the laptop) keep their own. */
export const hiddenStorageKey = (bank: string) => `bookdesk:ask-panel-hidden:${bank}`;

/** The stored choice; a storage that is missing or refuses (a private window's quota, a policy) reads as shown. */
function readHidden(bank: string): boolean {
  try {
    return window.localStorage.getItem(hiddenStorageKey(bank)) === "hidden";
  } catch {
    return false;
  }
}

function writeHidden(bank: string, hidden: boolean): void {
  try {
    if (hidden) window.localStorage.setItem(hiddenStorageKey(bank), "hidden");
    else window.localStorage.removeItem(hiddenStorageKey(bank));
  } catch {
    // not stored: the choice still holds until the page is reloaded
  }
}

/** The panel's state over the page registry it reads its context from; mounted above the routes. */
export function AskPanelProvider({
  children,
  geniePollMs = GENIE_POLL_MS,
  askPollMs = ASK_POLL_MS,
}: {
  children: ReactNode;
  geniePollMs?: number;
  askPollMs?: number;
}) {
  return (
    <PageContextProvider>
      <AskPanelState geniePollMs={geniePollMs} askPollMs={askPollMs}>
        {children}
      </AskPanelState>
    </PageContextProvider>
  );
}

type GenieRead = { state: GenieAnswerState } | { gone: true };

/** Genie One's side of a comparison; `gone` when the server no longer has it (404: another user, a restart, an hour on). */
async function readGenie(answerId: string, profile: string): Promise<GenieRead> {
  const res = await fetch(`/api/genie/answers/${encodeURIComponent(answerId)}`, { headers: { "x-bank-profile": profile } });
  if (res.status === 404) return { gone: true };
  // a proxy's error page is not JSON: its status is the message then
  const json = (await res.json().catch(() => ({}))) as Partial<GenieAnswerState> & { error?: string };
  if (!res.ok || json.status === undefined) throw new Error(json.error ?? `${res.status} ${res.statusText}`);
  return { state: json as GenieAnswerState };
}

type AskRead = { state: AskRunState } | { gone: true };

/** Our Ask's steps so far; `gone` when the server no longer has the question (404: another user, a restart, an hour on). */
async function readAsk(askId: string, profile: string): Promise<AskRead> {
  const res = await fetch(`/api/genie/asks/${encodeURIComponent(askId)}`, { headers: { "x-bank-profile": profile } });
  if (res.status === 404) return { gone: true };
  const json = (await res.json().catch(() => ({}))) as Partial<AskRunState> & { error?: string };
  if (!res.ok || json.status === undefined || !Array.isArray(json.steps)) throw new Error(json.error ?? `${res.status} ${res.statusText}`);
  return { state: json as AskRunState };
}

const message = (err: unknown) => (err instanceof Error ? err.message : String(err));

function AskPanelState({ children, geniePollMs, askPollMs }: { children: ReactNode; geniePollMs: number; askPollMs: number }) {
  const { key } = useBank();
  const page = usePageContext();
  const [open, setOpen] = useState(false);
  const [hidden, setHidden] = useState(() => readHidden(key));
  const [optOuts, setOptOuts] = useState(0);
  const [buttonWantsFocus, setButtonWantsFocus] = useState(false);
  const [turns, setTurns] = useState<AskTurn[]>([]);
  const [draft, setDraft] = useState("");
  const [wantsFocus, setWantsFocus] = useState(false);
  // the path whose context the user cleared: it holds until the route changes
  const [clearedOn, setClearedOn] = useState<string | null>(null);
  const next = useRef(0);
  const pending = turns.some((t) => t.answer === undefined && t.error === undefined);
  const comparing = turns.some((t) => comparisonOf(t.answer) !== null);
  const turnsNow = useRef(turns);
  turnsNow.current = turns;
  // the polls in flight, cleared when the provider goes (a reload, a test's cleanup)
  const timers = useRef(new Set<ReturnType<typeof setTimeout>>());
  useEffect(() => {
    const live = timers.current;
    return () => {
      for (const t of live) clearTimeout(t);
      live.clear();
    };
  }, []);
  const update = useCallback((id: number, patch: Partial<AskTurn>) => setTurns((ts) => ts.map((t) => (t.id === id ? { ...t, ...patch } : t))), []);

  // Genie One's side until it leaves `running`: a 404 stops at once; a failed read is tried once more, then shown
  const poll = useCallback(
    (id: number, answerId: string, failures = 0) => {
      const timer = setTimeout(() => {
        timers.current.delete(timer);
        readGenie(answerId, key).then(
          (read) => {
            if ("gone" in read) {
              update(id, { genieError: "Genie's answer is no longer on the server, so it cannot be shown." });
              return;
            }
            update(id, { genie: read.state });
            if (read.state.status === "running") poll(id, answerId);
          },
          (err: unknown) => {
            if (failures === 0) poll(id, answerId, 1);
            else update(id, { genieError: `Genie's answer could not be read: ${message(err)}` });
          },
        );
      }, geniePollMs);
      timers.current.add(timer);
    },
    [key, geniePollMs, update],
  );
  // our Ask's run (CAU-2224): its steps until the answer, then Genie's side as before when the comparison is on
  const applyAsk = useCallback(
    (id: number, state: AskRunState, pollAgain: () => void) => {
      const last = state.steps[state.steps.length - 1];
      if (state.status === "answered" && last?.answer) {
        const answer = last.answer;
        const comparison = comparisonOf(answer);
        update(id, comparison ? { steps: state.steps, answer, genie: comparison.genie } : { steps: state.steps, answer });
        if (comparison?.genie.status === "running") poll(id, comparison.genieAnswerId);
      } else if (state.status !== "running") {
        update(id, { steps: state.steps, error: last?.error ?? "Ask could not answer this question." });
      } else {
        update(id, { steps: state.steps });
        pollAgain();
      }
    },
    [poll, update],
  );
  // the steps every `askPollMs` until the answer or the error: a 404 ends the turn; a failed read is tried once more
  const pollAsk = useCallback(
    (id: number, askId: string, failures = 0) => {
      const timer = setTimeout(() => {
        timers.current.delete(timer);
        readAsk(askId, key).then(
          (read) => {
            if ("gone" in read) update(id, { error: "The question is no longer on the server, so its answer cannot be shown. Ask it again." });
            else applyAsk(id, read.state, () => pollAsk(id, askId));
          },
          (err: unknown) => {
            if (failures === 0) pollAsk(id, askId, 1);
            else update(id, { error: `The answer could not be read: ${message(err)}` });
          },
        );
      }, askPollMs);
      timers.current.add(timer);
    },
    [key, askPollMs, update, applyAsk],
  );
  const path = page?.path ?? null;
  // a new page brings its context back, even on a return to the page where it was cleared
  if (clearedOn !== null && clearedOn !== path) setClearedOn(null);
  const cleared = page?.title != null && clearedOn === path;
  const about = cleared ? null : (page?.title ?? null);
  // read at send time through a ref, so `ask` keeps one identity while the page and its panels change
  const current = useRef({ page, cleared });
  current.current = { page, cleared };

  const ask = useCallback(
    (raw: string) => {
      const question = raw.trim();
      if (question.length < 2) return;
      const id = next.current++;
      const { page: p, cleared: c } = current.current;
      const context = c ? null : (p?.read() ?? null);
      setTurns((ts) => [...ts, { id, question, steps: [], ...(context ? { about: context.title } : {}) }]);
      postJson<AskRunState>("/api/genie/asks", askBody(question, context), key).then(
        (state) => applyAsk(id, state, () => pollAsk(id, state.askId)),
        (err: unknown) => update(id, { error: message(err) }),
      );
    },
    [key, applyAsk, pollAsk, update],
  );

  const vote = useCallback(
    (turnId: number, choice: VoteChoice) => {
      const traceId = comparisonOf(turnsNow.current.find((t) => t.id === turnId)?.answer)?.traceId;
      if (!traceId) return; // nothing to vote on without the comparison's trace
      update(turnId, { voting: choice, voteError: undefined });
      postJson<VoteRecorded>("/api/genie/vote", { traceId, choice }, key).then(
        (saved) => update(turnId, { vote: saved.choice, voting: undefined }),
        (err: unknown) => update(turnId, { voting: undefined, voteError: message(err) }),
      );
    },
    [key, update],
  );

  const setStoredHidden = useCallback(
    (h: boolean) => {
      setHidden(h);
      writeHidden(key, h);
    },
    [key],
  );
  const hide = useCallback(() => {
    setStoredHidden(true);
    setButtonWantsFocus(true);
  }, [setStoredHidden]);
  const show = useCallback(() => {
    setStoredHidden(false);
    setWantsFocus(true);
  }, [setStoredHidden]);
  const optOut = useCallback(() => {
    setOptOuts((n) => n + 1);
    setOpen(false); // a sheet left open does not come back on the next page
    return () => setOptOuts((n) => n - 1);
  }, []);

  const askAbout = useCallback(
    (message: string) => {
      setDraft(aboutQuestion(message));
      setClearedOn(null); // asked about a panel of this page: the page goes with it
      setOpen(true);
      setStoredHidden(false); // a hidden dock comes back with the question in it
      setWantsFocus(true);
    },
    [setStoredHidden],
  );

  const value = useMemo<AskPanelValue>(
    () => ({
      open,
      setOpen,
      toggle: () => setOpen((o) => !o),
      absent: optOuts > 0,
      hidden,
      hide,
      show,
      buttonWantsFocus,
      buttonFocused: () => setButtonWantsFocus(false),
      optOut,
      turns,
      pending,
      comparing,
      vote,
      ask,
      draft,
      setDraft,
      askAbout,
      wantsFocus,
      focused: () => setWantsFocus(false),
      about,
      cleared,
      pageTitle: page?.title ?? null,
      clearAbout: () => setClearedOn(path),
      restoreAbout: () => setClearedOn(null),
    }),
    [
      open,
      optOuts,
      hidden,
      hide,
      show,
      buttonWantsFocus,
      optOut,
      turns,
      pending,
      comparing,
      vote,
      ask,
      draft,
      askAbout,
      wantsFocus,
      about,
      cleared,
      path,
      page?.title,
    ],
  );
  return <AskPanelContext.Provider value={value}>{children}</AskPanelContext.Provider>;
}

export function useAskPanel(): AskPanelValue {
  const ctx = useContext(AskPanelContext);
  if (!ctx) throw new Error("useAskPanel must be used inside AskPanelProvider");
  return ctx;
}

/**
 * A page that is already a conversation calls this, and the panel, its header button and "Ask about this" are left off
 * while it is mounted, at every width (CAU-2225). A layout effect, so the dock never paints beside it; outside the
 * provider (a page rendered on its own) it does nothing.
 */
export function useNoAskPanel(): void {
  const optOut = useContext(AskPanelContext)?.optOut;
  useLayoutEffect(() => optOut?.(), [optOut]);
}

/** The panel's state where it may be absent (a `Panel` rendered on its own): null outside the provider. */
export function useOptionalAskPanel(): AskPanelValue | null {
  return useContext(AskPanelContext);
}
