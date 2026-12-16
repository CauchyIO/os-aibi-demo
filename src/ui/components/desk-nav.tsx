/**
 * The desk's navigation in the shell: the sidebar's sections, of which the folding ones fold against
 * each other so that exactly one of them is open (the one holding the route, else the one last open, the
 * book on first load) while the others are always open, and the breadcrumb, both read from the navigation
 * the bank's folder declares (`useBank().app.nav`) through `matchNav`.
 */

import { useState } from "react";
import { Link, useLocation } from "react-router";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
} from "@databricks/appkit-ui/react";
import { matchNav, type NavGroup, type NavItem, openSection, sidebarLayout } from "@/nav";

/**
 * The sidebar's sections in the navigation's order: the folding groups as one AppKit accordion, one open
 * at a time (`type="single"`, not collapsible), opened by its header or by a route in it, and kept open
 * on a route outside them; the other groups as plain sidebar groups, always open, with no fold control.
 * The accordion gives the keyboard (its arrows move over its own headers only) and `aria-expanded`; the
 * shared reduced-motion rule stops its transitions.
 */
export function DeskNav({ nav, onDark = false }: { nav: NavGroup[]; onDark?: boolean }) {
  const { pathname } = useLocation();
  const active = matchNav(nav, pathname)?.item.to;
  const { before, folding, after } = sidebarLayout(nav);
  // the open section follows a route into a folding group and stays where the reader put it otherwise
  const [open, setOpen] = useState({ path: pathname, section: openSection(nav, pathname) });
  if (open.path !== pathname) setOpen({ path: pathname, section: openSection(nav, pathname, open.section) });
  const plain = (group: NavGroup) => (
    <SidebarGroup key={group.label} className="py-1">
      {/* always open: the header in the sidebar's ink, as the open folding header, never the folded ones' muted ink;
          a heading, as the accordion's headers are (its trigger sits in an h3) */}
      <SidebarGroupLabel asChild className="text-sidebar-foreground">
        <h3>{group.label}</h3>
      </SidebarGroupLabel>
      <SidebarGroupContent>
        <Entries items={group.items} active={active} />
      </SidebarGroupContent>
    </SidebarGroup>
  );
  return (
    <>
      {before.map(plain)}
      {folding.length > 0 && (
        <Accordion
          type="single"
          value={open.section}
          onValueChange={(section: string) => {
            if (section) setOpen({ path: pathname, section });
          }}
        >
          {folding.map((group) => (
            <AccordionItem key={group.label} value={group.label} className="border-b-0">
              <SidebarGroup className="py-1">
                {/* the open section's header reads as current; the focus ring is the sidebar's, which shows on a dark skin */}
                <SidebarGroupLabel asChild className={group.label === open.section ? "text-sidebar-foreground" : onDark ? "text-sidebar-muted" : ""}>
                  <AccordionTrigger className="h-8 items-center py-0 hover:no-underline hover:text-sidebar-foreground focus-visible:ring-2 focus-visible:ring-sidebar-ring data-[state=open]:cursor-default [&>svg]:text-current">
                    {group.label}
                  </AccordionTrigger>
                </SidebarGroupLabel>
                <AccordionContent className="pb-1">
                  <SidebarGroupContent>
                    <Entries items={group.items} active={active} />
                  </SidebarGroupContent>
                </AccordionContent>
              </SidebarGroup>
            </AccordionItem>
          ))}
        </Accordion>
      )}
      {after.map(plain)}
    </>
  );
}

/** A section's entries; the active one (the longest match) carries the rail and `aria-current`. */
function Entries({ items, active }: { items: NavItem[]; active: string | undefined }) {
  return (
    <SidebarMenu>
      {items.map((item) => {
        const isActive = item.to === active;
        return (
          <SidebarMenuItem key={item.to}>
            <SidebarMenuButton asChild isActive={isActive} className={isActive ? "sidebar-rail rounded-l-none" : ""}>
              <Link to={item.to} aria-current={isActive ? "page" : undefined}>
                <item.icon />
                <span>{item.label}</span>
              </Link>
            </SidebarMenuButton>
          </SidebarMenuItem>
        );
      })}
    </SidebarMenu>
  );
}

/**
 * The breadcrumb: the bank, the section and the page's entry (the longest match, so an objective's page
 * reads "Objectives › Deposits and margin", not its Overview). The entry links back when the route is
 * deeper than it (a customer, a dashboard); the landing page has none.
 */
export function DeskCrumbs({ nav, bankName }: { nav: NavGroup[]; bankName: string }) {
  const { pathname } = useLocation();
  if (pathname === "/") return null;
  const match = matchNav(nav, pathname);
  return (
    <Breadcrumb className="min-w-0">
      <BreadcrumbList className="gap-1.5 sm:gap-1.5">
        <BreadcrumbItem>
          <BreadcrumbLink asChild>
            <Link to="/" className="hover:underline">
              {bankName}
            </Link>
          </BreadcrumbLink>
        </BreadcrumbItem>
        {match && (
          <>
            <BreadcrumbSeparator>›</BreadcrumbSeparator>
            <BreadcrumbItem>{match.group.label}</BreadcrumbItem>
            <BreadcrumbSeparator>›</BreadcrumbSeparator>
            <BreadcrumbItem>
              {pathname === match.item.to ? (
                <BreadcrumbPage>{match.item.label}</BreadcrumbPage>
              ) : (
                <BreadcrumbLink asChild>
                  <Link to={match.item.to} className="hover:underline">
                    {match.item.label}
                  </Link>
                </BreadcrumbLink>
              )}
            </BreadcrumbItem>
          </>
        )}
      </BreadcrumbList>
    </Breadcrumb>
  );
}
