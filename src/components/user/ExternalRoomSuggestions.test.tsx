// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { ExternalRoomSuggestions } from "@/components/user/ExternalRoomSuggestions";
import { ApiError } from "@/lib/api-client";

vi.mock("@/lib/website-external-search", async (orig) => ({
  ...(await orig<typeof import("@/lib/website-external-search")>()),
  searchExternalRooms: vi.fn(),
  claimExternalCard: vi.fn(),
  getInterestNotice: vi.fn(),
  captureInterest: vi.fn(),
  claimInterests: vi.fn(),
}));
vi.mock("@/lib/external-search", async (orig) => ({
  ...(await orig<typeof import("@/lib/external-search")>()),
  requestProviderContact: vi.fn(),
}));

import {
  captureInterest,
  claimExternalCard,
  claimInterests,
  getInterestNotice,
  searchExternalRooms,
  type WebsiteExternalSearch,
} from "@/lib/website-external-search";
import { requestProviderContact } from "@/lib/external-search";

const NOTICE = {
  enabled: true, version: "ZR-INTEREST-NOTICE-1",
  text: "Zoiko Rooms keeps your email and phone for up to 7 days only to continue your request once you create an account. Nothing is shared with the provider until you have signed in and chosen what to share.",
};

const CARD = {
  handle: "h1", title: "Room in Leeds", locationCity: "Leeds", locationRegion: null, locationCountry: "GB",
  rentMonthly: 700, rentIsFrom: false, currency: "GBP", roomType: "PRIVATE_ROOM", availabilityText: null, lastSeenAt: null, freshness: "Last checked 26 Nov 2026 12:00 UTC",
  roomDetails: null,
};
const FOUND: WebsiteExternalSearch = { state: "EXTERNAL_DISCOVERED", messageCode: "ZR-EXT-003", disclosureText: "", cards: [CARD], internalMatches: 0 };

async function searchLeeds() {
  render(<ExternalRoomSuggestions city="Leeds" />);
  await screen.findByText("Private room in Leeds");
}

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  localStorage.clear();
  window.history.replaceState(null, "", "/find-a-room?city=Leeds");
  vi.mocked(getInterestNotice).mockResolvedValue(NOTICE);
  vi.mocked(claimInterests).mockResolvedValue({ claimed: [], awaiting: 0 });
});

describe("ExternalRoomSuggestions", () => {
  it("shows when the source was last checked, never a real-time claim", async () => {
    vi.mocked(searchExternalRooms).mockResolvedValue(FOUND);
    await searchLeeds();
    expect(screen.getByText("Last checked 26 Nov 2026 12:00 UTC")).toBeTruthy();
    expect(screen.queryByText(/real-time/i)).toBeNull();
  });

  it("says the rooms are the newest ones and why older adverts are left out", async () => {
    vi.mocked(searchExternalRooms).mockResolvedValue(FOUND);
    await searchLeeds();
    const note = screen.getByLabelText("How external rooms are chosen");
    expect(note.textContent).toContain("Newest listings first");
    expect(note.textContent).not.toContain("reach the advertiser"); // the reachable-only rule is off, so the page must not claim it
    expect(note.textContent).toContain("may already be taken");
  });

  it("shows room facts and a photo when the source gave them, and a placeholder when it did not", async () => {
    const details = { bedrooms: 2, bathrooms: 1, squareFeet: 950, yearBuilt: null, daysOnMarket: 12, scope: "WHOLE_UNIT", photos: ["https://img.test/a.jpg"] };
    vi.mocked(searchExternalRooms).mockResolvedValue({ ...FOUND, cards: [{ ...CARD, roomDetails: details }] });
    await searchLeeds();
    expect(screen.getByText("Whole unit")).toBeInTheDocument();
    expect(screen.getByText("2 bed")).toBeInTheDocument();
    expect(screen.getByText("950 sq ft")).toBeInTheDocument();
    expect(screen.getByText("Listed 12 days ago")).toBeInTheDocument();
    expect(document.querySelector("img")?.getAttribute("src")).toBe("https://img.test/a.jpg");
  });

  it("shows a small no-photo note, not a broken image or an empty box, when there is no photo", async () => {
    const bare = { bedrooms: 1, bathrooms: null, squareFeet: null, yearBuilt: null, daysOnMarket: null, scope: "WHOLE_UNIT", photos: [] };
    vi.mocked(searchExternalRooms).mockResolvedValue({ ...FOUND, cards: [{ ...CARD, roomDetails: bare }] });
    await searchLeeds();
    expect(document.querySelector("img")).toBeNull();
    expect(screen.getByLabelText("No photo provided by the source")).toBeInTheDocument();
  });

  it("titles the card by what and where, never by the source's own title", async () => {
    vi.mocked(searchExternalRooms).mockResolvedValue({ ...FOUND, cards: [{ ...CARD, title: "[External listing — masked]", roomType: "Single Family", locationRegion: "TX", locationCity: "Dallas" }] });
    render(<ExternalRoomSuggestions city="Dallas" />);
    expect(await screen.findByText("Single family in Dallas, TX")).toBeInTheDocument();
    expect(screen.queryByText(/masked/i)).toBeNull();
  });

  it("searches by itself when there is a city, with no country picker or opt-in step", async () => {
    vi.mocked(searchExternalRooms).mockResolvedValue(FOUND);
    await searchLeeds();
    expect(searchExternalRooms).toHaveBeenCalledTimes(1);
    expect(screen.queryByLabelText("Country")).toBeNull();
    expect(screen.queryByRole("button", { name: /search external sources/i })).toBeNull();
  });

  it("does not search, and shows nothing, without a city", () => {
    const { container } = render(<ExternalRoomSuggestions city="" />);
    expect(searchExternalRooms).not.toHaveBeenCalled();
    expect(container.textContent).toBe("");
  });

  it("does not search a partial word, so no source request is wasted", () => {
    const { container } = render(<ExternalRoomSuggestions city="Da" />);
    expect(searchExternalRooms).not.toHaveBeenCalled();
    expect(container.textContent).toBe("");
  });

  it("tries the next market when the first has no rooms, and stops at the first with rooms", async () => {
    vi.mocked(searchExternalRooms)
      .mockResolvedValueOnce({ ...FOUND, state: "INTERNAL_ZERO", cards: [] })
      .mockResolvedValueOnce(FOUND);
    await searchLeeds();
    expect(searchExternalRooms).toHaveBeenCalledTimes(2);
    const [first, second] = vi.mocked(searchExternalRooms).mock.calls.map((c) => c[1]);
    expect(first).not.toBe(second);
  });

  it("shows unverified cards with one call to action and no outside links or contact", async () => {
    vi.mocked(searchExternalRooms).mockResolvedValue(FOUND);
    await searchLeeds();
    expect(searchExternalRooms).toHaveBeenCalledWith("Leeds", expect.any(String), expect.anything());
    expect(screen.getByText(/independently unverified/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /request verification/i })).toBeInTheDocument();
    expect(document.querySelector("a[href^='http']")).toBeNull();
  });

  it("shows the ZR-SRCH-001 message, not an empty result, when the search could not complete", async () => {
    vi.mocked(searchExternalRooms).mockResolvedValue({ ...FOUND, state: "INDETERMINATE", messageCode: "ZR-SRCH-001", cards: [] });
    render(<ExternalRoomSuggestions city="Leeds" />);
    expect(await screen.findByText(/we have not checked external sources/i)).toBeInTheDocument();
  });

  it("a signed-out visitor is asked for an email and phone, with the notice, and nothing is sent to the provider", async () => {
    vi.mocked(searchExternalRooms).mockResolvedValue(FOUND);
    vi.mocked(claimExternalCard).mockRejectedValue(new ApiError(401, "Not authenticated"));
    await searchLeeds();
    fireEvent.click(screen.getByRole("button", { name: /request verification/i }));
    expect(await screen.findByText(/tell us how to reach you/i)).toBeInTheDocument();
    expect(screen.getByText(/nothing is shared with the provider until you have signed in/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /save and continue/i })).toBeDisabled(); // notice not accepted yet
    expect(captureInterest).not.toHaveBeenCalled();
    expect(requestProviderContact).not.toHaveBeenCalled();
  });

  async function fillAndSave(email = "visitor@example.test", digits = "9876543210") {
    vi.mocked(searchExternalRooms).mockResolvedValue(FOUND);
    vi.mocked(claimExternalCard).mockRejectedValue(new ApiError(401, "Not authenticated"));
    vi.mocked(captureInterest).mockResolvedValue(undefined);
    await searchLeeds();
    fireEvent.click(screen.getByRole("button", { name: /request verification/i }));
    await screen.findByText(/tell us how to reach you/i);
    fireEvent.change(screen.getByLabelText(/email address/i), { target: { value: email } });
    fireEvent.change(document.querySelector('input[type="tel"]') as HTMLInputElement, { target: { value: digits } });
    fireEvent.click(screen.getByRole("checkbox"));
  }

  it("saves the interest with the email and phone, then offers sign-up that returns to the same search", async () => {
    await fillAndSave();
    fireEvent.click(screen.getByRole("button", { name: /save and continue/i }));
    await waitFor(() => expect(captureInterest).toHaveBeenCalled());
    const [handle, email, phone] = vi.mocked(captureInterest).mock.calls[0];
    expect(handle).toBe("h1");
    expect(email).toBe("visitor@example.test");
    expect(phone.replace(/\D/g, "")).toContain("9876543210");
    expect(await screen.findByText(/saved\. now create your account/i)).toBeInTheDocument();
    expect(screen.getByText(/nothing has been sent to the provider/i)).toBeInTheDocument();

    const signUp = screen.getByRole("link", { name: /sign up to create your account/i }).getAttribute("href") ?? "";
    expect(signUp.startsWith("/account/register?next=/find-a-room")).toBe(true);
    const next = new URLSearchParams(signUp.split("?")[1]).get("next");
    expect(next).toBe("/find-a-room?city=Leeds&resume=interest"); // the city and filters survive, plus the marker
    expect(signUp).toContain("email=visitor%40example.test");
    const signIn = screen.getByRole("link", { name: /i already have an account/i }).getAttribute("href") ?? "";
    expect(new URLSearchParams(signIn.split("?")[1]).get("next")).toBe("/find-a-room?city=Leeds&resume=interest");
    expect(requestProviderContact).not.toHaveBeenCalled();
  });

  it("refuses a bad phone number before anything is saved", async () => {
    await fillAndSave("visitor@example.test", "12");
    fireEvent.click(screen.getByRole("button", { name: /save and continue/i }));
    expect((await screen.findAllByText(/must be (exactly|between)/i)).length).toBeGreaterThan(0);
    expect(captureInterest).not.toHaveBeenCalled();
  });

  it("refuses a bad email before anything is saved", async () => {
    await fillAndSave("not-an-email");
    fireEvent.click(screen.getByRole("button", { name: /save and continue/i }));
    await new Promise((r) => setTimeout(r, 20));
    expect(captureInterest).not.toHaveBeenCalled();
  });

  it("when the saved result has expired it searches again instead of failing", async () => {
    await fillAndSave();
    vi.mocked(captureInterest).mockRejectedValue(new ApiError(410, "This search result has expired. Please search again."));
    fireEvent.click(screen.getByRole("button", { name: /save and continue/i }));
    await waitFor(() => expect(searchExternalRooms).toHaveBeenCalledTimes(2));
  });

  it("falls back to plain sign-in, still returning to the same search, when saving interest is switched off", async () => {
    vi.mocked(getInterestNotice).mockResolvedValue({ ...NOTICE, enabled: false });
    vi.mocked(searchExternalRooms).mockResolvedValue(FOUND);
    vi.mocked(claimExternalCard).mockRejectedValue(new ApiError(401, "Not authenticated"));
    await searchLeeds();
    fireEvent.click(screen.getByRole("button", { name: /request verification/i }));
    expect(await screen.findByText(/sign in to continue/i)).toBeInTheDocument();
    const href = screen.getByRole("link", { name: "Sign in" }).getAttribute("href") ?? "";
    expect(new URLSearchParams(href.split("?")[1]).get("next")).toBe("/find-a-room?city=Leeds&resume=interest");
    expect(screen.queryByText(/tell us how to reach you/i)).toBeNull();
    expect(captureInterest).not.toHaveBeenCalled();
  });

  it("after signing in, picks up the saved room and goes straight to the consent step for it", async () => {
    window.history.replaceState(null, "", "/find-a-room?city=Dallas&resume=interest");
    vi.mocked(searchExternalRooms).mockResolvedValue({ ...FOUND, cards: [] });
    vi.mocked(claimInterests).mockResolvedValue({
      awaiting: 0,
      claimed: [{ opportunityId: 42, card: { locationCity: "Dallas", locationRegion: "TX", locationCountry: "US", roomType: "Apartment", rentMonthly: 2020, currency: "USD" } }],
    });
    render(<ExternalRoomSuggestions city="Dallas" />);
    expect(await screen.findByText(/your request: apartment in dallas, tx/i)).toBeInTheDocument();
    expect(screen.getByText(/what may we tell the provider/i)).toBeInTheDocument();
    expect(requestProviderContact).not.toHaveBeenCalled(); // linking sends nothing; the visitor still chooses
    expect(window.location.search).not.toContain("resume"); // the marker is removed so a refresh does not repeat it

    vi.mocked(requestProviderContact).mockResolvedValue({ outreachId: 1, status: "PENDING", channel: "EMAIL" });
    fireEvent.click(screen.getByRole("checkbox", { name: /desired area/i })); // nothing is pre-ticked
    fireEvent.click(screen.getByRole("button", { name: /send request/i }));
    await waitFor(() => expect(requestProviderContact).toHaveBeenCalled());
    expect(vi.mocked(requestProviderContact).mock.calls[0][0]).toBe(42); // the room the visitor chose before signing up
  });

  it("tells a visitor on another device to confirm their email, and keeps their request", async () => {
    window.history.replaceState(null, "", "/find-a-room?city=Dallas&resume=interest");
    vi.mocked(searchExternalRooms).mockResolvedValue({ ...FOUND, cards: [] });
    vi.mocked(claimInterests).mockResolvedValue({ claimed: [], awaiting: 1 });
    render(<ExternalRoomSuggestions city="Dallas" />);
    expect(await screen.findByText(/confirm your email address/i)).toBeInTheDocument();
    expect(screen.queryByText(/what may we tell the provider/i)).toBeNull();
  });

  it("does nothing, and says nothing, for someone who is not signed in yet", async () => {
    window.history.replaceState(null, "", "/find-a-room?city=Leeds&resume=interest");
    vi.mocked(claimInterests).mockRejectedValue(new ApiError(401, "Not authenticated"));
    const { container } = render(<ExternalRoomSuggestions city="" />);
    await waitFor(() => expect(claimInterests).toHaveBeenCalled());
    expect(container.textContent).toBe("");
  });

  it("does not call the server at all for an ordinary visitor with nothing saved", () => {
    render(<ExternalRoomSuggestions city="" />);
    expect(claimInterests).not.toHaveBeenCalled();
  });

  describe("the external room filters (their own bar, separate from the Zoiko Rooms filters)", () => {
    const details = (over: Record<string, number | null>) => ({
      bedrooms: 1, bathrooms: 1, squareFeet: 600, yearBuilt: null, daysOnMarket: 10, scope: "WHOLE_UNIT", photos: [], ...over,
    });
    const THREE: WebsiteExternalSearch = {
      ...FOUND,
      cards: [
        { ...CARD, handle: "cheap", rentMonthly: 700, roomType: "Apartment", roomDetails: details({ bedrooms: 1, daysOnMarket: 40 }) },
        { ...CARD, handle: "mid", rentMonthly: 1300, roomType: "Single Family", roomDetails: details({ bedrooms: 3, bathrooms: 2, squareFeet: 1400, daysOnMarket: 5 }) },
        { ...CARD, handle: "dear", rentMonthly: 2500, roomType: "Single Family", roomDetails: details({ bedrooms: 4, bathrooms: 3, squareFeet: 2200, daysOnMarket: 20 }) },
      ],
    };
    const asks = () => screen.queryAllByRole("button", { name: /request verification/i });
    /** Open a filter by its label and choose an option. */
    function pick(label: string, option: string) {
      fireEvent.click(screen.getByText(label).parentElement!.querySelector("button")!);
      fireEvent.click(screen.getByRole("option", { name: option }));
    }
    const prices = () => screen.getAllByText(/^[£$][\d,]+$/).map((n) => n.textContent);

    it("shows its own filter bar with only filters a source can answer", async () => {
      vi.mocked(searchExternalRooms).mockResolvedValue(THREE);
      render(<ExternalRoomSuggestions city="Leeds" displayCurrency="GBP" />);
      await waitFor(() => expect(asks()).toHaveLength(3));
      const bar = screen.getByLabelText("Filter external rooms");
      for (const name of ["Price (per month)", "Property type", "Bedrooms", "Bathrooms", "Size", "Listed", "Sort by"]) {
        expect(bar.textContent).toContain(name);
      }
      for (const name of ["Furnished", "Amenities", "Availability", "Accessibility"]) expect(bar.textContent).not.toContain(name);
      expect(screen.queryByLabelText("External room filters")).toBeNull(); // nothing chosen yet, nothing said
    });

    it("a price limit keeps only the rooms within it, and says how many of how many", async () => {
      vi.mocked(searchExternalRooms).mockResolvedValue(THREE);
      render(<ExternalRoomSuggestions city="Leeds" displayCurrency="GBP" />);
      await waitFor(() => expect(asks()).toHaveLength(3));
      pick("Price (per month)", "Up to £1,000");
      expect(asks()).toHaveLength(1);
      const note = screen.getByLabelText("External room filters").textContent;
      expect(note).toContain("Showing 1 of 3 external rooms");
      expect(note).toContain("Price up to 1,000 GBP");
    });

    it("filters by property type, bedrooms, bathrooms, size and how recently listed", async () => {
      vi.mocked(searchExternalRooms).mockResolvedValue(THREE);
      render(<ExternalRoomSuggestions city="Leeds" displayCurrency="GBP" />);
      await waitFor(() => expect(asks()).toHaveLength(3));
      pick("Property type", "Single Family");
      expect(asks()).toHaveLength(2);
      pick("Bedrooms", "4+ beds");
      expect(asks()).toHaveLength(1);
      pick("Bedrooms", "Any");
      pick("Bathrooms", "2+ baths");
      expect(asks()).toHaveLength(2);
      pick("Size", "2,000+ sq ft");
      expect(asks()).toHaveLength(1);
      pick("Size", "Any size");
      pick("Listed", "Within 7 days");
      expect(asks()).toHaveLength(1); // only the one listed 5 days ago
    });

    it("changing a filter re-filters the rooms already shown and never searches again", async () => {
      vi.mocked(searchExternalRooms).mockResolvedValue(THREE);
      render(<ExternalRoomSuggestions city="Leeds" displayCurrency="GBP" />);
      await waitFor(() => expect(asks()).toHaveLength(3));
      pick("Bedrooms", "3+ beds");
      expect(asks()).toHaveLength(2);
      pick("Bedrooms", "1+ beds");
      expect(asks()).toHaveLength(3);
      expect(searchExternalRooms).toHaveBeenCalledTimes(1); // no new request to a source for any filter change
    });

    it("when nothing matches it says so, offers all the rooms, and can apply the filters again", async () => {
      vi.mocked(searchExternalRooms).mockResolvedValue(THREE);
      render(<ExternalRoomSuggestions city="Leeds" displayCurrency="GBP" />);
      await waitFor(() => expect(asks()).toHaveLength(3));
      pick("Price (per month)", "Up to £500");
      expect(await screen.findByText(/no external rooms match your filters/i)).toBeInTheDocument();
      expect(screen.getByText(/3 external rooms are available in Leeds/i)).toBeInTheDocument();
      expect(asks()).toHaveLength(0);

      fireEvent.click(screen.getByRole("button", { name: /show all 3 external rooms/i }));
      expect(asks()).toHaveLength(3);
      expect(screen.getByText(/your filters are not applied/i)).toBeInTheDocument();

      fireEvent.click(screen.getByRole("button", { name: /apply my filters/i }));
      expect(asks()).toHaveLength(0);
    });

    it("clears every external filter at once", async () => {
      vi.mocked(searchExternalRooms).mockResolvedValue(THREE);
      render(<ExternalRoomSuggestions city="Leeds" displayCurrency="GBP" />);
      await waitFor(() => expect(asks()).toHaveLength(3));
      pick("Bedrooms", "4+ beds");
      pick("Size", "2,000+ sq ft");
      expect(asks()).toHaveLength(1);
      fireEvent.click(screen.getByRole("button", { name: /clear external filters/i }));
      expect(asks()).toHaveLength(3);
    });

    it("sorts by rent and by newest listed", async () => {
      vi.mocked(searchExternalRooms).mockResolvedValue(THREE);
      render(<ExternalRoomSuggestions city="Leeds" displayCurrency="GBP" />);
      await waitFor(() => expect(asks()).toHaveLength(3));
      pick("Sort by", "Price: high to low");
      expect(prices()).toEqual(["£2,500", "£1,300", "£700"]);
      pick("Sort by", "Price: low to high");
      expect(prices()).toEqual(["£700", "£1,300", "£2,500"]);
      pick("Sort by", "Newest listed");
      expect(prices()).toEqual(["£1,300", "£2,500", "£700"]); // 5, 20 and 40 days
    });

    it("shows the newest rooms first without the visitor choosing anything", async () => {
      vi.mocked(searchExternalRooms).mockResolvedValue(THREE);
      render(<ExternalRoomSuggestions city="Leeds" displayCurrency="GBP" />);
      await waitFor(() => expect(asks()).toHaveLength(3));
      expect(prices()).toEqual(["£1,300", "£2,500", "£700"]);
      expect(screen.queryByRole("button", { name: /clear external filters/i })).toBeNull();
    });

    it("offers a State filter and a hint only when the rooms are in more than one state", async () => {
      const MIXED: WebsiteExternalSearch = {
        ...THREE,
        cards: [
          { ...THREE.cards[0], locationRegion: "AK" },
          { ...THREE.cards[1], locationRegion: "MA" },
          { ...THREE.cards[2], locationRegion: "AK" },
        ],
      };
      vi.mocked(searchExternalRooms).mockResolvedValue(MIXED);
      render(<ExternalRoomSuggestions city="Palmer" displayCurrency="GBP" />);
      await waitFor(() => expect(asks()).toHaveLength(3));
      expect(screen.getByText(/exists in 2 states \(AK, MA\)/i)).toBeInTheDocument();
      pick("State", "AK");
      expect(asks()).toHaveLength(2);
      expect(screen.getByLabelText("External room filters").textContent).toContain("State: AK");
      expect(searchExternalRooms).toHaveBeenCalledTimes(1); // choosing a state never searches again
    });

    it("has no State filter when every room is in one state, or in no US state", async () => {
      vi.mocked(searchExternalRooms).mockResolvedValue({
        ...THREE, cards: THREE.cards.map((c) => ({ ...c, locationRegion: "AK" })),
      });
      render(<ExternalRoomSuggestions city="Palmer, AK" displayCurrency="GBP" />);
      await waitFor(() => expect(asks()).toHaveLength(3));
      expect(screen.queryByText("State")).toBeNull();
      expect(screen.queryByText(/exists in/i)).toBeNull();
    });

    it("offers only the property types the source returned", async () => {
      vi.mocked(searchExternalRooms).mockResolvedValue(THREE);
      render(<ExternalRoomSuggestions city="Leeds" displayCurrency="GBP" />);
      await waitFor(() => expect(asks()).toHaveLength(3));
      fireEvent.click(screen.getByText("Property type").parentElement!.querySelector("button")!);
      const names = screen.getAllByRole("option").map((o) => o.textContent);
      expect(names).toEqual(["Any type", "Apartment", "Single Family"]);
    });
  });

  async function openPopup() {
    vi.mocked(searchExternalRooms).mockResolvedValue(FOUND);
    vi.mocked(claimExternalCard).mockRejectedValue(new ApiError(401, "Not authenticated"));
    await searchLeeds();
    fireEvent.click(screen.getByRole("button", { name: /request verification/i }));
    return screen.findByRole("dialog");
  }

  it("opens the steps in a popup over the page, not at the foot of the results", async () => {
    const dialog = await openPopup();
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(dialog.parentElement?.className).toContain("fixed inset-0"); // the same popup style as Zoiko Rooms
    expect(dialog.textContent).toContain("Tell us how to reach you");
    expect(dialog.textContent).toContain("Your request: Private room in Leeds");
    expect(screen.getByRole("region", { name: /external room search/i }).contains(dialog)).toBe(false);
    expect(screen.getByLabelText(/email address/i)).toBeInTheDocument();
  });

  it("closes with the close button, Escape or the backdrop, and sends nothing", async () => {
    let dialog = await openPopup();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /request verification/i }));
    dialog = await screen.findByRole("dialog");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /request verification/i }));
    dialog = await screen.findByRole("dialog");
    fireEvent.click(dialog.previousElementSibling as Element); // the dimmed backdrop
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(captureInterest).not.toHaveBeenCalled();
    expect(requestProviderContact).not.toHaveBeenCalled();
    expect(screen.getByText("Private room in Leeds")).toBeInTheDocument(); // the results are still there
  });

  it("shows the consent step in the popup after sign-in, and the result in the popup too", async () => {
    window.history.replaceState(null, "", "/find-a-room?city=Dallas&resume=interest");
    vi.mocked(searchExternalRooms).mockResolvedValue({ ...FOUND, cards: [] });
    vi.mocked(claimInterests).mockResolvedValue({
      awaiting: 0,
      claimed: [{ opportunityId: 42, card: { locationCity: "Dallas", locationRegion: "TX", locationCountry: "US", roomType: "Apartment", rentMonthly: 2020, currency: "USD" } }],
    });
    vi.mocked(requestProviderContact).mockResolvedValue({ outreachId: 1, status: "PENDING", channel: "EMAIL" });
    render(<ExternalRoomSuggestions city="Dallas" />);
    const dialog = await screen.findByRole("dialog");
    expect(dialog.textContent).toContain("What may we tell the provider?");
    fireEvent.click(screen.getByRole("checkbox", { name: /desired area/i })); // nothing is pre-ticked
    fireEvent.click(screen.getByRole("button", { name: /send request/i }));
    await waitFor(() => expect(screen.getByRole("dialog").textContent).toContain("Request recorded."));
    expect(screen.getByRole("dialog").textContent).toMatch(/no details have been shared with them/i);
  });

  it("signed in: shows consent choices first, then sends only the ticked fields", async () => {
    vi.mocked(searchExternalRooms).mockResolvedValue(FOUND);
    vi.mocked(claimExternalCard).mockResolvedValue({ opportunityId: 7 });
    vi.mocked(requestProviderContact).mockResolvedValue({ outreachId: 1, status: "PENDING", channel: "EMAIL" });
    await searchLeeds();
    fireEvent.click(screen.getByRole("button", { name: /request verification/i }));
    expect(await screen.findByText(/what may we tell the provider/i)).toBeInTheDocument();
    expect(requestProviderContact).not.toHaveBeenCalled(); // nothing sent before consent

    // Nothing is pre-ticked, and nothing can be sent until the renter chooses something.
    for (const box of screen.getAllByRole("checkbox")) expect((box as HTMLInputElement).checked).toBe(false);
    expect(screen.getByRole("button", { name: /send request/i })).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: /desired area/i }));
    fireEvent.click(screen.getByRole("checkbox", { name: /move-in/i }));
    fireEvent.click(screen.getByRole("button", { name: /send request/i }));
    await waitFor(() => expect(requestProviderContact).toHaveBeenCalled());
    const [id, payload] = vi.mocked(requestProviderContact).mock.calls[0];
    expect(id).toBe(7);
    expect(payload.consentFields).not.toContain("budget_band");
    expect(payload.consentFields).toContain("desired_area");
    expect(await screen.findByText(/request recorded/i)).toBeInTheDocument();
    expect(screen.getByText(/no details have been shared with them/i)).toBeInTheDocument();
  });

  it("tells the visitor to search again when the result has expired", async () => {
    vi.mocked(searchExternalRooms).mockResolvedValue(FOUND);
    vi.mocked(claimExternalCard).mockRejectedValue(new ApiError(410, "This search result has expired. Please search again."));
    await searchLeeds();
    fireEvent.click(screen.getByRole("button", { name: /request verification/i }));
    // The expired result is dropped and the search runs again by itself.
    await waitFor(() => expect(searchExternalRooms).toHaveBeenCalledTimes(2));
  });
});
