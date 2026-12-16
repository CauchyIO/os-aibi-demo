/**
 * New dashboard (CAU-2163): the conversation with the dashboard builder. The question, the builder's
 * note on how it read it, the proposed tiles run over the data, a cost line against the build budget,
 * and "Keep" or "Change". The proposal lives in the conversation on the server; keeping it saves that
 * proposal, never anything the browser sends. `/dashboards/:id/edit` is the same conversation with the
 * dashboard's current specification as the builder's context; keeping saves a new version.
 *
 * Since CAU-2184 a build runs in the background (a team build outlives the 120 s the Apps proxy gives a
 * request): the page starts it, polls its status lines into a timeline, picks it up again after a reload
 * (the conversation names its running build) and can cancel it. The team may answer with questions
 * instead, each with its default: reply to them, or build with the assumptions. Beside the result stay
 * the review and what each agent spent.
 *
 * Since CAU-2210 the team may answer a small question in the chat instead (Ask's answer: its SQL, rows and
 * summary), with "Make this a dashboard", which builds one for the same question.
 */

import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, AlertDescription, AlertTitle, Badge, Button, Input, Label, Textarea } from "@databricks/appkit-ui/react";
import { BuildHistory, BuildTimeline, ReviewSummary } from "@/components/build-timeline";
import { ChatAnswerPanel } from "@/components/chat-answer";
import { DashboardTiles } from "@/components/dashboard-tile";
import { Page } from "@/components/page";
import { Panel } from "@/components/panel";
import { ErrorState, Loading } from "@/components/states";
import { getJson } from "@/hooks/use-analytics-query";
import { useNoAskPanel } from "@/hooks/use-ask-panel";
import { useBank } from "@/hooks/use-bank";
import { useBuild, useDashboard, useDashboardSetup } from "@/hooks/use-dashboards";
import { useFmt } from "@/hooks/use-fmt";
import { api } from "@/lib/dashboards";
import type { WhoAmI } from "@/types/api-types";
import type { BuildStarted, ClarificationView, ConversationView, DashboardView, Proposal } from "@/types/dashboard-types";

function CostLine({ proposal }: { proposal: Proposal }) {
  const f = useFmt();
  const c = proposal.cost;
  if (c.toolCalls === 0 && c.inputTokens === 0 && c.outputTokens === 0) return null;
  return (
    <p className="text-xs text-muted-foreground">
      Cost of this build: {f.int(c.toolCalls)} of {f.int(c.budgetToolCalls)} tool calls, {f.int(c.inputTokens)} of {f.int(c.budgetInputTokens)} input tokens,{" "}
      {f.int(c.outputTokens)} of {f.int(c.budgetOutputTokens)} output tokens, {f.num(c.seconds, 1)} seconds.
    </p>
  );
}

function ProposalPanel({
  proposal,
  onKeep,
  onChange,
  keeping,
  editing,
}: {
  proposal: Proposal;
  onKeep: () => void;
  onChange: () => void;
  keeping: boolean;
  editing: boolean;
}) {
  const f = useFmt();
  const built = proposal.spec.builtBy;
  return (
    <section className="space-y-6" aria-label="Proposed dashboard">
      <Panel
        message={proposal.spec.title}
        subject={`Proposed, not saved yet; data for ${f.month(proposal.asOf, "long")}`}
        actions={
          <div className="flex flex-wrap gap-2">
            <Button onClick={onKeep} disabled={keeping}>
              {keeping ? "Saving…" : editing ? "Keep as a new version" : "Keep"}
            </Button>
            <Button variant="outline" onClick={onChange} disabled={keeping}>
              Change
            </Button>
          </div>
        }
      >
        <div className="space-y-2">
          <p className="max-w-prose text-sm">{proposal.note}</p>
          {built.model && (
            <p className="text-xs text-muted-foreground">
              Built by the dashboard team{built.model?.endsWith("replayed") ? ", replayed from a recorded build" : ""}; check each tile's SQL before acting on
              it.
            </p>
          )}
          {proposal.review ? <p className="text-xs text-muted-foreground">{reviewLine(proposal)}</p> : <CostLine proposal={proposal} />}
        </div>
      </Panel>
      <DashboardTiles tiles={proposal.spec.tiles} layout={proposal.spec.layout} results={proposal.results} asOf={proposal.asOf} />
      {proposal.review && <ReviewSummary review={proposal.review} rounds={proposal.rounds} agents={proposal.agents} cost={proposal.cost} />}
      {proposal.buildId && <FinishedBuild buildId={proposal.buildId} />}
    </section>
  );
}

/** The review in one line under the proposal; the whole review follows the tiles. */
function reviewLine(proposal: Proposal): string {
  const r = proposal.review;
  if (!r) return "";
  const open = r.openFindings.length;
  const verdict = r.verdict === "passed" ? "Review passed" : `Review passed, with ${open} ${open === 1 ? "point" : "points"} of advice below the dashboard`;
  return `${verdict}; ${proposal.rounds} ${proposal.rounds === 1 ? "round" : "rounds"}, ${r.sendBacks} ${r.sendBacks === 1 ? "point" : "points"} sent back.`;
}

/** The status lines of the build that wrote the proposal, folded away. */
function FinishedBuild({ buildId }: { buildId: string }) {
  const build = useBuild(buildId);
  // a refusal the team never worked on (an off-list question) has no lines worth reading
  if (!build.data || build.data.status === "running" || build.data.events.length < 3) return null;
  return <BuildHistory build={build.data} />;
}

/** The team's questions with a reply box each; an empty box takes the default shown in it. */
function ClarificationPanel({
  clarification,
  onAnswer,
  onAssume,
  busy,
}: {
  clarification: ClarificationView;
  onAnswer: (answers: string[]) => void;
  onAssume: () => void;
  busy: boolean;
}) {
  const [answers, setAnswers] = useState<string[]>(() => clarification.questions.map(() => ""));
  return (
    <section aria-label="Questions before building">
      <Panel message="Before building, the team asks">
        <form
          className="space-y-6"
          onSubmit={(e) => {
            e.preventDefault();
            onAnswer(answers);
          }}
        >
          <p className="max-w-prose text-sm">{clarification.note}</p>
          {clarification.questions.map((q, i) => (
            <div key={q.question} className="max-w-prose space-y-2">
              <Label htmlFor={`answer-${i}`}>{q.question}</Label>
              <Input
                id={`answer-${i}`}
                value={answers[i] ?? ""}
                placeholder="Your answer, in one line"
                aria-describedby={`default-${i}`}
                onChange={(e) => setAnswers((a) => a.map((v, j) => (j === i ? e.target.value : v)))}
              />
              <p id={`default-${i}`} className="text-xs text-muted-foreground">
                Left empty, the team assumes: {q.default}
              </p>
            </div>
          ))}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={busy}>
              Build
            </Button>
            <Button type="button" variant="ghost" onClick={onAssume} disabled={busy}>
              Build with these assumptions
            </Button>
          </div>
        </form>
      </Panel>
    </section>
  );
}

export function NewDashboardPage() {
  // already a conversation, on `/new-dashboard` and on `/dashboards/:id/edit` alike: no Ask panel beside it (CAU-2225)
  useNoAskPanel();
  const { bank, key } = useBank();
  const { dashboardId } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const conversationId = params.get("c");
  const initial = params.get("q");
  const [question, setQuestion] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  const asked = useRef(false);

  const setup = useDashboardSetup();
  const editing = useDashboard(dashboardId);
  const who = useQuery({ queryKey: ["whoami"], queryFn: () => getJson<WhoAmI>("/api/whoami", key) });
  const convo = useQuery({
    queryKey: ["dashboard-conversation", key, conversationId],
    enabled: Boolean(conversationId),
    queryFn: () => api<ConversationView>("GET", `/api/dashboards/conversations/${encodeURIComponent(conversationId ?? "")}`, key),
    retry: false,
  });

  // the build this page started, until the conversation names it (a reload reads it from there)
  const [started, setStarted] = useState<string | null>(null);
  const build = useMutation({
    mutationFn: (body: { question?: string; answers?: string[]; assume?: boolean; makeDashboard?: boolean }) =>
      api<BuildStarted>("POST", "/api/dashboards/builds", key, { ...body, conversationId: conversationId ?? undefined, dashboardId }),
    onSuccess: (res) => {
      setStarted(res.buildId);
      setParams({ c: res.conversationId }, { replace: true });
      void queryClient.invalidateQueries({ queryKey: ["dashboard-conversation", key, res.conversationId] });
    },
  });
  const activeId = started ?? convo.data?.activeBuildId ?? null;
  const running = useBuild(activeId);
  const runningView = running.data && running.data.status === "running" ? running.data : null;
  const ended = running.data && running.data.status !== "running" ? running.data.status : null;
  // a build that ended: the conversation now holds its proposal, questions or refusal
  useEffect(() => {
    if (ended && activeId) {
      void queryClient.invalidateQueries({ queryKey: ["dashboard-conversation", key, conversationId] }).then(() => setStarted(null));
    }
  }, [ended, activeId, key, conversationId, queryClient]);
  const cancel = useMutation({
    mutationFn: () => api<unknown>("POST", `/api/dashboards/builds/${encodeURIComponent(activeId ?? "")}/cancel`, key),
    onSuccess: () => void running.refetch(),
  });
  const busy = build.isPending || Boolean(runningView);
  const keep = useMutation({
    mutationFn: () =>
      dashboardId
        ? api<DashboardView>("PUT", `/api/dashboards/${encodeURIComponent(dashboardId)}`, key, { conversationId })
        : api<DashboardView>("POST", "/api/dashboards", key, { conversationId }),
    onSuccess: (view) => {
      queryClient.setQueryData(["dashboard", key, view.dashboardId], view);
      void queryClient.invalidateQueries({ queryKey: ["dashboards", key] });
      navigate(`/dashboards/${view.dashboardId}`);
    },
  });

  const submit = (q: string) => {
    const text = q.trim();
    if (text.length < 2 || busy) return;
    build.mutate({ question: text });
    setQuestion("");
  };

  // a suggested question from My dashboards (?q=) is asked once on arrival
  useEffect(() => {
    if (initial && !conversationId && !asked.current) {
      asked.current = true;
      build.mutate({ question: initial });
    }
  }, [initial, conversationId, build]);

  const view = convo.data;
  // a chat answer (CAU-2210) is the conversation's last word: an earlier proposal waits behind it
  const answer = busy ? null : (view?.answer ?? null);
  const proposal = view?.answer ? null : (view?.proposal ?? null);
  const refusal = busy ? null : (view?.refusal ?? null);
  const clarification = busy ? null : (view?.clarification ?? null);
  const editTitle = editing.data?.title;
  const prepared = setup.data?.builder === "prepared";
  const replaying = setup.data?.builder === "replay";
  const noModel = setup.data && setup.data.builder === "agent" && !setup.data.modelConfigured;
  const readOnly = editing.data && editing.data.role !== "owner";

  const chips = !proposal && !dashboardId ? (setup.data?.suggestions ?? []) : refusal ? refusal.suggestions : [];
  const composer = !readOnly && !clarification && !busy && (
    <Panel message={dashboardId ? "What should change?" : proposal ? "What should change?" : "Your question"}>
      <div className="space-y-2">
        <Textarea
          ref={box}
          aria-label={dashboardId || proposal ? "What should change" : "Your question"}
          aria-describedby="composer-help"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              submit(question);
            }
          }}
          placeholder={
            dashboardId || proposal
              ? prepared
                ? "For example: show it by month instead, or one of the other prepared questions"
                : "For example: show it by month instead"
              : replaying && setup.data?.suggestions[0]
                ? `For example: ${setup.data.suggestions[0]}`
                : "For example: who is the fraud wave aimed at?"
          }
          rows={2}
        />
        <p id="composer-help" className="text-xs text-muted-foreground">
          Enter sends; Shift+Enter adds a line.
        </p>
        <div className="flex flex-wrap items-center gap-2">
          {chips.map((s) => (
            <Button
              key={s}
              variant="outline"
              size="sm"
              className="h-auto max-w-full whitespace-normal py-1 text-start"
              onClick={() => submit(s)}
              disabled={busy}
            >
              {s}
            </Button>
          ))}
          <span className="flex-1" />
          {dashboardId && (
            <Button variant="outline" asChild>
              <Link to={`/dashboards/${dashboardId}`}>Back without changing it</Link>
            </Button>
          )}
          <Button onClick={() => submit(question)} disabled={busy || question.trim().length < 2}>
            {busy ? "Working…" : dashboardId || proposal ? "Propose the change" : "Build"}
          </Button>
        </div>
      </div>
    </Panel>
  );

  return (
    <Page
      // Ask's own surface: a panel question here goes without a page context (CAU-2215)
      askContext={false}
      question={dashboardId ? `Change “${editTitle ?? "this dashboard"}”` : "Build a dashboard from a question"}
      lead={
        dashboardId
          ? "Say what to change. The builder starts from the dashboard as it is saved now; keeping the result saves a new version, and the earlier ones stay in its history."
          : prepared
            ? `Ask in plain words. The builder proposes tiles from ${bank.bankName}'s saved queries and runs them; keep the proposal to save it in My dashboards, or say what to change.`
            : "Ask a question about the book. One that a figure or a short table answers gets its answer here in the chat; for a bigger one, four agents build a dashboard and check each other's work, to keep in My dashboards."
      }
      asOf={proposal?.asOf}
      aside={
        who.data?.source === "databricks" && (
          <Badge variant="outline" className="max-w-full whitespace-normal text-start font-normal">
            {who.data.executionIdentity.startsWith("on behalf of") ? "Answers use your Databricks permissions" : "Answers use the app's Databricks permissions"}
          </Badge>
        )
      }
    >
      {editing.error && <ErrorState message={(editing.error as Error).message} />}
      {readOnly && <p className="text-sm text-muted-foreground">Only the owner can change this dashboard.</p>}
      {setup.error && <ErrorState message={(setup.error as Error).message} action={{ label: "Try again", onClick: () => void setup.refetch() }} />}
      {noModel && (
        <ErrorState message="No model is configured for this app, so the dashboard builder cannot run. Ask the app's administrator to set the model key." />
      )}
      {replaying && (
        <Alert role="note">
          <AlertTitle>Replaying recorded builds</AlertTitle>
          <AlertDescription>
            This demo replays the team's recorded builds turn by turn, with no model call; every query still runs over the data. Ask one of the recorded
            questions below.
          </AlertDescription>
        </Alert>
      )}

      {view && view.messages.length > 0 && (
        <Panel message="The conversation">
          <ol className="space-y-2">
            {view.messages.map((m) => (
              <li key={m.seq} className={`max-w-prose rounded-sm px-3 py-2 text-sm ${m.role === "user" ? "bg-muted" : "border"}`}>
                <span className="block text-xs text-muted-foreground">{m.role === "user" ? "You" : "Builder"}</span>
                {m.text}
              </li>
            ))}
          </ol>
        </Panel>
      )}

      {convo.isPending && conversationId && !busy && (
        <Panel message="Loading the conversation">
          <Loading />
        </Panel>
      )}
      {convo.error && (
        <ErrorState message={(convo.error as Error).message} action={{ label: "Start again", onClick: () => setParams({}, { replace: true }) }} />
      )}

      {build.isPending && (
        <Panel message="Starting the build">
          <Loading lines={2} />
        </Panel>
      )}
      {runningView && <BuildTimeline build={runningView} onCancel={() => cancel.mutate()} cancelling={cancel.isPending} />}
      {running.error && activeId && (
        <ErrorState message={(running.error as Error).message} action={{ label: "Try again", onClick: () => void running.refetch() }} />
      )}
      {build.error && (
        <ErrorState
          message={(build.error as Error).message}
          action={build.variables ? { label: "Try again", onClick: () => build.mutate(build.variables!) } : undefined}
        />
      )}
      {cancel.error && <ErrorState message={(cancel.error as Error).message} />}
      {ended === "failed" && !refusal && running.data?.error && <ErrorState message={running.data.error} />}
      {refusal && !busy && view?.lastBuildId && <FinishedBuild buildId={view.lastBuildId} />}
      {clarification && (
        <ClarificationPanel
          key={clarification.buildId ?? "questions"}
          clarification={clarification}
          busy={busy}
          onAnswer={(answers) => build.mutate({ answers })}
          onAssume={() => build.mutate({ assume: true })}
        />
      )}
      {keep.error && <ErrorState message={(keep.error as Error).message} />}

      {answer && !clarification && <ChatAnswerPanel view={answer} who={who.data} busy={busy} onMakeDashboard={() => build.mutate({ makeDashboard: true })} />}

      {proposal && !busy && !clarification && (
        <ProposalPanel
          proposal={proposal}
          editing={Boolean(dashboardId)}
          keeping={keep.isPending}
          onKeep={() => keep.mutate()}
          onChange={() => {
            box.current?.focus();
            box.current?.scrollIntoView({ block: "center" });
          }}
        />
      )}

      {composer}
    </Page>
  );
}
