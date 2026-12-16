/**
 * "Ask the book" beside every page (CAU-2213): on a wide screen a strip docked on the right of the page, open on every
 * page from the first load (Victor, 2026-10-20: "Keep the chatbot panel always open"), with the page usable beside it;
 * on a narrower screen a sheet from the right that the header button opens. The conversation
 * is the provider's (`use-ask-panel.tsx`), so it stays while the user moves between pages. Each answer is CAU-2210's
 * chat answer body: the summary, the AI note, how the question was read, the SQL that ran and the rows. Above the
 * composer a chip names the page the next question goes with (CAU-2215), which the user can clear for this page.
 * With the bank's comparison on, each answer is the Book Desk's beside Genie One's, with a vote (CAU-2219,
 * `ask-compare.tsx`), and the docked panel widens while the conversation holds one. While Ask answers, the turn shows
 * its steps, then the SQL and the rows as they arrive, and the summary only with the answer (CAU-2224, `ask-steps.tsx`).
 * Since CAU-2225 (Victor, 2026-10-21: "Keeping an option to hide the chat interface is good") the docked panel has a hide
 * button in its header (Escape inside it does the same), and while hidden the shell's header has the button that shows
 * it again; the choice is the provider's, stored per bank. A page that is already a conversation (`useNoAskPanel`) gets
 * neither the panel nor the button, at every width.
 */

import { Badge, Button, Sheet, SheetContent, SheetDescription, SheetTitle, Textarea } from "@databricks/appkit-ui/react";
import { useQuery } from "@tanstack/react-query";
import { MessageSquareText, PanelRightClose, X } from "lucide-react";
import { type ReactNode, useEffect, useRef } from "react";
import { ComparedAnswerView } from "@/components/ask-compare";
import { AskSteps } from "@/components/ask-steps";
import { AnswerBody, answerFailed, identityLine } from "@/components/chat-answer";
import { EmptyState, ErrorState, Loading } from "@/components/states";
import { getJson } from "@/hooks/use-analytics-query";
import { type AskTurn, isCompared, useAskPanel } from "@/hooks/use-ask-panel";
import { useBank } from "@/hooks/use-bank";
import { useFmt } from "@/hooks/use-fmt";
import { useMediaQuery } from "@/hooks/use-media-query";
import type { GenieAnswer, Health, WhoAmI } from "@/types/api-types";

export const ASK_PANEL_ID = "ask-panel";

/**
 * From this width the panel docks beside the page; below it, the sheet. Victor, 2026-10-21 (CAU-2219): from 1024 px, so
 * the demo MacBook's Chrome window (about 1,260 px wide) keeps the panel docked.
 */
export const DOCKED_QUERY = "(min-width: 1024px)";

/**
 * The docked panel's width while the conversation holds a Book Desk and Genie pair (Victor, 2026-10-21): 48rem, capped
 * so the page keeps 560 px beside the sidebar, and never below the panel's own 24rem; the two sides sit side by side
 * from a 36rem panel (`@xl/ask`, a window of about 1,392 px) and stack below it. One literal class, so Tailwind sees it.
 */
export const COMPARE_DOCK_CLASS = "w-[max(24rem,min(48rem,calc(100vw_-_var(--sidebar-width,16rem)_-_560px)))]";

/**
 * The shell header's button: where the panel is a sheet, it opens and closes it; on a wide screen it is there only while
 * the user has hidden the docked panel, and shows it again (CAU-2225). Never on a page without the panel.
 */
export function AskPanelButton() {
  const { open, toggle, absent, hidden, show, buttonWantsFocus, buttonFocused } = useAskPanel();
  const docked = useMediaQuery(DOCKED_QUERY);
  const button = useRef<HTMLButtonElement>(null);
  // the panel was just hidden from inside: the focus comes here, so a keyboard user keeps their place
  useEffect(() => {
    if (!buttonWantsFocus) return;
    button.current?.focus();
    buttonFocused();
  }, [buttonWantsFocus, buttonFocused]);
  if (absent || (docked && !hidden)) return null;
  const expanded = docked ? false : open;
  return (
    <Button
      ref={button}
      variant={expanded ? "secondary" : "outline"}
      size="sm"
      className="ml-auto shrink-0"
      onClick={docked ? show : toggle}
      aria-expanded={expanded}
      aria-controls={expanded ? ASK_PANEL_ID : undefined}
      // the visible words, plus what tells it from the Ask page's link in the sidebar
      aria-label="Ask the book panel"
    >
      <MessageSquareText />
      <span className="hidden sm:inline">Ask the book</span>
    </Button>
  );
}

/**
 * The panel itself: a strip docked on a wide screen, open unless the user hid it; on a narrower one a sheet, nothing while
 * closed; nothing at all on a page that asked for no panel.
 */
export function AskPanelDock() {
  const { open, setOpen, comparing, absent, hidden, hide } = useAskPanel();
  const { bank } = useBank();
  const docked = useMediaQuery(DOCKED_QUERY);
  const title = `Ask the ${bank.bankName} book`;
  const description = "A question in plain words, answered with the SQL that ran and the rows.";
  if (absent) return null;
  if (docked) {
    if (hidden) return null;
    return (
      <aside
        id={ASK_PANEL_ID}
        aria-label="Ask the book"
        className={`@container/ask sticky top-0 flex h-svh shrink-0 flex-col border-l bg-background ${comparing ? COMPARE_DOCK_CLASS : "w-96"}`}
        // Escape hides the strip from anywhere inside it, as it closes the sheet
        onKeyDown={(e) => {
          if (e.key === "Escape") hide();
        }}
      >
        <AskConversation
          heading={
            <div className="flex items-start justify-between gap-2">
              <h2 className="min-w-0 text-base font-semibold leading-snug">{title}</h2>
              <Button
                variant="ghost"
                size="icon"
                className="-mt-1 size-8 shrink-0"
                onClick={hide}
                aria-label="Hide Ask the book"
                aria-expanded
                aria-controls={ASK_PANEL_ID}
                title="Hide the panel"
              >
                <PanelRightClose aria-hidden />
              </Button>
            </div>
          }
        />
      </aside>
    );
  }
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetContent
        side="right"
        id={ASK_PANEL_ID}
        aria-label="Ask the book"
        className="@container/ask w-full gap-0 sm:max-w-md"
        // focus stays on the sheet itself, not on its first suggestion
        onOpenAutoFocus={(e) => e.preventDefault()}
      >
        <SheetDescription className="sr-only">{description}</SheetDescription>
        <AskConversation heading={<SheetTitle className="pr-8 text-base leading-snug">{title}</SheetTitle>} />
      </SheetContent>
    </Sheet>
  );
}

/** The conversation: the header with who the answers run as, the turns (or the suggestions while empty), the composer. */
function AskConversation({ heading }: { heading: ReactNode }) {
  const { bank, key } = useBank();
  const f = useFmt();
  const { turns, pending, ask, draft: question, setDraft: setQuestion, wantsFocus, focused } = useAskPanel();
  const composer = useRef<HTMLTextAreaElement>(null);
  const who = useQuery({ queryKey: ["whoami"], queryFn: () => getJson<WhoAmI>("/api/whoami", key) });
  const health = useQuery({ queryKey: ["health"], queryFn: () => getJson<Health>("/api/health", key), staleTime: Infinity });
  const identity = identityLine(who.data);
  const scroller = useRef<HTMLDivElement>(null);

  // the latest turn from its question down, inside the panel only: the page beside it does not move; only when a turn
  // is asked or our answer arrives, never on a poll of Genie's side or a vote (CAU-2219), so a reader is not pulled back
  const latest = turns[turns.length - 1];
  const scrollKey = `${turns.length}:${latest?.answer !== undefined || latest?.error !== undefined}`;
  // biome-ignore lint/correctness/useExhaustiveDependencies: the key is the trigger, the turn is read from the DOM
  useEffect(() => {
    const el = scroller.current;
    const last = el?.lastElementChild;
    if (el && last instanceof HTMLElement) el.scrollTop = last.offsetTop - 16;
  }, [scrollKey]);

  // "Ask about this" on a panel filled the composer: it takes the focus, once (CAU-2215)
  useEffect(() => {
    if (!wantsFocus) return;
    const el = composer.current;
    if (el) {
      el.focus();
      el.setSelectionRange(el.value.length, el.value.length);
    }
    focused();
  }, [wantsFocus, focused]);

  const submit = (q: string) => {
    if (pending || q.trim().length < 2) return;
    ask(q);
    setQuestion("");
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="space-y-2 border-b p-4">
        {heading}
        {who.isError ? (
          // the answers still run; the panel does not claim whose permissions they use when it could not find out
          <Badge variant="outline" className="max-w-full whitespace-normal rounded-md text-start font-normal">
            Could not confirm whose permissions the answers use
          </Badge>
        ) : (
          identity && (
            <Badge variant="outline" className="max-w-full whitespace-normal rounded-md text-start font-normal">
              {identity}
            </Badge>
          )
        )}
      </div>
      <div ref={scroller} className="relative min-h-0 flex-1 space-y-6 overflow-y-auto p-4">
        {turns.length === 0 ? <Starters onAsk={submit} disabled={pending} /> : turns.map((t) => <Turn key={t.id} turn={t} onAsk={submit} disabled={pending} />)}
      </div>
      <form
        className="space-y-2 border-t p-4"
        onSubmit={(e) => {
          e.preventDefault();
          submit(question);
        }}
      >
        <AboutChip />
        <Textarea
          ref={composer}
          aria-label="Your question"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              submit(question);
            }
          }}
          placeholder="Ask about customers, deposits, loans or fraud"
          rows={2}
        />
        <div className="flex items-center justify-between gap-3">
          <p className="text-xs text-muted-foreground">
            {health.data?.model.provider === "none"
              ? health.data.askReplay
                ? "No model is configured: recorded questions replay, and the scripted questions answer."
                : "No model is configured, so only the scripted questions answer."
              : `Enter sends; data to ${f.month(bank.window.to, "long")}`}
          </p>
          <Button type="submit" size="sm" disabled={pending || question.trim().length < 2}>
            {pending ? "Asking…" : "Ask"}
          </Button>
        </div>
      </form>
    </div>
  );
}

/** The page the next question goes with, and the button that clears it; once cleared, the way back (CAU-2215). */
function AboutChip() {
  const { about, cleared, pageTitle, clearAbout, restoreAbout } = useAskPanel();
  if (about) {
    return (
      <div className="flex min-w-0 items-center">
        <span
          className="inline-flex max-w-full min-w-0 items-center gap-0.5 rounded-md border border-dashed ps-2 text-xs text-muted-foreground"
          title="This page's headlines go with your question"
        >
          {/* wraps rather than truncates: a dashboard's title can be long, and nothing in the panel may scroll sideways */}
          <span className="min-w-0 break-words py-0.5">About: {about}</span>
          <button
            type="button"
            onClick={clearAbout}
            className="inline-flex size-6 shrink-0 items-center justify-center rounded-md hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
            aria-label={`Ask without the page: clear "About: ${about}"`}
          >
            <X className="size-3.5" aria-hidden />
          </button>
        </span>
      </div>
    );
  }
  if (!cleared || !pageTitle) return null;
  return (
    <p className="text-xs text-muted-foreground">
      Asking without this page.{" "}
      <button type="button" onClick={restoreAbout} className="underline underline-offset-2 hover:text-foreground">
        Include {pageTitle} again
      </button>
    </p>
  );
}

/** The empty conversation: what the panel answers, and the bank's suggested questions. */
function Starters({ onAsk, disabled }: { onAsk: (q: string) => void; disabled: boolean }) {
  const { bank, key } = useBank();
  const f = useFmt();
  const suggestions = useQuery({ queryKey: ["genie-suggestions", key], queryFn: () => getJson<{ suggestions: string[] }>("/api/genie/suggestions", key) });
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        Ask about the {bank.bankName} book in plain words, with data to {f.month(bank.window.to, "long")}. Each answer shows the SQL that ran and the rows.
      </p>
      {suggestions.isPending ? (
        <Loading lines={3} />
      ) : suggestions.error ? (
        <ErrorState message={(suggestions.error as Error).message} action={{ label: "Try again", onClick: () => void suggestions.refetch() }} />
      ) : suggestions.data.suggestions.length === 0 ? (
        <EmptyState title="No suggested questions for this bank" hint="Type a question below." />
      ) : (
        <QuestionList label="Try one of these" questions={suggestions.data.suggestions} onAsk={onAsk} disabled={disabled} />
      )}
    </div>
  );
}

function QuestionList({ label, questions, onAsk, disabled }: { label: string; questions: string[]; onAsk: (q: string) => void; disabled: boolean }) {
  return (
    <div className="space-y-2">
      <p className="text-xs text-muted-foreground">{label}</p>
      <ul className="space-y-2">
        {questions.map((q) => (
          <li key={q}>
            <Button
              variant="outline"
              size="sm"
              className="h-auto w-full justify-start whitespace-normal py-2 text-start"
              onClick={() => onAsk(q)}
              disabled={disabled}
            >
              {q}
            </Button>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** One question and what came back: the answer (or the pair, with the comparison on), the wait, or why it failed. */
function Turn({ turn, onAsk, disabled }: { turn: AskTurn; onAsk: (q: string) => void; disabled: boolean }) {
  const { vote } = useAskPanel();
  return (
    <article aria-label={`Asked: ${turn.question}`} className="space-y-3">
      <div className="ml-auto w-fit max-w-[85%] space-y-1 text-end">
        <p className="rounded-lg bg-muted px-3 py-2 text-start text-sm">{turn.question}</p>
        {/* the curated list matches words and reads no page, so its answers claim none (CAU-2215) */}
        {turn.about && turn.answer?.provider !== "curated-local" && <p className="text-xs text-muted-foreground">About: {turn.about}</p>}
      </div>
      {turn.error !== undefined ? (
        <ErrorState message={turn.error} action={disabled ? undefined : { label: "Ask again", onClick: () => onAsk(turn.question) }} />
      ) : turn.answer === undefined ? (
        // the steps so far, the SQL and the rows as they arrive; the summary only with the answer (CAU-2224)
        <AskSteps steps={turn.steps ?? []} />
      ) : isCompared(turn.answer) ? (
        <ComparedAnswerView
          turn={turn}
          answer={turn.answer}
          onVote={(choice) => vote(turn.id, choice)}
          footer={
            !turn.answer.sql && turn.answer.suggestions.length > 0 ? (
              <QuestionList label="Try one of these instead" questions={turn.answer.suggestions} onAsk={onAsk} disabled={disabled} />
            ) : undefined
          }
        />
      ) : (
        <Answer answer={turn.answer} onAsk={onAsk} disabled={disabled} />
      )}
    </article>
  );
}

function Answer({ answer: a, onAsk, disabled }: { answer: GenieAnswer; onAsk: (q: string) => void; disabled: boolean }) {
  const { bank } = useBank();
  const f = useFmt();
  const failed = answerFailed(a);
  if (a.provider === "curated-local" && !a.sql) {
    // without a model, a question the prepared list does not hold: the one line that says so, and the prepared questions
    return (
      <div className="space-y-3">
        <p className="text-sm">{a.summary}</p>
        {a.suggestions.length > 0 && <QuestionList label="Try one of these instead" questions={a.suggestions} onAsk={onAsk} disabled={disabled} />}
      </div>
    );
  }
  return (
    <div className="space-y-3">
      <div className="space-y-1">
        <p className="text-sm font-semibold leading-snug">{failed ? "The query failed, so there is no answer" : a.summary}</p>
        <p className="text-xs text-muted-foreground">Data to {f.month(bank.window.to, "long")}, synthetic</p>
      </div>
      <AnswerBody answer={a} failed={failed} narrow emptyHint="Ask it for a wider period." />
      {!a.sql && a.suggestions.length > 0 && <QuestionList label="Try one of these instead" questions={a.suggestions} onAsk={onAsk} disabled={disabled} />}
    </div>
  );
}
