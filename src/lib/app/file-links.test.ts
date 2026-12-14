import { describe, expect, it } from "vitest";
import { fileNameFor, isApiFileLink } from "@/lib/app/file-links";

describe("file links", () => {
  it("only takes links to the API's own files", () => {
    expect(isApiFileLink("https://api.zoikorooms.com/api/users/rentals/agreements/1/pdf", "https://api.zoikorooms.com")).toBe(true);
    expect(isApiFileLink("https://api.zoikorooms.com/api/x", "https://api.zoikorooms.com/")).toBe(true);
    expect(isApiFileLink("https://app.zoikorooms.com/account", "https://api.zoikorooms.com")).toBe(false);
    expect(isApiFileLink("https://api.zoikorooms.com.evil.test/api/x", "https://api.zoikorooms.com")).toBe(false);
    expect(isApiFileLink("https://zoikorooms.com/legal/privacy-notice", "https://api.zoikorooms.com")).toBe(false);
  });
  it("names the file sensibly", () => {
    expect(fileNameFor("https://api.zoikorooms.com/api/users/rentals/agreements/1/pdf", "application/pdf", null, null)).toBe("zoiko-rooms-rentals-agreements-1.pdf");
    expect(fileNameFor("https://x/api/a", "application/pdf", 'attachment; filename="Tenancy Agreement.pdf"', null)).toBe("Tenancy Agreement.pdf");
    expect(fileNameFor("https://x/api/a", "text/html; charset=utf-8", null, "record.html")).toBe("record.html");
  });
});
