import { ApiError, apiClientFetch } from "@/lib/api-client";
import {
  RentalConversation,
  RentalMessage,
  RenterThread,
  SupportTicket,
  SupportTicketInput,
  HostRentalRecord,
  HostRefund,
  HabitabilityIncident,
  HabitabilitySeverity,
  UserPreferences,
  AccountClosureCheck,
  UserProfile,
  AgreementAmendment,
  Agreement,
  Application,
  ListingAgreementDetails,
  AuthorityRecord,
  AuthorityRelationshipType,
  AutopayMandate,
  BookingChangeRequest,
  ConditionRating,
  ConditionReportItem,
  ConditionReportType,
  DisclosureRequirement,
  DisputeCaseCreate,
  DisputeCaseExportRead,
  DisputeCaseRead,
  DisputeClaimCreate,
  PaymentDisputePartyAction,
  DisputeClaimRead,
  DisputeDeadlineRead,
  DisputeCaseMessageRead,
  DisputeEvidenceRead,
  DisputeExternalProceedingRead,
  DisputePartyRead,
  DisputeSettlementRead,
  DisputeSettlementRespondAction,
  EvidenceArtifact,
  HandoverEvent,
  HostedListing,
  IdentityVerificationRecord,
  ListingFeeCheckoutSession,
  ListingFeeListingStatus,
  ListingFeePayment,
  ListingFeeQuote,
  ListingFeeRefund,
  Occupancy,
  Offer,
  PaymentConnection,
  PaymentPreview,
  PreMoveInCancellationResult,
  OpenJurisdiction,
  PaymentCapabilities,
  Property,
  PropertyVerification,
  PublicListing,
  PublicListingsPage,
  PublishEligibility,
  RefundEntitlement,
  RentalPaymentCorrection,
  RentalPaymentDiscrepancyReason,
  RentalPaymentDispute,
  RentalPaymentInstruction,
  PaymentMethodCatalog,
  PaymentMethodCategory,
  PaymentMethodContext,
  RentalPaymentExcessAllocation,
  RentalPaymentInstructionMethod,
  RentalPaymentObligation,
  RentalPaymentObligationsPage,
  RentalPaymentReturn,
  RentalPaymentReturnCandidate,
  RentalPaymentReturnKind,
  RentalPaymentTimelinePage,
  RentalTransactionRecord,
  RenterVerificationStatus,
  Room,
  SimulatedPayment,
  SubletArrangementType,
  SubletRenterLookup,
  SubletRequest,
  TerminationCase,
  TerminationCasePreview,
  UserApplication,
  UserOccupancy,
  DepositClaim,
  DepositRecord,
} from "@/lib/types";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/**
 * Typed clients for the USER-facing backend surface. Every path here is an endpoint
 * that already exists on the FastAPI app -- nothing is invented. Auth is the
 * `zoiko_user_token` cookie, sent automatically by `apiClientFetch`.
 */

/** Pulls a readable message out of whatever the API layer threw. */
export function errorMessage(err: unknown, fallback = "Something went wrong. Please try again."): string {
  if (err instanceof ApiError) return err.message || fallback;
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

// --- Identity verification -------------------------------------------------

export function listIdentityVerifications(): Promise<IdentityVerificationRecord[]> {
  return apiClientFetch<IdentityVerificationRecord[]>("/api/users/identity-verifications");
}

/** ZR-ENG-CLR-012 Section 19: the renter's own identity + occupancy-eligibility
 *  status summary, scoped server-side to their own party. */
export function getMyVerificationStatus(): Promise<RenterVerificationStatus> {
  return apiClientFetch<RenterVerificationStatus>("/api/users/verification-status");
}


// --- Renting ---------------------------------------------------------------

/** Public catalogue of PUBLISHED listings -- the inventory a user can apply to. */
export interface PublicListingFilters {
  city?: string;
  minPrice?: number;
  maxPrice?: number;
  roomType?: string;
  amenities?: string[];
  limit?: number;
  offset?: number;
}

/** Server-side filtered + paginated search over PUBLISHED listings. Filtering
 *  happens entirely in the backend query -- never fetch everything and filter
 *  client-side. */
export function listPublicListings(filters: PublicListingFilters = {}): Promise<PublicListingsPage> {
  const params = new URLSearchParams();
  if (filters.city) params.set("city", filters.city);
  if (filters.minPrice != null) params.set("min_price", String(filters.minPrice));
  if (filters.maxPrice != null) params.set("max_price", String(filters.maxPrice));
  if (filters.roomType) params.set("room_type", filters.roomType);
  if (filters.amenities?.length) params.set("amenities", filters.amenities.join(","));
  params.set("limit", String(filters.limit ?? 20));
  params.set("offset", String(filters.offset ?? 0));
  return apiClientFetch<PublicListingsPage>(`/api/public/listings?${params.toString()}`);
}

/** Every public listing, read page by page. The endpoint returns at most 100 per request, so a
 *  single call silently drops everything after the first 100 rooms. Stops when the server says
 *  there is no more, and at a sanity cap so a misbehaving server can't loop forever. */
export async function listAllPublicListings(
  filters: Omit<PublicListingFilters, "limit" | "offset"> = {},
  maxListings = 2000,
): Promise<PublicListingsPage> {
  const pageSize = 100;
  const items: PublicListingsPage["items"] = [];
  let total = 0;
  while (items.length < maxListings) {
    const page = await listPublicListings({ ...filters, limit: pageSize, offset: items.length });
    total = page.total;
    items.push(...page.items);
    if (!page.hasMore || page.items.length === 0) break;
  }
  return { items, limit: pageSize, offset: 0, total, hasMore: items.length < total };
}

/** Single-listing detail view -- same PUBLISHED-only visibility as the list endpoint. */
export function getPublicListing(listingId: string): Promise<PublicListing> {
  return apiClientFetch<PublicListing>(`/api/public/listings/${listingId}`);
}

export function submitRentalApplication(payload: {
  listingId: string;
  message?: string;
  desiredMoveIn?: string | null;
}): Promise<UserApplication> {
  return apiClientFetch<UserApplication>("/api/users/rentals/applications", {
    method: "POST",
    body: JSON.stringify({ message: "", desiredMoveIn: null, ...payload }),
  });
}

export function listRentalApplications(): Promise<UserApplication[]> {
  return apiClientFetch<UserApplication[]>("/api/users/rentals/applications");
}

export function getRentalApplication(applicationId: number): Promise<UserApplication> {
  return apiClientFetch<UserApplication>(`/api/users/rentals/applications/${applicationId}`);
}

export function withdrawRentalApplication(applicationId: number): Promise<UserApplication> {
  return apiClientFetch<UserApplication>(`/api/users/rentals/applications/${applicationId}/withdraw`, {
    method: "POST",
  });
}

export function getOwnOffer(applicationId: number): Promise<Offer> {
  return apiClientFetch<Offer>(`/api/users/rentals/applications/${applicationId}/offer`);
}

/** overrideReason: only needed when the occupant-overlap check comes back
 *  BLOCK (ZR-ENG-CLR-001 Rule 6/Section 9) -- the renter self-declares why
 *  they still want to proceed, captured on the offer for later admin
 *  review. Leave blank for a normal accept. */
export function acceptOwnOffer(offerId: number, overrideReason?: string): Promise<Offer> {
  return apiClientFetch<Offer>(`/api/users/rentals/offers/${offerId}/accept`, {
    method: "POST",
    body: JSON.stringify({ overrideReason: overrideReason ?? "" }),
  });
}

export function declineOwnOffer(offerId: number): Promise<Offer> {
  return apiClientFetch<Offer>(`/api/users/rentals/offers/${offerId}/decline`, { method: "POST" });
}

/** Renter's counter to a sent offer: the rent/deposit they can pay instead.
 *  startDate/termMonths omitted = keep the current terms' values. */
export function counterOwnOffer(
  offerId: number,
  payload: { monthlyRent: number; depositAmount: number; startDate?: string | null; termMonths?: number | null; message?: string }
): Promise<Offer> {
  return apiClientFetch<Offer>(`/api/users/rentals/offers/${offerId}/counter`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function signOwnAgreement(agreementId: number): Promise<Agreement> {
  return apiClientFetch<Agreement>(`/api/users/rentals/agreements/${agreementId}/sign`, { method: "POST" });
}

export function listOwnAgreementDisclosures(agreementId: number): Promise<DisclosureRequirement[]> {
  return apiClientFetch<DisclosureRequirement[]>(`/api/users/rentals/agreements/${agreementId}/disclosures`);
}

export function acknowledgeOwnDisclosure(agreementId: number, disclosureId: number): Promise<DisclosureRequirement> {
  return apiClientFetch<DisclosureRequirement>(
    `/api/users/rentals/agreements/${agreementId}/disclosures/${disclosureId}/acknowledge`, { method: "POST" },
  );
}

export function listOccupancies(): Promise<UserOccupancy[]> {
  return apiClientFetch<UserOccupancy[]>("/api/users/rentals/occupancies");
}

export function getOccupancy(occupancyId: number): Promise<UserOccupancy> {
  return apiClientFetch<UserOccupancy>(`/api/users/rentals/occupancies/${occupancyId}`);
}

/** Rental Transaction Record wireframe: a computed, read-only composite over
 *  this occupancy's own Application/Offer/Agreement, payments, handover,
 *  sublet and termination records -- see backend/app/crud/
 *  rental_transaction_record.py. Renter-scoped: 403s for another renter's
 *  occupancy, same as getOccupancy above. */
export function getRentalTransactionRecord(occupancyId: number): Promise<RentalTransactionRecord> {
  return apiClientFetch<RentalTransactionRecord>(`/api/users/rentals/occupancies/${occupancyId}/transaction-record`);
}

/** Move-in checklist: records that the renter reviewed the verified payment recipient. */
export function reviewPaymentRecipient(occupancyId: number): Promise<UserOccupancy> {
  return apiClientFetch<UserOccupancy>(`/api/users/rentals/occupancies/${occupancyId}/payment-recipient/review`, {
    method: "POST",
  });
}

export function confirmHandoverReceipt(occupancyId: number): Promise<HandoverEvent> {
  return apiClientFetch<HandoverEvent>(`/api/users/rentals/occupancies/${occupancyId}/handover/receipt`, {
    method: "POST",
    body: JSON.stringify({ evidenceRef: "", notes: "" }),
  });
}

/** Section 9 gap: the move-out mirror of confirmHandoverReceipt above --
 *  previously a naturally-expiring tenancy had no renter-notice step. */
export function giveMoveOutNotice(occupancyId: number, notes: string): Promise<HandoverEvent> {
  return apiClientFetch<HandoverEvent>(`/api/users/rentals/occupancies/${occupancyId}/move-out/notice`, {
    method: "POST",
    body: JSON.stringify({ notes }),
  });
}

export function confirmMoveOutReady(occupancyId: number, notes: string): Promise<HandoverEvent> {
  return apiClientFetch<HandoverEvent>(`/api/users/rentals/occupancies/${occupancyId}/move-out/ready`, {
    method: "POST",
    body: JSON.stringify({ notes }),
  });
}

/** Section 9 gap: move-in/move-out condition report (photos + notes). */
export function listOwnConditionReport(occupancyId: number, reportType?: ConditionReportType): Promise<ConditionReportItem[]> {
  const query = reportType ? `?report_type=${reportType}` : "";
  return apiClientFetch<ConditionReportItem[]>(`/api/users/rentals/occupancies/${occupancyId}/condition-report${query}`);
}

export function addOwnConditionReportItem(
  occupancyId: number,
  payload: { reportType: ConditionReportType; area?: string; conditionRating?: ConditionRating; notes?: string; file?: File | null },
): Promise<ConditionReportItem> {
  const form = new FormData();
  form.set("report_type", payload.reportType);
  if (payload.area) form.set("area", payload.area);
  if (payload.conditionRating) form.set("condition_rating", payload.conditionRating);
  if (payload.notes) form.set("notes", payload.notes);
  if (payload.file) form.set("file", payload.file);
  return apiClientFetch<ConditionReportItem>(`/api/users/rentals/occupancies/${occupancyId}/condition-report`, {
    method: "POST",
    body: form,
  });
}

export function lookupSubletRenter(email: string): Promise<SubletRenterLookup> {
  return apiClientFetch<SubletRenterLookup>(`/api/users/rentals/sublet-lookup?email=${encodeURIComponent(email)}`);
}

/** ZR-SUB-003 Section 8 sublet.uiTerm -- the jurisdiction-resolved word for
 *  "sublet" (e.g. "sublease" elsewhere), fetched before the create wizard
 *  renders. Every jurisdiction defaults to "sublet" today, so this is real,
 *  wired infrastructure with no visible effect yet -- see its own schema
 *  docstring. */
export function getOwnSubletTerminology(occupancyId: number): Promise<{ uiTerm: string }> {
  return apiClientFetch<{ uiTerm: string }>(`/api/users/rentals/occupancies/${occupancyId}/sublet-terminology`);
}

/** Section 7 gap: cancel a signed-but-not-moved-in booking, with a real
 *  refund (minus any cancellation fee outside the free-cancellation
 *  window) -- not just a status flip. */
export function cancelOwnBookingBeforeMoveIn(
  occupancyId: number, reason: string
): Promise<PreMoveInCancellationResult> {
  return apiClientFetch<PreMoveInCancellationResult>(`/api/users/rentals/occupancies/${occupancyId}/cancel-before-move-in`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

// -- Section 6 gap: termination cases + refund entitlements -- previously
// had a complete backend and zero renter-facing UI anywhere.

export function previewOwnTermination(
  occupancyId: number, payload: { causeCode: string; proposedEffectiveDate?: string; evidenceRefs?: string[] }
): Promise<TerminationCasePreview> {
  return apiClientFetch<TerminationCasePreview>(`/api/users/rentals/occupancies/${occupancyId}/termination-cases/preview`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function requestOwnTermination(
  occupancyId: number, payload: { causeCode: string; notes?: string; proposedEffectiveDate?: string; evidenceRefs?: string[] }
): Promise<TerminationCase> {
  return apiClientFetch<TerminationCase>(`/api/users/rentals/occupancies/${occupancyId}/termination-cases`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listOwnTerminationCases(occupancyId: number): Promise<TerminationCase[]> {
  return apiClientFetch<TerminationCase[]>(`/api/users/rentals/occupancies/${occupancyId}/termination-cases`);
}

export function withdrawOwnTerminationCase(caseId: number): Promise<TerminationCase> {
  return apiClientFetch<TerminationCase>(`/api/users/rentals/termination-cases/${caseId}/withdraw`, { method: "POST" });
}

export function acceptOwnMutualSurrender(caseId: number): Promise<TerminationCase> {
  return apiClientFetch<TerminationCase>(`/api/users/rentals/termination-cases/${caseId}/accept-surrender`, { method: "POST" });
}

export function declineOwnMutualSurrender(caseId: number): Promise<TerminationCase> {
  return apiClientFetch<TerminationCase>(`/api/users/rentals/termination-cases/${caseId}/decline-surrender`, { method: "POST" });
}

export function getOwnRefundEntitlement(caseId: number): Promise<RefundEntitlement> {
  return apiClientFetch<RefundEntitlement>(`/api/users/rentals/termination-cases/${caseId}/refund-entitlement`);
}

export type TerminationResponseInput = { response: "ACCEPT" | "COUNTER" | "CONTEST"; proposedDate?: string; note?: string };
export type TerminationExternalDecisionInput = {
  outcome: "ENDS_ON_DATE" | "TENANCY_CONTINUES";
  orderRef: string;
  effectiveDate?: string;
  liabilityAmount?: number;
};

function terminationClient(base: string) {
  return {
    /** Accept, counter (with another date) or contest a proposed end date. */
    respond: (caseId: number, input: TerminationResponseInput) =>
      apiClientFetch<TerminationCase>(`${base}/termination-cases/${caseId}/respond`, { method: "POST", body: JSON.stringify(input) }),
    /** Record a court/tribunal order that settles a contested case. */
    recordExternalDecision: (caseId: number, input: TerminationExternalDecisionInput) =>
      apiClientFetch<TerminationCase>(`${base}/termination-cases/${caseId}/external-decision`, {
        method: "POST",
        body: JSON.stringify(input),
      }),
    /** Proof of off-portal delivery, by whoever gave the notice. */
    attachNoticeProof: (caseId: number, proofRef: string, servedAt: string) =>
      apiClientFetch<TerminationCase>(`${base}/termination-cases/${caseId}/notice-proof`, {
        method: "POST",
        body: JSON.stringify({ proofRef, servedAt }),
      }),
    /** The receiving side confirms they got the notice. */
    acknowledge: (caseId: number) =>
      apiClientFetch<TerminationCase>(`${base}/termination-cases/${caseId}/acknowledge`, { method: "POST" }),
  };
}

export const renterTermination = terminationClient("/api/users/rentals");
export const hostTermination = {
  ...terminationClient("/api/users/hosting"),
  withdraw: (caseId: number) =>
    apiClientFetch<TerminationCase>(`/api/users/hosting/termination-cases/${caseId}/withdraw`, { method: "POST" }),
};

export function submitSubletRequest(
  occupancyId: number,
  payload: {
    proposedRenterPartyId: number;
    authorityEvidenceRef?: string;
    arrangementType?: SubletArrangementType;
    proposedMonthlyRent?: number;
    /** The new occupant's own deposit; 0 = none, omitted = same as the original tenancy's. */
    proposedDepositAmount?: number;
    reason?: string;
    proposedStartDate?: string;
    proposedEndDate?: string;
  }
): Promise<SubletRequest> {
  return apiClientFetch<SubletRequest>(`/api/users/rentals/occupancies/${occupancyId}/sublet-request`, {
    method: "POST",
    // The backend rejects the request unless occupancyId in the body matches the path.
    body: JSON.stringify({ occupancyId, authorityEvidenceRef: "", ...payload }),
  });
}

export function listSubletRequests(): Promise<SubletRequest[]> {
  return apiClientFetch<SubletRequest[]>("/api/users/rentals/sublet-requests");
}

/** Answers the Host's "more information" request on the tenant's own sublet request. */
export function respondToSubletInfoRequest(subletRequestId: number, notes: string): Promise<SubletRequest> {
  return apiClientFetch<SubletRequest>(`/api/users/rentals/sublet-requests/${subletRequestId}/respond`, {
    method: "POST",
    body: JSON.stringify({ notes }),
  });
}

/** Tenant withdraws their own sublet request before a decision is made. */
export function withdrawSubletRequest(subletRequestId: number): Promise<SubletRequest> {
  return apiClientFetch<SubletRequest>(`/api/users/rentals/sublet-requests/${subletRequestId}/withdraw`, { method: "POST" });
}

/** Co-tenancy requests that name the current user (they're the co-tenant). */
export function listCoTenancies(): Promise<SubletRequest[]> {
  return apiClientFetch<SubletRequest[]>("/api/users/rentals/co-tenancies");
}

/** The named co-tenant accepts (sends it to the host) or declines (closes it). */
/** The renter or the co-tenant ends a shared room. */
export function endCoTenancy(subletRequestId: number, reason = ""): Promise<SubletRequest> {
  return apiClientFetch<SubletRequest>(`/api/users/rentals/co-tenancies/${subletRequestId}/end`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

/** The renter's tenancy, read-only, for the co-tenant sharing it. */
export function getCoTenancyTransactionRecord(subletRequestId: number): Promise<RentalTransactionRecord> {
  return apiClientFetch<RentalTransactionRecord>(`/api/users/rentals/co-tenancies/${subletRequestId}/transaction-record`);
}

/** The tenant's own downloadable decision record (ZR-SUB-003 Wireframe J) --
 *  a direct link, a plain authenticated URL built client-side. 409s until the
 *  request reaches a completed state (approved/rejected/withdrawn). */
export function tenantSubletDecisionRecordUrl(subletRequestId: number): string {
  return `${API_URL}/api/users/rentals/sublet-requests/${subletRequestId}/record`;
}

export interface SubletDocument {
  id: number;
  originalFilename: string;
  contentType: string;
  fileSize: number;
  sha256Hash: string;
  scanStatus: string;
  uploadedByAdminId: number | null;
  uploadedByUserId: number | null;
  createdAt: string;
  downloadUrl: string;
}

export function createSubletRequestDraft(occupancyId: number): Promise<SubletRequest> {
  return apiClientFetch<SubletRequest>(`/api/users/rentals/occupancies/${occupancyId}/sublet-request/draft`, {
    method: "POST",
  });
}

export function listSubletDocuments(subletRequestId: number): Promise<SubletDocument[]> {
  return apiClientFetch<SubletDocument[]>(`/api/users/rentals/sublet-requests/${subletRequestId}/documents`);
}

export function uploadSubletDocument(subletRequestId: number, file: File): Promise<SubletDocument> {
  const form = new FormData();
  form.set("file", file);
  return apiClientFetch<SubletDocument>(`/api/users/rentals/sublet-requests/${subletRequestId}/documents`, {
    method: "POST",
    body: form,
  });
}

/** ZR-ENG-CLR-004 Section 4.10: "All contractual parties must have continuing
 *  access." The renter's own copy of their agreement PDF -- the backend route
 *  already existed with no frontend caller anywhere. */
export function tenantAgreementPdfUrl(agreementId: number): string {
  return `${API_URL}/api/users/rentals/agreements/${agreementId}/pdf`;
}

// --- Booking change requests (ZR-ENG-CLR-008 Section 8 MVP) ---------------

export function submitDateChangeRequest(
  agreementId: number,
  payload: { proposedStartDate: string; reason?: string }
): Promise<BookingChangeRequest> {
  return apiClientFetch<BookingChangeRequest>(`/api/users/rentals/agreements/${agreementId}/change-requests`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function submitTermShiftRequest(
  agreementId: number,
  payload: { proposedStartDate: string; newTermMonths: number; reason?: string }
): Promise<BookingChangeRequest> {
  return apiClientFetch<BookingChangeRequest>(`/api/users/rentals/agreements/${agreementId}/term-shift-requests`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function submitExtensionRequest(
  agreementId: number,
  payload: { additionalTermMonths: number; reason?: string }
): Promise<BookingChangeRequest> {
  return apiClientFetch<BookingChangeRequest>(`/api/users/rentals/agreements/${agreementId}/extension-requests`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function submitShorteningRequest(
  agreementId: number,
  payload: { reducedTermMonths: number; reason?: string }
): Promise<BookingChangeRequest> {
  return apiClientFetch<BookingChangeRequest>(`/api/users/rentals/agreements/${agreementId}/shortening-requests`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function submitPremisesChangeRequest(
  agreementId: number,
  payload: { targetListingId: string; reason?: string }
): Promise<BookingChangeRequest> {
  return apiClientFetch<BookingChangeRequest>(`/api/users/rentals/agreements/${agreementId}/premises-change-requests`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function submitFinancialChangeRequest(
  agreementId: number,
  payload: { proposedMonthlyRent: number; proposedDepositAmount?: number; reason?: string }
): Promise<BookingChangeRequest> {
  return apiClientFetch<BookingChangeRequest>(`/api/users/rentals/agreements/${agreementId}/financial-change-requests`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listMyChangeRequests(): Promise<BookingChangeRequest[]> {
  return apiClientFetch<BookingChangeRequest[]>("/api/users/rentals/change-requests");
}

export function withdrawChangeRequest(bcrId: number): Promise<BookingChangeRequest> {
  return apiClientFetch<BookingChangeRequest>(`/api/users/rentals/change-requests/${bcrId}/withdraw`, {
    method: "POST",
  });
}

export function submitDepositChangeRequest(
  agreementId: number,
  payload: { proposedDepositAmount: number; reason?: string }
): Promise<BookingChangeRequest> {
  return apiClientFetch<BookingChangeRequest>(`/api/users/rentals/agreements/${agreementId}/deposit-change-requests`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function acceptAlternativeChangeTerms(bcrId: number): Promise<BookingChangeRequest> {
  return apiClientFetch<BookingChangeRequest>(`/api/users/rentals/change-requests/${bcrId}/accept-alternative`, {
    method: "POST",
  });
}

export function declineAlternativeChangeTerms(bcrId: number): Promise<BookingChangeRequest> {
  return apiClientFetch<BookingChangeRequest>(`/api/users/rentals/change-requests/${bcrId}/decline-alternative`, {
    method: "POST",
  });
}

// --- Hosting ---------------------------------------------------------------

export function listHostedProperties(): Promise<Property[]> {
  return apiClientFetch<Property[]>("/api/users/hosting/properties");
}

export type HostedPropertyInput = { address: string; city: string; landmark?: string; jurisdictionCode: string };

export function listOpenJurisdictions(): Promise<OpenJurisdiction[]> {
  return apiClientFetch<OpenJurisdiction[]>("/api/users/hosting/jurisdictions");
}

export function createHostedProperty(payload: HostedPropertyInput): Promise<Property> {
  return apiClientFetch<Property>("/api/users/hosting/properties", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateHostedProperty(propertyId: number, payload: HostedPropertyInput,
                                     locationVersion?: number): Promise<Property> {
  return apiClientFetch<Property>(`/api/users/hosting/properties/${propertyId}`, {
    method: "PUT",
    headers: locationVersion ? { "If-Match": String(locationVersion) } : undefined,
    body: JSON.stringify(payload),
  });
}

export function archiveHostedProperty(propertyId: number): Promise<Property> {
  return apiClientFetch<Property>(`/api/users/hosting/properties/${propertyId}/archive`, { method: "POST" });
}

export function listHostedRooms(propertyId: number): Promise<Room[]> {
  return apiClientFetch<Room[]>(`/api/users/hosting/properties/${propertyId}/rooms`);
}

export function createHostedRoom(
  propertyId: number,
  payload: { size: number; hasEnsuite: boolean; maxOccupants?: number }
): Promise<Room> {
  return apiClientFetch<Room>(`/api/users/hosting/properties/${propertyId}/rooms`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateHostedRoom(
  propertyId: number,
  roomId: number,
  payload: { size: number; hasEnsuite: boolean; maxOccupants?: number }
): Promise<Room> {
  return apiClientFetch<Room>(`/api/users/hosting/properties/${propertyId}/rooms/${roomId}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

// Lister, Property & Authority Verification wireframe: host self-service
// submission of authority-to-list and property evidence for a room they
// own -- separate claims from identity (see VerificationStatusSummary).

export function listHostedRoomAuthorityRecords(roomId: number): Promise<AuthorityRecord[]> {
  return apiClientFetch<AuthorityRecord[]>(`/api/users/hosting/rooms/${roomId}/authority-records`);
}

export function declareHostedAuthorityRecord(
  roomId: number,
  payload: { relationshipType: AuthorityRelationshipType; evidenceRef: string }
): Promise<AuthorityRecord> {
  return apiClientFetch<AuthorityRecord>(`/api/users/hosting/rooms/${roomId}/authority-records`, {
    method: "POST",
    body: JSON.stringify({ roomId, ...payload }),
  });
}

export function listHostedRoomPropertyVerifications(roomId: number): Promise<PropertyVerification[]> {
  return apiClientFetch<PropertyVerification[]>(`/api/users/hosting/rooms/${roomId}/property-verifications`);
}

export function declareHostedPropertyVerification(
  roomId: number, payload: { evidenceRef: string; file: File },
): Promise<PropertyVerification> {
  const form = new FormData();
  form.append("evidence_ref", payload.evidenceRef);
  form.append("file", payload.file);
  return apiClientFetch<PropertyVerification>(`/api/users/hosting/rooms/${roomId}/property-verifications`, {
    method: "POST",
    body: form,
  });
}

/** ZR-PAY-LINK-003 Section 3.1: the consolidated recipient+destination
 *  status view for a room. */
export function getHostedRoomPaymentConnection(roomId: number): Promise<PaymentConnection> {
  return apiClientFetch<PaymentConnection>(`/api/users/hosting/rooms/${roomId}/payment-connection`);
}

/** Rental Transaction Record wireframe, host view -- lists the occupancies
 *  (current and past tenancies) for a room the calling host's own party
 *  owns, so the host UI has an occupancy id to request a transaction
 *  record for. Same room ownership scoping as listHostedRoomAuthorityRecords
 *  above. */
export function listHostedRoomOccupancies(roomId: number): Promise<Occupancy[]> {
  return apiClientFetch<Occupancy[]>(`/api/users/hosting/rooms/${roomId}/occupancies`);
}

/** Rental Transaction Record wireframe, host view -- scoped to a room the
 *  calling host's own party owns (room.property.ownerPartyId). Never
 *  includes the renter's own identity-verification claim -- see
 *  backend/app/api/routes/user_hosting.py's own route docstring. */
export function getHostedRentalTransactionRecord(occupancyId: number): Promise<RentalTransactionRecord> {
  return apiClientFetch<RentalTransactionRecord>(`/api/users/hosting/occupancies/${occupancyId}/transaction-record`);
}

/** ZR-ENG-CLR-011 Section 10/ZR-ENG-CLR-004 Section 4.3: confirming move-in
 *  is a Host commercial action -- previously reachable only from Zoiko's
 *  internal admin console. Mirrors the gate this action itself evaluates:
 *  the host must record HANDOVER_READY and POSSESSION_DELIVERED first (the
 *  renter's own RENTER_RECEIPT confirmation already lives on their Rentals
 *  page), then move-in-eligibility/confirm-move-in become available. */
export function getHostedMoveInEligibility(occupancyId: number): Promise<{ eligible: boolean; reasons: string[] }> {
  return apiClientFetch(`/api/users/hosting/occupancies/${occupancyId}/move-in-eligibility`);
}

export function confirmHostedMoveIn(occupancyId: number): Promise<Occupancy> {
  return apiClientFetch<Occupancy>(`/api/users/hosting/occupancies/${occupancyId}/confirm-move-in`, { method: "POST" });
}

export function prepareHostedHandover(occupancyId: number): Promise<void> {
  return apiClientFetch(`/api/users/hosting/occupancies/${occupancyId}/handover/prepare`, {
    method: "POST", body: JSON.stringify({}),
  });
}

export function confirmHostedPossessionDelivered(occupancyId: number): Promise<void> {
  return apiClientFetch(`/api/users/hosting/occupancies/${occupancyId}/handover/possession-delivered`, {
    method: "POST", body: JSON.stringify({}),
  });
}

export interface HostedListingInput {
  name: string;
  roomType: string;
  city: string;
  location: string;
  pricePerNight: number;
  currency: string;
  guests: number;
  bedrooms: number;
  bathrooms: number;
  size: number;
  description: string;
  amenities: string[];
  images: string[];
  minStayNights: number;
  /** First day the room can be moved into; null = available now. */
  availableFrom?: string | null;
  roomId: number;
  contactName: string;
  contactPhone: string;
  contactEmail: string;
  defaultMonthlyRent?: number | null;
  defaultDepositAmount?: number | null;
  defaultTermMonths?: number | null;
  defaultCadence?: string;
  agreementDetails?: ListingAgreementDetails;
}

export function listHostedListings(): Promise<HostedListing[]> {
  return apiClientFetch<HostedListing[]>("/api/users/hosting/listings");
}

export function createHostedListing(payload: HostedListingInput): Promise<HostedListing> {
  return apiClientFetch<HostedListing>("/api/users/hosting/listings", {
    method: "POST",
    // Whole-home / nightly inventory is rejected platform-wide, so propertyType is fixed.
    body: JSON.stringify({ propertyType: "private_room", tags: [], featured: false, ...payload }),
  });
}

export function updateHostedListing(
  listingId: string,
  payload: Partial<HostedListingInput>
): Promise<HostedListing> {
  return apiClientFetch<HostedListing>(`/api/users/hosting/listings/${listingId}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function getHostedListingPublishEligibility(listingId: string): Promise<PublishEligibility> {
  return apiClientFetch<PublishEligibility>(`/api/users/hosting/listings/${listingId}/publish-eligibility`);
}

/** Publishing itself is always an explicit admin/super-admin decision -- a host can
 *  only ask for review. */
export function submitHostedListingForReview(listingId: string): Promise<HostedListing> {
  return apiClientFetch<HostedListing>(`/api/users/hosting/listings/${listingId}/submit-for-review`, {
    method: "POST",
  });
}

/** PUBLISHED -> PAUSED: stops new applications; existing rentals are untouched. */
export function pauseHostedListing(listingId: string): Promise<HostedListing> {
  return apiClientFetch<HostedListing>(`/api/users/hosting/listings/${listingId}/pause`, { method: "POST" });
}

/** PAUSED -> PUBLISHED, re-checking the publication gates. */
export function resumeHostedListing(listingId: string): Promise<HostedListing> {
  return apiClientFetch<HostedListing>(`/api/users/hosting/listings/${listingId}/resume`, { method: "POST" });
}

/** Refused (409) while the room has an accepted offer or a live agreement. */
export function archiveHostedListing(listingId: string): Promise<HostedListing> {
  return apiClientFetch<HostedListing>(`/api/users/hosting/listings/${listingId}/archive`, { method: "POST" });
}

// --- Applications to review (ZR-ENG-CLR-011 Section 10) --------------------

/** Applications submitted to any of the host's own party-owned listings. */
export function listHostedApplications(): Promise<Application[]> {
  return apiClientFetch<Application[]>("/api/users/hosting/applications");
}

export function decideHostedApplication(
  applicationId: number,
  payload: { decision: "APPROVED" | "REJECTED"; note?: string; reasonCode?: string }
): Promise<Application> {
  return apiClientFetch<Application>(`/api/users/hosting/applications/${applicationId}/decide`, {
    method: "POST",
    body: JSON.stringify({ reasonCode: "", note: "", ...payload }),
  });
}

// --- Sublet requests (ZR-SUB-003: the Host, not Zoiko Admin, decides) -------

/** Sublet requests routed to any of the host's own party-owned listings. */
export function listHostedSubletRequests(): Promise<SubletRequest[]> {
  return apiClientFetch<SubletRequest[]>("/api/users/hosting/sublet-requests");
}

export function requestHostedSubletMoreInfo(
  subletRequestId: number,
  notes: string,
  payload: { requestedDocumentTypes?: string[]; dueAt?: string | null } = {}
): Promise<SubletRequest> {
  return apiClientFetch<SubletRequest>(`/api/users/hosting/sublet-requests/${subletRequestId}/request-info`, {
    method: "POST",
    body: JSON.stringify({ notes, requestedDocumentTypes: [], dueAt: null, ...payload }),
  });
}

export function approveHostedSubletRequest(
  subletRequestId: number,
  payload: {
    notes?: string; conditions?: string; expiresAt?: string | null; conditionList?: string[];
    authorityConfirmed?: boolean; stepUpPassword?: string; overrideReason?: string;
  } = {}
): Promise<SubletRequest> {
  return apiClientFetch<SubletRequest>(`/api/users/hosting/sublet-requests/${subletRequestId}/approve`, {
    method: "POST",
    body: JSON.stringify({
      notes: "", conditions: "", expiresAt: null, conditionList: [], authorityConfirmed: false, stepUpPassword: "",
      overrideReason: "", ...payload,
    }),
  });
}

/** The host ends a co-tenancy on their own listing. */
export function endHostedSharedRoom(subletRequestId: number, reason = ""): Promise<SubletRequest> {
  return apiClientFetch<SubletRequest>(`/api/users/hosting/sublet-requests/${subletRequestId}/end-shared-room`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

export function declineHostedSubletRequest(subletRequestId: number, notes = "", declineReasonCode = ""): Promise<SubletRequest> {
  return apiClientFetch<SubletRequest>(`/api/users/hosting/sublet-requests/${subletRequestId}/decline`, {
    method: "POST",
    body: JSON.stringify({ notes, declineReasonCode }),
  });
}

// --- Host <-> renter messages (one thread per application) -----------------

export function listRenterConversations(): Promise<RentalConversation[]> {
  return apiClientFetch<RentalConversation[]>("/api/users/rentals/conversations");
}

/** Opening a thread also marks the host's messages in it as read. */
export function listRenterApplicationMessages(applicationId: number): Promise<RentalMessage[]> {
  return apiClientFetch<RentalMessage[]>(`/api/users/rentals/applications/${applicationId}/messages`);
}

export function sendRenterApplicationMessage(applicationId: number, body: string): Promise<RentalMessage> {
  return apiClientFetch<RentalMessage>(`/api/users/rentals/applications/${applicationId}/messages`, {
    method: "POST", body: JSON.stringify({ body }),
  });
}

// --- Renter <-> subtenant messages (one thread per sublet request) ------------

/** Either side of a sublet; opening the thread marks the other side's messages read. */
/** thread "host" = the co-tenant's (or permitted occupant's) private thread with the host. */
export function listSubletMessages(subletRequestId: number, thread: "peer" | "host" = "peer"): Promise<RentalMessage[]> {
  return apiClientFetch<RentalMessage[]>(`/api/users/rentals/sublet-requests/${subletRequestId}/messages?thread=${thread}`);
}

export function sendSubletMessage(subletRequestId: number, body: string, thread: "peer" | "host" = "peer"): Promise<RentalMessage> {
  return apiClientFetch<RentalMessage>(`/api/users/rentals/sublet-requests/${subletRequestId}/messages?thread=${thread}`, {
    method: "POST", body: JSON.stringify({ body }),
  });
}

/** The host's side of that thread. */
export function listHostedSubletMessages(subletRequestId: number): Promise<RentalMessage[]> {
  return apiClientFetch<RentalMessage[]>(`/api/users/hosting/sublet-requests/${subletRequestId}/messages`);
}

export function sendHostedSubletMessage(subletRequestId: number, body: string): Promise<RentalMessage> {
  return apiClientFetch<RentalMessage>(`/api/users/hosting/sublet-requests/${subletRequestId}/messages`, {
    method: "POST", body: JSON.stringify({ body }),
  });
}

export function listHostConversations(): Promise<RentalConversation[]> {
  return apiClientFetch<RentalConversation[]>("/api/users/hosting/conversations");
}

/** Opening a thread also marks the renter's messages in it as read. */
/** The original renter and any subtenant on an application -- each has their own thread. */
export function listHostRenterThreads(applicationId: number): Promise<RenterThread[]> {
  return apiClientFetch<RenterThread[]>(`/api/users/hosting/applications/${applicationId}/renters`);
}

const guestQuery = (guestId?: string) => (guestId ? `?guestId=${encodeURIComponent(guestId)}` : "");

/** guestId picks which renter's thread (defaults to the current occupant, else the applicant). */
export function listHostApplicationMessages(applicationId: number, guestId?: string): Promise<RentalMessage[]> {
  return apiClientFetch<RentalMessage[]>(`/api/users/hosting/applications/${applicationId}/messages${guestQuery(guestId)}`);
}

export function sendHostApplicationMessage(applicationId: number, body: string, guestId?: string): Promise<RentalMessage> {
  return apiClientFetch<RentalMessage>(`/api/users/hosting/applications/${applicationId}/messages${guestQuery(guestId)}`, {
    method: "POST", body: JSON.stringify({ body }),
  });
}

/** The host's copy of the agreement PDF (same document the renter downloads). */
export function hostAgreementPdfUrl(agreementId: number): string {
  return `${API_URL}/api/users/hosting/agreements/${agreementId}/pdf`;
}

/** The Host's own copy of the same downloadable decision record. */
export function hostSubletDecisionRecordUrl(subletRequestId: number): string {
  return `${API_URL}/api/users/hosting/sublet-requests/${subletRequestId}/record`;
}

// --- Offers and agreements (ZR-ENG-CLR-004 Section 4.3) ---------------------

export function createHostedOffer(applicationId: number): Promise<Offer> {
  return apiClientFetch<Offer>(`/api/users/hosting/applications/${applicationId}/offers`, { method: "POST" });
}

export function getHostedOffer(offerId: number): Promise<Offer> {
  return apiClientFetch<Offer>(`/api/users/hosting/offers/${offerId}`);
}

export function addHostedOfferTerms(
  offerId: number,
  payload: { monthlyRent: number; depositAmount: number; startDate: string; termMonths: number }
): Promise<Offer> {
  return apiClientFetch(`/api/users/hosting/offers/${offerId}/terms`, {
    method: "POST",
    body: JSON.stringify(payload),
  }).then(() => getHostedOffer(offerId));
}

export function acceptHostedOfferCounter(offerId: number, counterId: number, note = ""): Promise<Offer> {
  return apiClientFetch<Offer>(`/api/users/hosting/offers/${offerId}/counters/${counterId}/accept`, {
    method: "POST",
    body: JSON.stringify({ note }),
  });
}

export function rejectHostedOfferCounter(offerId: number, counterId: number, note = ""): Promise<Offer> {
  return apiClientFetch<Offer>(`/api/users/hosting/offers/${offerId}/counters/${counterId}/reject`, {
    method: "POST",
    body: JSON.stringify({ note }),
  });
}

/** After a decline/expiry: reopen the offer as a draft for new terms. */
export function reopenHostedOffer(offerId: number): Promise<Offer> {
  return apiClientFetch<Offer>(`/api/users/hosting/offers/${offerId}/reopen`, { method: "POST" });
}

export function sendHostedOffer(offerId: number): Promise<Offer> {
  return apiClientFetch<Offer>(`/api/users/hosting/offers/${offerId}/send`, { method: "POST" });
}

export function createHostedAgreement(offerId: number): Promise<Agreement> {
  return apiClientFetch<Agreement>(`/api/users/hosting/offers/${offerId}/agreement`, { method: "POST" });
}

export function getHostedAgreement(agreementId: number): Promise<Agreement> {
  return apiClientFetch<Agreement>(`/api/users/hosting/agreements/${agreementId}`);
}

export function sendHostedAgreement(agreementId: number): Promise<Agreement> {
  return apiClientFetch<Agreement>(`/api/users/hosting/agreements/${agreementId}/send`, { method: "POST" });
}

export function signHostedAgreement(agreementId: number): Promise<Agreement> {
  return apiClientFetch<Agreement>(`/api/users/hosting/agreements/${agreementId}/sign`, { method: "POST" });
}

export function listHostedAgreementDisclosures(agreementId: number): Promise<DisclosureRequirement[]> {
  return apiClientFetch<DisclosureRequirement[]>(`/api/users/hosting/agreements/${agreementId}/disclosures`);
}

export function deliverHostedDisclosure(agreementId: number, disclosureId: number): Promise<DisclosureRequirement> {
  return apiClientFetch<DisclosureRequirement>(
    `/api/users/hosting/agreements/${agreementId}/disclosures/${disclosureId}/deliver`, { method: "POST" },
  );
}

// --- Payments --------------------------------------------------------------

export function listUserPayments(): Promise<SimulatedPayment[]> {
  return apiClientFetch<SimulatedPayment[]>("/api/users/payments");
}

/** Renter self-service payment for their own rent/deposit obligation --
 *  real PSP dispatch, not an admin manually recording it. */
/** ZR-PAY-CFG-001 9.1: which payment actions exist (rental money never moves through Zoiko Rooms). */
export function getPaymentCapabilities(): Promise<PaymentCapabilities> {
  return apiClientFetch<PaymentCapabilities>("/api/users/payments/capabilities");
}

export function payOwnObligation(obligationId: number, methodClass: string): Promise<SimulatedPayment> {
  return apiClientFetch<SimulatedPayment>(`/api/users/payments/obligations/${obligationId}/pay`, {
    method: "POST",
    body: JSON.stringify({ methodClass }),
  });
}

/** Real, jurisdiction-resolved payment methods for this obligation -- never
 *  hard-code a method list on the frontend (ZR-ENG-CLR-005 AC-12). */
export function getObligationAvailableMethods(obligationId: number): Promise<{ methodClasses: string[] }> {
  return apiClientFetch<{ methodClasses: string[] }>(`/api/users/payments/obligations/${obligationId}/available-methods`);
}

export function getOwnAgreementPaymentPreview(agreementId: number): Promise<PaymentPreview> {
  return apiClientFetch<PaymentPreview>(`/api/users/rentals/agreements/${agreementId}/payment-preview`);
}


// --- Listing Fee (ZR-PAY-002 Section 8) --------------------------------------
// The only payment Zoiko Rooms collects for itself.

/** The current fee in a market, for disclosure before a listing exists. */
export function getListingFeePrice(market: string): Promise<{
  totalAmount: number;
  taxAmount: number;
  currency: string;
  taxBehavior: string;
  durationDays: number | null;
}> {
  return apiClientFetch(`/api/users/listing-fees/price?market=${encodeURIComponent(market)}`);
}

export function createListingFeeQuote(
  listingId: string,
  options?: { billingCountry?: string; promoCode?: string },
): Promise<ListingFeeQuote> {
  return apiClientFetch<ListingFeeQuote>(`/api/users/listing-fees/listings/${listingId}/quotes`, {
    method: "POST",
    ...(options ? { body: JSON.stringify(options) } : {}),
  });
}

/** Asks for the fee back; a Zoiko super admin decides. */
export function requestListingFeeRefundByHost(paymentId: number, reason: string): Promise<void> {
  return apiClientFetch<void>(`/api/users/listing-fees/payments/${paymentId}/refund-requests`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

export function createListingFeeCheckoutSession(payload: {
  quoteId: number;
  idempotencyKey: string;
  billingCountry: string;
}): Promise<ListingFeeCheckoutSession> {
  return apiClientFetch<ListingFeeCheckoutSession>("/api/users/listing-fees/checkout-sessions", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** ZR-PAY-002 Section 3.2: 'Listing fee receipts | View.' */
export function listMyListingFeePayments(): Promise<ListingFeePayment[]> {
  return apiClientFetch<ListingFeePayment[]>("/api/users/listing-fees/payments");
}

/** ZR-PAY-002 Section 8.4: the lister's own view of refund status against
 *  their payment -- issuing one stays admin-restricted. */
export function listListingFeeRefundsForPayment(paymentId: number): Promise<ListingFeeRefund[]> {
  return apiClientFetch<ListingFeeRefund[]>(`/api/users/listing-fees/payments/${paymentId}/refunds`);
}

/** The listing, what's still open before its fee can be paid, and the
 *  latest fee payment (receipt number, refunds) -- one call for the flow. */
export function getListingFeeStatus(listingId: string): Promise<ListingFeeListingStatus> {
  return apiClientFetch<ListingFeeListingStatus>(`/api/users/listing-fees/listings/${listingId}/status`);
}

/** Records that the host came back from Stripe without paying. */
export function reportListingFeeCheckoutCancelled(checkoutSessionId: string): Promise<void> {
  return apiClientFetch<void>(`/api/users/listing-fees/checkout-sessions/${checkoutSessionId}/cancelled`, {
    method: "POST",
  });
}

export function getListingFeePayment(paymentId: number): Promise<ListingFeePayment> {
  return apiClientFetch<ListingFeePayment>(`/api/users/listing-fees/payments/${paymentId}`);
}

/** The return leg once Stripe redirects back from its own hosted checkout
 *  page -- resolves the `checkoutSessionId` query param (Stripe's own
 *  {CHECKOUT_SESSION_ID} placeholder, substituted server-side) to the
 *  ListingFeePayment it belongs to. */
export function resolveListingFeeCheckoutSession(checkoutSessionId: string): Promise<ListingFeePayment> {
  return apiClientFetch<ListingFeePayment>(`/api/users/listing-fees/checkout-sessions/${checkoutSessionId}/resolve`);
}

/** Returns the receipt PDF as a Blob (not JSON) -- only exists once the
 *  payment has SUCCEEDED. Caller is responsible for turning this into a
 *  download (e.g. via URL.createObjectURL). */
/** The credit note for a confirmed refund of the host's own Listing Fee. */
export async function downloadListingFeeCreditNote(refundId: number): Promise<Blob> {
  const res = await fetch(`${API_URL}/api/users/listing-fees/refunds/${refundId}/credit-note`, { credentials: "include" });
  if (!res.ok) throw new Error("Could not download the credit note.");
  return res.blob();
}

export async function downloadListingFeeReceipt(paymentId: number): Promise<Blob> {
  const res = await fetch(`${API_URL}/api/users/listing-fees/payments/${paymentId}/receipt`, { credentials: "include" });
  if (!res.ok) throw new ApiError(res.status, "Could not download the Listing Fee receipt.");
  return res.blob();
}

// --- Rental payments: tenant view (ZR-PAY-002 Section 4) ---------------------
// Evidence/workflow only -- Zoiko Rooms never receives or holds this money.

export function listMyRentalPaymentObligations(
  obligationType?: RentalPaymentObligation["obligationType"],
  page?: { limit?: number; offset?: number; agreementId?: number; occupancyId?: number }
): Promise<RentalPaymentObligationsPage> {
  const params = new URLSearchParams();
  if (obligationType) params.set("obligation_type", obligationType);
  if (page?.limit != null) params.set("limit", String(page.limit));
  if (page?.offset != null) params.set("offset", String(page.offset));
  if (page?.agreementId != null) params.set("agreement_id", String(page.agreementId));
  if (page?.occupancyId != null) params.set("occupancy_id", String(page.occupancyId));
  const query = params.toString() ? `?${params.toString()}` : "";
  return apiClientFetch<RentalPaymentObligationsPage>(`/api/users/rental-payments/obligations${query}`);
}

export function getMyRentalPaymentObligation(obligationId: number): Promise<RentalPaymentObligation> {
  return apiClientFetch<RentalPaymentObligation>(`/api/users/rental-payments/obligations/${obligationId}`);
}

/** ZR-PAY-METHODS-GLOBAL-001 Section 10.1: the payment-method dropdowns for
 *  one country/context, resolved server-side. */
/** Section 10 overpayment allocation (recipient): apply the extra to
 *  another open payment from the same renter... */
export function applyRentalPaymentExcess(
  recordId: number,
  payload: { targetObligationId: number; amount?: number; note?: string }
): Promise<RentalPaymentExcessAllocation> {
  return apiClientFetch<RentalPaymentExcessAllocation>(
    `/api/users/rental-payments/recipient/records/${recordId}/excess/apply`,
    { method: "POST", body: JSON.stringify(payload) }
  );
}

/** ...or record sending it back to the renter directly. */
export function returnRentalPaymentExcess(
  recordId: number,
  payload: PaymentMethodPayload & { amount?: number; returnedDate: string; note?: string }
): Promise<RentalPaymentExcessAllocation> {
  return apiClientFetch<RentalPaymentExcessAllocation>(
    `/api/users/rental-payments/recipient/records/${recordId}/excess/return`,
    { method: "POST", body: JSON.stringify(payload) }
  );
}

export function getPaymentMethodCatalog(country: string, context: PaymentMethodContext): Promise<PaymentMethodCatalog> {
  const params = new URLSearchParams({ country, context });
  return apiClientFetch<PaymentMethodCatalog>(`/api/users/payment-methods?${params}`);
}

/** What every payment-recording form sends about the method used: canonical
 *  codes only, never display strings (criterion 26). */
export interface PaymentMethodPayload {
  paymentMethodCategory: PaymentMethodCategory;
  paymentMethodSubtype?: string;
  paymentMethodDescription?: string;
  externalReference?: string;
  /** Resend as true once the person confirms a possible-duplicate warning. */
  confirmNotDuplicate?: boolean;
}

/** Recording more than is owed needs an explicit acknowledgement; the
 *  excess is then held for the recipient to apply or return. */
export interface OverpaymentAck {
  acknowledgeOverpayment?: boolean;
}

export function markRentalPaymentPaid(
  obligationId: number,
  payload: PaymentMethodPayload & OverpaymentAck & {
    amount: number;
    currency: string;
    declaredDate: string;
    note?: string;
  }
): Promise<RentalPaymentObligation> {
  return apiClientFetch<RentalPaymentObligation>(`/api/users/rental-payments/obligations/${obligationId}/mark-paid`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function uploadRentalPaymentEvidence(recordId: number, file: File): Promise<EvidenceArtifact> {
  const form = new FormData();
  form.append("file", file);
  return apiClientFetch<EvidenceArtifact>(`/api/users/rental-payments/records/${recordId}/evidence`, {
    method: "POST",
    body: form,
  });
}

export function reportRentalPaymentDiscrepancyAsTenant(
  recordId: number,
  payload: { reasonCode: RentalPaymentDiscrepancyReason; details?: string }
): Promise<RentalPaymentDispute> {
  return apiClientFetch<RentalPaymentDispute>(`/api/users/rental-payments/records/${recordId}/disputes`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** field's *value* is the backend's own snake_case column name
 *  ("external_reference" / "payment_method_category"), not a camelCase JS
 *  field name -- it's used directly server-side in getattr/setattr. */
export function correctOwnRentalPaymentRecord(
  recordId: number,
  payload: {
    fieldName: "external_reference" | "payment_method_category" | "payment_method_subtype";
    newValue: string;
    reason?: string;
  }
): Promise<RentalPaymentCorrection> {
  return apiClientFetch<RentalPaymentCorrection>(`/api/users/rental-payments/records/${recordId}/self-correct`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getMyRentalPaymentInstructions(obligationId: number): Promise<RentalPaymentInstruction> {
  return apiClientFetch<RentalPaymentInstruction>(`/api/users/rental-payments/obligations/${obligationId}/instructions`);
}

export function listRentalPaymentEvidence(recordId: number): Promise<EvidenceArtifact[]> {
  return apiClientFetch<EvidenceArtifact[]>(`/api/users/rental-payments/records/${recordId}/evidence`);
}

/** ZR-PAY-LINK-003 Section 19: immutable declare/confirm/dispute/correction
 *  timeline for one record -- available to either side of it (tenant or
 *  the authorized recipient), same access rule as the evidence routes. */
export function getRentalPaymentRecordTimeline(
  recordId: number,
  page?: { limit?: number; offset?: number }
): Promise<RentalPaymentTimelinePage> {
  const params = new URLSearchParams();
  if (page?.limit != null) params.set("limit", String(page.limit));
  if (page?.offset != null) params.set("offset", String(page.offset));
  const query = params.toString() ? `?${params.toString()}` : "";
  return apiClientFetch<RentalPaymentTimelinePage>(`/api/users/rental-payments/records/${recordId}/timeline${query}`);
}

export function downloadRentalPaymentEvidence(recordId: number, artifactId: number): Promise<Blob> {
  return fetch(`${API_URL}/api/users/rental-payments/records/${recordId}/evidence/${artifactId}`, {
    credentials: "include",
  }).then((res) => {
    if (!res.ok) throw new ApiError(res.status, "Could not open this evidence file.");
    return res.blob();
  });
}

// --- Rental payments: recipient view (ZR-PAY-002 Section 5/9) ---------------
// The landlord/agent's own side -- confirming receipt, disputing, and
// managing payment instructions. Same evidence/workflow-only boundary.

export function listRecipientRentalPaymentObligations(
  obligationType?: RentalPaymentObligation["obligationType"],
  page?: { limit?: number; offset?: number; agreementId?: number }
): Promise<RentalPaymentObligationsPage> {
  const params = new URLSearchParams();
  if (obligationType) params.set("obligation_type", obligationType);
  if (page?.limit != null) params.set("limit", String(page.limit));
  if (page?.offset != null) params.set("offset", String(page.offset));
  if (page?.agreementId != null) params.set("agreement_id", String(page.agreementId));
  const query = params.toString() ? `?${params.toString()}` : "";
  return apiClientFetch<RentalPaymentObligationsPage>(`/api/users/rental-payments/recipient/obligations${query}`);
}

/** amount omitted means 'confirm the full declared amount'. A lesser
 *  amount records a partial confirmation -- ZR-PAY-002 Section 6
 *  PARTIALLY_PAID -- and can never exceed the record's own declared amount. */
export function confirmRentalPaymentReceipt(recordId: number, amount?: number, note?: string): Promise<RentalPaymentObligation> {
  return apiClientFetch<RentalPaymentObligation>(`/api/users/rental-payments/recipient/records/${recordId}/confirm-receipt`, {
    method: "POST",
    body: JSON.stringify({ amount: amount ?? null, note: note ?? "" }),
  });
}

/** The host marks rent/deposit as received -- paid to them directly,
 *  outside Zoiko -- without the renter recording it first. amount omitted =
 *  everything still outstanding. */
export function recordRentalPaymentReceiptAsRecipient(
  obligationId: number,
  payload: PaymentMethodPayload & OverpaymentAck & {
    amount?: number;
    receivedDate: string;
    note?: string;
  }
): Promise<RentalPaymentObligation> {
  return apiClientFetch<RentalPaymentObligation>(`/api/users/rental-payments/recipient/obligations/${obligationId}/record-receipt`, {
    method: "POST",
    body: JSON.stringify({ ...payload, amount: payload.amount ?? null }),
  });
}

// --- Money returned host -> renter directly (deposit / cancelled booking) ---

export function listMyRentalPaymentReturns(): Promise<RentalPaymentReturn[]> {
  return apiClientFetch<RentalPaymentReturn[]>("/api/users/rental-payments/returns");
}

export function confirmRentalPaymentReturn(returnId: number): Promise<RentalPaymentReturn> {
  return apiClientFetch<RentalPaymentReturn>(`/api/users/rental-payments/returns/${returnId}/confirm`, { method: "POST" });
}

export function disputeRentalPaymentReturn(returnId: number, details: string): Promise<RentalPaymentReturn> {
  return apiClientFetch<RentalPaymentReturn>(`/api/users/rental-payments/returns/${returnId}/dispute`, {
    method: "POST",
    body: JSON.stringify({ details }),
  });
}

export function listRecipientRentalPaymentReturns(): Promise<RentalPaymentReturn[]> {
  return apiClientFetch<RentalPaymentReturn[]>("/api/users/rental-payments/recipient/returns");
}

export function listRecipientRentalPaymentReturnCandidates(): Promise<RentalPaymentReturnCandidate[]> {
  return apiClientFetch<RentalPaymentReturnCandidate[]>("/api/users/rental-payments/recipient/returns/candidates");
}

export function recordRentalPaymentReturn(
  occupancyId: number,
  payload: PaymentMethodPayload & {
    kind: RentalPaymentReturnKind;
    amount: number;
    deductionsAmount?: number;
    deductionsReason?: string;
    returnedDate: string;
    note?: string;
  }
): Promise<RentalPaymentReturn> {
  return apiClientFetch<RentalPaymentReturn>(`/api/users/rental-payments/recipient/occupancies/${occupancyId}/returns`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function reportRentalPaymentDiscrepancyAsRecipient(
  recordId: number,
  payload: { reasonCode: RentalPaymentDiscrepancyReason; details?: string }
): Promise<RentalPaymentDispute> {
  return apiClientFetch<RentalPaymentDispute>(`/api/users/rental-payments/recipient/records/${recordId}/disputes`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateOwnOpenRentalPaymentDispute(
  disputeId: number,
  payload: { reasonCode?: RentalPaymentDiscrepancyReason; details?: string }
): Promise<RentalPaymentDispute> {
  return apiClientFetch<RentalPaymentDispute>(`/api/users/rental-payments/recipient/disputes/${disputeId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function uploadRentalPaymentEvidenceAsRecipient(recordId: number, file: File): Promise<EvidenceArtifact> {
  const form = new FormData();
  form.append("file", file);
  return apiClientFetch<EvidenceArtifact>(`/api/users/rental-payments/recipient/records/${recordId}/evidence`, {
    method: "POST",
    body: form,
  });
}

export function listMyRentalPaymentInstructions(): Promise<RentalPaymentInstruction[]> {
  return apiClientFetch<RentalPaymentInstruction[]>("/api/users/rental-payments/recipient/instructions");
}

export function submitRentalPaymentInstruction(payload: {
  method: RentalPaymentInstructionMethod;
  /** The rail/provider (e.g. "UPI") for instant, wallet and mobile-money methods. */
  methodSubtype?: string;
  recipientName: string;
  countryCode: string;
  bankDetails: Record<string, string>;
  authorizedRecipientConfirmed: boolean;
  referenceFormat?: string;
  additionalInstructions?: string;
}): Promise<RentalPaymentInstruction> {
  return apiClientFetch<RentalPaymentInstruction>("/api/users/rental-payments/recipient/instructions", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function resendRentalPaymentInstructionCode(instructionId: number): Promise<void> {
  return apiClientFetch<void>(`/api/users/rental-payments/recipient/instructions/${instructionId}/resend-code`, {
    method: "POST",
  });
}

/** Stop a scheduled (cooling-off) payment-details change. */
export function cancelRentalPaymentInstruction(instructionId: number): Promise<RentalPaymentInstruction> {
  return apiClientFetch<RentalPaymentInstruction>(`/api/users/rental-payments/recipient/instructions/${instructionId}/cancel`, {
    method: "POST",
  });
}

export function confirmRentalPaymentInstruction(instructionId: number, code: string): Promise<RentalPaymentInstruction> {
  return apiClientFetch<RentalPaymentInstruction>(`/api/users/rental-payments/recipient/instructions/${instructionId}/confirm`, {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}









/** ZR-PAY-LINK-003 Section 3.1: the tenant-facing counterpart to
 *  getHostedRoomPaymentConnection -- lets the tenant Payments UI warn when
 *  their room's connection is SUSPENDED instead of silently offering
 *  payment actions against it. */
export function getRentalPaymentObligationConnection(obligationId: number): Promise<PaymentConnection> {
  return apiClientFetch<PaymentConnection>(`/api/users/rental-payments/obligations/${obligationId}/connection`);
}




/** Section 5 gap: autopay mandates existed only in the admin/backend --
 *  these are the renter's own self-service opt-in/list/revoke calls. */
export function listMyAutopayMandates(): Promise<AutopayMandate[]> {
  return apiClientFetch<AutopayMandate[]>("/api/users/payments/mandates");
}

export function createAutopayMandate(occupancyId: number): Promise<AutopayMandate> {
  return apiClientFetch<AutopayMandate>("/api/users/payments/mandates", {
    method: "POST",
    body: JSON.stringify({ occupancyId }),
  });
}

export function revokeAutopayMandate(mandateId: number): Promise<AutopayMandate> {
  return apiClientFetch<AutopayMandate>(`/api/users/payments/mandates/${mandateId}`, {
    method: "DELETE",
  });
}

// -- Section 10 gap: ZR-ENG-CLR-010 general-purpose Dispute Resolution
// engine -- previously had zero frontend anywhere despite a fully-built
// backend (backend/app/api/routes/disputes.py's renter_router/host_router,
// each ~30 identical endpoints mirrored one for RENTER, one for HOST). This
// factory builds one identical client per side rather than hand-duplicating
// every function twice -- the two backend routers really are byte-for-byte
// mirrors of each other (guest-scoped vs party-scoped), so this isn't a
// premature abstraction, it's just not retyping the same 20 functions twice.
function makeDisputeClient(basePath: string) {
  return {
    openCase(payload: DisputeCaseCreate): Promise<DisputeCaseRead> {
      return apiClientFetch<DisputeCaseRead>(basePath, { method: "POST", body: JSON.stringify(payload) });
    },
    listCases(): Promise<DisputeCaseRead[]> {
      return apiClientFetch<DisputeCaseRead[]>(basePath);
    },
    getCase(caseId: number): Promise<DisputeCaseRead> {
      return apiClientFetch<DisputeCaseRead>(`${basePath}/${caseId}`);
    },
    getCaseExport(caseId: number): Promise<DisputeCaseExportRead> {
      return apiClientFetch<DisputeCaseExportRead>(`${basePath}/${caseId}/export`);
    },
    uploadEvidence(
      caseId: number,
      payload: { file?: File | null; noteText?: string; claimIds?: number[]; capturedAt?: string | null },
    ): Promise<DisputeEvidenceRead> {
      const form = new FormData();
      if (payload.file) form.set("file", payload.file);
      if (payload.noteText) form.set("note_text", payload.noteText);
      for (const id of payload.claimIds ?? []) form.append("claim_ids", String(id));
      if (payload.capturedAt) form.set("captured_at", payload.capturedAt);
      return apiClientFetch<DisputeEvidenceRead>(`${basePath}/${caseId}/evidence`, { method: "POST", body: form });
    },
    listEvidence(caseId: number): Promise<DisputeEvidenceRead[]> {
      return apiClientFetch<DisputeEvidenceRead[]>(`${basePath}/${caseId}/evidence`);
    },
    evidenceFileUrl(caseId: number, evidenceId: number): string {
      return `${API_URL}${basePath}/${caseId}/evidence/${evidenceId}/file`;
    },
    /** The person who opened a resolved/closed dispute deletes it from their own view (no admin step). */
    removeCase(caseId: number): Promise<void> {
      return apiClientFetch<void>(`${basePath}/${caseId}/remove`, { method: "POST" });
    },
    requestEvidenceDeletion(caseId: number, evidenceId: number): Promise<DisputeEvidenceRead> {
      return apiClientFetch<DisputeEvidenceRead>(`${basePath}/${caseId}/evidence/${evidenceId}/delete`, { method: "POST" });
    },
    listExternalProceedings(caseId: number): Promise<DisputeExternalProceedingRead[]> {
      return apiClientFetch<DisputeExternalProceedingRead[]>(`${basePath}/${caseId}/external-proceedings`);
    },
    proposeSettlement(
      caseId: number,
      payload: { claimIds: number[]; termsText: string; amount?: number | null; currency?: string | null; expiresAt?: string | null; acknowledgesNoNonwaivableWaiver?: boolean },
    ): Promise<DisputeSettlementRead> {
      return apiClientFetch<DisputeSettlementRead>(`${basePath}/${caseId}/settlements`, { method: "POST", body: JSON.stringify(payload) });
    },
    listSettlements(caseId: number): Promise<DisputeSettlementRead[]> {
      return apiClientFetch<DisputeSettlementRead[]>(`${basePath}/${caseId}/settlements`);
    },
    listDeadlines(caseId: number): Promise<DisputeDeadlineRead[]> {
      return apiClientFetch<DisputeDeadlineRead[]>(`${basePath}/${caseId}/deadlines`);
    },
    postMessage(caseId: number, body: string): Promise<DisputeCaseMessageRead> {
      return apiClientFetch<DisputeCaseMessageRead>(`${basePath}/${caseId}/messages`, { method: "POST", body: JSON.stringify({ body }) });
    },
    listMessages(caseId: number): Promise<DisputeCaseMessageRead[]> {
      return apiClientFetch<DisputeCaseMessageRead[]>(`${basePath}/${caseId}/messages`);
    },
    listParties(caseId: number): Promise<DisputePartyRead[]> {
      return apiClientFetch<DisputePartyRead[]>(`${basePath}/${caseId}/parties`);
    },
    respondSettlement(
      caseId: number, settlementId: number,
      payload: { action: DisputeSettlementRespondAction; counterTermsText?: string | null; counterAmount?: number | null; counterCurrency?: string | null; counterExpiresAt?: string | null },
    ): Promise<DisputeSettlementRead> {
      return apiClientFetch<DisputeSettlementRead>(`${basePath}/${caseId}/settlements/${settlementId}/respond`, { method: "POST", body: JSON.stringify(payload) });
    },
    voidSettlement(caseId: number, settlementId: number): Promise<DisputeSettlementRead> {
      return apiClientFetch<DisputeSettlementRead>(`${basePath}/${caseId}/settlements/${settlementId}/void`, { method: "POST" });
    },
    addClaim(caseId: number, payload: DisputeClaimCreate): Promise<DisputeClaimRead> {
      return apiClientFetch<DisputeClaimRead>(`${basePath}/${caseId}/claims`, { method: "POST", body: JSON.stringify(payload) });
    },
    requestClaimReview(caseId: number, claimId: number, reason: string): Promise<DisputeClaimRead> {
      return apiClientFetch<DisputeClaimRead>(`${basePath}/${caseId}/claims/${claimId}/request-review`, { method: "POST", body: JSON.stringify({ reason }) });
    },
    /** The other side accepts or contests a host<->renter claim (silence past the deadline = accepted). */
    respondToClaim(caseId: number, claimId: number, response: "ACCEPT" | "CONTEST", note = ""): Promise<DisputeClaimRead> {
      return apiClientFetch<DisputeClaimRead>(`${basePath}/${caseId}/claims/${claimId}/respond`, {
        method: "POST",
        body: JSON.stringify({ response, note }),
      });
    },
    /** Either party records that claims were taken to the outside body (tribunal, deposit scheme...). */
    fileExternalProceeding(
      caseId: number,
      payload: { claimIds: number[]; authorityType: string; authorityName: string; externalReference: string },
    ): Promise<DisputeExternalProceedingRead> {
      return apiClientFetch<DisputeExternalProceedingRead>(`${basePath}/${caseId}/external-proceedings`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
    },
    /** Either party records the outside body's decision; it's applied to the claims automatically. */
    recordExternalDecision(
      caseId: number,
      proceedingId: number,
      payload: { outcome: string; decisionDate: string; finalityState: "FINAL" | "UNDER_REVIEW"; reasonCode?: string },
    ): Promise<DisputeExternalProceedingRead> {
      return apiClientFetch<DisputeExternalProceedingRead>(`${basePath}/${caseId}/external-proceedings/${proceedingId}/decision`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
    },
    /** A payment-record problem, resolved between tenant and host (no Zoiko Rooms decision). */
    resolvePaymentClaim(caseId: number, claimId: number, action: PaymentDisputePartyAction, notes: string): Promise<DisputeCaseRead> {
      return apiClientFetch<DisputeCaseRead>(`${basePath}/${caseId}/claims/${claimId}/payment-resolution`, {
        method: "POST",
        body: JSON.stringify({ action, notes }),
      });
    },
  };
}

export const renterDisputes = makeDisputeClient("/api/users/rentals/disputes");
export const hostDisputes = makeDisputeClient("/api/users/hosting/disputes");


// --- Help & Support tickets --------------------------------------------------

export function listSupportTickets(): Promise<SupportTicket[]> {
  return apiClientFetch<SupportTicket[]>("/api/users/support/tickets");
}

export function createSupportTicket(input: SupportTicketInput): Promise<SupportTicket> {
  const form = new FormData();
  form.append("category", input.category);
  form.append("issue", input.issue);
  form.append("description", input.description);
  if (input.linkedType && input.linkedId != null) {
    form.append("linkedType", input.linkedType);
    form.append("linkedId", String(input.linkedId));
  }
  form.append("linkedLabel", input.linkedLabel ?? "");
  form.append("timeSensitive", String(input.timeSensitive));
  form.append("replyChannel", input.replyChannel);
  input.files.forEach((f) => form.append("files", f));
  return apiClientFetch<SupportTicket>("/api/users/support/tickets", { method: "POST", body: form });
}

/** A reply to an ACTION_REQUIRED ticket puts it back IN_REVIEW. */
export function replyToSupportTicket(ref: string, body: string, files: File[] = []): Promise<SupportTicket> {
  const form = new FormData();
  form.append("body", body);
  files.forEach((f) => form.append("files", f));
  return apiClientFetch<SupportTicket>(`/api/users/support/tickets/${encodeURIComponent(ref)}/messages`, {
    method: "POST",
    body: form,
  });
}

/** Only a RESOLVED ticket can be reopened; CLOSED is final. */
/** The user says the case is solved (e.g. by the automatic first reply). */
export function markSupportTicketSolved(ref: string): Promise<SupportTicket> {
  return apiClientFetch<SupportTicket>(`/api/users/support/tickets/${encodeURIComponent(ref)}/solved`, { method: "POST" });
}

export function reopenSupportTicket(ref: string, reason = ""): Promise<SupportTicket> {
  return apiClientFetch<SupportTicket>(`/api/users/support/tickets/${encodeURIComponent(ref)}/reopen`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

export function supportAttachmentUrl(ref: string, attachmentId: number): string {
  return `${API_URL}/api/users/support/tickets/${encodeURIComponent(ref)}/attachments/${attachmentId}`;
}

// --- Host Rental Records and tenancy decisions --------------------------------

export function listHostRentalRecords(): Promise<HostRentalRecord[]> {
  return apiClientFetch<HostRentalRecord[]>("/api/users/hosting/rental-records");
}

/** The host's own confirmation that the room was handed back. */
export function confirmHostMoveOut(occupancyId: number, notes = ""): Promise<unknown> {
  return apiClientFetch(`/api/users/hosting/occupancies/${occupancyId}/move-out/confirm`, {
    method: "POST",
    body: JSON.stringify({ notes }),
  });
}

export function listHostChangeRequests(): Promise<BookingChangeRequest[]> {
  return apiClientFetch<BookingChangeRequest[]>("/api/users/hosting/change-requests");
}

/** Approving a term/rent change creates a new agreement version both sides re-sign. */
export function approveHostChangeRequest(bcrId: number, decisionNote = ""): Promise<BookingChangeRequest> {
  return apiClientFetch<BookingChangeRequest>(`/api/users/hosting/change-requests/${bcrId}/approve`, {
    method: "POST",
    body: JSON.stringify({ decisionNote }),
  });
}

export function declineHostChangeRequest(bcrId: number, decisionNote = ""): Promise<BookingChangeRequest> {
  return apiClientFetch<BookingChangeRequest>(`/api/users/hosting/change-requests/${bcrId}/decline`, {
    method: "POST",
    body: JSON.stringify({ decisionNote }),
  });
}

/** Host-proposed extension and/or rent change on a signed agreement. */
export function proposeHostAmendment(
  agreementId: number,
  input: { monthlyRent?: number; additionalTermMonths?: number; reason?: string },
): Promise<AgreementAmendment> {
  return apiClientFetch<AgreementAmendment>(`/api/users/hosting/agreements/${agreementId}/amendments`, {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function startHostTermination(
  occupancyId: number,
  input: { causeCode: string; notes?: string; proposedEffectiveDate?: string },
): Promise<TerminationCase> {
  return apiClientFetch<TerminationCase>(`/api/users/hosting/occupancies/${occupancyId}/termination-cases`, {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function acceptHostSurrender(caseId: number): Promise<TerminationCase> {
  return apiClientFetch<TerminationCase>(`/api/users/hosting/termination-cases/${caseId}/accept-surrender`, {
    method: "POST",
  });
}

export function declineHostSurrender(caseId: number): Promise<TerminationCase> {
  return apiClientFetch<TerminationCase>(`/api/users/hosting/termination-cases/${caseId}/decline-surrender`, {
    method: "POST",
  });
}

// --- Account settings ----------------------------------------------------------

export function getUserPreferences(): Promise<UserPreferences> {
  return apiClientFetch<UserPreferences>("/api/users/preferences");
}

export function updateUserPreferences(changes: Partial<UserPreferences>): Promise<UserPreferences> {
  return apiClientFetch<UserPreferences>("/api/users/preferences", { method: "PUT", body: JSON.stringify(changes) });
}

export function uploadProfilePhoto(file: File): Promise<UserProfile> {
  const form = new FormData();
  form.append("file", file);
  return apiClientFetch<UserProfile>("/api/users/profile/avatar", { method: "POST", body: form });
}

export function removeProfilePhoto(): Promise<UserProfile> {
  return apiClientFetch<UserProfile>("/api/users/profile/avatar", { method: "DELETE" });
}

/** `version` (the user's avatarUpdatedAt) busts the browser cache after a change. */
export function profilePhotoUrl(version?: string | null): string {
  return `${API_URL}/api/users/profile/avatar${version ? `?v=${encodeURIComponent(version)}` : ""}`;
}

export function getPendingEmailChange(): Promise<{ pendingEmail: string | null }> {
  return apiClientFetch<{ pendingEmail: string | null }>("/api/users/email-change");
}

/** Emails a confirmation link to the new address; nothing changes until it's opened. */
export function requestEmailChange(newEmail: string, currentPassword: string): Promise<{ pendingEmail: string }> {
  return apiClientFetch<{ pendingEmail: string }>("/api/users/email-change", {
    method: "POST",
    body: JSON.stringify({ newEmail, currentPassword }),
  });
}

export function confirmEmailChange(token: string): Promise<UserProfile> {
  return apiClientFetch<UserProfile>("/api/users/email-change/confirm", { method: "POST", body: JSON.stringify({ token }) });
}

/** Sends a fresh confirm-your-email link (the one from signup); earlier links stop working. */
export function resendEmailConfirmation(): Promise<{ emailVerified: boolean }> {
  return apiClientFetch<{ emailVerified: boolean }>("/api/users/email-confirmation/resend", { method: "POST" });
}

export function signOutOtherSessions(): Promise<{ ok: boolean }> {
  return apiClientFetch<{ ok: boolean }>("/api/users/sessions/revoke-others", { method: "POST" });
}

export function dataExportUrl(): string {
  return `${API_URL}/api/users/data-export`;
}

export function getAccountClosureCheck(): Promise<AccountClosureCheck> {
  return apiClientFetch<AccountClosureCheck>("/api/users/account/closure-check");
}

export function closeAccount(password: string, reason: string): Promise<{ ok: boolean }> {
  return apiClientFetch<{ ok: boolean }>("/api/users/account/close", {
    method: "POST",
    body: JSON.stringify({ password, reason }),
  });
}

/**
 * Permanently erases the account's personal data (App Store / Google Play requirement).
 * Records the law or other people depend on are kept without the person's name or contact
 * details; `retained` lists them so the page can say so.
 */
export function deleteAccount(password: string, reason: string): Promise<{ ok: boolean; retained: string[] }> {
  return apiClientFetch<{ ok: boolean; retained: string[] }>("/api/users/account/delete", {
    method: "POST",
    body: JSON.stringify({ password, reason }),
  });
}

/** Both sides agreeing to move in although a dispute on the occupancy is open. */
export function hostProceedDespiteDispute(occupancyId: number): Promise<unknown> {
  return apiClientFetch(`/api/users/hosting/occupancies/${occupancyId}/proceed-despite-dispute`, { method: "POST" });
}

export function renterProceedDespiteDispute(occupancyId: number): Promise<unknown> {
  return apiClientFetch(`/api/users/rentals/occupancies/${occupancyId}/proceed-despite-dispute`, { method: "POST" });
}

// --- Refunds after a tenancy ends ----------------------------------------------

export function listHostOwedRefunds(): Promise<HostRefund[]> {
  return apiClientFetch<HostRefund[]>("/api/users/hosting/refunds");
}

export function markHostRefundPaid(refundId: number, reference: string): Promise<HostRefund> {
  return apiClientFetch<HostRefund>(`/api/users/hosting/refunds/${refundId}/mark-paid`, {
    method: "POST",
    body: JSON.stringify({ reference }),
  });
}

export function listMyRefunds(): Promise<HostRefund[]> {
  return apiClientFetch<HostRefund[]>("/api/users/rentals/refunds");
}

export function confirmRefundReceived(refundId: number): Promise<HostRefund> {
  return apiClientFetch<HostRefund>(`/api/users/rentals/refunds/${refundId}/confirm`, { method: "POST" });
}

export function reportRefundNotReceived(refundId: number, note: string): Promise<HostRefund> {
  return apiClientFetch<HostRefund>(`/api/users/rentals/refunds/${refundId}/not-received`, {
    method: "POST",
    body: JSON.stringify({ note }),
  });
}

// --- Habitability issues ----------------------------------------------------------

export function reportHabitabilityIssue(occupancyId: number, severity: HabitabilitySeverity, description: string): Promise<HabitabilityIncident> {
  return apiClientFetch<HabitabilityIncident>(`/api/users/rentals/occupancies/${occupancyId}/habitability-incidents`, {
    method: "POST",
    body: JSON.stringify({ severity, description }),
  });
}

export function listMyHabitabilityIssues(occupancyId: number): Promise<HabitabilityIncident[]> {
  return apiClientFetch<HabitabilityIncident[]>(`/api/users/rentals/occupancies/${occupancyId}/habitability-incidents`);
}

export function confirmHabitabilityFixed(incidentId: number): Promise<HabitabilityIncident> {
  return apiClientFetch<HabitabilityIncident>(`/api/users/rentals/habitability-incidents/${incidentId}/confirm-fixed`, { method: "POST" });
}

export function rejectHabitabilityFix(incidentId: number, note: string): Promise<HabitabilityIncident> {
  return apiClientFetch<HabitabilityIncident>(`/api/users/rentals/habitability-incidents/${incidentId}/reject-fix`, {
    method: "POST",
    body: JSON.stringify({ note }),
  });
}

export function listHostHabitabilityIssues(): Promise<HabitabilityIncident[]> {
  return apiClientFetch<HabitabilityIncident[]>("/api/users/hosting/habitability-incidents");
}

export function acknowledgeHabitabilityIssue(incidentId: number): Promise<HabitabilityIncident> {
  return apiClientFetch<HabitabilityIncident>(`/api/users/hosting/habitability-incidents/${incidentId}/acknowledge`, { method: "POST" });
}

export function reportHabitabilityFixed(incidentId: number, notes: string): Promise<HabitabilityIncident> {
  return apiClientFetch<HabitabilityIncident>(`/api/users/hosting/habitability-incidents/${incidentId}/fixed`, {
    method: "POST",
    body: JSON.stringify({ notes }),
  });
}

// --- Deposits and deposit claims (host <-> renter, no admin) -----------------

export const DEPOSIT_CLAIM_CATEGORIES: { value: string; label: string }[] = [
  { value: "UNPAID_RENT", label: "Unpaid rent" },
  { value: "DAMAGE_BEYOND_NORMAL_WEAR", label: "Damage beyond normal wear" },
  { value: "MISSING_ITEMS_OR_KEYS", label: "Missing items or keys" },
  { value: "CLEANING_REMEDIATION", label: "Cleaning" },
  { value: "UTILITIES_OR_OTHER_OCCUPANCY_CHARGES", label: "Utilities or other charges" },
];

export function listHostDeposits(): Promise<DepositRecord[]> {
  return apiClientFetch<DepositRecord[]>("/api/users/hosting/deposits");
}

export function listHostDepositClaims(depositId: number): Promise<DepositClaim[]> {
  return apiClientFetch<DepositClaim[]>(`/api/users/hosting/deposits/${depositId}/claims`);
}

export function submitHostDepositClaim(
  depositId: number,
  items: { categoryCode: string; amountRequested: number; description: string }[],
): Promise<DepositClaim> {
  return apiClientFetch<DepositClaim>(`/api/users/hosting/deposits/${depositId}/claims`, {
    method: "POST",
    body: JSON.stringify({ items }),
  });
}

export function attachHostDepositClaimEvidence(itemId: number, file: File): Promise<DepositClaim> {
  const form = new FormData();
  form.set("file", file);
  return apiClientFetch<DepositClaim>(`/api/users/hosting/deposit-claim-items/${itemId}/evidence`, { method: "POST", body: form });
}

/** The host lowers (0 = drops) a disputed item. */
export function reviseHostDepositClaimItem(itemId: number, amount: number): Promise<DepositClaim> {
  return apiClientFetch<DepositClaim>(`/api/users/hosting/deposit-claim-items/${itemId}/revise`, {
    method: "POST",
    body: JSON.stringify({ amount }),
  });
}

/** The host gives up further claims and settles the deposit now. */
export function settleHostDeposit(depositId: number): Promise<DepositRecord> {
  return apiClientFetch<DepositRecord>(`/api/users/hosting/deposits/${depositId}/settle`, { method: "POST" });
}

export function listMyDeposits(): Promise<DepositRecord[]> {
  return apiClientFetch<DepositRecord[]>("/api/users/rentals/deposits");
}

export function listMyDepositClaims(): Promise<DepositClaim[]> {
  return apiClientFetch<DepositClaim[]>("/api/users/rentals/deposit-claims");
}

export function respondToDepositClaimItem(
  itemId: number,
  response: "ACCEPT" | "PARTIAL_ACCEPT" | "DISPUTE",
  acceptedAmount?: number,
): Promise<unknown> {
  return apiClientFetch(`/api/users/rentals/deposit-claim-items/${itemId}/respond`, {
    method: "POST",
    body: JSON.stringify({ response, acceptedAmount: acceptedAmount ?? null }),
  });
}

/** Either side records the deposit scheme's decision on the disputed items. */
export function recordDepositSchemeDecision(
  side: "host" | "renter",
  claimId: number,
  payload: { itemFinalAmounts: { itemId: number; finalAmount: number }[]; schemeReference: string; notes?: string },
): Promise<DepositClaim> {
  const base = side === "host" ? "/api/users/hosting" : "/api/users/rentals";
  return apiClientFetch<DepositClaim>(`${base}/deposit-claims/${claimId}/scheme-decision`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function depositEvidenceUrl(side: "host" | "renter", itemId: number): string {
  const base = side === "host" ? "/api/users/hosting" : "/api/users/rentals";
  return `${API_URL}${base}/deposit-claim-items/${itemId}/evidence`;
}


// --- Help centre articles (from the knowledge base) --------------------------

export interface HelpCentreArticle {
  id: string;
  category: string;
  type: string;
  title: string;
  summary: string;
  body: string;
  report: boolean;
  updatedAt: string;
}

export function listHelpArticles(): Promise<HelpCentreArticle[]> {
  return apiClientFetch<HelpCentreArticle[]>("/api/users/help/articles");
}

export function sendHelpArticleFeedback(articleId: string, helpful: boolean): Promise<{ ok: boolean }> {
  return apiClientFetch<{ ok: boolean }>(`/api/users/help/articles/${encodeURIComponent(articleId)}/feedback`, {
    method: "POST",
    body: JSON.stringify({ helpful }),
  });
}

/** A review the signed-in renter has written (GET /api/users/rentals/reviews). */
export interface MyReview {
  id: string;
  listingId: string;
  listingName: string;
  rating: number;
  comment: string;
  date: string;
}

export function listMyReviews(): Promise<MyReview[]> {
  return apiClientFetch<MyReview[]>("/api/users/rentals/reviews");
}

/** Allowed only for a listing the renter has had a tenancy at; one review per listing. */
export function submitReview(payload: { listingId: string; rating: number; comment: string }): Promise<MyReview> {
  return apiClientFetch<MyReview>("/api/users/rentals/reviews", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** A review shown publicly on a listing (reviewer name is already shortened to "First L."). */
export interface PublicReview {
  id: string;
  guestName: string;
  rating: number;
  comment: string;
  date: string;
}

export function listPublicListingReviews(listingId: string): Promise<PublicReview[]> {
  return apiClientFetch<PublicReview[]>(`/api/public/listings/${encodeURIComponent(listingId)}/reviews`);
}

// --- Host sublet policy (Sublet Requests > Sublet policy settings) ---

export interface HostSubletPolicy {
  minNoticeEnabled: boolean;
  minNoticeDays: number;
}

export function getHostSubletPolicy(): Promise<HostSubletPolicy> {
  return apiClientFetch<HostSubletPolicy>("/api/users/hosting/sublet-policy");
}

export function saveHostSubletPolicy(policy: HostSubletPolicy): Promise<HostSubletPolicy> {
  return apiClientFetch<HostSubletPolicy>("/api/users/hosting/sublet-policy", { method: "PUT", body: JSON.stringify(policy) });
}

// --- Indicative exchange rates (Find a Room price filter only) ---

export interface ExchangeRates {
  base: string;
  /** US dollars one unit of each currency is worth -- indicative, never used for payments. */
  usdPerUnit: Record<string, number>;
  asOf: string | null;
  indicative: boolean;
}

export function getExchangeRates(): Promise<ExchangeRates> {
  return apiClientFetch<ExchangeRates>("/api/public/exchange-rates");
}

// --- Visitor currency (Find a Room price filter) ---

export interface VisitorCurrency {
  /** ISO currency the visitor most likely thinks in, or null when it couldn't be worked out. */
  currency: string | null;
  country: string | null;
  source: "header" | "ip" | "browser" | null;
}

/** Detected from the visitor's location (not fixed to any currency). `region` is the browser's language
 *  region and `tz` its time zone -- only used by the server when the IP can't say (e.g. local development). */
export function getVisitorCurrency(region?: string, tz?: string): Promise<VisitorCurrency> {
  const params = new URLSearchParams();
  if (region && /^[A-Za-z]{2}$/.test(region)) params.set("region", region.toUpperCase());
  if (tz && tz.length <= 64) params.set("tz", tz);
  const query = params.toString();
  return apiClientFetch<VisitorCurrency>(`/api/public/visitor-currency${query ? `?${query}` : ""}`);
}

// ------------------------------------------------------------ saved rooms (app "Saved" tab)

export interface SavedListing {
  listingId: string;
  savedAt: string;
  /** False once the room is no longer public; `listing` is then null. */
  available: boolean;
  listing: PublicListing | null;
}

export function listSavedListings(): Promise<SavedListing[]> {
  return apiClientFetch<SavedListing[]>("/api/users/saved-listings");
}

/** Just the ids, for filled hearts on search results. */
export function listSavedListingIds(): Promise<string[]> {
  return apiClientFetch<string[]>("/api/users/saved-listings/ids");
}

export function saveListing(listingId: string): Promise<void> {
  return apiClientFetch<void>(`/api/users/saved-listings/${encodeURIComponent(listingId)}`, { method: "PUT" });
}

export function unsaveListing(listingId: string): Promise<void> {
  return apiClientFetch<void>(`/api/users/saved-listings/${encodeURIComponent(listingId)}`, { method: "DELETE" });
}
