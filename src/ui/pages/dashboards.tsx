/**
 * "Mine" (CAU-2163): the user's own dashboards and those shared with them. Each bank's folder adds
 * the `MINE` group to its navigation and `DASHBOARD_ROUTES` to its routes (`bank.tsx`), so every app
 * get the same pages in their own identity; the suggested questions are the bank's own, served by
 * /api/dashboards/setup from its folder's `dashboards.py`.
 */

import { Link, useNavigate } from "react-router";
import { Badge, Button } from "@databricks/appkit-ui/react";
import { LayoutDashboard, MessageSquarePlus } from "lucide-react";
import type { BankRoute } from "@/bank";
import { Page } from "@/components/page";
import { Panel } from "@/components/panel";
import { ErrorState, Loading } from "@/components/states";
import { useBank } from "@/hooks/use-bank";
import { useFmt } from "@/hooks/use-fmt";
import { useDashboardList, useDashboardSetup } from "@/hooks/use-dashboards";
import { browserZone, sharedWords, zonedLabel } from "@/lib/dashboards";
import type { NavGroup } from "@/nav";
import { TileFigure } from "@/pages/home";
import type { DashboardListItem } from "@/types/dashboard-types";
import { DashboardPage } from "./dashboard";
import { NewDashboardPage } from "./new-dashboard";

/** The landing tile's figure: how many dashboards the reader has, and how many run on a schedule. */
function MyDashboardsTile() {
  const f = useFmt();
  const list = useDashboardList();
  if (list.isPending) return <TileFigure slot={{ state: "loading" }} />;
  if (list.error) return <TileFigure slot={{ state: "error", message: (list.error as Error).message }} />;
  const all = list.data ?? [];
  if (all.length === 0) return <TileFigure slot={{ state: "static", text: "None yet: start from a suggested question" }} />;
  const scheduled = all.filter((d) => d.scheduleActive).length;
  return (
    <TileFigure
      slot={{
        state: "ready",
        figure: { value: f.int(all.length), label: `${all.length === 1 ? "dashboard" : "dashboards"}, ${f.int(scheduled)} on a schedule` },
      }}
    />
  );
}

function NewDashboardTile() {
  return <TileFigure slot={{ state: "static", text: "A question in plain words becomes tiles over the bank's saved queries" }} />;
}

export const MINE: NavGroup = {
  label: "Mine",
  items: [
    {
      to: "/dashboards",
      label: "My dashboards",
      icon: LayoutDashboard,
      blurb: "Dashboards you built from a question, and those colleagues shared with you.",
      tile: MyDashboardsTile,
    },
    {
      to: "/new-dashboard",
      label: "New dashboard",
      icon: MessageSquarePlus,
      blurb: "Ask a question, see the proposed tiles run, then keep them or say what to change.",
      tile: NewDashboardTile,
    },
  ],
};

export const DASHBOARD_ROUTES: BankRoute[] = [
  { path: "/dashboards", element: <MyDashboardsPage /> },
  { path: "/new-dashboard", element: <NewDashboardPage /> },
  { path: "/dashboards/:dashboardId", element: <DashboardPage /> },
  { path: "/dashboards/:dashboardId/edit", element: <NewDashboardPage /> },
];

/** Three questions to start from, each opening the conversation with it. */
export function SuggestedQuestions({ suggestions }: { suggestions: string[] }) {
  const navigate = useNavigate();
  return (
    <ul className="grid grid-cols-1 gap-3 @3xl/page:grid-cols-3">
      {suggestions.map((q) => (
        <li key={q} className="min-w-0">
          <Button
            variant="outline"
            className="h-auto w-full max-w-full justify-start whitespace-normal py-2 text-start"
            onClick={() => navigate(`/new-dashboard?q=${encodeURIComponent(q)}`)}
          >
            {q}
          </Button>
        </li>
      ))}
    </ul>
  );
}

function DashboardRow({ d }: { d: DashboardListItem }) {
  const f = useFmt();
  const zone = browserZone();
  return (
    <li className="min-w-0 space-y-2 border-border py-4 first:pt-0 [&+&]:border-t">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <Link to={`/dashboards/${d.dashboardId}`} className="max-w-[60ch] text-base font-semibold leading-snug underline-offset-4 hover:underline">
          {d.title}
        </Link>
        {d.role === "viewer" && (
          <Badge variant="outline" className="font-normal">
            Shared by {d.ownerName}, read-only
          </Badge>
        )}
      </div>
      <p className="max-w-prose text-sm text-muted-foreground">“{d.question}”</p>
      <dl className="grid gap-x-6 gap-y-1 text-xs sm:grid-cols-3">
        <div className="min-w-0">
          <dt className="text-muted-foreground">Last run</dt>
          <dd>{d.lastRunAt ? `${zonedLabel(d.lastRunAt, zone, f.locale)}, your time` : "Not run yet"}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-muted-foreground">Schedule</dt>
          <dd>{d.scheduleActive && d.nextRunAt ? `Next run ${zonedLabel(d.nextRunAt, zone, f.locale)}, your time` : "Not scheduled"}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-muted-foreground">{d.role === "owner" ? "Shared with" : "Owner"}</dt>
          <dd>{d.role === "owner" ? sharedWords(d.sharedWith, d.sharedWithEveryone) : d.ownerName}</dd>
        </div>
      </dl>
    </li>
  );
}

export function MyDashboardsPage() {
  const { bank } = useBank();
  const list = useDashboardList();
  const setup = useDashboardSetup();
  const mine = (list.data ?? []).filter((d) => d.role === "owner");
  const shared = (list.data ?? []).filter((d) => d.role === "viewer");
  return (
    <Page
      // Ask's own surface: a panel question here goes without a page context (CAU-2215)
      askContext={false}
      question="My dashboards"
      lead={`Dashboards you built from a question over ${bank.bankName}'s book, and the ones colleagues shared with you. Each keeps its SQL, its last run and its schedule.`}
      aside={
        <Button asChild>
          <Link to="/new-dashboard">New dashboard</Link>
        </Button>
      }
    >
      {list.isPending ? (
        <Panel message="Your dashboards">
          <Loading />
        </Panel>
      ) : list.error ? (
        <ErrorState message={(list.error as Error).message} action={{ label: "Try again", onClick: () => void list.refetch() }} />
      ) : (
        <>
          {mine.length === 0 ? (
            <Panel message="You have no dashboards yet">
              <div className="space-y-4">
                <p className="max-w-prose text-sm text-muted-foreground">
                  Pick one of these, or ask your own on the next page. The builder proposes tiles from the bank's saved queries and runs them before you keep
                  anything.
                </p>
                {setup.data ? (
                  <SuggestedQuestions suggestions={setup.data.suggestions} />
                ) : setup.error ? (
                  <ErrorState message={(setup.error as Error).message} />
                ) : (
                  <Loading lines={2} />
                )}
              </div>
            </Panel>
          ) : (
            <Panel message="Your dashboards">
              <ul>
                {mine.map((d) => (
                  <DashboardRow key={d.dashboardId} d={d} />
                ))}
              </ul>
            </Panel>
          )}
          {shared.length > 0 && (
            <Panel
              message={`${shared.length === 1 ? "One dashboard" : `${shared.length} dashboards`} shared with you`}
              subject="Read-only: only the owner changes them"
            >
              <ul>
                {shared.map((d) => (
                  <DashboardRow key={d.dashboardId} d={d} />
                ))}
              </ul>
            </Panel>
          )}
        </>
      )}
    </Page>
  );
}
