import type { ReactNode } from "react";
import { Clock, ImageOff, MapPin, ShieldAlert } from "lucide-react";
import { formatCurrency, formatPlaceName } from "@/lib/utils";
import { convertAmount } from "@/lib/find-a-room-search";
import type { WebsiteRoomDetails } from "@/lib/website-external-search";

/**
 * One external room, drawn exactly like a Zoiko Rooms listing card (photo panel on the left, title, approximate
 * location, badges, availability line, facts, then price and one action along the bottom) so a visitor reads
 * both kinds of result the same way. The only visible difference is the amber "Not verified by Zoiko Rooms"
 * badge: an external room has not been through our checks and its availability is not confirmed.
 *
 * Used by the public website (action = "Request verification") and the admin screen
 * (action = "Send invitation"). The public card never receives the owner, contact, address or source link.
 */
export interface RoomCardData {
  locationCity: string | null;
  locationRegion: string | null;
  locationCountry: string | null;
  rentMonthly: number | null;
  rentIsFrom: boolean;
  currency: string | null;
  roomType: string | null;
  availabilityText: string | null;
  /** "Last checked ..." or "Live"; a polled feed never says live. */
  freshness: string | null;
  roomDetails: WebsiteRoomDetails | null;
}

/** "PRIVATE_ROOM" / "Single Family" -> "Private room" / "Single family". */
export function humanType(raw: string | null): string {
  const text = (raw ?? "").replace(/_/g, " ").replace(/\s+/g, " ").trim().toLowerCase();
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : "Room";
}

/** A title that says what it is and where, from the card's own safe fields (the source's title is never used). */
export function cardTitle(card: Pick<RoomCardData, "roomType" | "locationCity" | "locationRegion">): string {
  const where = [card.locationCity, card.locationRegion].filter(Boolean).join(", ");
  return where ? `${humanType(card.roomType)} in ${where}` : humanType(card.roomType);
}

const SCOPE_LABEL: Record<string, string> = {
  WHOLE_UNIT: "Whole unit",
  ROOM: "Private room",
  SHARED_ROOM: "Shared room",
  BED_SPACE: "Bed space",
};

/** The amount only ("£700"), or null when the source gave no price. */
export function priceAmount(card: Pick<RoomCardData, "rentMonthly" | "currency" | "rentIsFrom">): string | null {
  if (card.rentMonthly == null) return null;
  let amount: string;
  try {
    // The same formatter the Zoiko Rooms cards use, so "$2,020" reads the same on both.
    amount = formatCurrency(card.rentMonthly, card.currency ?? "GBP");
  } catch {
    amount = String(card.rentMonthly);
  }
  return `${card.rentIsFrom ? "From " : ""}${amount}`;
}

/** The price as the visitor should read it. A room advertised in another currency (a US room seen from India) is
 *  shown in the visitor's own currency at the indicative exchange rates, with the advertised amount kept beside it,
 *  so a ₹ budget and a $ rent are never compared by eye. With no rate, or no visitor currency, the advertised amount
 *  is shown as it is. */
export function priceView(
  card: Pick<RoomCardData, "rentMonthly" | "currency" | "rentIsFrom">,
  displayCurrency?: string | null,
  rates?: Record<string, number> | null,
): { main: string | null; advertised: string | null } {
  const original = priceAmount(card);
  if (!original || card.rentMonthly == null || !displayCurrency || !card.currency || card.currency === displayCurrency) {
    return { main: original, advertised: null };
  }
  const converted = convertAmount(card.rentMonthly, card.currency, displayCurrency, rates);
  if (converted == null) return { main: original, advertised: null };
  let shown: string;
  try {
    shown = formatCurrency(Math.round(converted), displayCurrency);
  } catch {
    return { main: original, advertised: null };
  }
  return { main: `${card.rentIsFrom ? "From " : ""}≈ ${shown}`, advertised: original };
}

function factsOf(card: RoomCardData): string[] {
  const d = card.roomDetails;
  if (!d) return [];
  return [
    d.scope ? SCOPE_LABEL[d.scope] : null,
    d.bedrooms != null && (d.bedrooms === 0 ? "Studio" : `${d.bedrooms} bed`),
    d.bathrooms != null && `${d.bathrooms} bath`,
    d.squareFeet != null && `${d.squareFeet.toLocaleString()} sq ft`,
    d.yearBuilt != null && `Built ${d.yearBuilt}`,
    d.daysOnMarket != null && `Listed ${d.daysOnMarket} day${d.daysOnMarket === 1 ? "" : "s"} ago`,
  ].filter(Boolean) as string[];
}

export function ExternalRoomCard({
  card,
  action,
  details,
  disabledAction = false,
  displayCurrency,
  rates,
}: {
  card: RoomCardData;
  /** The one call to action along the bottom (a button). */
  action: ReactNode;
  /** Extra content under the card body (the admin screen puts what we hold about the room here). */
  details?: ReactNode;
  disabledAction?: boolean;
  /** The visitor's currency: a room advertised in another currency is shown converted to it (indicative rates). */
  displayCurrency?: string | null;
  /** Indicative exchange rates (USD per unit), the same table the Find a Room filters use. */
  rates?: Record<string, number> | null;
}) {
  const photo = card.roomDetails?.photos[0];
  const facts = factsOf(card);
  const price = priceView(card, displayCurrency, rates);
  const amount = price.main;
  const title = cardTitle(card);
  const place = [formatPlaceName(card.locationCity), card.locationRegion, card.locationCountry].filter(Boolean).join(", ");

  return (
    <article
      aria-label={`${title}. Potential room match, independently unverified.`}
      className="group grid grid-cols-1 overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-xs transition-all hover:border-slate-300 hover:shadow-md sm:grid-cols-[210px_1fr] dark:border-slate-800 dark:bg-slate-900"
    >
      {/* Photo section (same panel as a Zoiko Rooms card; a quiet placeholder when the source sent no photo) */}
      <div className={`relative overflow-hidden bg-slate-100 sm:min-h-[220px] dark:bg-slate-800 ${photo ? "min-h-[160px]" : "min-h-[52px]"}`}>
        {photo ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={photo}
            alt={`${humanType(card.roomType)} in ${card.locationCity ?? "this area"}`}
            loading="lazy"
            referrerPolicy="no-referrer"
            className="h-full w-full object-cover transition-transform duration-500 group-hover:scale-105"
          />
        ) : (
          <div
            aria-label="No photo provided by the source"
            role="img"
            className="flex h-full min-h-[52px] w-full flex-row items-center justify-center gap-2 text-slate-400 sm:min-h-[220px] sm:flex-col sm:gap-1.5"
          >
            <ImageOff className="h-6 w-6" />
            <span className="text-[11px] font-semibold">No photos from the source</span>
          </div>
        )}
      </div>

      {/* Content section */}
      <div className="flex flex-col justify-between gap-2.5 p-4">
        <div>
          <h3 className="font-heading text-base font-extrabold text-[#0B1B3F] dark:text-white">{title}</h3>
          <p className="mt-0.5 flex items-center gap-1 text-xs text-slate-500 dark:text-slate-400">
            <MapPin className="h-3 w-3 text-slate-400" />
            <span>Approx. location: {place || "Not given"}</span>
          </p>

          {/* Trust badge: the honest counterpart of "Property Verified" on a Zoiko Rooms card */}
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-bold text-amber-800 ring-1 ring-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:ring-amber-900/50">
              <ShieldAlert className="h-3 w-3" /> Potential room match — independently unverified
            </span>
          </div>

          {/* Availability line */}
          <div className="mt-2 flex items-center gap-1.5 text-xs font-bold text-[#93370D] dark:text-amber-400">
            <Clock className="h-3.5 w-3.5 shrink-0" />
            <span>{card.availabilityText ?? "Availability has not been confirmed"}</span>
          </div>
          {card.freshness && <p className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">{card.freshness}</p>}

          {/* Facts */}
          {facts.length > 0 && (
            <ul className="mt-2 flex flex-wrap gap-1.5" aria-label="Room facts">
              {facts.map((f, i) => (
                <li
                  key={f}
                  className={
                    i === 0 && card.roomDetails?.scope
                      ? "rounded-full bg-[#EEF3FF] px-2 py-0.5 text-[11px] font-bold text-[#1D3F8F] dark:bg-blue-950/40 dark:text-blue-300"
                      : "rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                  }
                >
                  {f}
                </li>
              ))}
            </ul>
          )}

          {details}
        </div>

        {/* Footer: price and the one action */}
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-t border-slate-100 pt-2.5 dark:border-slate-800">
          <div>
            {amount ? (
              <>
                <p className="font-heading text-lg font-extrabold text-[#0E2F73] dark:text-white">{amount}</p>
                <p className="text-[11px] text-slate-500 dark:text-slate-400">
                  / month{price.advertised ? ` · advertised at ${price.advertised}` : ""}
                </p>
                {price.advertised && (
                  <p className="text-[10px] text-slate-400 dark:text-slate-500">Converted at indicative rates</p>
                )}
              </>
            ) : (
              <p className="text-xs font-semibold text-slate-500">Price not given</p>
            )}
          </div>
          <div className={disabledAction ? "opacity-60" : undefined}>{action}</div>
        </div>
      </div>
    </article>
  );
}

/** The button style every card action uses, so the website and admin match the Zoiko Rooms "View Room" button. */
export const CARD_ACTION_CLASS =
  "rounded-xl bg-[#0E2F73] px-4 py-2 text-xs font-bold text-white transition-colors hover:bg-[#0B2560] disabled:cursor-not-allowed disabled:opacity-50";
