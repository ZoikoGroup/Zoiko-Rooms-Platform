// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import type { UserOccupancy } from "@/lib/types";

vi.mock("@/lib/user-api", async (orig) => ({
  ...(await orig<typeof import("@/lib/user-api")>()),
  listSubletMessages: vi.fn(),
  sendSubletMessage: vi.fn(),
  listRenterApplicationMessages: vi.fn(),
  sendRenterApplicationMessage: vi.fn(),
  listHostedSubletMessages: vi.fn(),
  sendHostedSubletMessage: vi.fn(),
}));

import { listRenterApplicationMessages, listSubletMessages, sendSubletMessage } from "@/lib/user-api";
import { RentalMessagesTab } from "@/components/user/RentalMessagesTab";

const MSG = { id: 1, senderRole: "RENTER", body: "Hello", createdAt: "2026-12-02T10:00:00Z", readAt: null, mine: false };

function occupancy(over: Partial<UserOccupancy> = {}): UserOccupancy {
  return { id: 5, hostName: "Hana Host", applicationId: 11, currency: "GBP", ...over } as UserOccupancy;
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(listSubletMessages).mockResolvedValue([]);
  vi.mocked(listRenterApplicationMessages).mockResolvedValue([]);
});

describe("My Rentals -> Messages (ZR-55)", () => {
  it("a subtenant can message the host AND the renter who sublet the room to them", async () => {
    render(<RentalMessagesTab occupancy={occupancy({ subletFromRequestId: 3, subletFromRenterName: "Rita Renter", subletFromHostThread: true })} />);
    const tabs = await screen.findAllByRole("tab");
    expect(tabs.map((t) => t.textContent)).toEqual(["Host · Hana Host", "Renter · Rita Renter"]);
    // the host thread is the first, on the sublet itself
    await waitFor(() => expect(listSubletMessages).toHaveBeenCalledWith(3, "host"));
  });

  it("writes to the renter on the sublet's own (peer) thread, not the host's", async () => {
    vi.mocked(sendSubletMessage).mockResolvedValue({ ...MSG, id: 2, body: "Is the key ready?", mine: true } as never);
    render(<RentalMessagesTab occupancy={occupancy({ subletFromRequestId: 3, subletFromRenterName: "Rita Renter", subletFromHostThread: true })} />);
    fireEvent.click(await screen.findByRole("tab", { name: /Renter · Rita Renter/ }));
    await waitFor(() => expect(listSubletMessages).toHaveBeenCalledWith(3));
    const box = await screen.findByPlaceholderText(/Message Rita Renter/);
    fireEvent.change(box, { target: { value: "Is the key ready?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));
    await waitFor(() => expect(sendSubletMessage).toHaveBeenCalledWith(3, "Is the key ready?"));
    expect(await screen.findByText("Is the key ready?")).toBeInTheDocument();
  });

  it("a subtenant who is not on a host thread still reaches the host through their own application, and the renter too", async () => {
    render(<RentalMessagesTab occupancy={occupancy({ subletFromRequestId: 4, subletFromRenterName: "", subletFromHostThread: false, applicationId: 22 })} />);
    const tabs = await screen.findAllByRole("tab");
    expect(tabs.map((t) => t.textContent)).toEqual(["Host · Hana Host", "Renter"]);
    await waitFor(() => expect(listRenterApplicationMessages).toHaveBeenCalledWith(22));
  });

  it("an ordinary renter (no sublet) sees only the host thread, as before", async () => {
    render(<RentalMessagesTab occupancy={occupancy()} />);
    await waitFor(() => expect(listRenterApplicationMessages).toHaveBeenCalledWith(11));
    expect(screen.queryAllByRole("tab")).toHaveLength(0);
    expect(screen.queryByText(/Renter ·/)).toBeNull();
  });

  it("says so plainly when there is nobody to message", () => {
    render(<RentalMessagesTab occupancy={occupancy({ applicationId: null })} />);
    expect(screen.getByText(/Messaging isn.t available for this rental/)).toBeInTheDocument();
  });
});
