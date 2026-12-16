import { Link, Navigate, Route, Routes } from "react-router";
import {
  Alert,
  AlertDescription,
  AlertTitle,
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarInset,
  SidebarProvider,
  SidebarTrigger,
} from "@databricks/appkit-ui/react";
import { useQuery } from "@tanstack/react-query";
import { AskPanelButton, AskPanelDock } from "./components/ask-panel";
import { BrandLogo } from "./components/brand";
import { DeskCrumbs, DeskNav } from "./components/desk-nav";
import { useBank } from "./hooks/use-bank";
import { useFmt } from "./hooks/use-fmt";
import { getJson } from "./hooks/use-analytics-query";
import type { Health, WhoAmI } from "@/types/api-types";
import type { BankProfile } from "@/types/profile";

/**
 * The desk's frame: the sidebar with the bank's mark and navigation, the breadcrumb with the Ask panel's button,
 * the bank's routes, and the Ask panel beside them, all from the declaration its app folder passed in (`useBank().app`).
 */
export default function App() {
  const { bank, key, app } = useBank();
  const f = useFmt();
  const onDark = app.sidebarOnDark;
  const who = useQuery({ queryKey: ["whoami"], queryFn: () => getJson<WhoAmI>("/api/whoami", key) });
  const health = useQuery({ queryKey: ["health"], queryFn: () => getJson<Health>("/api/health", key), staleTime: Infinity });
  const pinned = health.data?.profile ?? null;
  // a server pinned to another bank: its profile (GET /api/profiles) names that bank in the warning
  const elsewhere = pinned !== null && pinned !== key;
  const served = useQuery({ queryKey: ["profiles"], queryFn: () => getJson<BankProfile[]>("/api/profiles", key), enabled: elsewhere });
  const mismatch = elsewhere ? { bankName: served.data?.find((p) => p.key === pinned)?.bankName ?? pinned } : null;
  return (
    <SidebarProvider>
      <Sidebar>
        <SidebarHeader className="px-4 pt-5">
          <Link to="/" className="rounded-sm" aria-label={`${bank.bankName} home`}>
            <BrandLogo onDark={onDark} />
          </Link>
        </SidebarHeader>
        <SidebarContent>
          <DeskNav nav={app.nav} onDark={onDark} />
        </SidebarContent>
        <SidebarFooter className={`space-y-1 px-4 pb-4 text-xs ${onDark ? "text-sidebar-muted" : "text-muted-foreground"}`}>
          {/* the signed-in name, never the address: on Databricks the forwarded user name is often the email */}
          {who.data && <div className={onDark ? "text-white" : "text-foreground"}>{who.data.user.split("@")[0]}</div>}
          <div>
            Synthetic data, {f.month(bank.window.from)} to {f.month(bank.window.to)}
          </div>
        </SidebarFooter>
      </Sidebar>
      <SidebarInset className="@container/page min-w-0">
        <div className="flex items-center gap-2 border-b px-4 py-2 text-sm text-muted-foreground">
          <SidebarTrigger />
          <DeskCrumbs nav={app.nav} bankName={bank.bankName} />
          <AskPanelButton />
        </div>
        {mismatch && (
          <Alert variant="destructive" className="m-4" role="alert">
            <AlertTitle>
              This build is {bank.bankName}; the server is pinned to {mismatch.bankName}
            </AlertTitle>
            <AlertDescription>
              Every figure on these pages comes from {mismatch.bankName}'s data. Start the matching server, or rebuild the client for {mismatch.bankName}.
            </AlertDescription>
          </Alert>
        )}
        <Routes>
          {app.routes.map((r) => (
            <Route key={r.path} path={r.path} element={r.element} />
          ))}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </SidebarInset>
      {/* Ask the book beside the page (CAU-2213): a docked strip in this row on a wide screen, a sheet on a narrower one */}
      <AskPanelDock />
    </SidebarProvider>
  );
}
