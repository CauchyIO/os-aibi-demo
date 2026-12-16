/**
 * Cauchy Bank's app: its profile, skin choices, logo, navigation and routes, with the pages and panels
 * that make its product. The shared shell (`src/ui/app.tsx`) renders exactly this.
 */

import { Building2, House } from "lucide-react";
import type { BankApp } from "@/bank";
import { CUSTOMERS, DEPOSITS, deskNav, FRAUD, LOANS, type NavItem, OVERVIEW } from "@/nav";
import { AskPage } from "@/pages/ask";
import { CustomersPage } from "@/pages/customers";
import { DASHBOARD_ROUTES, MINE } from "@/pages/dashboards";
import { DepositsPage } from "@/pages/deposits";
import { FindingsPage } from "@/pages/findings";
import { FraudPage } from "@/pages/fraud";
import { HomePage } from "@/pages/home";
import { DelinquencyByProductPanel, LoansPage } from "@/pages/loans";
import { OkrIndexPage, OkrPage } from "@/pages/okr";
import { OverviewPage } from "@/pages/overview";
import profile from "../profile.json";
import { CauchyLogo } from "./brand";
import { SavingsGapPanel } from "./panels/deposits";
import { MortgagesTile, PrimaryBankTile } from "./panels/tiles";
import { MortgagesPage } from "./pages/mortgages";
import { PrimaryBankPage } from "./pages/primary-bank";

const PRIMARY_BANK: NavItem = {
  to: "/primary-bank",
  label: "Primary bank",
  icon: Building2,
  blurb: "Payment-account adoption and the customers one step from making Cauchy their main bank.",
  tile: PrimaryBankTile,
};

const MORTGAGES: NavItem = {
  to: "/mortgages",
  label: "Mortgages",
  icon: House,
  blurb: "Interest-only maturities, affordability, energy labels and the rate resets ahead.",
  tile: MortgagesTile,
};

/** A customer's loans: interest-only is the term the Cauchy mortgage book turns on. */
const LOAN_COLUMNS = ["product", "maturity_date", "outstanding_balance", "interest_rate_pct", "is_interest_only"];

export const BANK: BankApp = {
  profile,
  sidebarOnDark: false,
  Logo: CauchyLogo,
  // the desk's groups, the book's pages that carry an objective (the `page:` of each domain in okr.yaml,
  // held there by nav.test.ts), then "Mine": the user's own dashboards (CAU-2163)
  nav: [...deskNav([OVERVIEW, DEPOSITS, LOANS, PRIMARY_BANK, MORTGAGES, FRAUD, CUSTOMERS], [DEPOSITS, LOANS, PRIMARY_BANK, MORTGAGES, FRAUD, CUSTOMERS]), MINE],
  routes: [
    { path: "/", element: <HomePage /> },
    { path: "/overview", element: <OverviewPage /> },
    {
      path: "/deposits",
      element: (
        <DepositsPage
          question="Did the savings rate cut earn its margin, or did it cost the relationships?"
          lead="Net flow by product against the bank's rate and the competitor's. The question is who left, not only how much."
          ownRate="savings"
          ownRateName="savings"
          policyRate="ecb_dfr"
          // the competitor's rate right after Cauchy's own, so it takes the ink it has on the savings-gap chart (CAU-2197)
          // the deposit rates and the policy rate; the mortgage rate prices loans: off the deposits chart (CAU-2197)
          rateOrder={["savings", "market_savings", "ecb_dfr", "annuity"]}
          panels={<SavingsGapPanel />}
        />
      ),
    },
    {
      path: "/loans",
      element: (
        <LoansPage
          question="Where is credit risk building in the book?"
          lead="Delinquent balance by product, and how the share has moved month by month."
          firstPanel={<DelinquencyByProductPanel />}
        />
      ),
    },
    { path: "/primary-bank", element: <PrimaryBankPage /> },
    { path: "/mortgages", element: <MortgagesPage /> },
    {
      path: "/fraud",
      element: (
        <FraudPage
          question="Who is the fraud wave aimed at?"
          family="scam"
          cohortNote="; the series starts when payment accounts launched"
          cohortOrder={["payment account 6 months or older", "payment account under 6 months"]}
        />
      ),
    },
    { path: "/customers", element: <CustomersPage loanColumns={LOAN_COLUMNS} /> },
    { path: "/customers/:customerId", element: <CustomersPage loanColumns={LOAN_COLUMNS} /> },
    { path: "/okr", element: <OkrIndexPage /> },
    { path: "/okr/:domain", element: <OkrPage /> },
    { path: "/findings", element: <FindingsPage storyMonths="January or June 2026" /> },
    { path: "/ask", element: <AskPage /> },
    ...DASHBOARD_ROUTES,
  ],
};
