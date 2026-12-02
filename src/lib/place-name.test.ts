import { describe, expect, it } from "vitest";
import { formatPlaceName } from "./utils";

describe("formatPlaceName", () => {
  it("writes all-capital and all-lowercase names the same way", () => {
    expect(formatPlaceName("SIDMOUTH")).toBe("Sidmouth");
    expect(formatPlaceName("madhira")).toBe("Madhira");
    expect(formatPlaceName("Madhira")).toBe("Madhira");
  });
  it("handles several words and keeps short codes and mixed case", () => {
    expect(formatPlaceName("NEW YORK")).toBe("New York");
    expect(formatPlaceName("Dallas, TX")).toBe("Dallas, TX");
    expect(formatPlaceName("McDonald")).toBe("McDonald");
    expect(formatPlaceName("stratford-upon-avon")).toBe("Stratford-Upon-Avon");
  });
  it("copes with empty values", () => {
    expect(formatPlaceName(null)).toBe("");
  });
});
