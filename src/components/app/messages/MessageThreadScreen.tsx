"use client";

import { useCallback } from "react";
import { useParams, useSearchParams } from "next/navigation";
import { AppError, AppScreen } from "@/components/app/ui";
import { RentalChatThread } from "@/components/user/RentalChatThread";
import {
  listHostApplicationMessages,
  listRenterApplicationMessages,
  sendHostApplicationMessage,
  sendRenterApplicationMessage,
} from "@/lib/user-api";

/** One conversation from the Messages inbox: renter <-> landlord, or host <-> tenant. */
export function MessageThreadScreen() {
  const params = useParams<{ side: string; applicationId: string }>();
  const search = useSearchParams();
  const side = params.side === "host" ? "host" : params.side === "renter" ? "renter" : null;
  const applicationId = Number(params.applicationId);
  const guestId = search.get("guest") || undefined;
  const name = search.get("name") || (side === "host" ? "Tenant" : "Landlord");
  const listing = search.get("listing") || "";

  const load = useCallback(
    () => (side === "host" ? listHostApplicationMessages(applicationId, guestId) : listRenterApplicationMessages(applicationId)),
    [side, applicationId, guestId],
  );
  const send = useCallback(
    (body: string) => (side === "host" ? sendHostApplicationMessage(applicationId, body, guestId) : sendRenterApplicationMessage(applicationId, body)),
    [side, applicationId, guestId],
  );

  if (!side || !Number.isInteger(applicationId) || applicationId <= 0) {
    return (
      <AppScreen title="Messages" back="/account/messages">
        <AppError message="This conversation link isn't valid." />
      </AppScreen>
    );
  }

  return (
    <AppScreen title={name} subtitle={listing || undefined} back="/account/messages" fill>
      <RentalChatThread
        variant="app"
        key={`${side}-${applicationId}-${guestId ?? ""}`}
        load={load}
        send={send}
        placeholder={`Message ${name}`}
        emptyText="No messages yet. Say hello — keep all rental communication in Zoiko Rooms."
      />
    </AppScreen>
  );
}
