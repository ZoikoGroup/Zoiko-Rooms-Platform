import { Suspense } from "react";
import { MessageThreadScreen } from "@/components/app/messages/MessageThreadScreen";
import { AppLoading } from "@/components/app/ui";

/** One rental conversation. `side` is "renter" (you rent) or "host" (you host). */
export default function MessageThreadPage() {
  return (
    <Suspense fallback={<AppLoading label="Loading messages…" />}>
      <MessageThreadScreen />
    </Suspense>
  );
}
