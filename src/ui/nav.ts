/**
 * The desk's destinations: the sidebar lists them, the landing page tiles them. The entries every
 * bank has are here; a bank's own entries, its order and the pages its objectives cover sit in its
 * folder (`bank.tsx`), which builds its navigation with `deskNav`.
 */

import type { ComponentType } from "react";
import { BellRing, BookOpen, CircleDollarSign, Flag, Landmark, MessageSquareText, ShieldAlert, Users, type LucideIcon } from "lucide-react";

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  /** One line on the landing tile: what the reader finds there. */
  blurb: string;
  /** The figure the landing tile leads with, when the bank's page brings its own (`TileFigure`). */
  tile?: ComponentType;
}

export interface NavGroup {
  label: string;
  items: NavItem[];
  /** The landing page's tiles for the group, when they are not its menu (Objectives: one tile for all its pages). */
  tiles?: NavItem[];
  /** Folds against the other folding groups, one of them open; a group that does not fold is always open. */
  folds?: boolean;
}

export const OVERVIEW: NavItem = {
  to: "/overview",
  label: "Overview",
  icon: BookOpen,
  blurb: "The book at a glance, what the agents found, and the events the data carries.",
};
export const DEPOSITS: NavItem = {
  to: "/deposits",
  label: "Deposits and margin",
  icon: CircleDollarSign,
  blurb: "Balances by product and origin, what they cost, and where money is leaving.",
};
export const LOANS: NavItem = {
  to: "/loans",
  label: "Loans and credit",
  icon: Landmark,
  blurb: "Balances, delinquency by product and underwriter, and the maturities ahead.",
};
export const FRAUD: NavItem = {
  to: "/fraud",
  label: "Fraud",
  icon: ShieldAlert,
  blurb: "Cases and losses per month, the type mix, and the cohort that carries the spike.",
};
export const CUSTOMERS: NavItem = {
  to: "/customers",
  label: "Customers",
  icon: Users,
  blurb: "Find a customer by name or number and read their accounts, loans and activity.",
};

const OKR_BLURB = "What the bank set out to do per domain, and where the book stands against it.";

/**
 * The three groups of the desk: the bank's book pages in its order, the objectives as the book's own menu
 * (Overview, then each book page an objective covers, with the page's label and icon at `/okr<page>`), and
 * the agents. The book and the objectives fold against each other, side by side at the top; the agents
 * stay open. `objectives` are book pages; the OKR domain's key is its page's path (the bank's `okr.yaml`,
 * held there by each bank's `nav.test.ts`).
 */
export function deskNav(book: NavItem[], objectives: NavItem[]): NavGroup[] {
  const stray = objectives.filter((o) => !book.includes(o));
  if (stray.length) throw new Error(`Objectives without a book page: ${stray.map((o) => o.to).join(", ")}`);
  return [
    { label: "The book", items: book, folds: true },
    {
      label: "Objectives",
      folds: true,
      items: [
        { to: "/okr", label: "Overview", icon: Flag, blurb: OKR_BLURB },
        // in the book's order, whatever order the bank listed them in
        ...book
          .filter((page) => objectives.includes(page))
          .map((page) => ({
            to: `/okr${page.to}`,
            label: page.label,
            icon: page.icon,
            blurb: "The domain's objective, its key results and where each stands.",
          })),
      ],
      // the landing page keeps one tile for the objectives; the menu opens each domain
      tiles: [{ to: "/okr", label: "Objectives and key results", icon: Flag, blurb: OKR_BLURB }],
    },
    {
      label: "Agents",
      items: [
        { to: "/findings", label: "Findings", icon: BellRing, blurb: "What the agents found, the evidence, a priced proposal, and your decision." },
        { to: "/ask", label: "Ask the book", icon: MessageSquareText, blurb: "A question in plain words, answered with the SQL that ran." },
      ],
    },
  ];
}

/** Where a path sits in the navigation: the longest entry that is the path or a parent of it, and its group. */
export function matchNav(nav: NavGroup[], path: string): { group: NavGroup; item: NavItem } | null {
  let best: { group: NavGroup; item: NavItem } | null = null;
  for (const group of nav) {
    for (const item of group.items) {
      const holds = path === item.to || path.startsWith(`${item.to}/`);
      if (holds && (!best || item.to.length > best.item.to.length)) best = { group, item };
    }
  }
  return best;
}

/**
 * The folding section open on a path: the folding group holding its entry, else the one open before
 * (`previous`), else the first folding group (the landing page and a first load elsewhere open the book).
 */
export function openSection(nav: NavGroup[], path: string, previous?: string): string {
  const folding = nav.filter((g) => g.folds);
  const holder = matchNav(nav, path)?.group;
  if (holder?.folds) return holder.label;
  return (folding.find((g) => g.label === previous) ?? folding[0])?.label ?? "";
}

/**
 * The sidebar's order: the groups before the folding ones, the folding ones (one accordion, so they must
 * stand side by side, as `deskNav` puts them), and the groups after. A folding group apart from the others
 * throws rather than being moved into the accordion.
 */
export function sidebarLayout(nav: NavGroup[]): { before: NavGroup[]; folding: NavGroup[]; after: NavGroup[] } {
  const start = nav.findIndex((g) => g.folds);
  if (start < 0) return { before: nav, folding: [], after: [] };
  const rest = nav.slice(start);
  const end = rest.findIndex((g) => !g.folds);
  const folding = end < 0 ? rest : rest.slice(0, end);
  const after = end < 0 ? [] : rest.slice(end);
  const apart = after.filter((g) => g.folds);
  if (apart.length) throw new Error(`Folding groups apart from the others: ${apart.map((g) => g.label).join(", ")}`);
  return { before: nav.slice(0, start), folding, after };
}
