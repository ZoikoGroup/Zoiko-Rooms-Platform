"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { AlertTriangle, Building2, Calculator, Check, ChevronLeft, ChevronRight, FileEdit, Send, ShieldCheck } from "lucide-react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Modal } from "@/components/ui/Modal";
import { Switch } from "@/components/ui/Switch";
import { OpenJurisdiction, Property, Room } from "@/lib/types";
import {
  HostedListingInput,
  createHostedListing,
  createHostedProperty,
  createHostedRoom,
  errorMessage,
  getListingFeePrice,
  listHostedProperties,
  listHostedRooms,
  listOpenJurisdictions,
  submitHostedListingForReview,
} from "@/lib/user-api";
import { RegionSelect } from "@/components/user/RegionSelect";
import { ImageGalleryUploader } from "@/components/admin/ImageGalleryUploader";
import { ListingFilterFields, hasFurnishingAnswer } from "@/components/user/ListingFilterFields";
import { roomTypeChoices } from "@/lib/room-types";
import { formatCurrency, formatMoney, resolveImageUrl } from "@/lib/utils";
import { Field, inputClass, selectClass } from "@/components/user/ui";
import { useUserSession } from "@/components/user/UserSessionContext";

const MAX_LISTING_IMAGES = 10;

/** What happened when the host submitted: approval is automatic once every
 *  verification is complete, so the listing is live, waiting only for the
 *  Listing Fee, or (when something is still missing) saved as a draft. */
export type SubmitOutcome = { submitted: boolean; state: string; note?: string };

export function submitOutcomeMessage(outcome: SubmitOutcome): { text: string; tone: "success" | "error" } {
  if (outcome.state === "PUBLISHED") return { text: "Every check passed -- your listing is live.", tone: "success" };
  if (outcome.state === "APPROVED") {
    return { text: "Every check passed -- pay the Listing Fee and your listing goes live straight away.", tone: "success" };
  }
  if (outcome.state === "REVIEW") return { text: "Submitted -- this market reviews listings before they go live.", tone: "success" };
  if (outcome.note) return { text: `Saved as a draft. ${outcome.note}`, tone: "error" };
  return { text: "Draft listing created -- submit it from My Listings when you're ready.", tone: "success" };
}
export const SUPPORTED_CURRENCIES = ["INR", "GBP", "USD", "EUR", "CAD", "AUD", "AED", "SGD", "NZD"];

export function jurisdictionToCurrency(code?: string): string {
  if (!code) return "GBP";
  switch (code.toUpperCase()) {
    case "IN":
      return "INR";
    case "GB":
    case "UK":
      return "GBP";
    case "US":
      return "USD";
    case "AU":
      return "AUD";
    case "CA":
      return "CAD";
    case "NZ":
      return "NZD";
    case "SG":
      return "SGD";
    case "AE":
      return "AED";
    case "EU":
    case "DE":
    case "FR":
    case "ES":
    case "IT":
    case "NL":
    case "IE":
      return "EUR";
    default:
      return "GBP";
  }
}

const STEPS = ["Property", "Room", "Listing", "Photos", "Review"] as const;

type PropertyChoice =
  | { mode: "existing"; propertyId: number }
  | { mode: "new"; address: string; city: string; landmark: string; jurisdictionCode: string };
type RoomChoice = { mode: "existing"; roomId: number } | { mode: "new"; size: string; hasEnsuite: boolean };

interface ListingDetailsForm {
  name: string;
  roomType: string;
  location: string;
  pricePerNight: string;
  currency: string;
  minStayNights: string;
  availableFrom: string;
  guests: string;
  bedrooms: string;
  bathrooms: string;
  size: string;
  description: string;
  amenities: string[];
  images: string[];
  contactName: string;
  contactPhone: string;
  contactEmail: string;
}

function emptyDetails(contact: { name: string; phone: string; email: string }): ListingDetailsForm {
  return {
    name: "",
    roomType: "Private room",
    location: "",
    pricePerNight: "",
    currency: "GBP",
    minStayNights: "30",
    availableFrom: "",
    guests: "1",
    bedrooms: "1",
    bathrooms: "1",
    size: "0",
    description: "",
    amenities: [],
    images: [],
    contactName: contact.name,
    contactPhone: contact.phone,
    contactEmail: contact.email,
  };
}

/** One "List a Room" workflow spanning property -> room -> listing -> photos ->
 *  review, so a host never has to separately visit "My Properties" and "My
 *  Listings" just to publish their first room. Existing standalone Property/Room
 *  management (and listing editing) are untouched -- this is an additional,
 *  friendlier entry point on top of the same backend endpoints, not a
 *  replacement. Review offers "Save as Draft" (create only, same as before) or
 *  "Submit" (create, then submit -- approved automatically when identity,
 *  property and authority verification are complete). */
export function ListARoomWizard({
  open,
  onClose,
  onCreated,
  contact,
}: {
  open: boolean;
  onClose: () => void;
  /** The listing's state after "Submit" (or DRAFT for "Save as Draft"). */
  onCreated: (outcome: SubmitOutcome) => void;
  contact: { name: string; phone: string; email: string };
}) {
  const [step, setStep] = useState(0);
  const [properties, setProperties] = useState<Property[]>([]);
  const [regions, setRegions] = useState<OpenJurisdiction[]>([]);
  const [rooms, setRooms] = useState<Room[]>([]);
  const [loadingContext, setLoadingContext] = useState(true);

  const [propertyChoice, setPropertyChoice] = useState<PropertyChoice>({
    mode: "new",
    address: "",
    city: "",
    landmark: "",
    jurisdictionCode: "",
  });
  const [roomChoice, setRoomChoice] = useState<RoomChoice>({ mode: "new", size: "", hasEnsuite: false });
  // The bathroom filter reads the room's own en-suite setting, so the listing step just shows it.
  const selectedRoomBathroom: "Private" | "Shared" | null =
    roomChoice.mode === "new"
      ? roomChoice.hasEnsuite ? "Private" : "Shared"
      : (() => {
          const chosen = rooms.find((r) => r.id === roomChoice.roomId);
          return chosen ? (chosen.hasEnsuite ? "Private" : "Shared") : null;
        })();
  const [details, setDetails] = useState<ListingDetailsForm>(emptyDetails(contact));

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const { identityVerified } = useUserSession();

  // The Listing Fee is disclosed up front, for the market of the chosen
  // property. null = no region picked yet, so there is no price to show.
  const feeMarket =
    propertyChoice.mode === "existing"
      ? (properties.find((p) => p.id === propertyChoice.propertyId)?.jurisdictionCode ?? "")
      : propertyChoice.jurisdictionCode || null;
  const [feeNotice, setFeeNotice] = useState("");

  useEffect(() => {
    setFeeNotice("");
    if (!open || loadingContext || feeMarket === null) return;
    let cancelled = false;
    getListingFeePrice(feeMarket)
      .then((price) => {
        if (cancelled) return;
        const tax = price.taxAmount > 0 ? " incl. tax" : "";
        const period = price.durationDays ? ` for up to ${price.durationDays} days` : "";
        setFeeNotice(
          `Listing fee: ${formatMoney(price.totalAmount, price.currency)}${tax}, one-time${period}. Saving and submitting are free; ` +
            "you pay once the listing is approved, just before it's published.",
        );
      })
      .catch((err) => !cancelled && setFeeNotice(errorMessage(err, "")));
    return () => {
      cancelled = true;
    };
  }, [open, loadingContext, feeMarket]);

  const numericPrice = Number(details.pricePerNight) || 0;
  const numericMinStay = Math.max(1, Number(details.minStayNights) || 30);
  const totalStayPrice = numericPrice * numericMinStay;
  const totalMonthlyPrice = numericPrice * 30;

  useEffect(() => {
    if (!open) return;
    setStep(0);
    setError("");
    setDetails(emptyDetails(contact));
    setLoadingContext(true);
    Promise.all([listHostedProperties().catch(() => [] as Property[]), listOpenJurisdictions().catch(() => [] as OpenJurisdiction[])])
      .then(([owned, openRegions]) => {
        setProperties(owned);
        setRegions(openRegions);
        setPropertyChoice(
          owned.length > 0
            ? { mode: "existing", propertyId: owned[0].id }
            : // Region is never pre-selected: it decides which law governs the agreement,
              // so the host must pick it even when only one region is open.
              { mode: "new", address: "", city: "", landmark: "", jurisdictionCode: "" }
        );
        if (owned.length > 0 && owned[0].jurisdictionCode) {
          setDetails((d) => ({ ...d, currency: jurisdictionToCurrency(owned[0].jurisdictionCode) }));
        }
      })
      .finally(() => setLoadingContext(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (propertyChoice.mode === "existing") {
      const prop = properties.find((p) => p.id === propertyChoice.propertyId);
      if (prop?.jurisdictionCode) {
        setDetails((d) => ({ ...d, currency: jurisdictionToCurrency(prop.jurisdictionCode) }));
      }
    } else if (propertyChoice.mode === "new" && propertyChoice.jurisdictionCode) {
      setDetails((d) => ({ ...d, currency: jurisdictionToCurrency(propertyChoice.jurisdictionCode) }));
    }
  }, [propertyChoice, properties]);

  useEffect(() => {
    if (propertyChoice.mode !== "existing") {
      setRooms([]);
      setRoomChoice({ mode: "new", size: "", hasEnsuite: false });
      return;
    }
    listHostedRooms(propertyChoice.propertyId)
      .then((found) => {
        setRooms(found);
        setRoomChoice(found.length > 0 ? { mode: "existing", roomId: found[0].id } : { mode: "new", size: "", hasEnsuite: false });
      })
      .catch(() => setRooms([]));
  }, [propertyChoice]);

  function goNext() {
    setError("");
    if (step === 0) {
      if (propertyChoice.mode === "new" && (!propertyChoice.address.trim() || !propertyChoice.city.trim())) {
        setError("Enter an address and city, or pick an existing property.");
        return;
      }
      if (propertyChoice.mode === "new" && !propertyChoice.jurisdictionCode) {
        setError("Select the region this property is located in.");
        return;
      }
      // Reduce duplicate entry: default the listing's area/neighbourhood from the
      // property's own address instead of making the host retype it. Only fills
      // in an empty field -- never overwrites something they've already typed.
      if (!details.location.trim()) {
        const defaultLocation =
          propertyChoice.mode === "existing"
            ? properties.find((p) => p.id === propertyChoice.propertyId)?.address ?? ""
            : propertyChoice.address;
        if (defaultLocation) {
          setDetails((d) => ({ ...d, location: defaultLocation }));
        }
      }
    }
    if (step === 1) {
      if (roomChoice.mode === "new") {
        const size = Number(roomChoice.size || 0);
        if (!Number.isFinite(size) || size < 0) {
          setError("Enter a valid room size in square feet.");
          return;
        }
      }
    }
    if (step === 2) {
      if (!details.name.trim() || !details.location.trim()) {
        setError("Give the listing a name and an area/neighbourhood.");
        return;
      }
      const price = Number(details.pricePerNight);
      if (!Number.isFinite(price) || price <= 0) {
        setError("Enter a nightly price greater than zero.");
        return;
      }
      const minStay = Number(details.minStayNights);
      if (!Number.isFinite(minStay) || minStay < 30) {
        setError("Zoiko is a long-stay marketplace — the minimum stay must be at least 30 nights.");
        return;
      }
      // Renters filter by furnishing, so a listing that doesn't say is invisible to that filter.
      if (!hasFurnishingAnswer(details.amenities)) {
        setError("Choose Furnished, Part Furnished or Unfurnished so renters can find the room.");
        return;
      }
    }
    setStep((s) => Math.min(STEPS.length - 1, s + 1));
  }

  function goBack() {
    setError("");
    setStep((s) => Math.max(0, s - 1));
  }

  async function handleFinish(submitForReview: boolean) {
    const price = Number(details.pricePerNight);
    const minStay = Number(details.minStayNights);
    if (!details.name.trim() || !details.location.trim() || !Number.isFinite(price) || price <= 0 || !Number.isFinite(minStay) || minStay < 30) {
      // Should already be caught by goNext's per-step validation -- this only
      // guards against reaching Review some other way (e.g. browser back/forward).
      setError("Some listing details are missing or invalid. Go back to the Listing step to fix them.");
      return;
    }

    setError("");
    setSubmitting(true);
    try {
      let propertyId: number;
      let city: string;
      if (propertyChoice.mode === "existing") {
        propertyId = propertyChoice.propertyId;
        city = properties.find((p) => p.id === propertyId)?.city ?? "";
      } else {
        const created = await createHostedProperty({
          address: propertyChoice.address.trim(),
          city: propertyChoice.city.trim(),
          landmark: propertyChoice.landmark.trim() || undefined,
          jurisdictionCode: propertyChoice.jurisdictionCode,
        });
        propertyId = created.id;
        city = created.city;
      }

      let roomId: number;
      if (roomChoice.mode === "existing") {
        roomId = roomChoice.roomId;
      } else {
        const createdRoom = await createHostedRoom(propertyId, {
          size: Math.round(Number(roomChoice.size || 0)),
          hasEnsuite: roomChoice.hasEnsuite,
        });
        roomId = createdRoom.id;
      }

      const payload: HostedListingInput = {
        name: details.name.trim(),
        roomType: details.roomType.trim() || "Private room",
        city,
        location: details.location.trim(),
        pricePerNight: price,
        currency: details.currency,
        guests: Math.max(1, Number(details.guests) || 1),
        bedrooms: Number(details.bedrooms) || 0,
        bathrooms: Number(details.bathrooms) || 1,
        size: Number(details.size) || 0,
        description: details.description.trim(),
        amenities: details.amenities,
        images: details.images,
        minStayNights: Math.round(minStay),
        availableFrom: details.availableFrom || null,
        roomId,
        contactName: details.contactName.trim(),
        contactPhone: details.contactPhone.trim(),
        contactEmail: details.contactEmail.trim(),
        defaultMonthlyRent: Math.round(price * 30),
        defaultTermMonths: Math.max(1, Math.round(minStay / 30)),
      };
      const created = await createHostedListing(payload);
      let outcome: SubmitOutcome = { submitted: submitForReview, state: "DRAFT" };
      if (submitForReview) {
        // The listing exists now; a refused submit (verification still
        // missing) leaves it as a draft rather than failing the whole wizard.
        try {
          outcome = { submitted: true, state: (await submitHostedListingForReview(created.id)).state };
        } catch (err) {
          outcome = { submitted: true, state: "DRAFT", note: errorMessage(err, "It couldn't be submitted yet.") };
        }
      }
      onCreated(outcome);
    } catch (err) {
      setError(errorMessage(err, "Could not create the listing."));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="List a Room" size="xl">
      <div className="space-y-5">
        <div className="flex items-center gap-2">
          {STEPS.map((label, i) => (
            <div key={label} className={`flex items-center gap-2 ${i === step ? "flex-auto" : "min-w-0 flex-1"}`}>
              <span
                className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold ${
                  i < step
                    ? "bg-primary-700 text-white"
                    : i === step
                      ? "bg-primary-100 text-primary-800 ring-2 ring-primary-600 dark:bg-primary-500/20 dark:text-primary-200"
                      : "bg-slate-100 text-slate-400 dark:bg-slate-800"
                }`}
              >
                {i < step ? <Check className="h-3.5 w-3.5" /> : i + 1}
              </span>
              {/* On a phone only the current step is named, so all five steps fit on one line. */}
              <span className={`shrink-0 whitespace-nowrap text-xs font-medium ${i === step ? "text-primary-900 dark:text-white" : "hidden text-slate-400 sm:inline"}`}>
                {label}
              </span>
              {i < STEPS.length - 1 && <span className="h-px flex-1 bg-slate-100 dark:bg-slate-800" />}
            </div>
          ))}
        </div>

        {loadingContext ? (
          <p className="py-8 text-center text-sm text-slate-400">Loading your properties...</p>
        ) : (
          <div className="max-h-[55vh] space-y-4 overflow-y-auto pr-1">
            {feeNotice && (
              <p className="rounded-xl bg-primary-50 px-4 py-2.5 text-xs text-primary-900 dark:bg-primary-500/10 dark:text-primary-200">
                {feeNotice}
              </p>
            )}
            {step === 0 && (
              <div className="space-y-3">
                <p className="text-xs text-slate-500 dark:text-slate-400">Which property is this room in?</p>
                {properties.map((property) => (
                  <label
                    key={property.id}
                    className={`flex cursor-pointer items-center gap-3 rounded-xl px-4 py-3 ring-1 transition-colors ${
                      propertyChoice.mode === "existing" && propertyChoice.propertyId === property.id
                        ? "bg-primary-50 ring-primary-300 dark:bg-primary-500/10 dark:ring-primary-500/40"
                        : "bg-slate-50 ring-slate-100 dark:bg-slate-800/60 dark:ring-white/5"
                    }`}
                  >
                    <input
                      type="radio"
                      name="property-choice"
                      checked={propertyChoice.mode === "existing" && propertyChoice.propertyId === property.id}
                      onChange={() => setPropertyChoice({ mode: "existing", propertyId: property.id })}
                    />
                    <span>
                      <span className="block text-sm font-semibold text-slate-700 dark:text-slate-200">{property.address}</span>
                      <span className="block text-xs text-slate-400">
                        {property.city} · {property.jurisdictionCode}
                      </span>
                    </span>
                  </label>
                ))}

                <label
                  className={`flex cursor-pointer items-center gap-3 rounded-xl px-4 py-3 ring-1 transition-colors ${
                    propertyChoice.mode === "new"
                      ? "bg-primary-50 ring-primary-300 dark:bg-primary-500/10 dark:ring-primary-500/40"
                      : "bg-slate-50 ring-slate-100 dark:bg-slate-800/60 dark:ring-white/5"
                  }`}
                >
                  <input
                    type="radio"
                    name="property-choice"
                    checked={propertyChoice.mode === "new"}
                    onChange={() =>
                      setPropertyChoice({ mode: "new", address: "", city: "", landmark: "", jurisdictionCode: "" })
                    }
                  />
                  <span className="flex items-center gap-1.5 text-sm font-semibold text-slate-700 dark:text-slate-200">
                    <Building2 className="h-4 w-4" /> Add a new property
                  </span>
                </label>

                {propertyChoice.mode === "new" && (
                  <div className="grid grid-cols-1 gap-3 pl-4 sm:grid-cols-2">
                    <Field label="Address">
                      <input
                        value={propertyChoice.address}
                        onChange={(e) => setPropertyChoice({ ...propertyChoice, address: e.target.value })}
                        placeholder="14 Linking Road, Bandra West"
                        className={inputClass}
                      />
                    </Field>
                    <Field label="City">
                      <input
                        value={propertyChoice.city}
                        onChange={(e) => setPropertyChoice({ ...propertyChoice, city: e.target.value })}
                        placeholder="Mumbai"
                        className={inputClass}
                      />
                    </Field>
                    <Field
                      label="Nearby landmark (optional)"
                      hint="Only used as a backup if a property verification document doesn't clearly match the full address."
                    >
                      <input
                        value={propertyChoice.landmark}
                        onChange={(e) => setPropertyChoice({ ...propertyChoice, landmark: e.target.value })}
                        placeholder="Near Bandra Bandstand"
                        className={inputClass}
                      />
                    </Field>
                    <div className="sm:col-span-2">
                      <RegionSelect
                        regions={regions}
                        value={propertyChoice.jurisdictionCode}
                        onChange={(code) => setPropertyChoice({ ...propertyChoice, jurisdictionCode: code })}
                      />
                    </div>
                  </div>
                )}
              </div>
            )}

            {step === 1 && (
              <div className="space-y-3">
                <p className="text-xs text-slate-500 dark:text-slate-400">Which room are you listing?</p>
                {rooms.map((room) => (
                  <label
                    key={room.id}
                    className={`flex cursor-pointer items-center gap-3 rounded-xl px-4 py-3 ring-1 transition-colors ${
                      roomChoice.mode === "existing" && roomChoice.roomId === room.id
                        ? "bg-primary-50 ring-primary-300 dark:bg-primary-500/10 dark:ring-primary-500/40"
                        : "bg-slate-50 ring-slate-100 dark:bg-slate-800/60 dark:ring-white/5"
                    }`}
                  >
                    <input
                      type="radio"
                      name="room-choice"
                      checked={roomChoice.mode === "existing" && roomChoice.roomId === room.id}
                      onChange={() => setRoomChoice({ mode: "existing", roomId: room.id })}
                    />
                    <span className="block text-sm font-semibold text-slate-700 dark:text-slate-200">
                      Room #{room.id} — {room.size > 0 ? `${room.size} sq ft` : "size not set"} ·{" "}
                      {room.hasEnsuite ? "En-suite" : "Shared bathroom"}
                    </span>
                  </label>
                ))}

                <label
                  className={`flex cursor-pointer items-center gap-3 rounded-xl px-4 py-3 ring-1 transition-colors ${
                    roomChoice.mode === "new"
                      ? "bg-primary-50 ring-primary-300 dark:bg-primary-500/10 dark:ring-primary-500/40"
                      : "bg-slate-50 ring-slate-100 dark:bg-slate-800/60 dark:ring-white/5"
                  }`}
                >
                  <input
                    type="radio"
                    name="room-choice"
                    checked={roomChoice.mode === "new"}
                    onChange={() => setRoomChoice({ mode: "new", size: "", hasEnsuite: false })}
                  />
                  <span className="text-sm font-semibold text-slate-700 dark:text-slate-200">Add a new room</span>
                </label>

                {roomChoice.mode === "new" && (
                  <div className="space-y-3 pl-4">
                    <p className="rounded-xl bg-slate-50 px-4 py-3 text-xs text-slate-500 dark:bg-slate-800/60 dark:text-slate-400">
                      Zoiko only hosts private rooms for 30+ night stays, so every room is created as a private room.
                    </p>
                    <Field label="Size (sq ft)">
                      <input
                        inputMode="numeric"
                        value={roomChoice.size}
                        onChange={(e) => setRoomChoice({ ...roomChoice, size: e.target.value })}
                        placeholder="180"
                        className={inputClass}
                      />
                    </Field>
                    <div className="flex items-center justify-between rounded-xl bg-slate-50 px-4 py-3 dark:bg-slate-800/60">
                      <span className="text-sm font-medium text-slate-600 dark:text-slate-300">Has a private en-suite</span>
                      <Switch
                        checked={roomChoice.hasEnsuite}
                        onChange={(checked) => setRoomChoice({ ...roomChoice, hasEnsuite: checked })}
                      />
                    </div>
                  </div>
                )}
              </div>
            )}

            {step === 2 && (
              <div className="space-y-4">
                <Field label="Listing name">
                  <input
                    value={details.name}
                    onChange={(e) => setDetails((d) => ({ ...d, name: e.target.value }))}
                    placeholder="Sunlit private room in Bandra West"
                    className={inputClass}
                  />
                </Field>

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <Field label="Area / neighbourhood">
                    <input
                      value={details.location}
                      onChange={(e) => setDetails((d) => ({ ...d, location: e.target.value }))}
                      placeholder="Bandra West"
                      className={inputClass}
                    />
                  </Field>
                  <Field label="Room type">
                    <select
                      value={details.roomType}
                      onChange={(e) => setDetails((d) => ({ ...d, roomType: e.target.value }))}
                      className={selectClass}
                    >
                      {roomTypeChoices(details.roomType).map((type) => (
                        <option key={type} value={type}>
                          {type}
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field label="Price per night">
                    <input
                      inputMode="decimal"
                      value={details.pricePerNight}
                      onChange={(e) => setDetails((d) => ({ ...d, pricePerNight: e.target.value }))}
                      placeholder="1800"
                      className={inputClass}
                    />
                  </Field>
                  <Field label="Currency">
                    <select
                      value={details.currency}
                      onChange={(e) => setDetails((d) => ({ ...d, currency: e.target.value }))}
                      className={selectClass}
                    >
                      {SUPPORTED_CURRENCIES.map((code) => (
                        <option key={code} value={code}>
                          {code}
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field label="Minimum stay (nights)" hint="30 or more.">
                    <input
                      inputMode="numeric"
                      value={details.minStayNights}
                      onChange={(e) => setDetails((d) => ({ ...d, minStayNights: e.target.value }))}
                      className={inputClass}
                    />
                  </Field>
                  <Field label="Available from (optional)" hint="The first day a renter can move in. Leave empty if it's free now.">
                    <input
                      type="date"
                      min={new Date().toISOString().slice(0, 10)}
                      value={details.availableFrom}
                      onChange={(e) => setDetails((d) => ({ ...d, availableFrom: e.target.value }))}
                      className={inputClass}
                    />
                  </Field>
                  <div className="flex flex-col justify-center rounded-xl bg-slate-50 px-4 py-3 text-xs text-slate-500 dark:bg-slate-800/60 dark:text-slate-400">
                    <span className="font-semibold text-slate-700 dark:text-slate-200">Long-stay marketplace policy</span>
                    <span>Zoiko hosts long-term stays with a mandatory minimum of 30 nights.</span>
                  </div>

                  {/* Dynamic Total Room Price Calculation Box */}
                  <div className="sm:col-span-2 overflow-hidden rounded-2xl border border-primary-200 bg-gradient-to-br from-primary-50/70 via-white to-blue-50/40 p-4 shadow-xs dark:border-primary-900/40 dark:from-primary-950/30 dark:via-slate-900/50 dark:to-slate-800/40">
                    <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                      <div className="space-y-1">
                        <div className="flex items-center gap-2">
                          <span className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-primary-700 dark:text-primary-300 font-heading">
                            <Calculator className="h-3.5 w-3.5 text-primary-600 dark:text-primary-400" />
                            Total Room Price
                          </span>
                          <span className="rounded-full bg-primary-100 px-2 py-0.5 text-[10px] font-bold text-primary-800 dark:bg-primary-900/60 dark:text-primary-200">
                            {details.currency}
                          </span>
                        </div>
                        <div className="flex items-baseline gap-2">
                          <span className="font-heading text-2xl font-extrabold text-primary-900 dark:text-white">
                            {numericPrice > 0 ? formatCurrency(totalStayPrice, details.currency) : "—"}
                          </span>
                          <span className="text-xs text-slate-500 dark:text-slate-400">
                            total for {numericMinStay} nights stay
                          </span>
                        </div>
                      </div>

                      <div className="rounded-xl border border-primary-100 bg-white/90 px-4 py-2.5 text-right shadow-xs dark:border-white/10 dark:bg-slate-800/90 sm:self-center">
                        <div className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
                          Estimated Monthly Rent (30 nights)
                        </div>
                        <div className="font-heading text-base font-bold text-primary-900 dark:text-white">
                          {numericPrice > 0 ? formatCurrency(totalMonthlyPrice, details.currency) : "—"}
                          <span className="text-xs font-normal text-slate-400"> / month</span>
                        </div>
                      </div>
                    </div>

                    <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-primary-100/70 pt-2.5 text-xs text-slate-600 dark:border-white/5 dark:text-slate-300">
                      <span>
                        Nightly rate: <strong className="font-semibold text-primary-950 dark:text-white">{numericPrice > 0 ? formatCurrency(numericPrice, details.currency) : "—"}</strong> / night
                      </span>
                      <span className="text-slate-300 dark:text-slate-600">•</span>
                      <span>
                        Selected currency: <strong className="font-semibold text-primary-950 dark:text-white">{details.currency}</strong>
                      </span>
                      {numericPrice > 0 && (
                        <>
                          <span className="text-slate-300 dark:text-slate-600">•</span>
                          <span>
                            Calculation: <span className="font-mono text-[11px] font-semibold text-slate-700 dark:text-slate-200">{formatCurrency(numericPrice, details.currency)} × {numericMinStay} nights = {formatCurrency(totalStayPrice, details.currency)}</span>
                          </span>
                        </>
                      )}
                    </div>
                  </div>
                  <Field label="Guests">
                    <input
                      inputMode="numeric"
                      value={details.guests}
                      onChange={(e) => setDetails((d) => ({ ...d, guests: e.target.value }))}
                      className={inputClass}
                    />
                  </Field>
                  <Field label="Bedrooms">
                    <input
                      inputMode="numeric"
                      value={details.bedrooms}
                      onChange={(e) => setDetails((d) => ({ ...d, bedrooms: e.target.value }))}
                      className={inputClass}
                    />
                  </Field>
                  <Field label="Bathrooms">
                    <input
                      inputMode="numeric"
                      value={details.bathrooms}
                      onChange={(e) => setDetails((d) => ({ ...d, bathrooms: e.target.value }))}
                      className={inputClass}
                    />
                  </Field>
                  <Field label="Size (sq ft)">
                    <input
                      inputMode="numeric"
                      value={details.size}
                      onChange={(e) => setDetails((d) => ({ ...d, size: e.target.value }))}
                      className={inputClass}
                    />
                  </Field>
                </div>

                <Field label="Description">
                  <textarea
                    value={details.description}
                    onChange={(e) => setDetails((d) => ({ ...d, description: e.target.value }))}
                    rows={3}
                    placeholder="Quiet furnished room with a study desk, 10 minutes from the station..."
                    className={inputClass}
                  />
                </Field>

                <ListingFilterFields
                  amenities={details.amenities}
                  onChange={(amenities) => setDetails((d) => ({ ...d, amenities }))}
                  bathroom={selectedRoomBathroom}
                />

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                  <Field label="Contact name">
                    <input
                      value={details.contactName}
                      onChange={(e) => setDetails((d) => ({ ...d, contactName: e.target.value }))}
                      className={inputClass}
                    />
                  </Field>
                  <Field label="Contact phone">
                    <input
                      value={details.contactPhone}
                      onChange={(e) => setDetails((d) => ({ ...d, contactPhone: e.target.value }))}
                      className={inputClass}
                    />
                  </Field>
                  <Field label="Contact email">
                    <input
                      value={details.contactEmail}
                      onChange={(e) => setDetails((d) => ({ ...d, contactEmail: e.target.value }))}
                      className={inputClass}
                    />
                  </Field>
                </div>
              </div>
            )}

            {step === 3 && (
              <div className="space-y-3">
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Add photos of the room. The first photo is used as the cover image shown in search results.
                </p>
                <ImageGalleryUploader
                  images={details.images}
                  onChange={(images) => setDetails((d) => ({ ...d, images }))}
                  uploadUrl="/api/users/hosting/uploads/images"
                  maxImages={MAX_LISTING_IMAGES}
                />
              </div>
            )}

            {step === 4 && (
              <div className="space-y-4">
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Review your listing before saving. You can save it as a draft and come back later, or submit it.
                  Once your identity, property and authority are verified it&apos;s approved automatically and goes
                  live as soon as the Listing Fee is paid.
                </p>

                {identityVerified ? (
                  <div className="flex items-start gap-2 rounded-xl bg-emerald-50 px-4 py-3 text-xs text-emerald-700 ring-1 ring-emerald-200 dark:bg-emerald-500/10 dark:text-emerald-300 dark:ring-emerald-500/20">
                    <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    <span>Your identity is verified — once the property and your authority to let it are verified, this listing is approved automatically.</span>
                  </div>
                ) : (
                  <div className="flex flex-col gap-2 rounded-xl bg-amber-50 px-4 py-3 text-xs text-amber-700 ring-1 ring-amber-200 sm:flex-row sm:items-center sm:justify-between dark:bg-amber-500/10 dark:text-amber-300 dark:ring-amber-500/20">
                    <span className="flex items-start gap-2">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                      <span>
                        Your identity isn&apos;t verified yet. You can still save or submit this listing, but a
                        Zoiko admin won&apos;t be able to publish it until your identity is verified.
                      </span>
                    </span>
                    <Link href="/account/identity" className="shrink-0 font-semibold underline underline-offset-2">
                      Verify my identity
                    </Link>
                  </div>
                )}

                <div className="space-y-1 rounded-xl bg-slate-50 p-4 text-xs text-slate-500 ring-1 ring-slate-100 dark:bg-slate-800/60 dark:text-slate-400 dark:ring-white/10">
                  <p className="font-semibold text-primary-900 dark:text-white">Next: verify the property and your authority</p>
                  <p>
                    After you finish, open My Properties to verify this property&apos;s address and your authority to
                    list it (as owner, agent, property manager or tenant). Both are needed before the listing can go live.
                  </p>
                </div>

                <div className="overflow-hidden rounded-xl ring-1 ring-slate-100 dark:ring-white/10">
                  {details.images[0] ? (
                    /* eslint-disable-next-line @next/next/no-img-element */
                    <img src={resolveImageUrl(details.images[0])} alt={details.name} className="h-40 w-full object-cover" />
                  ) : (
                    <div className="flex h-24 w-full items-center justify-center bg-slate-50 text-xs text-slate-400 dark:bg-slate-800">
                      No photos added
                    </div>
                  )}
                  <div className="space-y-2 bg-slate-50 p-4 dark:bg-slate-800/60">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="font-heading text-sm font-bold text-primary-900 dark:text-white">
                        {details.name || "Untitled listing"}
                      </p>
                      <Badge tone="neutral">{details.roomType}</Badge>
                    </div>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      {details.location || "No area set"}
                      {propertyChoice.mode === "existing"
                        ? ` — ${properties.find((p) => p.id === propertyChoice.propertyId)?.address ?? ""}`
                        : propertyChoice.address
                          ? ` — ${propertyChoice.address}, ${propertyChoice.city}`
                          : ""}
                    </p>
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-baseline gap-2">
                        <p className="font-heading text-base font-bold text-primary-900 dark:text-white">
                          {details.pricePerNight ? formatCurrency(totalStayPrice, details.currency) : "—"}
                        </p>
                        <span className="text-xs font-semibold text-primary-700 dark:text-primary-300">
                          total room price for {details.minStayNights} nights ({details.currency})
                        </span>
                      </div>
                      <p className="text-xs text-slate-500 dark:text-slate-400">
                        {details.pricePerNight ? formatCurrency(numericPrice, details.currency) : "—"} / night ·{" "}
                        <span className="font-medium text-slate-700 dark:text-slate-200">
                          {details.pricePerNight ? formatCurrency(totalMonthlyPrice, details.currency) : "—"} / month
                        </span>
                      </p>
                    </div>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      {details.guests} guest{details.guests === "1" ? "" : "s"} · {details.bedrooms} bedroom
                      {details.bedrooms === "1" ? "" : "s"} · {details.bathrooms} bathroom{details.bathrooms === "1" ? "" : "s"}
                      {Number(details.size) > 0 ? ` · ${details.size} sq ft` : ""} · {details.images.length} photo
                      {details.images.length === 1 ? "" : "s"}
                    </p>
                  </div>
                </div>
              </div>
            )}
          </div>
        )}

        {error && (
          <p className="rounded-lg bg-accent-50 px-3 py-2 text-xs font-medium text-accent-700 ring-1 ring-accent-200">
            {error}
          </p>
        )}

        <div className="flex justify-between gap-2 pt-1">
          <Button type="button" variant="ghost" onClick={step === 0 ? onClose : goBack}>
            {step === 0 ? "Cancel" : (
              <>
                <ChevronLeft className="h-4 w-4" /> Back
              </>
            )}
          </Button>
          {step < STEPS.length - 1 ? (
            <Button type="button" onClick={goNext} disabled={loadingContext}>
              Next <ChevronRight className="h-4 w-4" />
            </Button>
          ) : (
            <div className="flex gap-2">
              <Button type="button" variant="outline" onClick={() => handleFinish(false)} loading={submitting}>
                <FileEdit className="h-4 w-4" /> Save as Draft
              </Button>
              <Button type="button" onClick={() => handleFinish(true)} loading={submitting}>
                <Send className="h-4 w-4" /> Submit
              </Button>
            </div>
          )}
        </div>
      </div>
    </Modal>
  );
}
