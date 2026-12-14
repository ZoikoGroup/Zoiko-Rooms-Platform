// @vitest-environment jsdom
import { Suspense } from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, act } from "@testing-library/react";
import ProviderInvitePage from "@/app/provider/invite/page";

vi.mock("@/components/ui/Logo", () => ({ Logo: () => <span>logo</span> }));
vi.mock("@/components/ui/ThemeToggle", () => ({ ThemeToggle: () => null }));
vi.mock("@/lib/external-rooms-admin", async (orig) => ({
  ...(await orig<typeof import("@/lib/external-rooms-admin")>()),
  getInvitation: vi.fn(),
  optOutOfInvitations: vi.fn(),
  respondToInvitation: vi.fn(),
}));

import { getInvitation, optOutOfInvitations, respondToInvitation, type InvitationView } from "@/lib/external-rooms-admin";

const VIEW: InvitationView = {
  status: "ACTIVE", area: "Dallas, TX", roomType: "Apartment", rentText: "USD 2,020 / month",
  senderEntity: "Zoiko Realty Group Inc.", privacyUrl: "https://www.zoikorooms.com/privacy", responded: false, claimed: false,
};

async function show(params: { token?: string; action?: string }) {
  const promise = Promise.resolve(params);
  await act(async () => {
    render(
      <Suspense fallback={<p>loading</p>}>
        <ProviderInvitePage searchParams={promise} />
      </Suspense>,
    );
  });
}

beforeEach(() => vi.clearAllMocks());

describe("ProviderInvitePage", () => {
  it("shows only the area, room type and rent, with the commercial terms and no verified claim", async () => {
    vi.mocked(getInvitation).mockResolvedValue(VIEW);
    await show({ token: "t.k" });
    expect(await screen.findByText("Dallas, TX")).toBeInTheDocument();
    expect(screen.getByText(/Zoiko Realty Group Inc\./)).toBeInTheDocument();
    expect(screen.getByText(/no rental commission and does not collect rent/i)).toBeInTheDocument();
    expect(screen.getByText(/creating an account is not verification/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /yes, i'd like to list this room/i })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /create a host account/i })).toBeNull(); // not until they have said yes
    expect(screen.queryByText(/property verified|approved by zoiko|partnered/i)).toBeNull();
  });

  it("saying yes records the reply once and then points to sign in or create an account, landing on the claim page", async () => {
    vi.mocked(getInvitation).mockResolvedValue(VIEW);
    vi.mocked(respondToInvitation).mockResolvedValue({ ...VIEW, responded: true });
    await show({ token: "t.k" });
    const button = await screen.findByRole("button", { name: /yes, i'd like to list this room/i });
    expect(respondToInvitation).not.toHaveBeenCalled();
    await act(async () => {
      fireEvent.click(button);
    });
    expect(respondToInvitation).toHaveBeenCalledWith("t.k");
    expect(await screen.findByText(/we've noted that you'd like to list this room/i)).toBeInTheDocument();
    const next = encodeURIComponent("/account/claim-invitation?token=t.k");
    expect(screen.getByRole("link", { name: /sign in to start my listing/i })).toHaveAttribute("href", `/account/login?next=${next}`);
    expect(screen.getByRole("link", { name: /create a host account/i })).toHaveAttribute("href", `/account/register?next=${next}`);
    expect(screen.queryByRole("button", { name: /yes, i'd like to list this room/i })).toBeNull();
  });

  it("a provider who already said yes sees the next step straight away", async () => {
    vi.mocked(getInvitation).mockResolvedValue({ ...VIEW, responded: true });
    await show({ token: "t.k" });
    expect(await screen.findByRole("link", { name: /sign in to start my listing/i })).toBeInTheDocument();
    expect(respondToInvitation).not.toHaveBeenCalled();
  });

  it("opting out needs a deliberate click and then confirms", async () => {
    vi.mocked(getInvitation).mockResolvedValue(VIEW);
    vi.mocked(optOutOfInvitations).mockResolvedValue({ ...VIEW, status: "OPTED_OUT" });
    await show({ token: "t.k", action: "opt-out" });
    const button = await screen.findByRole("button", { name: /opt out of contact/i });
    expect(optOutOfInvitations).not.toHaveBeenCalled();
    await act(async () => {
      fireEvent.click(button);
    });
    expect(optOutOfInvitations).toHaveBeenCalledWith("t.k");
    expect(await screen.findByText(/won't be contacted by zoiko rooms again/i)).toBeInTheDocument();
  });

  it("shows a clear message for a missing link", async () => {
    await show({});
    expect(await screen.findByRole("alert")).toHaveTextContent(/missing its token/i);
    expect(getInvitation).not.toHaveBeenCalled();
  });

  it("shows a clear message for an expired or invalid link", async () => {
    vi.mocked(getInvitation).mockRejectedValue(new Error("This link has expired."));
    await show({ token: "old" });
    expect(await screen.findByRole("alert")).toHaveTextContent(/expired|isn't valid/i);
  });
});
