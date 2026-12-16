/**
 * A panel is one surface on the page. The heading states what the numbers say; the subject names
 * measure, unit and period; the footer names the saved query every figure came from. A panel with a
 * saved query is part of the page's context for the Ask panel (CAU-2215) and offers "Ask about this".
 */

import { Button, Card, CardContent, CardHeader } from "@databricks/appkit-ui/react";
import { MessageSquareText } from "lucide-react";
import type { ReactNode } from "react";
import { useOptionalAskPanel } from "@/hooks/use-ask-panel";
import { usePublishPanel } from "@/hooks/use-page-context";

interface PanelProps {
  message: string;
  subject?: string;
  source?: string;
  children: ReactNode;
  className?: string;
  actions?: ReactNode;
  /**
   * "Ask about this" on a panel with a source; off where its message is a label, not a finding (a search box's match
   * count, "Recent activity", a list of cases or events): "What explains “Loans”?" is no question.
   */
  askable?: boolean;
}

export function Panel({ message, subject, source, children, className, actions, askable = true }: PanelProps) {
  usePublishPanel(message, subject, source);
  const panel = useOptionalAskPanel();
  // not on a page that asked for no Ask panel (CAU-2225): there is no panel to ask in
  const askAbout = panel && !panel.absent && source && askable ? panel.askAbout : null;
  return (
    <Card className={`min-w-0 gap-4 py-4 shadow-none ${className ?? ""}`}>
      <CardHeader className="space-y-1 px-4">
        {(subject || askAbout) && (
          // the subject line carries "Ask about this" on its right, so the headline keeps its measure and the action
          // never wraps under it
          <div className="flex items-start justify-between gap-4">
            <p className="min-w-0 text-xs text-muted-foreground">{subject}</p>
            {askAbout && (
              <Button
                variant="ghost"
                size="sm"
                className="-my-1 h-6 shrink-0 px-2 text-xs text-muted-foreground"
                onClick={() => askAbout(message)}
                // the visible words first, then which panel: the name a screen reader and a test go by
                aria-label={`Ask about this: ${message}`}
              >
                <MessageSquareText aria-hidden />
                Ask about this
              </Button>
            )}
          </div>
        )}
        <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
          <h2 className="max-w-[60ch] text-base font-semibold leading-snug">{message}</h2>
          {actions}
        </div>
      </CardHeader>
      <CardContent className="min-w-0 px-4">{children}</CardContent>
      {source && (
        <p className="px-4 text-xs text-muted-foreground">
          Query <span className="font-mono">{source}</span>
        </p>
      )}
    </Card>
  );
}
