import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Badge, Button, Textarea } from "@databricks/appkit-ui/react";
import { Page } from "@/components/page";
import { Panel } from "@/components/panel";
import { RowsTable } from "@/components/rows-table";
import { EmptyState, ErrorState, Loading } from "@/components/states";
import { getJson, postJson } from "@/hooks/use-analytics-query";
import { useNoAskPanel } from "@/hooks/use-ask-panel";
import { useBank } from "@/hooks/use-bank";
import { useFmt } from "@/hooks/use-fmt";
import type { GenieAnswer, Health, WhoAmI } from "@/types/api-types";

export function AskPage() {
  // the page is Ask itself: no panel beside it (CAU-2225)
  useNoAskPanel();
  const { bank, key } = useBank();
  const [question, setQuestion] = useState("");
  const [history, setHistory] = useState<GenieAnswer[]>([]);
  const f = useFmt();
  const who = useQuery({ queryKey: ["whoami"], queryFn: () => getJson<WhoAmI>("/api/whoami", key) });
  const health = useQuery({ queryKey: ["health"], queryFn: () => getJson<Health>("/api/health", key), staleTime: Infinity });
  const suggestions = useQuery({ queryKey: ["genie-suggestions", key], queryFn: () => getJson<{ suggestions: string[] }>("/api/genie/suggestions", key) });
  const ask = useMutation({
    mutationFn: (q: string) => postJson<GenieAnswer>("/api/genie/ask", { question: q }, key),
    onSuccess: (a) => setHistory((h) => [a, ...h]),
  });
  const submit = (q: string) => {
    if (q.trim().length < 2) return;
    ask.mutate(q.trim());
    setQuestion("");
  };

  return (
    <Page
      // Ask's own surface: a panel question here goes without a page context (CAU-2215)
      askContext={false}
      question={`Ask the ${bank.bankName} book`}
      lead={`A question in plain words, the SQL it became, and the rows. The tables in scope are the bank's customers, accounts, balances, transactions, loans, policies, fraud cases, rates and regions, with data to ${f.month(bank.window.to, "long")}.`}
      aside={
        // who the queries run as, never the viewer's address: on Databricks the user's own permissions (on behalf of) or the app's
        who.data?.source === "databricks" && (
          <Badge variant="outline" className="font-normal">
            {who.data.executionIdentity.startsWith("on behalf of") ? "Answers use your Databricks permissions" : "Answers use the app's Databricks permissions"}
          </Badge>
        )
      }
    >
      <Panel
        message="Your question"
        subject={
          health.data?.model.provider === "none"
            ? "Enter sends; Shift+Enter adds a line. No model is configured, so only the scripted questions below answer."
            : "Enter sends"
        }
      >
        <div className="space-y-4">
          <Textarea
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
          <div className="flex flex-wrap items-center gap-2">
            {suggestions.data?.suggestions.map((s) => (
              <Button key={s} variant="outline" size="sm" className="h-auto max-w-full whitespace-normal py-1.5 text-start" onClick={() => submit(s)}>
                {s}
              </Button>
            ))}
            <span className="flex-1" />
            <Button onClick={() => submit(question)} disabled={ask.isPending || question.trim().length < 2}>
              {ask.isPending ? "Asking…" : "Ask"}
            </Button>
          </div>
          {ask.error && (
            <ErrorState
              message={(ask.error as Error).message}
              action={ask.variables ? { label: "Ask again", onClick: () => ask.mutate(ask.variables!) } : undefined}
            />
          )}
        </div>
      </Panel>

      {ask.isPending && (
        <Panel message="Working on it" subject={ask.variables ?? ""}>
          <Loading />
        </Panel>
      )}

      {history.map((a, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: answers are appended in order and never reordered or removed
        <Panel key={i} message={a.summary} subject={`${a.question}; data to ${f.month(bank.window.to)}`}>
          <div className="space-y-4">
            {/* a question the prepared list does not hold, without a model: the summary says so in one line */}
            {(a.provider !== "curated-local" || a.sql) && (
              <p className="text-xs text-muted-foreground">
                {a.provider === "curated-local"
                  ? `Answered from the curated question list${a.matchedQuestion ? ` as "${a.matchedQuestion}"` : ""}; the SQL below is what ran.`
                  : "SQL and summary written by the model; the rows are what the query returned. Verify before acting on it."}
              </p>
            )}
            {a.note && <p className="max-w-prose text-sm">How the question was read: {a.note}</p>}
            {a.sql ? (
              <div className="space-y-1">
                <p className="text-xs text-muted-foreground">SQL that ran</p>
                <pre className="overflow-x-auto rounded bg-muted p-3 text-xs">{a.sql}</pre>
              </div>
            ) : (
              a.provider !== "curated-local" && <p className="text-xs text-muted-foreground">No query ran: the question could not be turned into one.</p>
            )}
            {a.rows.length > 0 ? (
              <RowsTable rows={a.rows} limit={30} />
            ) : a.suggestions.length > 0 ? (
              <div className="space-y-2">
                <p className="text-sm">Try one of these instead:</p>
                <div className="flex flex-wrap gap-2">
                  {a.suggestions.map((s) => (
                    <Button key={s} variant="outline" size="sm" className="h-auto max-w-full whitespace-normal py-1.5 text-start" onClick={() => submit(s)}>
                      {s}
                    </Button>
                  ))}
                </div>
              </div>
            ) : (
              <EmptyState title="The query returned no rows" hint="Try a wider question or a different month." />
            )}
          </div>
        </Panel>
      ))}
    </Page>
  );
}
