import { Badge } from "@databricks/appkit-ui/react";
import type { Finding } from "@/types/api-types";

const TEXT: Record<Finding["severity"], string> = { act: "Act", watch: "Watch", info: "Note" };

/**
 * Act is red, watch is amber, a note is plain; a stale thread's severity is plain too, so it never reads
 * as a call to act; a thread its agent resolved says "Resolved" instead of a severity (CAU-2195).
 */
export function SeverityBadge({
  severity,
  stale = false,
  resolved = false,
  raised,
}: {
  severity: Finding["severity"];
  stale?: boolean;
  resolved?: boolean;
  /** The month the stale thread was raised ("Apr 2026"): its badge reads "Act in Apr 2026", never a bare "Act". */
  raised?: string;
}) {
  if (resolved)
    return (
      <Badge variant="secondary" className="shrink-0">
        Resolved
      </Badge>
    );
  if (stale)
    return (
      <Badge variant="outline" className="shrink-0 text-muted-foreground">
        {raised ? `${TEXT[severity]} in ${raised}` : TEXT[severity]}
      </Badge>
    );
  if (severity === "act")
    return (
      <Badge variant="destructive" className="shrink-0">
        {TEXT.act}
      </Badge>
    );
  if (severity === "watch") return <Badge className="shrink-0 bg-[var(--warning)] text-[var(--warning-foreground)]">{TEXT.watch}</Badge>;
  return (
    <Badge variant="outline" className="shrink-0">
      {TEXT.info}
    </Badge>
  );
}
