// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";

// A source request is spent for every place asked about. These tests pin down WHEN the page asks the other sources:
// only on an explicit action, never while the visitor is still typing.

const params = { current: new URLSearchParams("") };
vi.mock("next/navigation", () => ({
  useSearchParams: () => params.current,
  usePathname: () => "/find-a-room",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), refresh: vi.fn() }),
}));
vi.mock("@/components/user/UserSessionContext", () => ({
  useUserSession: () => ({ user: null, identityVerified: false, loading: false }),
}));
vi.mock("@/lib/user-api", async (orig) => ({
  ...(await orig<typeof import("@/lib/user-api")>()),
  listAllPublicListings: vi.fn().mockResolvedValue({ items: [] }),
  listHostedListings: vi.fn().mockResolvedValue([]),
  listRentalApplications: vi.fn().mockResolvedValue([]),
  getExchangeRates: vi.fn().mockResolvedValue({ usdPerUnit: { USD: 1 }, asOf: null }),
  getVisitorCurrency: vi.fn().mockResolvedValue({ currency: "USD" }),
  getUserPreferences: vi.fn().mockResolvedValue({ personalizedRecommendations: false }),
}));
vi.mock("@/components/user/ExternalRoomSuggestions", () => ({
  ExternalRoomSuggestions: ({ city }: { city: string }) => <div data-testid="external" data-city={city} />,
}));
vi.mock("@/components/user/ListingReviews", () => ({ ListingReviews: () => null }));

import { RentBrowser } from "@/components/user/RentBrowser";

const askedCity = () => screen.getByTestId("external").getAttribute("data-city");
const box = () => screen.getByPlaceholderText(/city, neighborhood or area/i);
const wait = (ms: number) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });

async function open(search = "") {
  params.current = new URLSearchParams(search);
  render(<RentBrowser />);
  await screen.findByTestId("external");
}

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
});

describe("when Find a Room asks the other sources about a place", () => {
  it("does not while the visitor is typing, even after they pause, and offers a button instead", async () => {
    await open();
    fireEvent.change(box(), { target: { value: "Dalla" } });
    await wait(450); // longer than the typing pause the Zoiko Rooms results follow
    expect(askedCity()).toBe("");
    expect(await screen.findByRole("button", { name: /search other sources for .?Dalla.?/i })).toBeInTheDocument();
  });

  it("does when the visitor clicks that button", async () => {
    await open();
    fireEvent.change(box(), { target: { value: "Dallas" } });
    await wait(450);
    fireEvent.click(await screen.findByRole("button", { name: /search other sources for/i }));
    expect(askedCity()).toBe("Dallas");
    expect(screen.queryByRole("button", { name: /search other sources for/i })).toBeNull(); // already asked about this place
  });

  it("does when the visitor presses Enter or Search", async () => {
    await open();
    fireEvent.change(box(), { target: { value: "Austin" } });
    fireEvent.submit(box().closest("form") as HTMLFormElement);
    await waitFor(() => expect(askedCity()).toBe("Austin"));
  });

  it("does not offer the button for a word too short to be a place", async () => {
    await open();
    fireEvent.change(box(), { target: { value: "Da" } });
    await wait(450);
    expect(screen.queryByRole("button", { name: /search other sources for/i })).toBeNull();
    expect(askedCity()).toBe("");
  });

  it("keeps the place already asked about while the visitor keeps typing something else", async () => {
    await open();
    fireEvent.change(box(), { target: { value: "Dallas" } });
    fireEvent.submit(box().closest("form") as HTMLFormElement);
    await waitFor(() => expect(askedCity()).toBe("Dallas"));
    fireEvent.change(box(), { target: { value: "Dallas Fort Wo" } });
    await wait(450);
    expect(askedCity()).toBe("Dallas"); // the half-typed text did not reach a source
    expect(screen.getByRole("button", { name: /search other sources for .?Dallas Fort Wo.?/i })).toBeInTheDocument();
  });

  it("asks straight away for a place that arrives in the address (a shared link, or coming back after signing in)", async () => {
    await open("city=Dallas&resume=interest");
    expect(askedCity()).toBe("Dallas");
  });
});
