/**
 * Same name, signature and return shape as `useAnalyticsQuery` from @databricks/appkit-ui, and
 * the same endpoint path. On Databricks replace this import with the AppKit one; nothing else
 * in the pages changes. The x-bank-profile header is a local convenience for one API serving
 * every bank; a pinned server (BANK_PROFILE) ignores it.
 */

import { useQuery } from "@tanstack/react-query";
import type { QueryResponse, Row } from "@/types/api-types";
import { useBank } from "./use-bank";

export interface UseAnalyticsQueryResult<T> {
  data: T[] | null;
  loading: boolean;
  error: string | null;
  refetch: () => void;
}

export async function postJson<T>(url: string, body: unknown, profile: string): Promise<T> {
  const res = await fetch(url, {
    method: "POST",
    headers: { "content-type": "application/json", "x-bank-profile": profile },
    body: JSON.stringify(body),
  });
  const json = (await res.json()) as T & { error?: string };
  if (!res.ok) throw new Error(json.error ?? `${res.status} ${res.statusText}`);
  return json;
}

export async function getJson<T>(url: string, profile: string): Promise<T> {
  const res = await fetch(url, { headers: { "x-bank-profile": profile } });
  const json = (await res.json()) as T & { error?: string };
  if (!res.ok) throw new Error(json.error ?? `${res.status} ${res.statusText}`);
  return json;
}

export function useAnalyticsQuery<T extends Row = Row>(
  queryKey: string,
  parameters: Record<string, unknown> | null = null,
  options: { enabled?: boolean } = {},
): UseAnalyticsQueryResult<T> {
  const { key: profile } = useBank();
  const q = useQuery({
    queryKey: ["analytics", profile, queryKey, parameters],
    enabled: options.enabled ?? true,
    queryFn: () => postJson<QueryResponse>(`/api/analytics/query/${encodeURIComponent(queryKey)}`, { parameters: parameters ?? {} }, profile),
  });
  return {
    data: (q.data?.rows as T[] | undefined) ?? null,
    loading: q.isPending && (options.enabled ?? true),
    error: q.error ? (q.error as Error).message : null,
    refetch: () => void q.refetch(),
  };
}
