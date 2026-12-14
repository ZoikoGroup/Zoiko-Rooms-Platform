// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { ExternalInterestsManager, printLetter } from "@/components/admin/ExternalInterestsManager";

vi.mock("@/lib/external-rooms-admin", async (orig) => ({
  ...(await orig<typeof import("@/lib/external-rooms-admin")>()),
  checkInterestLocation: vi.fn(),
  recheckInterestWithSource: vi.fn(),
  listInterests: vi.fn(),
  lookUpInterestOwner: vi.fn(),
  previewInterestInvitation: vi.fn(),
  sendInterestInvitation: vi.fn(),
  previewOwnerLetter: vi.fn(),
  prepareOwnerLetter: vi.fn(),
  previewUnreachable: vi.fn(),
  markUnreachable: vi.fn(),
  editInterestProviderEmail: vi.fn(),
}));

import {
  checkInterestLocation,
  editInterestProviderEmail,
  recheckInterestWithSource,
  listInterests,
  lookUpInterestOwner,
  markUnreachable,
  prepareOwnerLetter,
  previewInterestInvitation,
  previewOwnerLetter,
  previewUnreachable,
  sendInterestInvitation,
  type InterestEntry,
  type OwnerLetter,
  type OwnerLookupInfo,
  type OwnerLookupResult,
  type UnreachablePreview,
} from "@/lib/external-rooms-admin";

const ON: OwnerLookupInfo = { enabled: true, used: 9, cap: 45 };
const OWNER = { names: ["Pat Example"], ownerType: "Individual", mailingAddress: "9 Mail St, Austin, TX 78701", ownerOccupied: false, fetchedAt: null };

function entry(over: Partial<InterestEntry> = {}): InterestEntry {
  return {
    key: "opp-1", availability: { state: "ADVERTISED", text: "The source lists this room as active, but that does not mean it is available to rent. Only the owner can confirm that it is available." }, location: { verdict: "NOT_CHECKED", text: "The location has not been checked yet.", saved: true }, contact: { state: "CONTACT_AVAILABLE", reason: null, reasonText: null, nextStep: null, ownerChecked: false, ownerRecordOnly: false },
    stage: "REQUESTED", createdAt: "2026-11-29T10:15:00Z", outreachStatus: "PENDING",
    customer: { name: "Bea Buyer", email: "bea@example.test", phone: "+1 2125551234" },
    consent: { message: "Please connect us", fields: ["desired_area", "budget_band"], details: {} },
    room: {
      sourceId: "rentcast", locationCity: "Dallas TX", locationRegion: null, locationCountry: "US", rentMonthly: 2020,
      rentIsFrom: false, currency: "USD", roomType: "Apartment", availabilityText: null, freshness: null,
      roomDetails: { bedrooms: 2, bathrooms: 1.5, squareFeet: 900, yearBuilt: 1999, daysOnMarket: 12, scope: null, photos: [] },
      exactAddress: "5500 Grand Lake Dr, San Antonio, TX 78244", providerName: "Dana Agent", providerContact: null, sourceUrl: null,
    },
    owner: { checked: false, owner: null }, invitation: null,
    emailInvite: { canSend: false, blockedReasons: ["No email address is stored for this room"], to: null },
    letter: { canPrepare: false, blockedReasons: ["No owner is stored for this room yet"] },
    outcome: null, unreachableBlockedReasons: [],
    ...over,
  };
}

const LOOKUP_FOUND: OwnerLookupResult = {
  status: "FOUND", requestMade: true, reasons: [], owner: { checked: true, owner: OWNER }, info: { enabled: true, used: 10, cap: 45 },
};

const LETTER: OwnerLetter = {
  addressee: ["Pat Example", "9 Mail St", "Austin", "TX 78701"], salutation: "Dear Pat Example,",
  heading: "You're invited to list your room on Zoiko Rooms",
  bodyLines: ["We are Zoiko Rooms, a trading name of Zoiko Realty Group Inc.", "Providers pay only the applicable Listing Fee."],
  linkLabel: "See your options online:", linkUrl: "https://site.test/provider/invite?token=abc", optOutUrl: "https://site.test/provider/invite?token=abc&action=opt-out",
  sender: "Zoiko Realty Group Inc.", templateVersion: "ZR-OWNER-LETTER-1.0",
};

const show = (entries: InterestEntry[], info: OwnerLookupInfo = ON) =>
  vi.mocked(listInterests).mockResolvedValue({
    interests: entries, ownerLookup: info,
    sourcing: { queue: [], coverage: { distinctRooms: 0, rawSourceContact: 0, reachableEmailContact: 0, legallyUsableContact: 0, unresolved: 0, ownerRecordOnly: 0 } },
  });

beforeEach(() => vi.clearAllMocks());

describe("ExternalInterestsManager", () => {
  it("shows each interested customer with the room, at a glance, and nothing private until it is opened", async () => {
    show([entry()]);
    render(<ExternalInterestsManager />);
    expect(await screen.findByText("Apartment in Dallas TX")).toBeInTheDocument();
    const customer = screen.getByLabelText("Customer");
    expect(customer.textContent).toContain("Bea Buyer");
    expect(customer.textContent).toContain("bea@example.test");
    expect(customer.textContent).toContain("+1 2125551234");
    expect(customer.textContent).toContain("Asked Zoiko Rooms to contact the provider");
    expect(customer.textContent).toContain("Please connect us");
    expect(customer.textContent).toContain("desired_area, budget_band");
    expect(screen.getByText("$2,020")).toBeInTheDocument();
    expect(screen.queryByText("5500 Grand Lake Dr, San Antonio, TX 78244")).toBeNull(); // not until opened
    expect(lookUpInterestOwner).not.toHaveBeenCalled();
  });

  it("tells the three stages apart", async () => {
    show([
      entry({ key: "opp-1", stage: "REQUESTED" }),
      entry({ key: "opp-2", stage: "SIGNED_UP", outreachStatus: null, consent: { message: null, fields: [], details: {} } }),
      entry({ key: "pending-3", stage: "WAITING_SIGNUP", customer: { name: null, email: "lead@example.test", phone: "+1 2125559876" } }),
    ]);
    render(<ExternalInterestsManager />);
    await screen.findAllByLabelText("Customer");
    expect(screen.getByText("Asked Zoiko Rooms to contact the provider")).toBeInTheDocument();
    expect(screen.getByText("Signed up, has not sent a request yet")).toBeInTheDocument();
    expect(screen.getByText("Left details, not signed up yet")).toBeInTheDocument();
    expect(screen.getByText("lead@example.test")).toBeInTheDocument();
  });

  it("opening a request is free: it shows the room details and asks the source for nothing", async () => {
    show([entry()]);
    render(<ExternalInterestsManager />);
    fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
    expect(await screen.findByText("5500 Grand Lake Dr, San Antonio, TX 78244")).toBeInTheDocument();
    expect(screen.getByText("Dana Agent")).toBeInTheDocument();
    expect(screen.getByLabelText("Owner").textContent).toContain("The owner has not been looked up yet.");
    await new Promise((r) => setTimeout(r, 30));
    expect(lookUpInterestOwner).not.toHaveBeenCalled(); // opening never spends a request
  });

  it("the owner is looked up once, only when the admin clicks the button, and the page then refreshes", async () => {
    show([entry()]);
    vi.mocked(lookUpInterestOwner).mockResolvedValue(LOOKUP_FOUND);
    render(<ExternalInterestsManager />);
    fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
    const button = await screen.findByRole("button", { name: /look up owner \(uses 1 request\)/i });
    expect(screen.getByLabelText("Owner").textContent).toContain("This month: 9 of 45");
    fireEvent.click(button);
    await waitFor(() => expect(lookUpInterestOwner).toHaveBeenCalledWith("opp-1"));
    expect(lookUpInterestOwner).toHaveBeenCalledTimes(1);
    expect(await screen.findByText(/owner found and saved \(encrypted\)\. one request was made\./i)).toBeInTheDocument();
    await waitFor(() => expect(listInterests).toHaveBeenCalledTimes(2)); // refreshed so the invitation options update
  });

  it("offers no lookup button once the owner is held, or the answer was already 'none'", async () => {
    show([entry({ owner: { checked: true, owner: OWNER } }), entry({ key: "opp-2", owner: { checked: true, owner: null } })]);
    render(<ExternalInterestsManager />);
    for (const open of await screen.findAllByRole("button", { name: /open request/i })) fireEvent.click(open);
    await screen.findByLabelText("Owner details");
    expect(screen.queryByRole("button", { name: /look up owner/i })).toBeNull();
  });

  it("shows the owner once found", async () => {
    show([entry({ owner: { checked: true, owner: OWNER } })]);
    render(<ExternalInterestsManager />);
    fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
    const details = await screen.findByLabelText("Owner details");
    expect(details.textContent).toContain("Pat Example");
    expect(details.textContent).toContain("Individual");
    expect(details.textContent).toContain("9 Mail St, Austin, TX 78701");
    expect(details.textContent).toContain("No"); // owner occupied
    expect(lookUpInterestOwner).not.toHaveBeenCalled(); // already held: no new request
  });

  it("says so, and asks for nothing, when the owner was already checked and there is none", async () => {
    show([entry({ owner: { checked: true, owner: null } })]);
    render(<ExternalInterestsManager />);
    fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
    expect(await screen.findByText(/no owner on record for this address/i)).toBeInTheDocument();
    expect(lookUpInterestOwner).not.toHaveBeenCalled();
  });

  it("cannot look the owner up when it is switched off, and says so", async () => {
    show([entry()], { enabled: false, used: 9, cap: 45 });
    render(<ExternalInterestsManager />);
    expect(await screen.findByLabelText("Owner lookup allowance")).toHaveTextContent(/switched off/i);
    fireEvent.click(screen.getByRole("button", { name: /open request/i }));
    const ownerBox = await screen.findByLabelText("Owner");
    expect(within(ownerBox).getByRole("button", { name: /look up owner/i })).toBeDisabled();
    expect(ownerBox.textContent).toContain("switched off (RENTCAST_OWNER_LOOKUP_ENABLED)");
    expect(lookUpInterestOwner).not.toHaveBeenCalled();
  });

  it("cannot look up a room that has no street address", async () => {
    show([entry({ room: { ...entry().room, exactAddress: null } })]);
    render(<ExternalInterestsManager />);
    fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
    const ownerBox = await screen.findByLabelText("Owner");
    expect(within(ownerBox).getByRole("button", { name: /look up owner/i })).toBeDisabled();
    expect(ownerBox.textContent).toContain("no street address");
  });

  it("states that opening is free and a lookup uses one request, with the monthly allowance, before anything is opened", async () => {
    show([entry()]);
    render(<ExternalInterestsManager />);
    const note = await screen.findByLabelText("Owner lookup allowance");
    expect(note).toHaveTextContent("Opening a request is free");
    expect(note).toHaveTextContent("Looking up an owner uses 1 RentCast request");
    expect(note).toHaveTextContent("This month: 9 of 45");
  });

  it("reports a failed lookup without claiming an owner, and the button stays available to retry", async () => {
    show([entry()]);
    vi.mocked(lookUpInterestOwner).mockRejectedValue(new Error("Server disconnected."));
    render(<ExternalInterestsManager />);
    fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
    fireEvent.click(await screen.findByRole("button", { name: /look up owner/i }));
    expect(await screen.findByText("Server disconnected.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Owner details")).toBeNull();
    expect(screen.getByRole("button", { name: /look up owner/i })).toBeEnabled();
  });

  describe("inviting the owner", () => {
    it("emails only a contact the source gave, after the admin has read it", async () => {
      show([entry({ owner: { checked: true, owner: OWNER }, emailInvite: { canSend: true, blockedReasons: [], to: "agent@example.com" } })]);
      vi.mocked(previewInterestInvitation).mockResolvedValue({
        subject: "Zoiko Rooms: you're invited to list your room", heading: "You're invited", bodyLines: ["We are Zoiko Rooms."],
        ctaLabel: "See your options", templateVersion: "ZR-LISTING-INVITE-1.0", canSend: true, blockedReasons: [], to: "agent@example.com",
      });
      vi.mocked(sendInterestInvitation).mockResolvedValue({ status: "SENT", sentAt: "2026-11-29T12:00:00Z" });
      render(<ExternalInterestsManager />);
      fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
      const box = await screen.findByLabelText("Email invitation");
      expect(box.textContent).toContain("agent@example.com");
      fireEvent.click(within(box).getByRole("button", { name: /review & send email invitation/i }));
      expect(await within(box).findByText("We are Zoiko Rooms.")).toBeInTheDocument();
      expect(sendInterestInvitation).not.toHaveBeenCalled(); // reading is not sending
      fireEvent.click(within(box).getByRole("button", { name: /confirm and send email invitation/i }));
      await waitFor(() => expect(sendInterestInvitation).toHaveBeenCalledWith("opp-1"));
      expect(await within(box).findByText("Invitation emailed to agent@example.com.")).toBeInTheDocument();
    });

    it("says there is no email and why the button is off, when the source gave none", async () => {
      show([entry({ owner: { checked: true, owner: OWNER } })]);
      render(<ExternalInterestsManager />);
      fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
      const box = await screen.findByLabelText("Email invitation");
      expect(box.textContent).toContain("The source gave no email for this room");
      expect(within(box).getByRole("button", { name: /review & send email invitation/i })).toBeDisabled();
      expect(within(box).getByLabelText("Why an email cannot be sent").textContent).toContain("No email address is stored");
    });

    it("explains why a letter cannot be prepared yet", async () => {
      show([entry({ letter: { canPrepare: false, blockedReasons: ["Post (a letter) is not a permitted channel for this source"] } })]);
      render(<ExternalInterestsManager />);
      fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
      const box = await screen.findByLabelText("Letter to the owner");
      expect(within(box).getByLabelText("Why a letter cannot be prepared").textContent).toContain("not a permitted channel");
      expect(within(box).getByRole("button", { name: /review letter/i })).toBeDisabled();
      expect(box.textContent).toContain("no email or phone");
    });

    it("prepares the letter only after it has been read, then offers to print it", async () => {
      show([entry({ owner: { checked: true, owner: OWNER }, letter: { canPrepare: true, blockedReasons: [] } })]);
      vi.mocked(previewOwnerLetter).mockResolvedValue({ canPrepare: true, blockedReasons: [], letter: { ...LETTER, linkUrl: "[personal link]" } });
      vi.mocked(prepareOwnerLetter).mockResolvedValue({ letter: LETTER, preparedAt: "2026-11-29T12:00:00Z" });
      render(<ExternalInterestsManager />);
      fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
      const box = await screen.findByLabelText("Letter to the owner");
      fireEvent.click(within(box).getByRole("button", { name: /review letter/i }));
      const letter = await within(box).findByLabelText("Letter");
      expect(letter.textContent).toContain("Pat Example");
      expect(letter.textContent).toContain("Dear Pat Example,");
      expect(letter.textContent).toContain("Providers pay only the applicable Listing Fee.");
      expect(prepareOwnerLetter).not.toHaveBeenCalled(); // a preview records nothing

      fireEvent.click(within(box).getByRole("button", { name: /confirm and prepare letter/i }));
      await waitFor(() => expect(prepareOwnerLetter).toHaveBeenCalledWith("opp-1"));
      expect(await within(box).findByText(/letter prepared and recorded/i)).toBeInTheDocument();
      expect(within(box).getByLabelText("Letter").textContent).toContain("https://site.test/provider/invite?token=abc");
      expect(within(box).getByRole("button", { name: /print letter/i })).toBeInTheDocument();
    });

    it("shows a refusal when the server will not prepare the letter", async () => {
      show([entry({ owner: { checked: true, owner: OWNER }, letter: { canPrepare: true, blockedReasons: [] } })]);
      vi.mocked(previewOwnerLetter).mockResolvedValue({ canPrepare: true, blockedReasons: [], letter: LETTER });
      vi.mocked(prepareOwnerLetter).mockRejectedValue(new Error("Not prepared: This owner has opted out of contact"));
      render(<ExternalInterestsManager />);
      fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
      const box = await screen.findByLabelText("Letter to the owner");
      fireEvent.click(within(box).getByRole("button", { name: /review letter/i }));
      fireEvent.click(await within(box).findByRole("button", { name: /confirm and prepare letter/i }));
      expect(await within(box).findByRole("alert")).toHaveTextContent("opted out");
      expect(within(box).queryByText(/letter prepared and recorded/i)).toBeNull();
    });
  });

  describe("when nobody can be reached", () => {
    const MSG: UnreachablePreview = {
      subject: "Zoiko Rooms: an update on the room you asked about", heading: "We can't reach the owner of this room yet",
      bodyLines: ["You showed interest in a single family in Kingman AZ.", "Nothing about you was shared with the owner or with anyone else."],
      ctaLabel: "See rooms in Kingman", ctaUrl: "https://site.test/find-a-room?city=Kingman", to: "bea@example.test",
      canSend: true, blockedReasons: [],
    };

    async function openIt(over: Partial<InterestEntry> = {}) {
      show([entry({ owner: { checked: true, owner: null }, ...over })]);
      render(<ExternalInterestsManager />);
      fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
      return screen.findByLabelText("Cannot be reached");
    }

    it("shows the message to the customer first, and tells them only after the admin confirms", async () => {
      vi.mocked(previewUnreachable).mockResolvedValue(MSG);
      vi.mocked(markUnreachable).mockResolvedValue({ notifiedAt: "2026-11-30T10:00:00Z", to: "bea@example.test" });
      const box = await openIt();
      fireEvent.click(within(box).getByRole("button", { name: /review message to the customer/i }));
      expect(await within(box).findByText("We can't reach the owner of this room yet")).toBeInTheDocument();
      expect(box.textContent).toContain("Nothing about you was shared");
      expect(box.textContent).toContain("To bea@example.test");
      expect(markUnreachable).not.toHaveBeenCalled(); // reading is not sending
      fireEvent.click(within(box).getByRole("button", { name: /confirm: cannot be reached, tell the customer/i }));
      await waitFor(() => expect(markUnreachable).toHaveBeenCalledWith("opp-1"));
      expect(await within(box).findByText(/marked as cannot be reached\. bea@example\.test was told/i)).toBeInTheDocument();
      await waitFor(() => expect(listInterests).toHaveBeenCalledTimes(2)); // refreshed
    });

    it("cancel sends nothing", async () => {
      vi.mocked(previewUnreachable).mockResolvedValue(MSG);
      const box = await openIt();
      fireEvent.click(within(box).getByRole("button", { name: /review message to the customer/i }));
      fireEvent.click(await within(box).findByRole("button", { name: /cancel/i }));
      expect(within(box).queryByText(MSG.heading)).toBeNull();
      expect(markUnreachable).not.toHaveBeenCalled();
    });

    it("says why it cannot be marked, for example when an invitation was already sent", async () => {
      const box = await openIt({ unreachableBlockedReasons: ["An invitation was already sent for this room, so it is not unreachable"] });
      expect(within(box).getByLabelText("Why this cannot be marked").textContent).toContain("invitation was already sent");
      expect(within(box).getByRole("button", { name: /review message to the customer/i })).toBeDisabled();
    });

    it("shows a refusal from the server without recording anything", async () => {
      vi.mocked(previewUnreachable).mockResolvedValue(MSG);
      vi.mocked(markUnreachable).mockRejectedValue(new Error("The email to the customer could not be delivered. Nothing was recorded."));
      const box = await openIt();
      fireEvent.click(within(box).getByRole("button", { name: /review message to the customer/i }));
      fireEvent.click(await within(box).findByRole("button", { name: /confirm: cannot be reached/i }));
      expect(await within(box).findByRole("alert")).toHaveTextContent("could not be delivered");
      expect(within(box).queryByText(/marked as cannot be reached/i)).toBeNull();
    });

    it("once done, shows when the customer was told and offers nothing more", async () => {
      show([entry({ outcome: { status: "UNREACHABLE", decidedAt: "2026-11-30T10:00:00Z", notifiedAt: "2026-11-30T10:00:00Z", notifyStatus: "SENT" } })]);
      render(<ExternalInterestsManager />);
      expect((await screen.findAllByText(/cannot be reached\. the customer was told 2026-11-30/i)).length).toBeGreaterThan(0);
      fireEvent.click(screen.getByRole("button", { name: /open request/i }));
      const box = await screen.findByLabelText("Cannot be reached");
      expect(within(box).queryByRole("button")).toBeNull();
    });
  });

  it("shows an invitation or letter that has already gone, and an empty state", async () => {
    show([entry({ invitation: { status: "LETTER", sentAt: "2026-11-28T10:00:00Z" } })]);
    const { unmount } = render(<ExternalInterestsManager />);
    expect(await screen.findByText(/Owner letter prepared 2026-11-28/)).toBeInTheDocument();
    unmount();
    show([]);
    render(<ExternalInterestsManager />);
    expect(await screen.findByText(/no customer has shown interest/i)).toBeInTheDocument();
  });
});

describe("printLetter", () => {
  it("escapes everything it writes into the print window, and reports a blocked window", () => {
    const write = vi.fn();
    const win = { document: { write, close: vi.fn() }, focus: vi.fn(), print: vi.fn() };
    vi.spyOn(window, "open").mockReturnValue(win as unknown as Window);
    const evil = { ...LETTER, addressee: ["<script>alert(1)</script> Pat"], bodyLines: ['"quoted" & <b>bold</b>'] };
    expect(printLetter(evil, new Date("2026-11-29T12:00:00Z"))).toBe(true);
    const html = String(write.mock.calls[0][0]);
    expect(html).not.toContain("<script>alert(1)</script>");
    expect(html).toContain("&lt;script&gt;");
    expect(html).toContain("&amp;");
    expect(html).toContain("29 November 2026");
    expect(win.print).toHaveBeenCalled();
    vi.spyOn(window, "open").mockReturnValue(null);
    expect(printLetter(LETTER)).toBe(false);
  });
});

describe("unresolved provider contact (ZR-EXT-OC-002 D02-02)", () => {
  const UNRESOLVED = { state: "CONTACT_UNRESOLVED" as const, reason: "NO_OWNER_ON_RECORD", ownerChecked: true, ownerRecordOnly: false,
    reasonText: "The source gave no advertiser contact, and RentCast has no owner on record for this address.",
    nextStep: "Nothing is sent and no contact is guessed. Route this room to approved partner sourcing." };

  it("says the room is unresolved, why, and what happens next, once it is opened", async () => {
    show([entry({ contact: UNRESOLVED, owner: { checked: true, owner: null } })]);
    render(<ExternalInterestsManager />);
    fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
    const note = await screen.findByRole("note", { name: /contact status/i });
    expect(note).toHaveTextContent(/no lawful provider contact/i);
    expect(note).toHaveTextContent(/no owner on record/i);
    expect(note).toHaveTextContent(/no contact is guessed/i);
  });

  it("shows no notice when a lawful contact is available", async () => {
    show([entry()]);
    render(<ExternalInterestsManager />);
    fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
    await screen.findByLabelText("Owner");
    expect(screen.queryByRole("note", { name: /contact status/i })).toBeNull();
  });

  it("lists the sourcing queue and the four coverage numbers, with no personal data", async () => {
    vi.mocked(listInterests).mockResolvedValue({
      interests: [entry({ contact: UNRESOLVED })], ownerLookup: ON,
      sourcing: {
        queue: [{ roomKey: "L1", area: "Palmer, MA", roomType: "Apartment", interested: 3, waitingSignup: 1, reason: "NO_OWNER_ON_RECORD", ownerChecked: true }],
        coverage: { distinctRooms: 4, rawSourceContact: 2, reachableEmailContact: 1, legallyUsableContact: 1, unresolved: 3, ownerRecordOnly: 1 },
      },
    });
    render(<ExternalInterestsManager />);
    const panel = await screen.findByLabelText("Provider sourcing");
    expect(panel).toHaveTextContent("Rooms asked about");
    expect(panel).toHaveTextContent("Lawfully usable now");
    expect(panel).toHaveTextContent(/Palmer, MA.*3 customers \(1 not signed up yet\)/);
    expect(panel).not.toHaveTextContent("bea@example.test");
  });
});

describe("location genuineness", () => {
  it("shows a badge on the row and runs the check on request", async () => {
    show([entry()]);
    vi.mocked(checkInterestLocation).mockResolvedValue({ verdict: "NOT_GENUINE", text: "Location is not genuine: the house number does not match the map.", saved: true });
    render(<ExternalInterestsManager />);
    expect(await screen.findByLabelText("Location verdict")).toHaveTextContent("Location not checked");
    fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
    fireEvent.click(await screen.findByRole("button", { name: /check location \(uses 1 map request\)/i }));
    await waitFor(() => expect(checkInterestLocation).toHaveBeenCalledWith("opp-1"));
    const panel = await screen.findByLabelText("Location check");
    await waitFor(() => expect(panel).toHaveTextContent("house number does not match"));
    expect(panel).toHaveTextContent("Location not genuine");
  });

  it("shows a room whose address exists on the map as genuine", async () => {
    show([entry({ location: { verdict: "GENUINE", text: "Location is genuine: the address exists on the map (building level).", saved: true } })]);
    render(<ExternalInterestsManager />);
    expect(await screen.findByLabelText("Location verdict")).toHaveTextContent("Location genuine");
  });
});

describe("availability", () => {
  it("says an advertised room is not confirmed available and that only the owner can confirm", async () => {
    show([entry()]);
    render(<ExternalInterestsManager />);
    fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
    const box = await screen.findByLabelText("Availability");
    expect(box).toHaveTextContent("Advertised, not confirmed");
    expect(box).toHaveTextContent("does not mean it is available to rent");
    expect(box).toHaveTextContent("Only the owner can confirm");
  });

  it("shows a room the owner confirmed, and one that is gone", async () => {
    show([entry({ availability: { state: "CONFIRMED_BY_OWNER", text: "The owner recently confirmed this room is available." } })]);
    const first = render(<ExternalInterestsManager />);
    fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
    expect(await screen.findByLabelText("Availability")).toHaveTextContent("Owner confirmed available");
    first.unmount();
    show([entry({ availability: { state: "UNAVAILABLE", text: "The source or the owner says this room is no longer available." } })]);
    render(<ExternalInterestsManager />);
    fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
    expect(await screen.findByLabelText("Availability")).toHaveTextContent("No longer available");
  });
});

describe("recheck with the source", () => {
  it("asks the source once on request and shows a withdrawn room as no longer available", async () => {
    show([entry()]);
    vi.mocked(recheckInterestWithSource).mockResolvedValue({
      recheck: { status: "INACTIVE", requestMade: true, saved: true, text: "The source has removed this listing, so the room is no longer available. It has been taken down.",
        availability: { state: "UNAVAILABLE", text: "The source or the owner says this room is no longer available." } },
      info: { enabled: true, used: 10, cap: 45 },
    });
    render(<ExternalInterestsManager />);
    fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
    fireEvent.click(await screen.findByRole("button", { name: /recheck with source \(uses 1 request\)/i }));
    await waitFor(() => expect(recheckInterestWithSource).toHaveBeenCalledWith("opp-1"));
    const box = await screen.findByLabelText("Availability");
    await waitFor(() => expect(box).toHaveTextContent("No longer available"));
    expect(box).toHaveTextContent("It has been taken down");
    expect(screen.queryByRole("button", { name: /recheck with source/i })).toBeNull();
  });

  it("says an active answer only means the source still lists it", async () => {
    show([entry()]);
    vi.mocked(recheckInterestWithSource).mockResolvedValue({
      recheck: { status: "ACTIVE", requestMade: true, saved: true, text: "The source still lists this room as active. That only means it has not been removed: the owner still has to confirm it is available.",
        availability: { state: "ADVERTISED", text: "The source lists this room as active, but that does not mean it is available to rent." } },
      info: ON,
    });
    render(<ExternalInterestsManager />);
    fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
    fireEvent.click(await screen.findByRole("button", { name: /recheck with source/i }));
    const box = await screen.findByLabelText("Availability");
    await waitFor(() => expect(box).toHaveTextContent("owner still has to confirm"));
    expect(box).toHaveTextContent("Advertised, not confirmed");
  });

  it("offers no recheck for a source other than RentCast", async () => {
    show([entry({ room: { ...entry().room, sourceId: "domain_au" } })]);
    render(<ExternalInterestsManager />);
    fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
    expect(await screen.findByRole("button", { name: /recheck with source/i })).toBeDisabled();
  });
});

describe("when the source gave a contact we can email", () => {
  const EMAILABLE = () => entry({
    emailInvite: { canSend: true, blockedReasons: [], to: "agent@example.test" },
    room: { ...entry().room, providerContact: "agent@example.test" },
  });
  const open = async () => {
    show([EMAILABLE()]);
    render(<ExternalInterestsManager />);
    fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
    return screen.findByLabelText("Reach the provider");
  };

  it("leads with the email invitation and keeps every RentCast-credit step out of the way", async () => {
    const reach = await open();
    expect(within(reach).getByRole("button", { name: /review & send email invitation|review message|review.*invitation/i })).toBeInTheDocument();
    expect(within(reach).queryByRole("button", { name: /look up owner/i })).toBeNull();
    expect(within(reach).queryByRole("button", { name: /review letter/i })).toBeNull();
    expect(within(reach).queryByLabelText("Letter")).toBeNull();
    // no source recheck is offered up front either: the provider can say whether the room is free
    expect(screen.queryByRole("button", { name: /recheck with source \(uses 1 request\)/i })).toBeNull();
    expect(lookUpInterestOwner).not.toHaveBeenCalled();
    expect(recheckInterestWithSource).not.toHaveBeenCalled();
  });

  it("explains why no source request is needed, and still lets the admin ask the source on purpose", async () => {
    await open();
    const box = await screen.findByLabelText("Availability");
    expect(box.textContent).toContain("asks whether the room is still free");
    fireEvent.click(within(box).getByRole("button", { name: /check with the source anyway/i }));
    expect(await within(box).findByRole("button", { name: /recheck with source \(uses 1 request\)/i })).toBeInTheDocument();
    expect(recheckInterestWithSource).not.toHaveBeenCalled(); // revealing the button spends nothing
  });

  it("keeps the map location check available, since it is not a RentCast request", async () => {
    await open();
    expect(await screen.findByRole("button", { name: /check location \(uses 1 map request\)/i })).toBeInTheDocument();
  });

  it("offers owner lookup, the letter and 'nobody can be reached' under More options", async () => {
    const reach = await open();
    fireEvent.click(within(reach).getByRole("button", { name: /^more options$/i }));
    const more = within(reach).getByLabelText("More options");
    expect(within(more).getByRole("button", { name: /look up owner \(uses 1 request\)/i })).toBeInTheDocument();
    expect(within(more).getByRole("button", { name: /review letter/i })).toBeInTheDocument();
    expect(within(more).getByText(/if nobody can be reached about this room/i)).toBeInTheDocument();
    expect(lookUpInterestOwner).not.toHaveBeenCalled(); // opening the section spends nothing
    fireEvent.click(within(reach).getByRole("button", { name: /hide more options/i }));
    expect(within(reach).queryByLabelText("More options")).toBeNull();
  });

  it("still shows owner lookup first when the contact email cannot be used (blocked)", async () => {
    show([entry({ emailInvite: { canSend: false, blockedReasons: ["Email is not a permitted channel"], to: "agent@example.test" } })]);
    render(<ExternalInterestsManager />);
    fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
    const reach = await screen.findByLabelText("Reach the provider");
    expect(within(reach).getByRole("button", { name: /look up owner \(uses 1 request\)/i })).toBeInTheDocument();
    expect(within(reach).queryByRole("button", { name: /^more options$/i })).toBeNull();
  });
});

describe("correcting the address the invitation goes to", () => {
  it("is offered for a customer who has not signed up yet, as well as for one who has", async () => {
    show([
      entry({ key: "pending-7", stage: "WAITING_SIGNUP", emailInvite: { canSend: true, blockedReasons: [], to: "agent@example.test" } }),
    ]);
    render(<ExternalInterestsManager />);
    fireEvent.click(await screen.findByRole("button", { name: /open request/i }));
    const reach = await screen.findByLabelText("Reach the provider");
    fireEvent.click(within(reach).getByRole("button", { name: /edit address/i }));
    fireEvent.change(within(reach).getByRole("textbox"), { target: { value: "me@mine.example" } });
    vi.mocked(editInterestProviderEmail).mockResolvedValue(undefined as never);
    fireEvent.click(within(reach).getByRole("button", { name: /^save address/i }));
    await waitFor(() => expect(editInterestProviderEmail).toHaveBeenCalledWith("pending-7", "me@mine.example"));
  });
});
