// @vitest-environment jsdom
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { ExternalRoomCard, cardTitle, priceAmount, type RoomCardData } from "@/components/user/ExternalRoomCard";

const CARD: RoomCardData = {
  locationCity: "Dallas", locationRegion: "TX", locationCountry: "US", rentMonthly: 2020, rentIsFrom: false,
  currency: "USD", roomType: "Single Family", availabilityText: null, freshness: "Last checked 27 Nov 2026",
  roomDetails: { bedrooms: 2, bathrooms: 1, squareFeet: 950, yearBuilt: 1999, daysOnMarket: 1, scope: "WHOLE_UNIT", photos: [] },
};

describe("ExternalRoomCard", () => {
  it("uses the Zoiko Rooms card layout: photo panel beside the content, title, approx location, price and one action", () => {
    render(<ExternalRoomCard card={CARD} action={<button>Do it</button>} />);
    const article = screen.getByRole("article");
    expect(article.className).toContain("sm:grid-cols-[210px_1fr]");
    expect(article.className).toContain("rounded-3xl");
    expect(screen.getByRole("heading", { level: 3 })).toHaveTextContent("Single family in Dallas, TX");
    expect(screen.getByText("Approx. location: Dallas, TX, US")).toBeInTheDocument();
    expect(screen.getByText("$2,020")).toBeInTheDocument();
    expect(screen.getByText("/ month")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Do it" })).toBeInTheDocument();
  });

  it("is honest that the room is not verified and availability is unconfirmed", () => {
    render(<ExternalRoomCard card={CARD} action={null} />);
    expect(screen.getByText(/independently unverified/i)).toBeInTheDocument();
    expect(screen.getByText("Availability has not been confirmed")).toBeInTheDocument();
    expect(screen.queryByText(/property verified|listing authority verified/i)).toBeNull();
  });

  it("shows each fact as a chip, 'Listed 1 day ago' singular", () => {
    render(<ExternalRoomCard card={CARD} action={null} />);
    for (const f of ["Whole unit", "2 bed", "1 bath", "950 sq ft", "Built 1999", "Listed 1 day ago"]) {
      expect(screen.getByText(f)).toBeInTheDocument();
    }
  });

  it("shows the photo when there is one and a quiet placeholder (no broken image) when there is none", () => {
    const { rerender } = render(<ExternalRoomCard card={CARD} action={null} />);
    expect(document.querySelector("img")).toBeNull();
    expect(screen.getByLabelText("No photo provided by the source")).toBeInTheDocument();
    rerender(<ExternalRoomCard card={{ ...CARD, roomDetails: { ...CARD.roomDetails!, photos: ["https://img.test/a.jpg"] } }} action={null} />);
    expect(document.querySelector("img")?.getAttribute("src")).toBe("https://img.test/a.jpg");
    expect(screen.queryByLabelText("No photo provided by the source")).toBeNull();
  });

  it("says price not given instead of a made-up figure", () => {
    render(<ExternalRoomCard card={{ ...CARD, rentMonthly: null }} action={null} />);
    expect(screen.getByText("Price not given")).toBeInTheDocument();
  });

  it("puts extra admin details under the body and never invents contact or address itself", () => {
    render(<ExternalRoomCard card={CARD} action={null} details={<p>held details</p>} />);
    expect(screen.getByText("held details")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/@|Cedar Springs/);
  });

  it("helpers: titles and prices read plainly", () => {
    expect(cardTitle({ roomType: "PRIVATE_ROOM", locationCity: "Leeds", locationRegion: null })).toBe("Private room in Leeds");
    expect(cardTitle({ roomType: null, locationCity: null, locationRegion: null })).toBe("Room");
    expect(priceAmount({ rentMonthly: 700, currency: "GBP", rentIsFrom: true })).toBe("From £700");
    expect(priceAmount({ rentMonthly: null, currency: "GBP", rentIsFrom: false })).toBeNull();
  });
});
