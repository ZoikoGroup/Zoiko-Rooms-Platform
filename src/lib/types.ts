// Private-room-only taxonomy per the marketplace standard -- whole-home, studio, hotel,
// nightly/vacation, hostel and dorm/shared-bed inventory is explicitly rejected.
export type PropertyType = "private_room";

export type ListingState =
  | "DRAFT"
  | "EVIDENCE_PENDING"
  | "REVIEW"
  | "REJECTED"
  | "APPROVED"
  | "PUBLISHED"
  | "PAUSED"
  | "SUSPENDED"
  | "WITHDRAWN"
  | "ARCHIVED";

export type BookingStatus = "confirmed" | "pending" | "cancelled" | "completed";
export type PaymentStatus = "paid" | "unpaid" | "refunded";
export type AdminRole = "admin" | "super_admin";
export type ApprovalStatus = "pending" | "approved" | "rejected";

export interface Listing {
  id: string;
  slug: string;
  name: string;
  propertyType: PropertyType;
  roomType: string;
  city: string;
  location: string;
  latitude?: number | null;
  longitude?: number | null;
  pricePerNight: number;
  // ISO-4217-style 3-letter code, e.g. "INR"/"GBP"/"USD". Always present on
  // current API responses (defaults to "INR" server-side); still worth an "?? INR"
  // fallback at display sites in case older cached data is ever read.
  currency: string;
  rating: number;
  reviewCount: number;
  guests: number;
  bedrooms: number;
  bathrooms: number;
  size: number;
  images: string[];
  amenities: string[];
  description: string;
  tags: string[];
  featured?: boolean;
  ownerId: number;
  partyId: number | null;
  roomId: number | null;
  minStayNights: number;
  /** First day the room can be moved into (YYYY-MM-DD); empty = available now. */
  availableFrom?: string | null;
  /** From the room itself: true = its own bathroom, false = shared, null/absent = unknown. */
  hasEnsuite?: boolean | null;
  marketReleaseId: number | null;
  state: ListingState;
  rejectionReason: string;
  contactName: string;
  contactPhone: string;
  contactEmail: string;
  // Real-time: state === "PUBLISHED" alone doesn't mean a renter hasn't since
  // moved in. Computed server-side (crud.listing.annotate_availability) --
  // never infer "is this actually live" from state alone.
  available: boolean;
  // Legacy, unused: only ever fed automatic offer creation, which has been removed.
  defaultMonthlyRent: number | null;
  defaultDepositAmount: number | null;
  defaultTermMonths: number | null;
  defaultCadence: string;
  /** Host-supplied Residential Occupancy Agreement facts (owner-facing reads only). */
  agreementDetails?: ListingAgreementDetails;
}

export type UtilityKey = "electricity" | "gas_heating" | "water_sewer" | "internet" | "local_taxes" | "building_fees";
export type UtilityPayer = "HOST" | "RENTER" | "SHARED" | "INCLUDED" | "NOT_APPLICABLE";

export interface ListingHouseRules {
  guests: string;
  pets: string;
  smoking: string;
  noise: string;
  parkingStorage: string;
  sharedAreas: string;
}

/** backend schemas/agreement_details.py ListingAgreementDetails. Utility
 *  keys are data keys (dict keys), so they stay snake_case on the wire. */
export interface ListingAgreementDetails {
  exclusiveUseAreas: string;
  sharedUseAreas: string;
  hostServiceAddress: string;
  rentDueRule: string;
  renewalRule: string;
  utilities: Partial<Record<UtilityKey, { payer: UtilityPayer | null; notes: string }>>;
  houseRules: ListingHouseRules;
}

export interface PublishEligibility {
  eligible: boolean;
  reasons: string[];
}

export interface OptionalClauseChoice {
  clauseId: string;
  title: string;
}

export type PartyType = "provider" | "renter" | "institution" | "zoiko_operator";

export interface Party {
  id: number;
  partyType: PartyType;
  status: "active" | "suspended" | "closed";
  jurisdiction: string;
  createdAt: string;
}

export interface MarketRelease {
  id: number;
  jurisdiction: string;
  status: "draft" | "active" | "disabled";
  minStayNights: number;
  effectiveFrom: string | null;
  approvedAt: string | null;
  createdAt: string;
  // See backend/app/services/policy.py for the known keys/defaults. Empty
  // means every policy uses the platform-wide default (manual/on).
  policyOverrides: Record<string, unknown>;
}

export interface Property {
  id: number;
  ownerPartyId: number;
  address: string;
  city: string;
  /** Optional -- used only as an OCR fallback signal for property verification when the formal address doesn't match. */
  landmark: string | null;
  status: "active" | "inactive" | "archived";
  /** The region whose market policy, market release and agreement clauses apply to this property. */
  jurisdictionCode: string;
  /** True once a live listing or tenancy is bound to the region's rules -- the region can no longer change. */
  regionLocked: boolean;
  /** Send back as If-Match when editing, so a stale window can't overwrite a newer address. */
  locationVersion: number;
  createdAt: string;
}

/** One version of an agreement clause in a region's registry (backend ClauseDefinitionRead). */
export interface ClauseDefinition {
  id: number;
  clauseId: string;
  jurisdictionScope: string;
  agreementClass: string;
  mandatoryLevel: "MANDATORY" | "OPTIONAL" | "PROHIBITED";
  status: "DRAFT" | "APPROVED" | "RETIRED";
  version: number;
  effectiveFrom: string | null;
  effectiveTo: string | null;
  title: string;
  approvalNote: string;
  createdAt: string;
}

/** A region a property can be created in: active market release + current market policy pack. */
export interface OpenJurisdiction {
  code: string;
  minStayNights: number;
  marketPolicyVersion: number;
  /** False when agreements in this region are routed to manual review (no approved clause registry yet). */
  agreementsSupported: boolean;
}

export interface Room {
  id: number;
  propertyId: number;
  roomType: string;
  size: number;
  hasEnsuite: boolean;
  /** How many people can live in the room (1 = just one renter). More than 1 allows a partial sublease or a co-tenant. */
  maxOccupants?: number;
  status: "active" | "inactive";
  createdAt: string;
}

export type AuthorityStatus =
  | "not_started"
  | "pending"
  | "verified"
  | "expiring"
  | "expired"
  | "failed"
  | "conflict"
  | "review_required"
  | "revoked";

export type AuthorityRelationshipType = "OWNER" | "AGENT" | "MANAGER";

export interface AuthorityRecord {
  id: number;
  partyId: number;
  roomId: number;
  authorityType: string;
  relationshipType: AuthorityRelationshipType | null;
  evidenceRef: string;
  verifiedAt: string | null;
  expiresAt: string | null;
  status: AuthorityStatus;
  createdAt: string;
}

/** ZR-PAY-LINK-003 Section 1.1/2: a separate claim from AuthorityRecord --
 *  "authority to list" and "authority to receive payments" are separate
 *  claims. partyId here is who actually receives rent for this room, which
 *  may be a different party than whoever holds the room's own list-authority. */
/** "pending_step_up" (ZR-PAY-LINK-003 Section 14.1) only appears for a
 *  CHANGE -- a room that already has a live verified recipient getting a
 *  new one -- never for a room's first-ever declaration, which goes
 *  straight to "pending". */
export type PaymentRecipientAuthorityStatus = "pending_step_up" | "pending" | "verified" | "failed" | "revoked";
export type PaymentRecipientRelationshipType = "OWNER" | "AGENT" | "MANAGER" | "OTHER";

export interface PaymentRecipientAuthority {
  id: number;
  partyId: number;
  roomId: number;
  relationshipType: PaymentRecipientRelationshipType;
  evidenceRef: string;
  verifiedAt: string | null;
  expiresAt: string | null;
  status: PaymentRecipientAuthorityStatus;
  isHighRisk: boolean;
  highRiskReason: string;
  createdAt: string;
}

/** ZR-PAY-LINK-003 Section 3.1: the consolidated recipient+destination
 *  status for a room -- what backs the "is rent collection actually usable
 *  yet, and why not if not" banner. CLOSED is not yet derived server-side
 *  (see crud/payment_connection.py's own docstring), so it never appears
 *  here today. */
export type PaymentConnectionState =
  | "DRAFT"
  | "RECIPIENT_SETUP_REQUIRED"
  | "PENDING_VERIFICATION"
  | "ACTIVE"
  | "SUSPENDED";

export interface PaymentConnection {
  roomId: number;
  state: PaymentConnectionState;
  recipientPartyId: number | null;
  recipientAuthorityId: number | null;
  recipientRelationshipType: PaymentRecipientRelationshipType | null;
  recipientAuthorityStatus: PaymentRecipientAuthorityStatus | null;
  recipientVerifiedAt: string | null;
  recipientExpiresAt: string | null;
  destinationMethod: string | null;
  destinationStatus: string | null;
  destinationAccountIdentifierMasked: string | null;
}

export interface RoomPassportClaim {
  id: number;
  roomId: number;
  claimType: string;
  value: string;
  evidenceTier: string;
  verifiedAt: string | null;
  expiresAt: string | null;
  createdAt: string;
}

export type OccupancyReviewState = "UNKNOWN" | "UNSUPPORTED" | "APPROVED";

export interface OccupancyClassification {
  id: number;
  roomId: number;
  classification: string;
  confidence: number;
  evidenceRef: string;
  jurisdiction: string;
  ruleVersion: number;
  reviewState: OccupancyReviewState;
  updatedAt: string;
}

export interface Booking {
  id: string;
  listingId: string;
  listingName: string;
  propertyType: PropertyType;
  guestName: string;
  guestEmail: string;
  guestAvatar: string;
  checkIn: string;
  checkOut: string;
  nights: number;
  guests: number;
  totalAmount: number;
  status: BookingStatus;
  paymentStatus: PaymentStatus;
  createdAt: string;
}

export interface Guest {
  id: string;
  name: string;
  email: string;
  phone: string;
  avatar: string;
  location: string;
  totalBookings: number;
  totalSpent: number;
  joinedAt: string;
  status: "active" | "inactive";
  /** Null when this guest has no linked Zoiko login (e.g. an admin-recorded
   *  walk-in) -- Party-keyed features like Occupancy Eligibility can't target them. */
  partyId: number | null;
}

export interface Review {
  id: string;
  listingId: string;
  listingName: string;
  guestName: string;
  guestAvatar: string;
  rating: number;
  comment: string;
  date: string;
  propertyType: PropertyType;
}

export interface Payment {
  id: string;
  bookingId: string;
  guestName: string;
  amount: number;
  method: "Credit Card" | "UPI" | "Net Banking" | "PayPal" | "Wallet";
  status: PaymentStatus;
  date: string;
}

export interface AdminUserSummary {
  id: number;
  email: string;
  fullName: string;
  phone: string;
  role: AdminRole;
  isActive: boolean;
  approvalStatus: ApprovalStatus;
  createdAt: string;
}

export interface SearchResult {
  id: string;
  type: "listing" | "guest" | "booking" | "application" | "occupancy";
  title: string;
  subtitle: string;
  href: string;
}

// --- Leasing pipeline (application -> offer -> agreement) ---

export type ApplicationStatus = "SUBMITTED" | "WITHDRAWN" | "DECIDED";

export interface ApplicationDecisionRecord {
  id: number;
  decision: "APPROVED" | "REJECTED";
  reasonCode: string;
  note: string;
  decidedByAdminId: number | null;
  decidedByUserId: number | null;
  decidedAt: string;
}

export type OfferStatus = "DRAFT" | "SENT" | "ACCEPTED" | "DECLINED" | "EXPIRED" | "WITHDRAWN";

export interface OfferTermsRecord {
  id: number;
  version: number;
  monthlyRent: number;
  depositAmount: number;
  currency: string;
  startDate: string;
  termMonths: number;
  createdAt: string;
}

export type OfferCounterStatus = "PENDING" | "ACCEPTED" | "REJECTED" | "SUPERSEDED";

/** A renter's counter to a sent offer (backend models/leasing.py
 *  OfferCounterProposal). startDate/termMonths null = unchanged from the
 *  terms version it was based on. */
export interface OfferCounterProposal {
  id: number;
  basedOnTermsVersion: number;
  monthlyRent: number;
  depositAmount: number;
  currency: string;
  startDate: string | null;
  termMonths: number | null;
  message: string;
  status: OfferCounterStatus;
  responseNote: string;
  createdAt: string;
  respondedAt: string | null;
}

export type AgreementStatus =
  | "DRAFT"
  | "SENT"
  | "PARTIALLY_EXECUTED"
  | "PAYMENT_IN_PROGRESS"
  | "PAYMENT_PENDING"
  | "SIGNED"
  | "EXPIRED"
  | "VOID"
  | "AMENDMENT_PENDING";

export interface Agreement {
  id: number;
  offerId: number;
  version: number;
  status: AgreementStatus;
  contentRef: string;
  signedByProviderAt: string | null;
  signedByRenterAt: string | null;
  signatureRef: string;
  paymentSessionExpiresAt: string | null;
  createdAt: string;
}

export type DisclosureStatus = "REQUIRED_MISSING" | "DELIVERED" | "ACKNOWLEDGED";

export interface DisclosureRequirement {
  id: number;
  agreementId: number;
  disclosureType: string;
  title: string;
  required: boolean;
  status: DisclosureStatus;
  deliveredAt: string | null;
  deliveredToParty: string;
  deliveryChannel: string;
  acknowledgedAt: string | null;
  documentContentHash: string;
  createdAt: string;
}

export interface Offer {
  id: number;
  applicationId: number;
  listingId: string;
  guestId: string;
  status: OfferStatus;
  currentVersion: number;
  createdAt: string;
  terms: OfferTermsRecord[];
  counterProposals: OfferCounterProposal[];
  agreement: Agreement | null;
  guestHasAccount: boolean;
}

export interface Application {
  id: number;
  listingId: string;
  listingName: string;
  guestId: string;
  guestName: string;
  guestEmail: string;
  guestPartyId: number | null;
  status: ApplicationStatus;
  message: string;
  desiredMoveIn: string | null;
  submittedAt: string;
  updatedAt: string;
  decisions: ApplicationDecisionRecord[];
  offer: Offer | null;
}

// --- Occupancy ---

export type OccupancyStatus = "PENDING_MOVE_IN" | "ACTIVE" | "ENDED" | "CANCELLED";

export interface Occupancy {
  id: number;
  offerId: number;
  listingId: string;
  listingName: string;
  roomId: number;
  propertyAddress: string;
  propertyCity: string;
  guestId: string;
  guestName: string;
  status: OccupancyStatus;
  moveInDate: string | null;
  expectedEndDate: string | null;
  moveOutDate: string | null;
  createdAt: string;
  endedAt: string | null;
  reassignedViaSubletRequestId: number | null;
}

export type HandoverEventType =
  | "HANDOVER_READY" | "POSSESSION_DELIVERED" | "RENTER_RECEIPT"
  | "MOVE_OUT_NOTICE_GIVEN" | "MOVE_OUT_READY" | "HOST_MOVE_OUT_CONFIRMED";

export interface HandoverEvent {
  id: number;
  occupancyId: number;
  eventType: HandoverEventType;
  actorKind: string;
  createdAt: string;
}

export type ConditionReportType = "MOVE_IN" | "MOVE_OUT";
export type ConditionRating = "GOOD" | "FAIR" | "DAMAGED";

export interface ConditionReportItem {
  id: number;
  occupancyId: number;
  reportType: ConditionReportType;
  area: string;
  conditionRating: ConditionRating | null;
  notes: string;
  originalFilename: string;
  contentType: string;
  sizeBytes: number;
  recordedByGuestId: string | null;
  recordedByAdminId: number | null;
  createdAt: string;
  hasFile: boolean;
}

export interface ActivationGateStatus {
  occupancyId: number;
  latestDecision: { outcome: string; reasonCodes: string[] } | null;
  handoverEvents: HandoverEvent[];
}

// --- Finance ledger ---

export type ObligationType = "RENT" | "DEPOSIT" | "FEE" | "TAX";
export type MoneyPlane = "OCCUPANCY" | "SAFEGUARDED" | "REVENUE";
export type ObligationStatus = "PENDING" | "PARTIALLY_PAID" | "PAID" | "WAIVED" | "FAILED" | "REFUNDED";

export interface Obligation {
  id: number;
  obligationType: ObligationType;
  moneyPlane: MoneyPlane;
  amount: number;
  currency: string;
  dueDate: string;
  status: ObligationStatus;
  guestId: string;
  agreementId: number | null;
  occupancyId: number | null;
  payoutId: number | null;
  createdAt: string;
}

export type SimulatedPaymentStatus = "PENDING" | "SUCCEEDED" | "FAILED";

export interface PaymentAllocation {
  id: number;
  paymentId: number;
  obligationId: number;
  amountAllocated: number;
  createdAt: string;
}

export interface SimulatedPayment {
  id: number;
  guestId: string;
  amount: number;
  currency: string;
  idempotencyKey: string;
  status: SimulatedPaymentStatus;
  createdAt: string;
  confirmedAt: string | null;
  allocations: PaymentAllocation[];
}

export interface ObligationRead {
  id: number;
  obligationType: string;
  moneyPlane: string;
  amount: number;
  currency: string;
  dueDate: string;
  status: string;
  guestId: string;
  agreementId: number | null;
  occupancyId: number | null;
  payoutId: number | null;
  createdAt: string;
}

export interface PaymentPreview {
  amountDueNow: ObligationRead[];
  cadence: string;
  remainingScheduledCount: number;
}

export interface AutopayMandate {
  id: number;
  occupancyId: number;
  payerGuestId: string;
  providerRef: string;
  status: string;
  consentSnapshot: Record<string, unknown>;
  createdAt: string;
  revokedAt: string | null;
}

export type DepositStatus = "HELD" | "RELEASED" | "FORFEITED" | "PARTIALLY_RELEASED" | "FROZEN";

export interface DepositRecord {
  id: number;
  obligationId: number;
  status: DepositStatus;
  heldAmount: number;
  releasedAmount: number;
  releasedAt: string | null;
  notes: string;
  currency: string;
}

export type PayoutStatus = "PENDING" | "PAID" | "FAILED" | "HELD";

export interface PayoutRecord {
  id: number;
  partyId: number;
  periodKey: string;
  amount: number;
  currency: string;
  status: PayoutStatus;
  holdReason: string;
  createdAt: string;
  paidAt: string | null;
}

export type RefundStatus = "REQUESTED" | "APPROVED" | "REJECTED" | "COMPLETED";

export interface RefundRequest {
  id: number;
  paymentId: number;
  obligationId: number;
  amount: number;
  reason: string;
  status: RefundStatus;
  requestedByAdminId: number;
  decidedByAdminId: number | null;
  createdAt: string;
  decidedAt: string | null;
  currency: string;
}

export type DisputeCategory = "CHARGEBACK" | "COMPENSATION" | "OTHER";
export type DisputeStatus = "OPEN" | "RESOLVED" | "REJECTED";

export interface DisputeCase {
  id: number;
  paymentId: number | null;
  occupancyId: number | null;
  category: DisputeCategory;
  description: string;
  status: DisputeStatus;
  openedAt: string;
  resolvedAt: string | null;
  resolutionNotes: string;
}

export type ReconciliationStatus = "CLEAN" | "DISCREPANCIES_FOUND";

export interface ReconciliationRun {
  id: number;
  runAt: string;
  totals: Record<string, number>;
  mismatches: string[];
  status: ReconciliationStatus;
}

// --- Listing Fee (ZR-PAY-002 Section 8) ---
// The only payment Zoiko Rooms collects for itself -- architecturally
// separate from the "Finance ledger" domain above (rent/deposit custody).
// Mirrors /api/users/listing-fees/* and /api/finance/listing-fees/*.

export type ListingFeePriceStatus = "DRAFT" | "APPROVED" | "ACTIVE" | "RETIRED";
export type ListingFeeTaxBehavior = "INCLUSIVE" | "EXCLUSIVE";

/** A ZR-PAY-CFG-001 Price Book entry. Created as DRAFT; only an approved ACTIVE price can be charged. */
export interface ListingFeePolicy {
  id: number;
  jurisdictionCode: string;
  version: number;
  effectiveFrom: string;
  effectiveTo: string | null;
  amount: number;
  /** Integer minor units (pence/cents) -- the source of truth. */
  amountMinor: number | null;
  currency: string;
  taxRate: number;
  taxBehavior: ListingFeeTaxBehavior;
  taxRuleReference: string;
  billingEntityId: number | null;
  status: ListingFeePriceStatus;
  environment: string;
  legalEntityName: string;
  taxRegistrationNumber: string;
  disclosureText: string;
  refundEligible: boolean;
  refundWindowDays: number | null;
  /** Tax rate by billing country where it differs from taxRate. */
  countryTaxRates: Record<string, number> | null;
  /** How long one payment keeps a listing public; null = no expiry. */
  durationDays: number | null;
  createdByAdminId: number | null;
  approvedByAdminId: number | null;
  approvedAt: string | null;
  createdAt: string;
  /** What still blocks a DRAFT from being approved (empty when it can be). */
  activationProblems?: string[];
}

/** ZR-PAY-CFG-001 Section 7.1 Billing Entity Registry. */
export interface BillingEntity {
  id: number;
  code: string;
  legalName: string;
  tradingName: string;
  registeredAddress: string;
  companyRegistrationNumber: string;
  taxRegistrationType: string;
  taxRegistrationNumber: string;
  supportedMarkets: string[];
  supportedCurrencies: string[];
  effectiveFrom: string;
  effectiveTo: string | null;
  status: "ACTIVE" | "INACTIVE";
  createdAt: string;
  updatedAt: string;
}

/** Which payment actions exist -- rental money never moves through Zoiko Rooms (ZR-PAY-CFG-001). */
export interface PaymentCapabilities {
  listing_fee_enabled: boolean;
  rental_payment_records_enabled: boolean;
  rental_payment_instructions_enabled: boolean;
  rental_money_movement_via_zoiko: boolean;
  rent_collection_enabled: boolean;
  deposit_collection_enabled: boolean;
  host_payouts_enabled: boolean;
  escrow_enabled: boolean;
  wallet_enabled: boolean;
  split_settlement_enabled: boolean;
  platform_fee_rate: null;
  host_commission_enabled: false;
}

/** Server-computed quote (ZR-PAY-CFG-001 10.1) -- the UI renders it and never calculates tax itself. */
export interface ListingFeeQuote {
  id: number;
  listingId: string;
  amount: number;
  taxAmount: number;
  totalAmount: number;
  currency: string;
  feeAmountMinor: number | null;
  taxAmountMinor: number | null;
  totalAmountMinor: number | null;
  market: string | null;
  taxBehavior: ListingFeeTaxBehavior | null;
  taxRate: number | null;
  priceBookVersion: number | null;
  billingEntityId: string | null;
  billingEntityName: string | null;
  disclosureText: string | null;
  promoCode: string | null;
  discountMinor: number;
  durationDays: number | null;
  refundEligible: boolean;
  refundWindowDays: number | null;
  /** Unpublished this long after payment = refunded in full; null = off. */
  autoRefundAfterHours: number | null;
  expiresAt: string;
  createdAt: string;
}

export interface ListingFeeCheckoutSession {
  id: number;
  quoteId: number;
  listingId: string;
  amount: number;
  currency: string;
  status: ListingFeePaymentStatus;
  /** Stripe's own hosted payment page -- redirect the browser here directly
   *  (window.location.href), never render a custom form for it. Empty when
   *  Stripe isn't configured server-side -- the payment already completed
   *  synchronously in that case; nothing to redirect to. */
  checkoutUrl: string;
  createdAt: string;
}

export type ListingFeePaymentStatus = "PENDING" | "SUCCEEDED" | "FAILED";

export interface ListingFeePayment {
  id: number;
  quoteId: number;
  listingId: string;
  amount: number;
  currency: string;
  status: ListingFeePaymentStatus;
  billingCountry: string;
  failureMessage: string;
  createdAt: string;
  paidAt: string | null;
  failedAt: string | null;
  refundEligible: boolean;
  /** Fee and tax from the quote this payment was for; `amount` is the total. */
  feeAmount: number | null;
  taxAmount: number | null;
  receiptNumber: string | null;
  refundedAmount: number;
  fullyRefunded: boolean;
  refundStatus: string | null;
  refundId: number | null;
  refundedAt: string | null;
  creditNoteNumber: string | null;
  /** OPEN / APPROVED / DECLINED -- the host's latest refund request. */
  refundRequestStatus?: string | null;
  disputeStatus: string | null;
}

/** ZR-LF-001 funnel: distinct listings reaching each stage in the window. */
export interface ListingFeeFunnel {
  days: number;
  since: string;
  stages: { name: string; listings: number }[];
  conversionRate: number | null;
}

/** A listing for a room whose other listing already paid the fee. */
export interface ListingFeeDuplicateFlag {
  listingId: string;
  listingName: string;
  listingState: string;
  roomId: number | null;
  paidListingId: string;
  paidListingName: string;
  paidListingState: string;
  partyId: number | null;
  flaggedAt: string;
}

/** Everything the Listing Fee screens need for one listing. */
export interface ListingFeeListingStatus {
  listingId: string;
  listingName: string;
  listingAddress: string;
  market: string | null;
  feePaid: boolean;
  /** e.g. PUBLISHED, or APPROVED while a paid listing waits to go live. */
  listingState: string;
  /** When the current paid period ends; null = not started or no expiry. */
  liveUntil: string | null;
  /** Publish requirements still open, other than the fee. Checkout is
   *  refused by the server while this isn't empty. */
  checkoutBlockers: string[];
  latestPayment: ListingFeePayment | null;
}

export interface ListingFeeReceipt {
  id: number;
  paymentId: number;
  receiptNumber: string;
  legalEntityName: string;
  taxRegistrationNumber: string;
  amount: number;
  taxRate: number;
  taxAmount: number;
  totalAmount: number;
  currency: string;
  issuedAt: string;
}

export type ListingFeeRefundStatus = "REQUESTED" | "PROCESSING" | "PARTIALLY_REFUNDED" | "REFUNDED" | "FAILED";

export interface ListingFeeRefund {
  id: number;
  paymentId: number;
  amount: number;
  currency: string;
  reason: string;
  status: ListingFeeRefundStatus;
  requestedByAdminId: number;
  failureMessage: string;
  createdAt: string;
  completedAt: string | null;
  /** Set once the refund is confirmed -- the credit note reversing the receipt. */
  creditNoteNumber: string | null;
}

// --- Rental payment records (ZR-PAY-002 Section 4-11) ---
// Zoiko Rooms never collects, holds or moves this money -- these are
// declarations, confirmations, disputes and corrections only. Independent
// of the "Finance ledger" domain above (see backend's own module docstring
// for why the two temporarily coexist).

export type RentalPaymentObligationType = "RENT" | "DEPOSIT" | "OTHER";

/** ZR-PAY-LINK-003 Section 16. CONFIRMED collapses the ZR-PAY-002-era
 *  CONFIRMED_BY_RECIPIENT/CONFIRMED_BY_PROVIDER pair -- "who confirmed" is
 *  still available on RentalPaymentRecord.provenance, rendered as its own
 *  field wherever status is shown. Rent is paid directly (bank transfer /
 *  UPI / cash) -- there is no card or payment-provider state. */
export type RentalPaymentStatus =
  | "UPCOMING"
  | "DUE"
  | "PAYER_RECORDED"
  | "RECIPIENT_CONFIRMATION_PENDING"
  | "CONFIRMED"
  | "PARTIALLY_PAID"
  | "OVERDUE"
  | "DISPUTED"
  | "REVERSED"
  | "WAIVED"
  | "CANCELLED";

export type RentalPaymentProvenance =
  | "TENANT_DECLARATION"
  | "RECIPIENT_CONFIRMATION"
  | "PROVIDER_CONFIRMATION"
  | "ADMIN_CORRECTION"
  | "SYSTEM_DERIVATION";

/** ZR-PAY-METHODS-GLOBAL-001 Section 2/6.2: the global canonical payment
 *  categories. The rail/provider (UPI, Pix, M-Pesa, ...) is a separate
 *  subtype -- never a top-level value. */
export type PaymentMethodCategory =
  | "BANK_TRANSFER"
  | "INSTANT_BANK_PAYMENT"
  | "BANK_DEBIT"
  | "STANDING_ORDER"
  | "PAYMENT_CARD"
  | "DIGITAL_WALLET_P2P"
  | "MOBILE_MONEY"
  | "REMITTANCE_SERVICE"
  | "CASH"
  | "CHEQUE_CHECK"
  | "BANK_DRAFT"
  | "MONEY_ORDER"
  | "OTHER";

export type PaymentMethodContext = "rent_record" | "deposit_record" | "return_record";
export type PaymentReferencePolicy = "OPTIONAL" | "RECOMMENDED" | "REQUIRED";

/** Section 5: reference/evidence semantics for one category (+ rail) choice. */
export interface PaymentMethodFieldRules {
  referenceLabel: string;
  referenceHelper: string;
  referencePolicy: PaymentReferencePolicy;
  evidencePolicy: "OPTIONAL" | "CONDITIONAL" | "REQUIRED";
  evidenceHelper: string;
  requiresDescription: boolean;
}

export interface PaymentMethodSubtypeOption extends PaymentMethodFieldRules {
  code: string;
  label: string;
  /** Where the rail is used ("UK", "EU/EEA", ...); "" when global. */
  region: string;
}

export interface PaymentMethodCategoryOption extends PaymentMethodFieldRules {
  code: PaymentMethodCategory;
  label: string;
  description: string;
  /** The conditional second control's label; "" = no second control. */
  subtypeLabel: string;
  subtypeRequired: boolean;
  subtypes: PaymentMethodSubtypeOption[];
}

/** GET /api/users/payment-methods -- server-resolved for one country/context. */
export interface PaymentMethodCatalog {
  version: string;
  countryCode: string;
  context: PaymentMethodContext;
  categories: PaymentMethodCategoryOption[];
}

/** Where a payee asks to be paid (payment instructions): canonical
 *  categories, with the rail/provider (e.g. UPI) in methodSubtype. */
export type RentalPaymentInstructionMethod =
  | "BANK_TRANSFER"
  | "INSTANT_BANK_PAYMENT"
  | "DIGITAL_WALLET_P2P"
  | "MOBILE_MONEY"
  | "CASH";

/** One decision about an overpayment's excess (Section 10). */
export interface RentalPaymentExcessAllocation {
  id: number;
  recordId: number;
  action: "APPLY_TO_OBLIGATION" | "RETURN_TO_PAYER";
  amount: number;
  currency: string;
  targetObligationId: number | null;
  targetRecordId: number | null;
  returnedDate: string | null;
  paymentMethodLabel: string;
  externalReference: string;
  note: string;
  createdAt: string;
}

export interface RentalPaymentRecord {
  id: number;
  obligationId: number;
  status: RentalPaymentStatus;
  provenance: RentalPaymentProvenance;
  declaredAmount: number;
  declaredCurrency: string;
  declaredDate: string;
  paymentMethodCategory: PaymentMethodCategory;
  /** The rail/provider code; "" when none was given. */
  paymentMethodSubtype: string;
  /** How it was paid, for "Other". */
  paymentMethodDescription: string;
  /** Label snapshot from when it was recorded -- always display this. */
  paymentMethodLabel: string;
  paymentMethodConfigVersion: string;
  externalReference: string;
  /** Optional note from whoever recorded it. */
  note: string;
  /** Paid above what was owed -- held until the recipient applies or
   *  returns it (excessStatus REVIEW_REQUIRED -> RESOLVED). */
  excessAmount: number;
  excessRemaining: number;
  excessStatus: "" | "REVIEW_REQUIRED" | "RESOLVED";
  excessAllocations: RentalPaymentExcessAllocation[];
  declaredByGuestId: string;
  confirmedByPartyId: number | null;
  /** Null until a confirmation exists. Less than declaredAmount means
   *  PARTIALLY_PAID (ZR-PAY-002 Section 6). */
  confirmedAmount: number | null;
  /** Set only when provenance is PROVIDER_CONFIRMATION -- the external
   *  provider's own transaction/reconciliation reference. */
  providerReference: string;
  confirmedAt: string | null;
  createdAt: string;
  /** ZR-PAY-LINK-003 Section 19/Wireframe PAY-18 -- previously only ever
   *  visible to admins; now nested here for the tenant/recipient views. */
  disputes: RentalPaymentDispute[];
  corrections: RentalPaymentCorrection[];
}

/** ZR-PAY-LINK-003 Section 15/Wireframe PAY-17: one co-tenant's share of a
 *  joint-tenancy obligation. Deliberately has no "contributed so far"
 *  amount/status of its own -- match payerGuestId against
 *  RentalPaymentObligation.records[].declaredByGuestId to find that payer's
 *  own latest record and its status, same nest-don't-duplicate shape the
 *  disputes/corrections nesting already uses. */
export interface RentalPaymentAllocation {
  id: number;
  obligationId: number;
  payerGuestId: string;
  allocatedAmount: number;
  createdAt: string;
}

export interface RentalPaymentObligation {
  id: number;
  obligationType: RentalPaymentObligationType;
  agreementId: number | null;
  occupancyId: number | null;
  tenantGuestId: string;
  recipientPartyId: number;
  amount: number;
  /** amount less what has already been received -- what "pay online" charges. */
  outstandingAmount: number;
  currency: string;
  dueDate: string;
  status: RentalPaymentStatus;
  /** Jurisdiction-resolved display term -- "rent", or the jurisdiction's own
   *  word for deposit ("tenancy deposit" / "bond" / "security deposit" / ...).
   *  Always use this over obligationType for user-facing copy. */
  displayLabel: string;
  /** What a payment with no agreement or occupancy is for, e.g. "Shared room · Sunny room" (a co-tenant's rent share). */
  contextLabel?: string;
  /** Listing (property) name and room the payment belongs to, for telling a host's payments apart. */
  listingName?: string;
  roomId?: number | null;
  /** ISO country the payment-method list resolves from ("" = unknown). */
  countryCode: string;
  waivedReason: string;
  waivedAt: string | null;
  createdAt: string;
  /** ZR-SUBLET-PAY-003 ledger fields: who the payee is and why, the period,
   *  the reference to quote on the transfer, and the Zoiko fee (always 0). */
  payeeType: "LANDLORD_AGENT" | "SUBLESSOR" | "CUSTODIAN";
  payeeBasis: string;
  payeeAuthorityRef: string;
  periodStart: string | null;
  periodEnd: string | null;
  arrangementId: number | null;
  arrangementVersion: number | null;
  agreementVersionNo: number | null;
  paymentReference: string;
  platformFeeAmount: number;
  version: number;
  records: RentalPaymentRecord[];
  /** Empty for the ordinary single-payer obligation (the default). */
  payerAllocations: RentalPaymentAllocation[];
}

export interface RentalPaymentObligationsPage {
  items: RentalPaymentObligation[];
  limit: number;
  offset: number;
  total: number;
  hasMore: boolean;
}

export type RentalPaymentDiscrepancyReason =
  | "NOT_ARRIVED"
  | "AMOUNT_DIFFERENT"
  | "REFERENCE_MISMATCH"
  | "RETURNED_OR_REVERSED"
  | "OTHER";

export interface RentalPaymentDispute {
  id: number;
  recordId: number;
  reasonCode: RentalPaymentDiscrepancyReason;
  details: string;
  status: "OPEN" | "RESOLVED";
  reportedByGuestId: string | null;
  reportedByPartyId: number | null;
  reportedAt: string;
  resolvedByAdminId: number | null;
  /** Set when the tenant / host resolved it themselves. */
  resolvedByGuestId: string | null;
  resolvedByPartyId: number | null;
  resolvedAt: string | null;
  resolutionNotes: string;
  outcome: RentalPaymentDisputeOutcome | null;
  /** The dispute case opened for this report (shown on the Disputes pages). */
  disputeCaseId: number | null;
}

/** What the tenant / host can do on a payment-record problem: the host
 *  confirms receiving it, the tenant confirms it wasn't paid, or whoever
 *  reported it withdraws the report. */
export type PaymentDisputePartyAction = "CONFIRM_RECEIVED" | "CONFIRM_NOT_PAID" | "WITHDRAW";

// --- Admin Payments page (/api/finance/payments-overview) ---
export interface CurrencyTotal {
  currency: string;
  amount: number;
}

export interface ListingFeeRevenue {
  collected: CurrencyTotal[];
  refunded: CurrencyTotal[];
  paidCount: number;
  pendingCount: number;
  failedCount: number;
}

export type RentRecordBucket = "confirmed" | "awaiting_host" | "overdue" | "disputed" | "due";

export interface RentRecordRow {
  obligationId: number;
  obligationLabel: string;
  status: string;
  bucket: RentRecordBucket | "";
  amount: number;
  outstandingAmount: number;
  currency: string;
  dueDate: string;
  renterName: string;
  hostName: string;
  listingName: string;
}

export interface RentRecords {
  summary: Record<RentRecordBucket, { count: number; totals: CurrencyTotal[] }>;
  rows: RentRecordRow[];
}

export type RentalPaymentReturnKind = "DEPOSIT_RETURN" | "CANCELLATION_RETURN";

/** Money the host sent back to the renter directly (deposit at move-out, or
 *  payments on a cancelled booking) -- Zoiko only records it. */
export interface RentalPaymentReturn {
  id: number;
  occupancyId: number;
  kind: RentalPaymentReturnKind;
  status: "RECORDED" | "CONFIRMED" | "DISPUTED";
  tenantGuestId: string;
  recipientPartyId: number;
  amount: number;
  currency: string;
  deductionsAmount: number;
  deductionsReason: string;
  paymentMethodCategory: PaymentMethodCategory;
  paymentMethodSubtype: string;
  paymentMethodDescription: string;
  paymentMethodLabel: string;
  externalReference: string;
  returnedDate: string;
  note: string;
  tenantRespondedAt: string | null;
  tenantDisputeDetails: string;
  createdAt: string;
}

export interface RentalPaymentReturnCandidate {
  occupancyId: number;
  kind: RentalPaymentReturnKind;
  listingName: string;
  occupancyStatus: string;
  currency: string;
  paid: number;
  settled: number;
  remaining: number;
  endedOn: string | null;
  /** Resolves which payment methods the return form offers. */
  countryCode: string;
}

export type RentalPaymentDisputeOutcome = "PAYMENT_STANDS" | "PAYMENT_NOT_RECEIVED" | "CLOSE_ONLY";

/** Admin view of a dispute, with the payment it's about. */
export interface RentalPaymentDisputeAdmin extends RentalPaymentDispute {
  recordStatus: string;
  declaredAmount: number;
  declaredCurrency: string;
  declaredDate: string;
  paymentMethodCategory: string;
  paymentMethodLabel: string;
  externalReference: string;
  obligationId: number;
  obligationLabel: string;
  obligationAmount: number;
  obligationStatus: string;
  tenantGuestId: string;
  recipientPartyId: number;
  reportedBy: "tenant" | "host";
}

export interface RentalPaymentCorrection {
  id: number;
  recordId: number;
  fieldName: string;
  previousValue: string;
  newValue: string;
  reason: string;
  actorAdminId: number | null;
  actorGuestId: string | null;
  actorPartyId: number | null;
  createdAt: string;
}

export type RentalPaymentInstructionStatus =
  | "PENDING_VERIFICATION"
  | "COOLING_OFF"
  | "PENDING_REVIEW"
  | "ACTIVE"
  | "SUPERSEDED"
  | "REJECTED"
  | "CANCELLED";

export interface RentalPaymentInstruction {
  id: number;
  partyId: number;
  status: RentalPaymentInstructionStatus;
  method: RentalPaymentInstructionMethod;
  methodSubtype: string;
  methodLabel: string;
  recipientName: string;
  countryCode: string;
  accountIdentifierMasked: string;
  /** ZR-PAY-LINK-003 Wireframe D's structured "Account details" -- decrypted
   *  server-side (app/core/field_encryption.py), only ever populated when
   *  the caller is actually authorized to see this party's instructions in
   *  full (the tenant with a due obligation, the recipient themselves, or
   *  restricted admin review). null everywhere else. */
  bankDetails: Record<string, string> | null;
  referenceFormat: string;
  additionalInstructions: string;
  verifiedAt: string | null;
  createdAt: string;
  isHighRisk: boolean;
  highRiskReason: string;
  reviewedAt: string | null;
  reviewReason: string;
  /** COOLING_OFF: when the change takes effect unless the host cancels it. */
  activatesAt?: string | null;
}

export interface EvidenceArtifact {
  id: number;
  relatedEntityType: string;
  relatedEntityId: string;
  originalFilename: string;
  contentType: string;
  fileSize: number;
  scanStatus: string;
  createdAt: string;
}

export interface RentalPaymentEvidenceHold {
  id: number;
  artifactId: number;
  status: "ACTIVE" | "RELEASED";
  reason: string;
  placedByAdminId: number;
  placedAt: string;
  releasedByAdminId: number | null;
  releasedAt: string | null;
}

// --- USER accounts (renters & hosts) ---
// These mirror the /api/users/* schemas. They are deliberately separate from the
// admin types above: a UserAccount authenticates with `zoiko_user_token` and is
// never an AdminUser.

export interface UserProfile {
  id: number;
  email: string;
  fullName: string;
  phone: string;
  partyId: number | null;
  emailVerified: boolean;
  isActive: boolean;
  createdAt: string;
  hasAvatar?: boolean;
  avatarUpdatedAt?: string | null;
  /** False for an account made through Google sign-in, until the person sets a password. */
  hasPassword?: boolean;
}

export type DocumentCategory = "identity" | "address" | "other";

export type IdentityDocumentType =
  // identity
  | "aadhaar"
  | "pan_card"
  | "passport"
  | "driving_license"
  | "voter_id"
  | "national_id"
  | "residence_permit"
  | "permanent_resident_card"
  | "government_photo_id"
  | "government_employee_id"
  // address / residency
  | "electricity_bill"
  | "water_bill"
  | "gas_bill"
  | "telephone_bill"
  | "internet_bill"
  | "property_tax_bill"
  | "bank_statement"
  | "credit_card_statement"
  | "government_address_certificate"
  | "rental_agreement"
  // other
  | "birth_certificate"
  | "marriage_certificate"
  | "other_government_document"
  | "other";

export type IdentityVerificationStatus =
  | "pending"
  | "verified"
  | "rejected"
  | "expired"
  | "additional_evidence_required";

/** User-facing shape, returned by /api/users/identity-verifications. */
export interface IdentityVerificationRecord {
  id: number;
  documentType: IdentityDocumentType;
  documentCategory: DocumentCategory;
  customDocumentName: string;
  documentNumber: string;
  evidenceRef: string;
  status: IdentityVerificationStatus;
  hasDocument: boolean;
  documentOriginalName: string;
  documentContentType: string;
  verifiedAt: string | null;
  expiresAt: string | null;
  createdAt: string;
  updatedAt: string;
  verifierNotes: string;
}

/* The admin identity queue/case shapes live in src/lib/identity.ts (ZR-IDENTITY-001). */

export interface UserApplication {
  id: number;
  listingId: string;
  /** May be empty if the listing was since deleted -- render listingId as a
   *  fallback in that case rather than a blank heading. */
  listingName: string;
  status: ApplicationStatus;
  message: string;
  desiredMoveIn: string | null;
  submittedAt: string;
  updatedAt: string;
  offerId: number | null;
  offerStatus: string | null;
  agreementId: number | null;
  agreementStatus: string | null;
  /** The host's latest decision -- status is "DECIDED" for both a shortlist/approval and a rejection. */
  decision?: "APPROVED" | "REJECTED" | null;
  /** The host's message to the applicant with that decision. */
  decisionNote?: string;
  decidedAt?: string | null;
}

/** Host <-> renter messaging, one thread per application. */
export interface RentalMessage {
  id: number;
  /** HOST threads: RENTER | HOST. Sublet threads: RENTER (who sublet) | SUBTENANT. */
  senderRole: "RENTER" | "HOST" | "SUBTENANT";
  body: string;
  createdAt: string;
  readAt: string | null;
  mine: boolean;
}

/** A renter the host can message on an application -- the original
 *  applicant or a subtenant (each has their own thread). */
export interface RenterThread {
  guestId: string;
  name: string;
  role: "APPLICANT" | "SUBTENANT";
  isCurrentOccupant: boolean;
  unreadCount: number;
  lastMessageAt: string | null;
}

export interface RentalConversation {
  applicationId: number;
  /** The renter side of the thread -- a subtenant has their own thread. */
  guestId: string;
  listingId: string;
  listingName: string;
  counterpartName: string;
  lastMessageAt: string | null;
  lastMessagePreview: string;
  unreadCount: number;
}

export interface UserOccupancy {
  id: number;
  listingId: string;
  /** The tenant's own guest id (how termination cases name them). */
  guestId?: string;
  listingName?: string;
  roomId: number;
  propertyAddress?: string;
  propertyCity?: string;
  hostName?: string;
  status: OccupancyStatus;
  moveInDate: string | null;
  expectedEndDate: string | null;
  moveOutDate: string | null;
  createdAt: string;
  endedAt: string | null;
  agreementId: number | null;
  currency: string;
  reassignedViaSubletRequestId: number | null;
  /** Move-in handover steps recorded so far (HANDOVER_READY, POSSESSION_DELIVERED, RENTER_RECEIPT, ...). */
  handoverEventTypes?: HandoverEventType[];
  /** When the renter reviewed the verified payment recipient (move-in checklist). */
  paymentRecipientReviewedAt?: string | null;
  /** Agreed lease start date and monthly rent (latest offer terms). */
  leaseStartDate?: string | null;
  monthlyRent?: number | null;
  /** Room has a free place for another tenancy (needed by the share-the-room sublet types). */
  roomHasSpaceForCoTenant?: boolean;
  /** The application this tenancy came from -- the key for messaging the host (also for a subtenant). */
  applicationId?: number | null;
  /** Set when this tenant got the room through someone else's sublet -- the key for messaging that renter. */
  subletFromRequestId?: number | null;
  subletFromRenterName?: string;
  /** Got the room by a handover: they message the host in the sublet's own thread, not the application's. */
  subletFromHostThread?: boolean;
  /** Days the host has to confirm a move-out before silence counts as confirmation. */
  moveOutConfirmDays?: number;
}

export interface PreMoveInCancellationResult {
  occupancy: { id: number; status: string; moveOutDate: string | null; endedAt: string | null };
  feeAmount: number;
  feeNote: string;
  refundedAmount: number;
}

// -- Section 6 gap: termination cases + refund entitlements (ZR-ENG-CLR-006) --

export type TerminationCauseCode =
  | "RENTER_ORDINARY_EARLY_EXIT"
  | "RENTER_CONTRACT_BREAK"
  | "RENTER_STATUTORY_RIGHT"
  | "MUTUAL_SURRENDER"
  | "ASSIGNMENT_OR_REPLACEMENT"
  | "HOST_FAULT_OR_NONPERFORMANCE"
  | "HOST_LAWFUL_POSSESSION_ACTION"
  | "RENTER_BREACH"
  | "PROPERTY_UNINHABITABLE"
  | "CASUALTY_OR_FORCE_EVENT"
  | "ABANDONMENT_REPORTED"
  | "PLATFORM_SAFETY_INTERVENTION"
  | "LEGAL_OR_REGULATORY_ORDER"
  | "OTHER_COUNSEL_APPROVED";

export type TerminationResponse = "ACCEPT" | "COUNTER" | "CONTEST";

export type TerminationCaseStatus =
  | "OPENED"
  | "SURRENDER_PROPOSED"
  | "SURRENDER_DECLINED"
  | "PENDING_REVIEW"
  | "REJECTED_PATHWAY"
  | "EFFECTIVE_DATE_SET"
  | "TERMINATED"
  | "WITHDRAWN"
  | "AWAITING_RESPONSE"
  | "CONTESTED";

export interface TerminationCase {
  id: number;
  occupancyId: number;
  agreementId: number;
  initiatorGuestId: string | null;
  initiatorAdminId: number | null;
  initiatorHostUserId?: number | null;
  /** AWAITING_RESPONSE: "HOST" or a tenant's guest id made the current proposal. */
  proposer?: string | null;
  responseRound?: number;
  responseDueAt?: string | null;
  deemedOnSilence?: boolean;
  pendingResponders?: string[];
  responses?: Array<{ responseRound: number; responder: string; response: TerminationResponse; proposedDate: string | null; note: string; createdAt: string }>;
  externalOutcome?: string;
  externalOrderRef?: string;
  noticeAcknowledgedAt?: string | null;
  noticeServiceRecordedByUserId?: number | null;
  causeCode: TerminationCauseCode;
  status: TerminationCaseStatus;
  notes: string;
  noticeCreatedAt: string;
  noticeServedAt: string | null;
  noticeMethod: string;
  evidenceRefs: string[];
  earliestEffectiveDate: string | null;
  effectiveTerminationDate: string | null;
  withdrawnAt: string | null;
  tribunalLiabilityAmount: number;
  tribunalLiabilityReason: string;
  adjudicatedEffectiveDate: string | null;
  adjudicatedEffectiveDateReason: string;
  createdAt: string;
}

export interface TerminationCasePreview {
  causeCode: TerminationCauseCode;
  resolvedStatus: string;
  requiresHostConsent: boolean;
  requiresEvidenceToResolveNow: boolean;
  earliestEffectiveDate: string | null;
  estimatedEarnedRent: number | null;
  estimatedRefundableUnearnedRent: number | null;
  estimatedLiabilityAmount: number | null;
  estimatedLiabilityNote: string;
  estimatedMitigationCredit: number | null;
  estimatedNetRefund: number | null;
  depositDisclaimer: string;
  alternativesNote: string;
}

export interface MitigationRecord {
  id: number;
  terminationCaseId: number;
  marketedForRelettingAt: string | null;
  listingChannels: string[];
  replacementBookingId: number | null;
  replacementOccupancyStart: string | null;
  replacementRentAmount: number | null;
  reasonableRelettingCosts: number | null;
  evidenceRefs: string[];
  notes: string;
  recordedByAdminId: number | null;
  createdAt: string;
}

export type RefundEntitlementStatus = "CALCULATED" | "APPROVED" | "EXECUTED";

export interface RefundEntitlementLineItem {
  id: number;
  type: string;
  sourceObligationId: number | null;
  periodDueDate: string | null;
  amount: number;
  basisNote: string;
  refundRequestId: number | null;
}

export interface RefundEntitlement {
  id: number;
  terminationCaseId: number;
  version: number;
  currency: string;
  grossRefundable: number;
  netRefund: number;
  status: RefundEntitlementStatus;
  calculatedByAdminId: number | null;
  calculatedAt: string;
  approvedByAdminId: number | null;
  approvedAt: string | null;
  executedByAdminId: number | null;
  executedAt: string | null;
  lineItems: RefundEntitlementLineItem[];
}

// -- Section 10 gap: ZR-ENG-CLR-010 general-purpose Dispute Resolution
// engine (DisputeResolutionCase et al, backend/app/models/dispute*.py) --
// entirely separate from the older, simpler finance.DisputeCase
// (chargeback/PSP-reversal-adjacent) already surfaced in
// FinanceOpsManager.tsx's "Disputes" section. Field names mirror the
// backend CamelModel schemas exactly (backend/app/schemas/disputes.py and
// dispute_*.py).
export type DisputeClaimFamily =
  | "DEPOSIT" | "PAYMENT" | "REFUND_PAYOUT" | "PROPERTY_CONDITION" | "BOOKING_AGREEMENT"
  | "SUBLET_OCCUPANCY" | "MARKETPLACE_CONDUCT" | "PROTECTED_SAFETY" | "VERIFICATION_FRAUD" | "ZOIKO_SERVICE";

export type DisputeAuthorityClass = "A0" | "A1" | "A2" | "A3" | "A4" | "A5" | "A6";
export type DisputeClaimantRole = "RENTER" | "HOST";
export type DisputeResolverConfidence = "RESOLVED" | "LEGAL_REVIEW_REQUIRED";

export type DisputeCaseStatus =
  | "SUBMITTED" | "TRIAGED" | "LEGAL_REVIEW_REQUIRED" | "IN_PROGRESS"
  | "PARTIALLY_RESOLVED" | "RESOLVED" | "CLOSED" | "ON_HOLD" | "EXTERNAL_PENDING" | "REOPENED";

export type DisputeClaimStatus =
  | "OPEN" | "RESPONSE_DUE" | "EVIDENCE" | "NEGOTIATION" | "INTERNAL_REVIEW"
  | "EXTERNAL_REFERRAL" | "UPHELD" | "PARTLY_UPHELD" | "NOT_UPHELD" | "SETTLED" | "WITHDRAWN";

export type DisputeCaseReopenGrounds =
  | "MATERIAL_NEW_EVIDENCE" | "PROCESSING_ERROR" | "EXTERNAL_DECISION" | "FRAUD_FINDING"
  | "INTERNAL_REVIEW_REQUESTED" | "OTHER";

export type DisputeCaseTeam = "DISPUTE_OPERATIONS" | "TRUST_AND_SAFETY" | "LEGAL_COMPLIANCE" | "FINANCE";

export type DisputeFinancialHoldStatus = "PROPOSED" | "ACTIVE" | "RELEASE_PENDING" | "RELEASED" | "CLOSED";

export type DisputeEvidenceProvenance = "RENTER_SUBMITTED" | "HOST_SUBMITTED" | "ADMIN_COLLECTED" | "SYSTEM_GENERATED";
export type DisputeEvidenceDisclosureClass = "ALL_PARTIES" | "HOST_VISIBLE_ONLY" | "RENTER_VISIBLE_ONLY" | "INTERNAL_ONLY";
export type DisputeEvidenceVerificationStatus = "RECEIVED" | "VERIFIED" | "UNVERIFIED" | "ARCHIVED";

export type DisputeSettlementStatus = "SENT" | "COUNTERED" | "ACCEPTED" | "REJECTED" | "EXPIRED" | "EFFECTIVE" | "VOID";
export type DisputeSettlementProposerRole = "RENTER" | "HOST";
export type DisputeSettlementRespondAction = "ACCEPT" | "REJECT" | "COUNTER";

export type DisputeDeadlineType = "PARTY_RESPONSE" | "EVIDENCE_CLOSE" | "INTERNAL_REVIEW";
export type DisputeDeadlineStatus = "PENDING" | "MET" | "EXTENDED" | "CANCELLED";
export type DisputeDeadlineSource = "SYSTEM_DEFAULT" | "ADMIN_SET";

export type DisputePartyRole = "RENTER" | "HOST" | "REPRESENTATIVE";
export type DisputePartyRepresentationType = "SELF" | "PROPERTY_MANAGER" | "LEGAL_COUNSEL" | "OTHER_AUTHORIZED";

export type DisputeExternalProceedingAuthorityType = string;
export type DisputeExternalProceedingStatus = "FILED" | "ACCEPTED" | "PENDING" | "DISMISSED" | "WITHDRAWN" | "DECIDED";
export type DisputeExternalProceedingFinalityState = "FINAL" | "UNDER_REVIEW";
export type DisputeExternalProceedingOutcome = "UPHELD" | "PARTLY_UPHELD" | "NOT_UPHELD" | "SETTLED";

export type DisputeMessageSenderRole = "RENTER" | "HOST" | "ADMIN";
export type DisputeMessageVisibilityClass = "PARTY_VISIBLE" | "INTERNAL_ONLY";
export type DisputeMessageModerationState = "VISIBLE" | "HIDDEN";

export type DisputeClaimDecideOutcome = "UPHELD" | "PARTLY_UPHELD" | "NOT_UPHELD";

export interface DisputeClaimCreate {
  claimCode: string;
  claimFamily: DisputeClaimFamily;
  amount?: number | null;
  currency?: string;
  requestedRemedy?: string;
  safetyFlag?: boolean;
}

export interface DisputeCaseCreate {
  occupancyId?: number | null;
  claim: DisputeClaimCreate;
}

export interface DisputeClaimRead {
  id: number;
  caseId: number;
  claimCode: string;
  claimFamily: DisputeClaimFamily;
  claimantRole: DisputeClaimantRole;
  amount: number | null;
  currency: string;
  requestedRemedy: string;
  authorityClass: DisputeAuthorityClass | null;
  resolverConfidence: DisputeResolverConfidence;
  resolverNotes: string;
  policyPackId: number | null;
  policyPackVersion: number | null;
  sourceRecordType: string | null;
  sourceRecordId: string | null;
  sourceRecordSnapshot: Record<string, unknown>;
  status: DisputeClaimStatus;
  outcome: DisputeClaimDecideOutcome | null;
  reasonCode: string;
  createdAt: string;
  decidedAt: string | null;
  decidedByAdminId: number | null;
  version: number;
}

export interface DisputeMoneyStatusByCurrency {
  currency: string;
  amountDisputed: number;
  amountHeld: number;
  amountUndisputed: number;
  amountSettled: number;
}

export interface DisputeCaseRead {
  id: number;
  occupancyId: number | null;
  propertyId: number | null;
  openedByGuestId: string | null;
  openedByPartyId: number | null;
  severity: string;
  status: DisputeCaseStatus;
  primaryClaimFamily: DisputeClaimFamily;
  externalDependencyFlag: boolean;
  openedAt: string;
  closedAt: string | null;
  reopenedAt: string | null;
  reopenedByAdminId: number | null;
  reopenGrounds: string | null;
  reopenNote: string;
  assignedTeam: DisputeCaseTeam | null;
  assignedAdminId: number | null;
  partialClosureReason: string;
  version: number;
  moneyStatus: DisputeMoneyStatusByCurrency[];
  claims: DisputeClaimRead[];
}

export interface DisputeEvidenceRead {
  id: number;
  caseId: number;
  provenance: DisputeEvidenceProvenance;
  uploadedByGuestId: string | null;
  uploadedByPartyId: number | null;
  uploadedByAdminId: number | null;
  originalFilename: string;
  contentType: string;
  /** False for a text-only note -- nothing to download. */
  hasFile: boolean;
  sizeBytes: number;
  sha256Hash: string;
  noteText: string;
  disclosureClass: DisputeEvidenceDisclosureClass;
  legalHold: boolean;
  verificationStatus: DisputeEvidenceVerificationStatus;
  redactedOfEvidenceId: number | null;
  claimIds: number[];
  deletionRequestedAt: string | null;
  deletedAt: string | null;
  deletionRefusedReason: string;
  createdAt: string;
  capturedAt: string | null;
}

export interface DisputeLegalHoldRead {
  id: number;
  evidenceId: number;
  caseId: number;
  status: "ACTIVE" | "RELEASED";
  reason: string;
  placedByAdminId: number;
  placedAt: string;
  releasedByAdminId: number | null;
  releasedAt: string | null;
}

export interface DisputeSettlementRead {
  id: number;
  caseId: number;
  proposedByRole: DisputeSettlementProposerRole;
  proposedByGuestId: string | null;
  proposedByPartyId: number | null;
  status: DisputeSettlementStatus;
  termsText: string;
  amount: number | null;
  currency: string;
  termsHash: string;
  acknowledgesNoNonwaivableWaiver: boolean;
  offeredAt: string;
  expiresAt: string | null;
  respondedByGuestId: string | null;
  respondedByPartyId: number | null;
  respondedAt: string | null;
  responseNote: string;
  effectiveAt: string | null;
  supersedesSettlementId: number | null;
  claimIds: number[];
  createdAt: string;
  version: number;
  acceptedPartySnapshot: Record<string, unknown>;
}

export interface DisputeCaseMessageRead {
  id: number;
  caseId: number;
  senderRole: DisputeMessageSenderRole;
  senderGuestId: string | null;
  senderPartyId: number | null;
  senderAdminId: number | null;
  body: string;
  visibilityClass: DisputeMessageVisibilityClass;
  moderationState: DisputeMessageModerationState;
  moderatedByAdminId: number | null;
  moderatedAt: string | null;
  createdAt: string;
}

export interface DisputePartyRead {
  id: number;
  caseId: number;
  partyRole: DisputePartyRole;
  guestId: string | null;
  partyId: number | null;
  represents: string | null;
  representationType: DisputePartyRepresentationType;
  authorityVerifiedAt: string | null;
  authorityEvidenceRef: string;
  communicationRestrictions: string;
  addedAt: string;
  addedByAdminId: number | null;
}

export interface DisputeDeadlineRead {
  id: number;
  caseId: number;
  claimId: number | null;
  deadlineType: DisputeDeadlineType;
  dueAt: string;
  originalDueAt: string | null;
  status: DisputeDeadlineStatus;
  extensionBasis: string;
  source: DisputeDeadlineSource;
  createdByAdminId: number | null;
  createdAt: string;
  reminderAt: string | null;
  isOverdue: boolean;
  isReminderDue: boolean;
}

export interface DisputeExternalProceedingRead {
  id: number;
  caseId: number;
  authorityType: string;
  authorityName: string;
  externalReference: string;
  status: DisputeExternalProceedingStatus;
  finalityState: DisputeExternalProceedingFinalityState | null;
  filedAt: string | null;
  decisionDate: string | null;
  outcomeEvidenceId: number | null;
  outcomeSummary: string;
  filedByAdminId: number | null;
  decidedByAdminId: number | null;
  claimIds: number[];
  createdAt: string;
  version: number;
  externalDeadlineAt: string | null;
  filedAfterDeadline: boolean;
}

export interface DisputeDecisionRead {
  id: number;
  claimId: number;
  caseId: number;
  outcome: string;
  decisionBasis: string;
  authority: "admin" | "external_proceeding" | "settlement";
  decidedByAdminId: number | null;
  reasonCode: string;
  reasonCategory: string;
  externalProceedingId: number | null;
  settlementId: number | null;
  decidedAt: string;
}

export interface DisputeFinancialHoldRead {
  id: number;
  claimId: number;
  amount: number;
  currency: string;
  authorityBasis: string;
  status: DisputeFinancialHoldStatus;
  version: number;
  reasonCode: string;
  createdByAdminId: number;
  createdAt: string;
  approvedByAdminId: number | null;
  approvedAt: string | null;
  releaseRequestedByAdminId: number | null;
  releaseRequestedAt: string | null;
  releasedAt: string | null;
  releaseReason: string;
  reviewAt: string | null;
  isOverdueForReview: boolean;
}

export interface DisputeChronologyEvent {
  timestamp: string;
  eventType: string;
  summary: string;
}

export interface DisputeCaseExportRead {
  case: DisputeCaseRead;
  evidenceIndex: DisputeEvidenceRead[];
  chronology: DisputeChronologyEvent[];
  generatedAt: string;
  note: string;
}

export type BookingChangeType =
  | "DATE_SHIFT"
  | "EXTENSION"
  | "SHORTENING"
  | "PREMISES_CHANGE"
  | "FINANCIAL_CHANGE"
  | "TERM_SHIFT"
  | "LEGAL_ORDER_CHANGE"
  | "DEPOSIT_CHANGE";

export type BookingChangeRequestStatus =
  | "AWAITING_HOST"
  | "AWAITING_RENTER"
  | "AWAITING_AGREEMENT_ACTION"
  | "EFFECTIVE"
  | "REJECTED"
  | "WITHDRAWN"
  | "EXPIRED"
  | "CONFLICT"
  | "FAILED";

export interface BookingChangeRequest {
  id: number;
  agreementId: number;
  requestedByGuestId: string;
  changeType: BookingChangeType;
  status: BookingChangeRequestStatus;
  originalStartDate: string;
  proposedStartDate: string;
  originalEndDate: string | null;
  proposedEndDate: string | null;
  additionalTermMonths: number | null;
  targetListingId: string | null;
  resultingApplicationId: number | null;
  originalMonthlyRent: number | null;
  proposedMonthlyRent: number | null;
  reason: string;
  decisionNote: string;
  decidedByAdminId: number | null;
  decidedByUserId?: number | null;
  decidedAt: string | null;
  resultingAmendmentId: number | null;
  createdAt: string;
  expiresAt: string;
  listingName: string;
  targetListingName: string;
  guestName: string;
  authorityEvidenceRef: string;
  originalDepositAmount: number | null;
  proposedDepositAmount: number | null;
  currency: string;
}

export type SubletRequestStatus =
  | "draft"
  | "pending_verification"
  | "pending_admin_review"
  | "more_information_requested"
  | "tenant_response_submitted"
  | "approved"
  | "rejected"
  | "withdrawn"
  | "expired"
  | "superseded"
  | "cancelled_by_authority"
  // ADD_CO_TENANT: waiting for the named co-tenant to agree; they declined; an
  // approved shared room that has since ended.
  | "awaiting_co_tenant"
  | "declined_by_co_tenant"
  | "ended";

export type SubletDeclineReasonCode =
  | "PROPERTY_UNSUITABLE_FOR_ARRANGEMENT"
  | "PROPOSED_OCCUPANT_NOT_ELIGIBLE"
  | "INSUFFICIENT_INFORMATION_PROVIDED"
  | "TERMS_NOT_ACCEPTABLE"
  | "POLICY_OR_JURISDICTION_RESTRICTION"
  | "AUTHORITY_OR_OWNERSHIP_CONCERN"
  | "OTHER";

export type SubletArrangementType =
  | "ASSIGNMENT_FULL"
  | "REPLACEMENT_OCCUPANT"
  | "SUBLEASE_PARTIAL"
  | "ADD_CO_TENANT"
  | "LODGER_OR_LICENSEE"
  | "ADDITIONAL_OCCUPANT";

export interface SubletRequest {
  id: number;
  currentOccupancyId: number;
  proposedRenterPartyId: number | null;
  status: SubletRequestStatus;
  authorityEvidenceRef: string;
  adminDecision: string;
  adminNotes: string;
  decidedByAdminId: number | null;
  decidedByUserId: number | null;
  createdAt: string;
  decidedAt: string | null;
  infoRequestNote: string;
  infoRequestedAt: string | null;
  infoResponseNote: string;
  infoRespondedAt: string | null;
  infoRequestedDocumentTypes: string[];
  infoRequestDueAt: string | null;
  proposedStartDate: string | null;
  proposedEndDate: string | null;
  approvalConditions: string;
  approvalConditionList: string[];
  approvedWithAuthorityConfirmation: boolean;
  approvalExpiresAt: string | null;
  withdrawnAt: string | null;
  reason: string;
  arrangementType: SubletArrangementType;
  listingName: string;
  /** The room's property (matches the host's authority record). */
  propertyId: number | null;
  listingCity: string;
  roomType: string;
  guests: number;
  bedrooms: number;
  bathrooms: number;
  currentTenantName: string;
  proposedRenterName: string;
  version: number;
  declineReasonCode: string;
  supersededBySubletRequestId: number | null;
  expiredAt: string | null;
  cancelledByAuthorityAt: string | null;
  cancelledByAuthorityAdminId: number | null;
  cancelledByAuthorityReason: string;
  // ADD_CO_TENANT shared room -- the co-tenant's answer, whether the room is
  // shared right now, and both people's live identity status.
  coTenantRespondedAt: string | null;
  endedAt: string | null;
  endReason: string;
  sharedRoomActive: boolean;
  /** The person added (a co-tenant / permitted occupant) and the host can message each other on this request. */
  hostThreadAvailable?: boolean;
  /** What the renter proposed for the new occupant (a co-tenant / sublease); null = same as the original tenancy. */
  proposedMonthlyRent?: number | null;
  proposedDepositAmount?: number | null;
  /** A sublease / lodger gets their own application, so they message the host from My Applications. */
  newApplicationId?: number | null;
  currentTenantIdentityVerified: boolean;
  proposedRenterIdentityVerified: boolean;
  // Only set for SUBLEASE_PARTIAL/ADD_CO_TENANT/LODGER_OR_LICENSEE -- the
  // co-tenant's own new agreement. When sublet.signatureMode is
  // E_SIGNATURE for this jurisdiction, it's left unsigned until both
  // parties actually sign it (see signOwnAgreement/signHostedAgreement).
  newAgreementId: number | null;
  // The incoming occupant's overlap with their other tenancies -- live while
  // pending, as recorded once decided. BLOCK needs an override reason to approve.
  occupantRiskTier: "NONE" | "REVIEW" | "BLOCK";
  occupantRiskReason: string;
}

export interface SubletChronologyEvent {
  timestamp: string;
  eventType: string;
  summary: string;
}

export interface SubletRenterLookup {
  found: boolean;
  partyId: number | null;
  name: string | null;
  identityVerified: boolean;
}

/** A listing owned by a user's party rather than an admin -- `ownerId` is always null
 *  for these, ownership is carried by the backend's `party_id` column instead. */
export interface HostedListing extends Omit<Listing, "ownerId"> {
  ownerId: number | null;
}

/** The unauthenticated browse view returned by /api/public/listings. */
export interface PublicListing {
  id: string;
  slug: string;
  name: string;
  propertyType: PropertyType;
  roomType: string;
  city: string;
  location: string;
  latitude?: number | null;
  longitude?: number | null;
  pricePerNight: number;
  currency: string;
  rating: number;
  reviewCount: number;
  guests: number;
  bedrooms: number;
  bathrooms: number;
  size: number;
  images: string[];
  amenities: string[];
  tags: string[];
  description: string;
  featured?: boolean;
  roomId: number | null;
  minStayNights: number;
  /** First day the room can be moved into (YYYY-MM-DD); empty = available now. */
  availableFrom?: string | null;
  /** From the room itself: true = its own bathroom, false = shared, null/absent = unknown. */
  hasEnsuite?: boolean | null;
  // Deliberately no ownerEmail/ownerPhone -- the public endpoint never returns a
  // host's contact details to an unauthenticated caller.
  ownerName: string;
}

export interface PublicListingsPage {
  items: PublicListing[];
  limit: number;
  offset: number;
  total: number;
  hasMore: boolean;
}

// --- Notifications (shared shape for both /api/notifications (admin) and
// /api/users/notifications (user) -- each endpoint only ever returns the
// authenticated caller's own rows). ---

export type NotificationCategory = "PAYMENTS" | "LEASING" | "OCCUPANCY" | "DISPUTES_AND_SAFETY" | "ACCOUNT";
export type NotificationPriority = "NORMAL" | "HIGH";

export interface AppNotification {
  id: number;
  title: string;
  message: string;
  notificationType: string;
  relatedEntityType: string;
  relatedEntityId: string;
  category: NotificationCategory;
  priority: NotificationPriority;
  isRead: boolean;
  createdAt: string;
  readAt: string | null;
}

// Section 11 gap: category opt-out + quiet hours -- DISPUTES_AND_SAFETY is
// deliberately not in NOTIFICATION_OPTABLE_CATEGORIES (backend/app/models/
// notification.py) and is filtered out server-side if sent anyway.
export interface NotificationPreference {
  optedOutCategories: NotificationCategory[];
  quietHoursEnabled: boolean;
  quietHoursStartMinute: number;
  quietHoursEndMinute: number;
}

// --- Verification (ZR-ENG-CLR-012) ---

export type OccupancyEligibilityMethod = "IDENTITY_DOCUMENT" | "DIGITAL_SHARE_CODE" | "MANUAL_DOCUMENT_CHECK";

export type OccupancyEligibilityStatus =
  | "IN_PROGRESS"
  | "PASS"
  | "INCONCLUSIVE"
  | "TECHNICAL_ERROR"
  | "FAIL_INELIGIBLE"
  | "FRAUD_REVIEW"
  | "EXPIRED"
  | "WAIVED_POLICY"
  | "SUSPENDED";

export interface OccupancyEligibilityCheck {
  id: number;
  partyId: number;
  jurisdictionCode: string;
  method: OccupancyEligibilityMethod;
  shareCode: string;
  evidenceRef: string;
  status: OccupancyEligibilityStatus;
  reasonNote: string;
  checkedByAdminId: number | null;
  checkedAt: string | null;
  followUpDueAt: string | null;
  createdAt: string;
}

export type PropertyComplianceCredentialStatus = "UNDER_REVIEW" | "VALID" | "EXPIRING" | "EXPIRED" | "REVOKED" | "SUSPENDED";

export interface PropertyComplianceCredential {
  id: number;
  roomId: number;
  requirementCode: string;
  status: PropertyComplianceCredentialStatus;
  issuerSource: string;
  evidenceRef: string;
  method: string;
  jurisdictionCode: string;
  validFrom: string;
  expiresAt: string | null;
  revokedAt: string | null;
  revokedReason: string;
  createdAt: string;
}

export interface RenterVerificationStatusItem {
  requirementCode: string;
  status: string;
  expiresAt: string | null;
  jurisdictionCode: string;
  explanation: string;
  sharingScope: string;
  retentionNote: string;
  alternativeMethodNote: string;
}

export interface RenterVerificationStatus {
  identity: RenterVerificationStatusItem;
  occupancyEligibility: RenterVerificationStatusItem[];
  // Lister, Property & Authority Verification wireframe: separate claims from
  // identity above -- one item per room the calling user hosts (empty for a
  // renter with no hosted rooms). Never implies identity verification proves
  // either of these.
  propertyVerification: RenterVerificationStatusItem[];
  authorityToList: RenterVerificationStatusItem[];
}

export type PropertyVerificationStatus = "pending" | "verified" | "rejected" | "additional_evidence_required" | "revoked";

export interface PropertyVerification {
  id: number;
  partyId: number;
  roomId: number;
  evidenceRef: string;
  status: PropertyVerificationStatus;
  verifierAdminId: number | null;
  verifierNotes: string;
  verifiedAt: string | null;
  expiresAt: string | null;
  createdAt: string;
  extractedOwnerName?: string | null;
  extractedAddress?: string | null;
  extractedDocumentNumber?: string | null;
  nameMatched?: boolean | null;
  addressMatched?: boolean | null;
  /** Map check of the property address (backend services/geocoding.py). Only
   *  "FOUND" lets the verification complete automatically; null = not checked. */
  geocodeStatus?: GeocodeStatus | null;
  geocodeProvider?: string;
  geocodeQuery?: string;
  geocodeFormattedAddress?: string;
  geocodeLatitude?: number | null;
  geocodeLongitude?: number | null;
  geocodePrecision?: "HOUSE" | "STREET" | "LOCALITY" | "REGION" | "";
  geocodeCountryCode?: string;
  geocodeDetail?: string;
  geocodedAt?: string | null;
  googleMapsUrl?: string;
}

export type GeocodeStatus = "FOUND" | "NOT_FOUND" | "IMPRECISE" | "COUNTRY_MISMATCH" | "UNAVAILABLE";

export type ScreeningDecisionStatus = "AUTHORIZED" | "PASS" | "FAIL" | "INCONCLUSIVE" | "DISPUTED_SOURCE";

export type AmendmentStatus =
  | "REQUESTED"
  | "CLASSIFIED"
  | "TERMS_PROPOSED"
  | "APPROVALS_PENDING"
  | "GENERATED"
  | "EXECUTION_PENDING"
  | "EXECUTED"
  | "EFFECTIVE";

export type AmendmentType = "MATERIAL_CHANGE" | "ADDENDUM" | "ASSIGNMENT_NOVATION" | "RESTATED_AGREEMENT" | "RENEWAL" | "CORRECTION";

export interface AgreementAmendment {
  id: number;
  agreementId: number;
  sourceVersionId: number;
  resultingVersionId: number | null;
  amendmentType: AmendmentType | null;
  status: AmendmentStatus;
  reason: string;
  proposedTerms: Record<string, unknown>;
  proposedGuarantor: { legalName?: string; contactEmail?: string };
  requestedByAdminId: number | null;
  requestedByUserId: number | null;
  createdAt: string;
  classifiedAt: string | null;
  termsProposedAt: string | null;
  approvalsPendingAt: string | null;
  generatedAt: string | null;
  executionPendingAt: string | null;
  executedAt: string | null;
  effectiveAt: string | null;
}

export interface AgreementParty {
  id: number;
  agreementId: number;
  role: string;
  legalName: string;
  contactEmail: string;
  partyId: number | null;
  consentMethod: string;
  consentEvidenceRef: string;
  consentedAt: string | null;
}

export interface MarketPolicyPack {
  id: number;
  jurisdictionCode: string;
  version: number;
  effectiveFrom: string;
  effectiveTo: string | null;
  confidence: "VERIFIED" | "REVIEW_REQUIRED" | "DEPRECATED" | "EMERGENCY_BLOCK";
  legalSourceNote: string;
  depositInstrumentAllowed: string;
  depositMaxRentMultiple: number;
  depositCustodyModel: string;
  depositProtectionDeadlineDays: number | null;
  depositReleaseDeadlineDays: number;
  subletConsentStandard: string;
  subletConsentResponseDays: number;
  subletMaxRentMultipleOfOriginal: number;
  subletAssignmentPayeeModel: string;
  subletSubleasePayeeModel: string;
  rentChangeMinIntervalDays: number;
  occupancyEligibilityRequired: boolean;
  occupancyEligibilityMethodNote: string;
  occupancyEligibilityFollowUpDays: number | null;
  occupancyEligibilityAutoPassCountries: string[];
  occupancyEligibilityDocumentKeywords: string[];
  identityEvidenceRetentionDays: number;
  requiredPropertyComplianceCodes: string[];
  identityRequiredAtApplication: boolean;
  screeningProhibitedCheckTypes: string[];
  /** Always null -- Zoiko Rooms takes no commission on rent (ZR-PAY-CFG-001). */
  platformFeeRate: null;
  fundsFlowProfile: string;
  permittedPaymentMethodClasses: string[];
  zoikoLegalEntityName: string;
  zoikoTaxRegistrationNumber: string;
  serviceFeeTaxRate: number;
  terminationNoticeDays: number;
  alignTerminationToRentCycle: boolean;
  terminationLiabilityModel: string;
  terminationBreakFeeRentMultiple: number;
  terminationLiabilityCapRentMultiple: number | null;
  disputeDepositAuthorityClass: string;
  disputeBookingAgreementAuthorityClass: string;
  disputePropertyConditionAuthorityClass: string;
  disputeSubletOccupancyAuthorityClass: string;
  disputeResponseWindowDays: number;
  disputeEvidenceWindowDays: number;
  disputeExternalFilingDeadlineDays: number | null;
  disputeConciliationRequirement: string;
  disputeNonWaivableClaimFamilies: string[];
  createdAt: string;
}

export interface ScreeningCheck {
  id: number;
  partyId: number;
  jurisdictionCode: string;
  checkType: string;
  providerName: string;
  permissiblePurpose: string;
  hostPolicyCriteria: string;
  providerResultSummary: string;
  decisionStatus: ScreeningDecisionStatus;
  decisionReason: string;
  adverseActionNoticeSentAt: string | null;
  reviewedByAdminId: number | null;
  reviewedAt: string | null;
  createdAt: string;
  disputeReason: string;
  disputedAt: string | null;
}

// --- Rental Transaction Record ---
// A computed, read-only composite over existing authoritative records
// (Occupancy is the root) -- see backend/app/schemas/rental_transaction_record.py.
// Composed from the interfaces above wherever one already exists, rather
// than redeclaring their fields.

export interface ActivationDecision {
  id: number;
  occupancyId: number;
  decisionVersion: number;
  gateRuleVersion: number;
  outcome: string;
  reasonCodes: string[];
  checks: Record<string, unknown>;
  trigger: string;
  evaluatingAdminId: number | null;
  correlationId: string;
  evaluatedAt: string;
}

export interface TerminationRecord {
  id: number;
  occupancyId: number;
  agreementId: number;
  basis: string;
  noticeGivenAt: string | null;
  liabilityEndDate: string | null;
  terminationEffectiveDate: string | null;
  physicalMoveOutDate: string | null;
  createdAt: string;
}

export interface RentalTransactionTimelineEntry {
  timestamp: string;
  source: string;
  eventType: string;
  detail: Record<string, unknown>;
}

export interface RentalPaymentTimelinePage {
  items: RentalTransactionTimelineEntry[];
  limit: number;
  offset: number;
  total: number;
  hasMore: boolean;
}

export interface RentalTransactionRecord {
  occupancy: Occupancy;
  application: Application | null;
  amendments: AgreementAmendment[];
  obligations: ObligationRead[];
  payments: SimulatedPayment[];
  deposit: DepositRecord | null;
  /** ZR-PAY-002's own record/evidence-layer obligations (never money-moving),
   *  kept alongside `obligations` above rather than replacing it. */
  rentalPaymentObligations: RentalPaymentObligation[];
  handoverEvents: HandoverEvent[];
  activationDecisions: ActivationDecision[];
  subletRequests: SubletRequest[];
  terminationCases: TerminationCase[];
  terminationRecord: TerminationRecord | null;
  propertyVerification: RenterVerificationStatusItem | null;
  authorityToList: RenterVerificationStatusItem | null;
  identityVerification: RenterVerificationStatusItem | null;
  timeline: RentalTransactionTimelineEntry[];
}

// --- Help & Support tickets (/api/users/support) ---

export type SupportTicketStatus = "SUBMITTED" | "IN_REVIEW" | "ACTION_REQUIRED" | "RESOLVED" | "CLOSED";
export type SupportLinkedType = "occupancy" | "application" | "property";

export interface SupportAttachment {
  id: number;
  messageId: number | null;
  originalFilename: string;
  contentType: string;
  size: number;
  createdAt: string;
}

export interface SupportTicketMessage {
  id: number;
  sender: "USER" | "SUPPORT" | "ASSISTANT";
  body: string;
  createdAt: string;
  attachments: SupportAttachment[];
}

export interface SupportTicket {
  ref: string;
  category: string;
  issue: string;
  linkedType: SupportLinkedType | null;
  linkedId: number | null;
  linkedLabel: string;
  description: string;
  timeSensitive: boolean;
  replyChannel: "both" | "app";
  status: SupportTicketStatus;
  actionRequest: string | null;
  resolution: string | null;
  createdAt: string;
  updatedAt: string;
  resolvedAt: string | null;
  messages: SupportTicketMessage[];
  attachments: SupportAttachment[];
}

export interface SupportTicketInput {
  category: string;
  issue: string;
  description: string;
  linkedType?: SupportLinkedType | null;
  linkedId?: number | null;
  linkedLabel?: string;
  timeSensitive: boolean;
  replyChannel: "both" | "app";
  files: File[];
}

// --- Host Rental Records (/api/users/hosting/rental-records) ---

export type HostRentalStatus =
  | "pending"
  | "upcoming"
  | "active"
  | "notice"
  | "ending"
  | "ended"
  | "cancelled"
  | "terminated";

export type HostRentalNextAction =
  | "SIGN_AGREEMENT"
  | "AWAITING_RENTER_SIGNATURE"
  | "PREPARE_MOVE_IN"
  | "REVIEW_NOTICE"
  | "RESPOND_SURRENDER"
  | "RESPOND_END_DATE"
  | "CONFIRM_MOVE_OUT"
  | "REVIEW_PAYMENTS"
  | "NONE";

export interface HostRentalRecord {
  ref: string;
  occupancyId: number | null;
  applicationId: number;
  offerId: number;
  agreementId: number | null;
  listingId: string;
  listingName: string;
  propertyId: number | null;
  propertyAddress: string;
  roomId: number | null;
  roomType: string;
  hasEnsuite: boolean;
  renters: string[];
  status: HostRentalStatus;
  occupancyStatus: string | null;
  offerStatus: string;
  agreementStatus: string | null;
  agreementVersion: number | null;
  hostSignedAt: string | null;
  renterSignedAt: string | null;
  monthlyRent: number | null;
  depositAmount: number | null;
  currency: string;
  termMonths: number | null;
  cadence: string | null;
  startDate: string | null;
  endDate: string | null;
  moveOutDate: string | null;
  nextAction: HostRentalNextAction;
  payments: {
    currency: string;
    paidCount: number;
    openCount: number;
    overdueCount: number;
    overdueAmount: number;
    disputedCount: number;
    nextDueDate: string | null;
    nextDueAmount: number | null;
    nextDueStatus: string | null;
  } | null;
  notice: {
    kind: "MOVE_OUT_NOTICE" | "TERMINATION_CASE";
    initiatedBy: "RENTER" | "HOST";
    givenAt: string;
    effectiveDate: string | null;
    status: string;
    terminationCaseId: number | null;
    causeCode: string | null;
    acknowledgedAt: string | null;
    pendingResponders: string[];
    responseDueAt: string | null;
  } | null;
  sublet: { id: number; status: string; createdAt: string } | null;
  updatedAt: string;
}

// --- Account settings (/api/users/preferences etc.) ---

export interface UserPreferences {
  language: "en-US" | "en-GB";
  region: "GB" | "US" | "IN";
  timeZone: string;
  timeFormat: "12h" | "24h";
  density: "comfortable" | "compact";
  motion: "system" | "reduce";
  defaultWorkspace: "renter" | "host";
  personalizedRecommendations: boolean;
}

export interface AccountClosureCheck {
  canClose: boolean;
  blockers: Array<{ code: string; label: string; count: number }>;
}

// --- Refunds a host owes after a tenancy ends (/refunds) ---

export interface HostRefund {
  id: number;
  occupancyId: number;
  terminationCaseId: number | null;
  amount: number;
  currency: string;
  reason: string;
  dueBy: string;
  status: "DUE" | "MARKED_PAID" | "CONFIRMED" | "OVERDUE" | "NOT_RECEIVED";
  paymentReference: string;
  markedPaidAt: string | null;
  confirmedAt: string | null;
  deemedConfirmed: boolean;
  notReceivedNote: string;
  createdAt: string;
}

// --- Habitability issues (room unsafe or unfit) ---

export type HabitabilitySeverity = "H0" | "H1" | "H2" | "H3";

export interface HabitabilityIncident {
  id: number;
  roomId: number;
  occupancyId: number;
  severity: HabitabilitySeverity;
  description: string;
  status: "OPEN" | "ACKNOWLEDGED" | "FIX_REPORTED" | "RESOLVED";
  openedAt: string;
  resolvedAt: string | null;
  resolutionNotes: string;
  creditedAmount: number;
  creditReason: string;
  acknowledgedAt: string | null;
  fixDueAt: string | null;
  fixReportedAt: string | null;
  fixRejectedCount: number;
  resolutionBasis: string;
}

// --- Deposits and deposit claims (settled between host and renter) ---------

export type DepositClaimStatus = "RENTER_RESPONSE_PENDING" | "AGREED" | "DISPUTED" | "REFERRED" | "RESOLVED";
export type DepositItemResponse = "" | "ACCEPT" | "PARTIAL_ACCEPT" | "DISPUTE" | "DEEMED_ACCEPTED";

export interface DepositRecord {
  id: number;
  obligationId: number;
  heldAmount: number;
  releasedAmount: number;
  releasedAt: string | null;
  notes: string;
  claimedAmount: number;
  disputedAmount: number;
  currency: string;
  occupancyId: number | null;
  claimWindowEndsAt: string | null;
  roomLabel: string;
}

export interface DepositClaimItem {
  id: number;
  claimId: number;
  categoryCode: string;
  amountRequested: number;
  description: string;
  hasEvidence: boolean;
  evidenceOriginalName: string;
  tenantResponse: DepositItemResponse;
  finalAmount: number | null;
  createdAt: string;
}

export interface DepositClaim {
  id: number;
  depositRecordId: number;
  status: DepositClaimStatus;
  submittedAt: string;
  responseDueAt: string | null;
  renterRespondedAt: string | null;
  negotiationEndsAt: string | null;
  referredAt: string | null;
  resolvedAt: string | null;
  schemeReference: string;
  resolutionNotes: string;
  currency: string;
  items: DepositClaimItem[];
}
