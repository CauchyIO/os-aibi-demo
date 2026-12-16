/**
 * What a bank's app folder declares to the shared UI (`src/apps/<bank>/ui/bank.tsx`): its profile,
 * its skin's choices, its logo, its navigation and its routes with the pages and the panels it
 * shows. The shell and the page shells read this and never test which bank they serve.
 */

import type { ComponentType, ReactElement } from "react";
import type { NavGroup } from "@/nav";
import type { BankProfile } from "@/types/profile";

export interface LogoProps {
  className?: string;
}

export interface BankRoute {
  path: string;
  element: ReactElement;
}

export interface BankApp {
  profile: BankProfile;
  /** The skin draws the sidebar on a dark ground; its labels switch to their light variants. */
  sidebarOnDark: boolean;
  /** The bank's official logo, its file shown as is (`brand.tsx` in the app folder): never recoloured or redrawn. */
  Logo: ComponentType<LogoProps>;
  /** The sidebar groups and the landing tiles, in order. */
  nav: NavGroup[];
  /** Every page the app serves, each with the bank's props; anything else goes to the landing page. */
  routes: BankRoute[];
}
