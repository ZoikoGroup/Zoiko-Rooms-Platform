import { describe, it, expect } from "vitest";
import { currencySymbol, formatCurrency } from "@/lib/utils";

describe("currency follows the property, never a fixed currency (ZR-106)", () => {
  it("names the symbol of each currency, so a form label shows the money being typed", () => {
    expect(currencySymbol("GBP")).toBe("£");
    expect(currencySymbol("INR")).toBe("₹");
    expect(currencySymbol("USD")).toBe("$");
    expect(currencySymbol("EUR")).toBe("€");
  });

  it("falls back to the code for a currency the browser cannot name, and never throws", () => {
    expect(currencySymbol("")).toBe("");
    expect(typeof currencySymbol("ZZZ")).toBe("string");
  });

  it("formats a zero platform fee and a proposed rent in the tenancy's own currency", () => {
    expect(formatCurrency(0, "GBP")).toBe("£0");
    expect(formatCurrency(950, "GBP")).toBe("£950");
    expect(formatCurrency(24000, "INR")).toBe("₹24,000");
    expect(formatCurrency(950, "GBP")).not.toContain("₹");
  });
});
