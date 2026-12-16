/**
 * Page frame: the question the page answers, a lead sentence, the month it is as of, then the panels. The question and
 * the month are the page's line of the Ask panel's context (CAU-2215).
 */

import type { ReactNode } from "react";
import { useFmt } from "@/hooks/use-fmt";
import { usePublishPage } from "@/hooks/use-page-context";

interface PageProps {
  question: string;
  lead?: string;
  /** Month the figures are as of; defaults to the end of the data window. */
  asOf?: string;
  children: ReactNode;
  aside?: ReactNode;
  /** Whether a question asked from the Ask panel goes with this page as its context (CAU-2215); off where the page is Ask's own. */
  askContext?: boolean;
}

export function Page({ question, lead, asOf, children, aside, askContext = true }: PageProps) {
  const f = useFmt();
  const month = asOf ?? f.bank.window.to;
  usePublishPage(question, month, askContext);
  return (
    <div className="mx-auto w-full max-w-6xl space-y-8 p-6">
      <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0 space-y-1">
          <h1 className="max-w-[36ch] text-2xl font-semibold tracking-tight">{question}</h1>
          {lead && <p className="max-w-prose text-sm text-muted-foreground">{lead}</p>}
          <p className="text-xs text-muted-foreground">Figures as of {f.month(month, "long")}, synthetic data</p>
        </div>
        {aside && <div className="shrink-0">{aside}</div>}
      </header>
      <div className="min-w-0 space-y-6">{children}</div>
    </div>
  );
}
