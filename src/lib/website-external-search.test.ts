// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from "vitest";
import {
  claimExternalCard,
  readStashedSearch,
  searchExternalRooms,
  stashSearch,
  clearStashedSearch,
  EXTERNAL_MARKETS,
  WebsiteExternalSearch,
} from "@/lib/website-external-search";
import { ApiError } from "@/lib/api-client";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

const MATCH = { title: "Room in Leeds", location_city: "Leeds", location_country: "GB", rent_monthly: 700, currency: "GBP" };

beforeEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
});

describe("searchExternalRooms", () => {
  it("posts only city and country, anonymously, and pairs each card with its handle", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        state: "EXTERNAL_DISCOVERED",
        message_code: "ZR-EXT-003",
        disclosure_text: "x",
        internal_matches: 0,
        external_matches: [MATCH, MATCH],
        external_handles: ["h1", "h2"],
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const out = await searchExternalRooms(" Leeds ", "GB");
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toContain("/api/public/rooms/search");
    expect(JSON.parse(init.body)).toEqual({ city: "Leeds", country: "GB" });
    expect(init.credentials).toBeUndefined(); // anonymous: no cookies sent
    expect(out.cards.map((c) => c.handle)).toEqual(["h1", "h2"]);
    expect(out.messageCode).toBe("ZR-EXT-003");
  });

  it("drops a card that has no handle (it could not be acted on)", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        jsonResponse({ state: "EXTERNAL_DISCOVERED", external_matches: [MATCH, MATCH], external_handles: ["h1"] }),
      ),
    );
    expect((await searchExternalRooms("Leeds", "GB")).cards).toHaveLength(1);
  });

  it("surfaces an INDETERMINATE result with its message code and no cards", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        jsonResponse({ state: "INDETERMINATE", message_code: "ZR-SRCH-001", external_matches: [], external_handles: [] }),
      ),
    );
    const out = await searchExternalRooms("Leeds", "GB");
    expect(out.messageCode).toBe("ZR-SRCH-001");
    expect(out.cards).toEqual([]);
  });

  it("offers only the five markets the backend can search", () => {
    expect(EXTERNAL_MARKETS.map((m) => m.code)).toEqual(["GB", "US", "AU", "IN", "NZ"]);
  });
});

describe("a cancelled request", () => {
  it("is an abort, not a 'Server disconnected' error, so typing more never shows a false server error", async () => {
    const abort = Object.assign(new Error("aborted"), { name: "AbortError" });
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(abort));
    const err = await searchExternalRooms("Dallas", "US").catch((e) => e);
    expect(err).not.toBeInstanceOf(ApiError);
    expect(err.name).toBe("AbortError");
  });

  it("a genuinely unreachable server is still reported as disconnected", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const err = await searchExternalRooms("Dallas", "US").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.message).toMatch(/server disconnected/i);
  });
});

describe("claimExternalCard", () => {
  it("sends the handle with the session cookie and returns the opportunity id", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ opportunity_id: 42 }));
    vi.stubGlobal("fetch", fetchMock);
    expect(await claimExternalCard("h1")).toEqual({ opportunityId: 42 });
    expect(fetchMock.mock.calls[0][1].credentials).toBe("include");
  });

  it("reports 401 (not signed in) and 410 (expired) as ApiError with that status", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(jsonResponse({ detail: "Not authenticated" }, 401)));
    await expect(claimExternalCard("h1")).rejects.toMatchObject({ status: 401 });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(jsonResponse({ detail: "expired" }, 410)));
    const err = await claimExternalCard("h1").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(410);
  });
});

describe("stashed search", () => {
  const result: WebsiteExternalSearch = { state: "EXTERNAL_DISCOVERED", messageCode: null, disclosureText: "", cards: [], internalMatches: 0 };

  it("round-trips and expires before the backend handle does", () => {
    stashSearch("Leeds", "GB", result);
    expect(readStashedSearch()?.city).toBe("Leeds");
    expect(readStashedSearch(Date.now() + 26 * 60 * 1000)).toBeNull();
  });

  it("can be cleared, and a missing or corrupt value reads as nothing", () => {
    stashSearch("Leeds", "GB", result);
    clearStashedSearch();
    expect(readStashedSearch()).toBeNull();
    sessionStorage.setItem("zr_external_results", "{not json");
    expect(readStashedSearch()).toBeNull();
  });
});
