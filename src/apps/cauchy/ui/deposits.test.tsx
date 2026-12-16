// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BankProvider } from "@/hooks/use-bank";
import { BANK } from "./bank";

vi.mock("@databricks/appkit-ui/react", async () => (await import("@/testing/plain-kit")).plainKit());
// no server in a page test: every saved query has answered with no rows
vi.mock("@/hooks/use-analytics-query", () => ({
  useAnalyticsQuery: () => ({ data: [], loading: false, error: null, refetch: () => undefined }),
}));

afterEach(cleanup);

// the net flow leaves out the interest credited, the balance a new account opens with and the payout when an account
// closes (`src/bankgen/dictionary.py`, `net_flow`; CAU-2222; counting the payouts is CAU-2223): the chart's subject
// names all three, in the bank's currency
describe("Cauchy Bank's Deposits page", () => {
  it("names interest and closing payouts as excluded from the net flow, in EUR", () => {
    const route = BANK.routes.find((r) => r.path === "/deposits");
    expect(route).toBeDefined();
    render(
      <BankProvider app={BANK}>
        <MemoryRouter initialEntries={["/deposits"]}>{route?.element}</MemoryRouter>
      </BankProvider>,
    );
    expect(BANK.profile.currency).toBe("EUR");
    expect(screen.getByText("Net flow per month by product, EUR, interest and closing payouts excluded")).toBeTruthy();
  });
});
