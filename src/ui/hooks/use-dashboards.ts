/** The dashboard pages' shared reads (CAU-2163): the builder's setup, the reader's list, one dashboard, a running build (CAU-2184). */

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/dashboards";
import type { BuilderSetup, BuildView, DashboardListItem, DashboardView } from "@/types/dashboard-types";
import { useBank } from "./use-bank";

export function useDashboardSetup() {
  const { key } = useBank();
  return useQuery({ queryKey: ["dashboards-setup", key], queryFn: () => api<BuilderSetup>("GET", "/api/dashboards/setup", key), staleTime: 300_000 });
}

export function useDashboardList() {
  const { key } = useBank();
  return useQuery({ queryKey: ["dashboards", key], queryFn: () => api<DashboardListItem[]>("GET", "/api/dashboards", key) });
}

export function useDashboard(dashboardId: string | undefined) {
  const { key } = useBank();
  return useQuery({
    queryKey: ["dashboard", key, dashboardId],
    enabled: Boolean(dashboardId),
    queryFn: () => api<DashboardView>("GET", `/api/dashboards/${encodeURIComponent(dashboardId ?? "")}`, key),
    retry: false,
  });
}

/** How often a running build is polled: the Apps proxy cuts a request at 120 s, so a build is read, not awaited. */
export const BUILD_POLL_MS = 1_500;

/** A background build (CAU-2184), polled while it runs and left alone once it has ended. */
export function useBuild(buildId: string | null | undefined) {
  const { key } = useBank();
  return useQuery({
    queryKey: ["dashboard-build", key, buildId],
    enabled: Boolean(buildId),
    queryFn: () => api<BuildView>("GET", `/api/dashboards/builds/${encodeURIComponent(buildId ?? "")}`, key),
    refetchInterval: (query) => (query.state.data && query.state.data.status !== "running" ? false : BUILD_POLL_MS),
    retry: 2,
  });
}
