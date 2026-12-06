import { describe, expect, it } from "vitest";
import { stripCitationMarkers } from "@/lib/chat-text";

describe("stripCitationMarkers", () => {
  it("removes the source markers the model copies into answers", () => {
    expect(stripCitationMarkers("See the recovery article【citation:kb:10:23】.")).toBe("See the recovery article.");
    expect(stripCitationMarkers("Done [source: kb:3:1] here")).toBe("Done here");
    expect(stripCitationMarkers("A (source: kb:3:1) B")).toBe("A B");
    expect(stripCitationMarkers("Two [citations: kb:1:2, kb:4:5].")).toBe("Two.");
  });
  it("leaves ordinary text and markdown alone", () => {
    expect(stripCitationMarkers("Rent is **due** on the 1st [see guide](https://x.test).")).toBe("Rent is **due** on the 1st [see guide](https://x.test).");
  });
});
