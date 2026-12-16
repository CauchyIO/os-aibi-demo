/**
 * What a bank's Objectives menu must be, read from its `okr.yaml` alone: Overview (`/okr`), then one entry
 * per domain at `/okr/<domain>`, in the book's order, with the label and icon of the book page its `page:`
 * names. The bank's `nav.test.ts` compares its declared navigation with this (CAU-2212).
 */

import { readFileSync } from "node:fs";
import { parse } from "yaml";
import type { NavGroup } from "@/nav";

interface OkrDomain {
  domain: string;
  title: string;
  page: string;
}

/** The entries a bank's Objectives group must list, by `to`, `label` and icon, from its `okr.yaml`. */
export function objectivesFromOkr(nav: NavGroup[], okrYaml: URL) {
  const okr = parse(readFileSync(okrYaml, "utf-8")) as { domains: OkrDomain[] };
  const book = nav.find((g) => g.label === "The book")?.items ?? [];
  const domains = okr.domains.map((d) => {
    const page = book.find((i) => i.to === d.page);
    if (!page) throw new Error(`okr.yaml domain ${d.domain}: page ${d.page} is not a book page`);
    // the OKR page is titled from okr.yaml, the menu entry from the book: the two must read the same
    if (page.label !== d.title) throw new Error(`okr.yaml domain ${d.domain}: title "${d.title}" against the book's "${page.label}"`);
    return { to: `/okr/${d.domain}`, label: page.label, icon: page.icon, at: book.indexOf(page) };
  });
  return [{ to: "/okr", label: "Overview" }, ...domains.sort((a, b) => a.at - b.at).map(({ to, label, icon }) => ({ to, label, icon }))];
}
