/**
 * A saved dashboard (CAU-2163): its tiles as the last run stored them, each with its SQL and as-of;
 * for the owner "Refresh now", "Email a summary" (the interpretation's schedule; Victor, 2026-10-19: daily, weekly on a
 * weekday or monthly on a day, a time in a time zone, recipients prefilled with the owner, Stop),
 * "Share" (named people of this app or everyone in it, read-only), "Edit" (back to the conversation)
 * and the version history. A viewer reads the same page without any of the owner's actions and
 * without anyone's address.
 */

import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert,
  AlertDescription,
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
  AlertTitle,
  Badge,
  Button,
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  Input,
  Label,
  RadioGroup,
  RadioGroupItem,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
  Textarea,
} from "@databricks/appkit-ui/react";
import { DashboardTiles } from "@/components/dashboard-tile";
import { Page } from "@/components/page";
import { Panel } from "@/components/panel";
import { EmptyState, ErrorState, Loading } from "@/components/states";
import { useBank } from "@/hooks/use-bank";
import { useDashboard, useDashboardSetup } from "@/hooks/use-dashboards";
import { useFmt } from "@/hooks/use-fmt";
import {
  api,
  browserZone,
  looksLikeAddress,
  parseAddresses,
  resolveZone,
  scheduleSentence,
  sharedWords,
  WEEKDAYS,
  zonedLabel,
  zoneName,
} from "@/lib/dashboards";
import type { DashboardView, Frequency, ScheduleInput, ScheduleView, VersionView } from "@/types/dashboard-types";

const STATUS_WORDS: Record<string, string> = {
  succeeded: "every tile ran",
  partial: "some tiles failed",
  failed: "every tile failed",
  running: "still running",
};

function useSetDashboard() {
  const { key } = useBank();
  const queryClient = useQueryClient();
  return (view: DashboardView) => {
    queryClient.setQueryData(["dashboard", key, view.dashboardId], view);
    void queryClient.invalidateQueries({ queryKey: ["dashboards", key] });
    void queryClient.invalidateQueries({ queryKey: ["dashboard-versions", key, view.dashboardId] });
  };
}

function ScheduleDialog({ d }: { d: DashboardView }) {
  const { key } = useBank();
  const f = useFmt();
  const setup = useDashboardSetup();
  const queryClient = useQueryClient();
  const current = d.schedule?.active ? d.schedule : null;
  const [open, setOpen] = useState(false);
  const [frequency, setFrequency] = useState<Frequency>(current?.frequency ?? "weekly");
  const [weekday, setWeekday] = useState(String(current?.weekday ?? 1));
  const [day, setDay] = useState(String(current?.dayOfMonth ?? 1));
  const [time, setTime] = useState(current?.timeOfDay ?? "07:00");
  const [zone, setZone] = useState(current ? zoneName(current.timezone) : "");
  const [recipients, setRecipients] = useState((current?.recipients ?? []).join("\n"));
  // the field shows a city; the schedule stores the IANA zone it names
  const typedZone = zone || zoneName(setup.data?.defaultTimezone ?? "UTC");
  const timezone = resolveZone(typedZone, setup.data?.timezones ?? []) ?? (typedZone === "UTC" ? "UTC" : null);
  const people = recipients.trim() ? parseAddresses(recipients) : setup.data?.me ? [setup.data.me] : [];
  const bad = people.find((p) => !looksLikeAddress(p));
  const input: ScheduleInput = {
    frequency,
    weekday: frequency === "weekly" ? Number(weekday) : null,
    dayOfMonth: frequency === "monthly" ? Number(day) : null,
    timeOfDay: time,
    timezone: timezone ?? "UTC",
    recipients: people,
  };
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["dashboard", key, d.dashboardId] });
  const save = useMutation({
    mutationFn: () => api<ScheduleView>("PUT", `/api/dashboards/${d.dashboardId}/schedule`, key, input),
    onSuccess: () => {
      refresh();
      void queryClient.invalidateQueries({ queryKey: ["dashboards", key] });
      setOpen(false);
    },
  });
  const stop = useMutation({
    mutationFn: () => api<{ ok: boolean }>("DELETE", `/api/dashboards/${d.dashboardId}/schedule`, key),
    onSuccess: () => {
      refresh();
      void queryClient.invalidateQueries({ queryKey: ["dashboards", key] });
      setOpen(false);
    },
  });
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (o && !recipients && setup.data?.me && !current) setRecipients(setup.data.me);
      }}
    >
      <DialogTrigger asChild>
        <Button variant="outline">Email a summary</Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Email a summary</DialogTitle>
          <DialogDescription>
            At each run the dashboard is refreshed, read and summarised, and the summary is mailed to the recipients with a link back here.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-6">
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">How often</legend>
            <RadioGroup value={frequency} onValueChange={(v) => setFrequency(v as Frequency)} className="flex flex-wrap gap-4">
              {(["daily", "weekly", "monthly"] as const).map((v) => (
                <div key={v} className="flex items-center gap-2">
                  <RadioGroupItem value={v} id={`freq-${v}`} />
                  <Label htmlFor={`freq-${v}`}>{{ daily: "Every day", weekly: "Every week", monthly: "Every month" }[v]}</Label>
                </div>
              ))}
            </RadioGroup>
          </fieldset>
          <div className="grid gap-4 sm:grid-cols-2">
            {frequency === "weekly" && (
              <div className="space-y-2">
                <Label htmlFor="weekday">On</Label>
                <Select value={weekday} onValueChange={setWeekday}>
                  <SelectTrigger id="weekday" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {WEEKDAYS.map((w, i) => (
                      <SelectItem key={w} value={String(i + 1)}>
                        {w}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}
            {frequency === "monthly" && (
              <div className="space-y-2">
                <Label htmlFor="day">On day</Label>
                <Input id="day" type="number" min={1} max={28} value={day} onChange={(e) => setDay(e.target.value)} />
                <p className="text-xs text-muted-foreground">1 to 28, so every month has the day.</p>
              </div>
            )}
            <div className="space-y-2">
              <Label htmlFor="time">At</Label>
              <Input id="time" type="time" step={60} value={time} onChange={(e) => setTime(e.target.value.slice(0, 5))} />
            </div>
          </div>
          <div className="space-y-2">
            <Label htmlFor="zone">Time zone</Label>
            <Input id="zone" list="dashboard-zones" value={typedZone} onChange={(e) => setZone(e.target.value)} />
            <datalist id="dashboard-zones">
              {setup.data?.timezones.map((z) => (
                <option key={z} value={zoneName(z)} />
              ))}
            </datalist>
            {timezone ? (
              <p className="text-xs text-muted-foreground">The bank's own city is filled in; type another city to change it.</p>
            ) : (
              <p className="text-sm text-destructive" role="alert">
                No time zone has that city: try a nearby large city.
              </p>
            )}
          </div>
          <div className="space-y-2">
            <Label htmlFor="recipients">Recipients</Label>
            <Textarea
              id="recipients"
              rows={3}
              value={recipients}
              onChange={(e) => setRecipients(e.target.value)}
              placeholder={setup.data?.me ?? "you@bank.example"}
            />
            <p className="text-xs text-muted-foreground">Your own address first; add others one per line or separated by commas, up to ten.</p>
          </div>
          <p className="text-sm">{scheduleSentence(input, f.locale)}.</p>
          {bad && (
            <p className="text-sm text-destructive" role="alert">
              Not an email address: {bad}
            </p>
          )}
          {save.error && <ErrorState message={(save.error as Error).message} />}
          {stop.error && <ErrorState message={(stop.error as Error).message} />}
        </div>
        <DialogFooter className="gap-2 sm:justify-between">
          {current ? (
            <Button variant="ghost" className="text-destructive" onClick={() => stop.mutate()} disabled={stop.isPending}>
              {stop.isPending ? "Stopping…" : "Stop the schedule"}
            </Button>
          ) : (
            <DialogClose asChild>
              <Button variant="outline">Cancel</Button>
            </DialogClose>
          )}
          <Button onClick={() => save.mutate()} disabled={save.isPending || Boolean(bad) || !timezone || people.length === 0 || !/^\d{2}:\d{2}$/.test(time)}>
            {save.isPending ? "Saving…" : current ? "Save the schedule" : "Schedule it"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function ShareDialog({ d }: { d: DashboardView }) {
  const { key } = useBank();
  const setDashboard = useSetDashboard();
  const [open, setOpen] = useState(false);
  const [everyone, setEveryone] = useState(Boolean(d.sharedWithEveryone));
  const [people, setPeople] = useState((d.sharedWith ?? []).join("\n"));
  const list = parseAddresses(people);
  const bad = list.find((p) => !looksLikeAddress(p));
  const save = useMutation({
    mutationFn: () => api<DashboardView>("PUT", `/api/dashboards/${d.dashboardId}/shares`, key, { people: list, everyone }),
    onSuccess: (view) => {
      setDashboard(view);
      setOpen(false);
    },
  });
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline">Share</Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Share this dashboard</DialogTitle>
          <DialogDescription>People you share with read the dashboard, its schedule and its last run in this app. Only you change it.</DialogDescription>
        </DialogHeader>
        <div className="space-y-6">
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="everyone">Everyone who can open this app</Label>
            <Switch id="everyone" checked={everyone} onCheckedChange={setEveryone} />
          </div>
          <div className="space-y-2">
            <Label htmlFor="people">Named people</Label>
            <Textarea id="people" rows={3} value={people} onChange={(e) => setPeople(e.target.value)} placeholder="name@company.example" />
            <p className="text-xs text-muted-foreground">
              Their sign-in address for this app, one per line or separated by commas. Empty and switched off: only you.
            </p>
          </div>
          {bad && (
            <p className="text-sm text-destructive" role="alert">
              Not an email address: {bad}
            </p>
          )}
          {save.error && <ErrorState message={(save.error as Error).message} />}
        </div>
        <DialogFooter className="gap-2">
          <DialogClose asChild>
            <Button variant="outline">Cancel</Button>
          </DialogClose>
          <Button onClick={() => save.mutate()} disabled={save.isPending || Boolean(bad)}>
            {save.isPending ? "Saving…" : "Save who can read it"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function Versions({ d, onDelete }: { d: DashboardView; onDelete?: () => void }) {
  const { key } = useBank();
  const f = useFmt();
  const setDashboard = useSetDashboard();
  const versions = useQuery({
    queryKey: ["dashboard-versions", key, d.dashboardId],
    queryFn: () => api<VersionView[]>("GET", `/api/dashboards/${d.dashboardId}/versions`, key),
  });
  const restore = useMutation({
    mutationFn: (version: number) => api<DashboardView>("POST", `/api/dashboards/${d.dashboardId}/versions/${version}/restore`, key),
    onSuccess: setDashboard,
  });
  return (
    <Panel message="Version history">
      {versions.isPending ? (
        <Loading lines={3} />
      ) : versions.error ? (
        <ErrorState message={(versions.error as Error).message} action={{ label: "Try again", onClick: () => void versions.refetch() }} />
      ) : !versions.data?.length ? (
        <EmptyState title="No versions" />
      ) : (
        <ol className="space-y-2">
          {versions.data.map((v) => (
            <li key={v.version} className="flex min-w-0 flex-wrap items-start justify-between gap-x-4 gap-y-1 border-border [&+&]:border-t [&+&]:pt-2">
              <div className="min-w-0 space-y-0.5">
                <p className="text-sm font-medium">
                  Version {f.int(v.version)}
                  {v.current ? " (shown)" : ""}: {v.title}
                </p>
                <p className="text-xs text-muted-foreground">
                  {zonedLabel(v.createdAt, browserZone(), f.locale)}, {v.writtenBy === "agent" ? "by the builder" : "by the owner"}, {f.int(v.tiles)} tiles
                  {v.note ? `. ${v.note}` : ""}
                </p>
              </div>
              {d.role === "owner" && !v.current && (
                <Button variant="outline" size="sm" onClick={() => restore.mutate(v.version)} disabled={restore.isPending}>
                  Restore
                </Button>
              )}
            </li>
          ))}
        </ol>
      )}
      {restore.error && <ErrorState message={(restore.error as Error).message} />}
      {onDelete && (
        <div className="border-t border-border pt-2">
          <AlertDialog>
            <AlertDialogTrigger asChild>
              <Button variant="ghost" size="sm" className="px-0 text-destructive">
                Delete this dashboard
              </Button>
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Delete “{d.title}”?</AlertDialogTitle>
                <AlertDialogDescription>It leaves My dashboards for you and everyone it is shared with, and its schedule stops.</AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Keep it</AlertDialogCancel>
                <AlertDialogAction className="bg-destructive text-destructive-foreground hover:bg-destructive/90" onClick={onDelete}>
                  Delete
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </div>
      )}
    </Panel>
  );
}

function RunAndSchedule({ d }: { d: DashboardView }) {
  const f = useFmt();
  const setup = useDashboardSetup();
  const run = d.lastRun;
  const s = d.schedule?.active ? d.schedule : null;
  const failed = run?.results.filter((r) => !r.ok).length ?? 0;
  return (
    <section aria-label="Last run, schedule and sharing" className="grid gap-6 @5xl/page:grid-cols-3">
      <div className="rule min-w-0 space-y-1 pt-3 text-sm">
        <p className="text-xs text-muted-foreground">Last refreshed</p>
        {run ? (
          <>
            <p className="font-medium">{zonedLabel(run.finishedAt ?? run.startedAt, browserZone(), f.locale)}, your time</p>
            <p className="text-xs text-muted-foreground">
              Data as of {f.month(run.asOf, "long")}; {STATUS_WORDS[run.status] ?? run.status}
              {failed > 0 ? ` (${f.int(failed)} of ${f.int(run.results.length)})` : ""}. Version {f.int(d.currentVersion)}.
            </p>
          </>
        ) : (
          <p className="font-medium">Never: {d.role === "owner" ? "Refresh now runs every tile" : "the owner has not run it yet"}</p>
        )}
      </div>
      <div className="rule min-w-0 space-y-1 pt-3 text-sm">
        <p className="text-xs text-muted-foreground">Emailed summary</p>
        {s ? (
          <>
            <p className="font-medium">
              Next run {zonedLabel(s.nextRunAt, s.timezone, f.locale)}, {zoneName(s.timezone)} time
            </p>
            <p className="text-xs text-muted-foreground">
              {scheduleSentence(s, f.locale)}
              {s.recipients ? `; to ${s.recipients.length === 1 && s.recipients[0] === setup.data?.me ? "you" : s.recipients.join(", ")}` : ""}.{" "}
              {s.lastRunAt ? `Last run ${zonedLabel(s.lastRunAt, s.timezone, f.locale)}.` : "Not run yet."}{" "}
              {run?.interpretation ? (
                <a href="#interpretation" className="underline underline-offset-4">
                  Read the last interpretation
                </a>
              ) : (
                "The first run writes the interpretation and mails it."
              )}
            </p>
          </>
        ) : (
          <p className="font-medium">Not scheduled</p>
        )}
      </div>
      <div className="rule min-w-0 space-y-1 pt-3 text-sm">
        <p className="text-xs text-muted-foreground">{d.role === "owner" ? "Shared with" : "Owner"}</p>
        <p className="font-medium">{d.role === "owner" ? sharedWords(d.sharedWith ?? [], Boolean(d.sharedWithEveryone)) : d.ownerName}</p>
        <p className="text-xs text-muted-foreground">
          {d.role === "owner" ? "Readers see the last run; only you change it." : "Read-only: only the owner changes it."}
        </p>
      </div>
    </section>
  );
}

export function DashboardPage() {
  const { dashboardId } = useParams();
  const { key } = useBank();
  const f = useFmt();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const setDashboard = useSetDashboard();
  const q = useDashboard(dashboardId);
  const refresh = useMutation({
    mutationFn: () => api<DashboardView>("POST", `/api/dashboards/${dashboardId}/refresh`, key),
    onSuccess: setDashboard,
  });
  const remove = useMutation({
    mutationFn: () => api<{ ok: boolean }>("DELETE", `/api/dashboards/${dashboardId}`, key),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["dashboards", key] });
      navigate("/dashboards");
    },
  });

  if (q.isPending) {
    return (
      <Page question="Loading the dashboard" askContext={false}>
        <Loading />
      </Page>
    );
  }
  if (q.error || !q.data) {
    return (
      <Page question="This dashboard could not be opened" askContext={false}>
        <ErrorState
          message={
            (q.error as Error | null)?.message === "No such dashboard"
              ? "There is no such dashboard, or it is not shared with you."
              : ((q.error as Error | null)?.message ?? "Unknown error")
          }
          action={{ label: "Try again", onClick: () => void q.refetch() }}
        />
        <p className="text-sm">
          <Link to="/dashboards" className="underline underline-offset-4">
            Back to My dashboards
          </Link>
        </p>
      </Page>
    );
  }
  const d = q.data;
  const owner = d.role === "owner";
  const run = d.lastRun;
  return (
    <Page
      question={d.title}
      lead={owner ? `Your question: “${d.question}”` : `Shared with you by ${d.ownerName}, read-only. The question: “${d.question}”`}
      asOf={run?.asOf}
    >
      {owner ? (
        <div className="flex flex-wrap gap-2" role="toolbar" aria-label="Dashboard actions">
          <Button onClick={() => refresh.mutate()} disabled={refresh.isPending}>
            {refresh.isPending ? "Refreshing…" : "Refresh now"}
          </Button>
          <ScheduleDialog key={`${d.schedule?.nextRunAt ?? "none"}`} d={d} />
          <ShareDialog key={`${(d.sharedWith ?? []).join(",")}:${d.sharedWithEveryone}`} d={d} />
          <Button variant="outline" asChild>
            <Link to={`/dashboards/${d.dashboardId}/edit`}>Edit</Link>
          </Button>
        </div>
      ) : (
        <Badge variant="outline" className="font-normal">
          Read-only
        </Badge>
      )}
      <RunAndSchedule d={d} />
      {refresh.error && <ErrorState message={(refresh.error as Error).message} />}
      {run && run.status !== "succeeded" && run.error && (
        <Alert variant="destructive" role="alert">
          <AlertTitle>The last run was not complete</AlertTitle>
          <AlertDescription>{run.error}; each failed tile shows its error below.</AlertDescription>
        </Alert>
      )}
      {d.spec.builtBy.questionReading && (
        <p className="max-w-prose text-sm text-muted-foreground">
          {d.spec.builtBy.model ? "Built by the dashboard team; check each tile's SQL before acting on it. " : "Prepared from the bank's saved queries. "}
          {d.spec.builtBy.questionReading}
        </p>
      )}
      <DashboardTiles tiles={d.spec.tiles} layout={d.spec.layout} results={run?.results ?? []} asOf={run?.asOf ?? null} />
      {run?.interpretation && (
        <Panel
          message="The last interpretation"
          subject={`${run.interpretationAuthoredBy ? `Written by ${run.interpretationAuthoredBy} f` : "F"}or the run of ${f.month(run.asOf, "long")}`}
        >
          <p id="interpretation" className="max-w-prose whitespace-pre-line text-sm">
            {run.interpretation}
          </p>
        </Panel>
      )}
      <Versions d={d} onDelete={owner ? () => remove.mutate() : undefined} />
      {remove.error && <ErrorState message={(remove.error as Error).message} />}
    </Page>
  );
}
