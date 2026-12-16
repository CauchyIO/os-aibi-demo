import { describe, expect, it } from "vitest";
import { label, money, perThousand, pctPoints, seriesLabel, valueLabel } from "./format";

const Cauchy = { locale: "nl-NL", currency: "EUR" };
const US_DESK = { locale: "en-US", currency: "USD" };
const plain = (s: string) => s.replace(/ /g, " ");

describe("money", () => {
  it("writes a book total in billions with two decimals", () => {
    expect(money(1_650_367_371, US_DESK, "headline")).toBe("$1.65B");
    expect(money(487_160_757, US_DESK, "headline")).toBe("$487.2M");
    expect(plain(money(487_160_757, Cauchy, "headline"))).toBe("€ 487,2 mln.");
  });

  it("never writes K on the Cauchy desk", () => {
    expect(plain(money(690_000, Cauchy))).toBe("€ 690.000");
    expect(plain(money(41_000, Cauchy, "k"))).toBe("€ 41.000");
    expect(money(690_000, US_DESK)).toBe("$690K");
    expect(plain(money(-2_000_000, Cauchy))).toBe("€ -2 mln.");
    expect(plain(money(-666_466, Cauchy))).toBe("€ -666.466");
  });

  it("keeps one decimal in a fixed unit", () => {
    expect(money(41_000_000, US_DESK, "m")).toBe("$41.0M");
    expect(money(41_400_000, US_DESK, "m")).toBe("$41.4M");
    expect(plain(money(-10_000_000, Cauchy, "m"))).toBe("€ -10,0 mln.");
  });
});

describe("rates", () => {
  it("writes percentage points with all their decimals", () => {
    expect(pctPoints(3.4, 2)).toBe("3.40%");
    expect(pctPoints(1.5, 2, "nl-NL")).toBe("1,50%");
  });

  it("writes per thousand in the bank's digits", () => {
    expect(perThousand("nl-NL")).toBe("per 1.000");
    expect(perThousand("en-US")).toBe("per 1,000");
  });
});

describe("labels", () => {
  it("shows names from the data as written", () => {
    for (const name of [
      "ING",
      "bunq",
      "Zuid-Holland",
      "ABN AMRO",
      "Openbank",
      "Raleigh / Triangle",
      "Shane Nguyen",
      "SOFR",
      "F-000340",
      "2026-01-11",
      "120dpd",
    ]) {
      expect(valueLabel(name)).toBe(name);
    }
    expect(valueLabel("bunq, Rabobank, ING")).toBe("bunq, Rabobank, ING");
  });

  it("labels the codes the dictionary knows and humanises other snake_case codes", () => {
    expect(valueLabel("ideal_invoice_scam")).toBe("iDEAL invoice scam");
    expect(valueLabel("savings")).toBe("Savings");
    expect(valueLabel("current")).toBe("Current");
    expect(valueLabel("personal_checking")).toBe("Personal checking");
    expect(valueLabel("ideal_payment")).toBe("iDEAL payment");
    expect(valueLabel("charged_off")).toBe("Charged off");
    expect(valueLabel("acquired:Example State Bank")).toBe("Acquired: Example State Bank");
    // CAU-2197: an acronym inside a humanised code keeps its capitals
    expect(valueLabel("atm_withdrawal")).toBe("ATM withdrawal");
  });

  it("labels the phrases the queries write, keeps lowercase names as written and leaves empty values empty", () => {
    expect(valueLabel("past pension age at maturity")).toBe("Past pension age at maturity");
    expect(valueLabel("by 2032")).toBe("By 2032");
    expect(valueLabel("business without Positive Pay")).toBe("Business checking without Positive Pay");
    expect(valueLabel("consumer")).toBe("Personal checking");
    for (const name of ["van den Brink", "van Daal NV", "le Gulcher Advies", "van Kempen Financieel Advies"]) {
      expect(valueLabel(name)).toBe(name);
    }
    expect(valueLabel(null)).toBe("");
    expect(valueLabel(undefined)).toBe("");
  });

  it("keeps humanising column names", () => {
    expect(label("moved_out")).toBe("Moved out");
    expect(label("banks_moved_to")).toBe("Banks moved to");
    // one name for the competitor's savings rate, whichever column or rate key carries it (CAU-2197)
    for (const key of ["market_rate", "market_savings", "competitor_rate"]) expect(label(key)).toBe("Competitor savings rate");
    expect(label("checks_24m")).toBe("Checks, 24 months");
  });
});

describe("seriesLabel (CAU-2203)", () => {
  it("names a legend's series without the unit token and its baseline as a reader says it", () => {
    expect(seriesLabel("cd_rate_pct")).toBe("CD rate");
    expect(seriesLabel("cost_pct_year_earlier")).toBe("Cost, a year earlier");
    expect(seriesLabel("cd_balance_year_earlier")).toBe("CD balance, a year earlier");
    expect(seriesLabel("spread_first_month")).toBe("Spread in the first month");
    expect(seriesLabel("net_flow_before_cut")).toBe("Net flow, before the cut");
    expect(seriesLabel("fed_funds")).toBe("Fed funds");
  });
});
