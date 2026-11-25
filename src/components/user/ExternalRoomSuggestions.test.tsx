// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { ExternalRoomSuggestions } from "@/components/user/ExternalRoomSuggestions";
import { ApiError } from "@/lib/api-client";

vi.mock("@/lib/website-external-search", async (orig) => ({
  ...(await orig<typeof import("@/lib/website-external-search")>()),
  searchExternalRooms: vi.fn(),
  claimExternalCard: vi.fn(),
}));
vi.mock("@/lib/external-search", async (orig) => ({
  ...(await orig<typeof import("@/lib/external-search")>()),
  requestProviderContact: vi.fn(),
}));

import { claimExternalCard, searchExternalRooms, type WebsiteExternalSearch } from "@/lib/website-external-search";
import { requestProviderContact } from "@/lib/external-search";

const CARD = {
  handle: "h1", title: "Room in Leeds", locationCity: "Leeds", locationRegion: null, locationCountry: "GB",
  rentMonthly: 700, rentIsFrom: false, currency: "GBP", roomType: "PRIVATE_ROOM", availabilityText: null, lastSeenAt: null,
};
const FOUND: WebsiteExternalSearch = { state: "EXTERNAL_DISCOVERED", messageCode: "ZR-EXT-003", disclosureText: "", cards: [CARD], internalMatches: 0 };

async function searchLeeds() {
  render(<ExternalRoomSuggestions city="Leeds" />);
  fireEvent.change(screen.getByLabelText("Country"), { target: { value: "GB" } });
  fireEvent.click(screen.getByRole("button", { name: /search external sources/i }));
  await screen.findByText("Room in Leeds");
}

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
});

describe("ExternalRoomSuggestions", () => {
  it("does nothing until the visitor picks a country and opts in", () => {
    render(<ExternalRoomSuggestions city="Leeds" />);
    expect(screen.getByRole("button", { name: /search external sources/i })).toBeDisabled();
    expect(searchExternalRooms).not.toHaveBeenCalled();
  });

  it("shows unverified cards with one call to action and no outside links or contact", async () => {
    vi.mocked(searchExternalRooms).mockResolvedValue(FOUND);
    await searchLeeds();
    expect(searchExternalRooms).toHaveBeenCalledWith("Leeds", "GB", expect.anything());
    expect(screen.getByText(/not verified by zoiko rooms/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /ask zoiko rooms to contact the provider/i })).toBeInTheDocument();
    expect(document.querySelector("a[href^='http']")).toBeNull();
  });

  it("shows the ZR-SRCH-001 message, not an empty result, when the search could not complete", async () => {
    vi.mocked(searchExternalRooms).mockResolvedValue({ ...FOUND, state: "INDETERMINATE", messageCode: "ZR-SRCH-001", cards: [] });
    render(<ExternalRoomSuggestions city="Leeds" />);
    fireEvent.change(screen.getByLabelText("Country"), { target: { value: "GB" } });
    fireEvent.click(screen.getByRole("button", { name: /search external sources/i }));
    expect(await screen.findByText(/we have not checked external sources/i)).toBeInTheDocument();
  });

  it("asks a signed-out visitor to sign in and shares nothing", async () => {
    vi.mocked(searchExternalRooms).mockResolvedValue(FOUND);
    vi.mocked(claimExternalCard).mockRejectedValue(new ApiError(401, "Not authenticated"));
    await searchLeeds();
    fireEvent.click(screen.getByRole("button", { name: /ask zoiko rooms/i }));
    expect(await screen.findByText(/sign in to continue/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/account/login?next=/find-a-room");
    expect(requestProviderContact).not.toHaveBeenCalled();
  });

  it("signed in: shows consent choices first, then sends only the ticked fields", async () => {
    vi.mocked(searchExternalRooms).mockResolvedValue(FOUND);
    vi.mocked(claimExternalCard).mockResolvedValue({ opportunityId: 7 });
    vi.mocked(requestProviderContact).mockResolvedValue({ outreachId: 1, status: "PENDING", channel: "EMAIL" });
    await searchLeeds();
    fireEvent.click(screen.getByRole("button", { name: /ask zoiko rooms/i }));
    expect(await screen.findByText(/what may we tell the provider/i)).toBeInTheDocument();
    expect(requestProviderContact).not.toHaveBeenCalled(); // nothing sent before consent

    fireEvent.click(screen.getByRole("checkbox", { name: /budget band/i })); // untick one default field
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
    fireEvent.click(screen.getByRole("button", { name: /ask zoiko rooms/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/expired/i);
    expect(screen.getByRole("button", { name: /search external sources/i })).toBeInTheDocument();
  });
});
