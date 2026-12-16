/** The states every data view must handle, as AppKit primitives: loading, error with a live action, empty. */

import { Alert, AlertDescription, AlertTitle, Button, Empty, EmptyDescription, EmptyHeader, EmptyTitle, Skeleton } from "@databricks/appkit-ui/react";
import type { ReactNode } from "react";

export function Loading({ lines = 4 }: { lines?: number }) {
  return (
    <div className="space-y-2" role="status" aria-busy="true" aria-label="Loading">
      {Array.from({ length: lines }, (_, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: placeholder lines have no identity and are never reordered
        <Skeleton key={i} className="h-4" style={{ width: `${90 - i * 12}%` }} />
      ))}
    </div>
  );
}

export function ErrorState({ message, action }: { message: string; action?: { label: string; onClick: () => void } }) {
  return (
    <Alert variant="destructive" role="alert">
      <AlertTitle>This view could not load</AlertTitle>
      <AlertDescription>
        <span>{message}</span>
        {action && (
          <Button variant="outline" size="sm" className="mt-2" onClick={action.onClick}>
            {action.label}
          </Button>
        )}
      </AlertDescription>
    </Alert>
  );
}

export function EmptyState({ title, hint }: { title: string; hint?: string }) {
  return (
    <Empty className="py-6">
      <EmptyHeader>
        <EmptyTitle className="text-sm">{title}</EmptyTitle>
        {hint && <EmptyDescription>{hint}</EmptyDescription>}
      </EmptyHeader>
    </Empty>
  );
}

interface QueryViewProps<T> {
  data: T[] | null;
  loading: boolean;
  error: string | null;
  empty?: string;
  emptyHint?: string;
  refetch?: () => void;
  children: (rows: T[]) => ReactNode;
}

/** Wraps a query result: loading, error and empty are handled once, here. */
export function QueryView<T>({ data, loading, error, empty = "Nothing to show for this view", emptyHint, refetch, children }: QueryViewProps<T>) {
  if (loading) return <Loading />;
  if (error) return <ErrorState message={error} action={refetch ? { label: "Try again", onClick: refetch } : undefined} />;
  if (!data || data.length === 0) return <EmptyState title={empty} hint={emptyHint} />;
  return <>{children(data)}</>;
}
