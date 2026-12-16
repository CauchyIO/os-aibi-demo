/**
 * The page the user is looking at, as the context of the Ask panel's questions (CAU-2215; Victor, 2026-10-20: "the
 * entire current page is a context"). One registry in the shell: `Page` publishes its question and as-of month,
 * every `Panel` with a `source` its message, subject and saved query, so no page hand-writes a list. The title is the
 * navigation entry when the route is that entry (prefixed by its group where an earlier group has an entry of the same
 * name: "Deposits and margin (Objectives)"), else the page's question (a customer's name, a dashboard's title), else the
 * entry the route is under. `read()` gives the context at the moment a question is sent, clipped to the server's caps
 * (`PAGE_CONTEXT_CAPS`); a route with no title has none, and so has a page that opts out (the Ask page, the dashboards
 * builder and list: the context would be the panel's own surface).
 */

import { createContext, type ReactNode, useCallback, useContext, useEffect, useId, useMemo, useRef, useState } from "react";
import { useLocation } from "react-router";
import { matchNav, type NavGroup } from "@/nav";
import { PAGE_CONTEXT_CAPS as CAPS, type PageContext, type PagePanel } from "@/types/api-types";
import { useBank } from "./use-bank";

interface PageInfo {
  question?: string;
  asOf?: string;
  /** The page asks for no context (`<Page askContext={false}>`). */
  none?: boolean;
}

interface PageContextValue {
  /** The route the context is about. */
  path: string;
  /** What the chip names: the navigation entry's label, else the page's question; null where there is no context. */
  title: string | null;
  /** The context as it stands now, or null. */
  read: () => PageContext | null;
  publishPage: (id: string, info: PageInfo | null) => void;
  publishPanel: (id: string, panel: PagePanel | null) => void;
}

const PageContextContext = createContext<PageContextValue | null>(null);

const SOURCE = /^[a-z][a-z0-9_]*$/;
// the characters the server takes in a path; anything else (none of today's routes) is replaced, never refused
const PATH_UNSAFE = /[^A-Za-z0-9_./:%-]/g;
const MONTH = /^\d{4}-\d{2}$/;

/** A field cut to its cap, with an ellipsis where it was cut. */
function clip(text: string, cap: number): string {
  const t = text.replace(/\s+/g, " ").trim();
  return t.length > cap ? `${t.slice(0, cap - 1)}…` : t;
}

/** The context the server takes: the fields clipped to its caps, panels it would refuse left out. */
export function pageContext(path: string, title: string, page: PageInfo | null, panels: PagePanel[]): PageContext {
  const kept = panels
    .filter((p) => SOURCE.test(p.source) && p.source.length <= CAPS.source && p.message.trim().length > 0)
    .slice(0, CAPS.panels)
    .map((p) => ({ message: clip(p.message, CAPS.message), ...(p.subject?.trim() ? { subject: clip(p.subject, CAPS.subject) } : {}), source: p.source }));
  return {
    path: path.replace(PATH_UNSAFE, "_").slice(0, CAPS.path),
    title: clip(title, CAPS.title),
    ...(page?.question?.trim() ? { question: clip(page.question, CAPS.question) } : {}),
    ...(page?.asOf && MONTH.test(page.asOf) ? { asOf: page.asOf } : {}),
    panels: kept,
  };
}

/** What the chip names on a route (see the module's comment). */
export function pageTitle(nav: NavGroup[], pathname: string, question: string | undefined): string | null {
  const match = matchNav(nav, pathname);
  if (match && match.item.to === pathname) {
    const earlier = nav.slice(0, nav.indexOf(match.group)).some((g) => g.items.some((i) => i.label === match.item.label));
    return earlier ? `${match.item.label} (${match.group.label})` : match.item.label;
  }
  return question?.trim() || match?.item.label || null;
}

export function PageContextProvider({ children }: { children: ReactNode }) {
  const { app } = useBank();
  const { pathname } = useLocation();
  // the page's own line is state (the chip may name it); the panels are read only when a question is sent
  const [page, setPage] = useState<{ id: string; info: PageInfo } | null>(null);
  const panels = useRef(new Map<string, PagePanel>());

  const publishPage = useCallback((id: string, info: PageInfo | null) => {
    setPage((current) => {
      if (info)
        return current?.id === id && current.info.question === info.question && current.info.asOf === info.asOf && current.info.none === info.none
          ? current
          : { id, info };
      return current?.id === id ? null : current;
    });
  }, []);
  const publishPanel = useCallback((id: string, panel: PagePanel | null) => {
    // Map.set keeps an entry's place, so a panel whose message changes as its data loads stays in page order
    if (panel) panels.current.set(id, panel);
    else panels.current.delete(id);
  }, []);

  const title = page?.info.none ? null : pageTitle(app.nav, pathname, page?.info.question);
  const read = useCallback(() => (title ? pageContext(pathname, title, page?.info ?? null, [...panels.current.values()]) : null), [pathname, title, page]);
  const value = useMemo<PageContextValue>(
    () => ({ path: pathname, title, read, publishPage, publishPanel }),
    [pathname, title, read, publishPage, publishPanel],
  );
  return <PageContextContext.Provider value={value}>{children}</PageContextContext.Provider>;
}

/** The page context, or null outside its provider (a component rendered on its own, in a test). */
export function usePageContext(): PageContextValue | null {
  return useContext(PageContextContext);
}

/** `Page`'s line of the context: its question and the month its figures are as of; `enabled` false opts the page out. */
export function usePublishPage(question: string, asOf: string | undefined, enabled = true): void {
  const ctx = usePageContext();
  const id = useId();
  const publish = ctx?.publishPage;
  useEffect(() => {
    if (!publish) return;
    publish(id, enabled ? { question, asOf } : { none: true });
    return () => publish(id, null);
  }, [publish, id, question, asOf, enabled]);
}

/** A `Panel`'s line of the context, when it has a saved query behind it; nothing otherwise. */
export function usePublishPanel(message: string, subject: string | undefined, source: string | undefined): void {
  const ctx = usePageContext();
  const id = useId();
  const publish = ctx?.publishPanel;
  useEffect(() => {
    if (!publish) return;
    publish(id, source ? { message, ...(subject ? { subject } : {}), source } : null);
  }, [publish, id, message, subject, source]);
  useEffect(() => {
    if (!publish) return;
    return () => publish(id, null);
  }, [publish, id]);
}
