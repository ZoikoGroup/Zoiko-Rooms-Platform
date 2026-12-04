import { Suspense } from "react";
import { AppViewSwitch } from "@/components/app/AppViewSwitch";
import { PaymentRecordsScreen } from "@/components/app/journey/PaymentRecordsScreen";
import { FullPage } from "@/components/app/journey/shared";
import { RentalPaymentsManager } from "@/components/user/RentalPaymentsManager";
import { Loader } from "@/components/ui/Loader";

export default async function RentPaymentsPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const { full, occupancy } = await searchParams;
  const occupancyId = typeof occupancy === "string" && /^\d+$/.test(occupancy) ? Number(occupancy) : undefined;
  const desktop = (
    <Suspense fallback={<Loader label="Loading payments..." />}>
      <RentalPaymentsManager />
    </Suspense>
  );
  return (
    <AppViewSwitch
      app={
        full ? (
          <FullPage title="Payment records" back={`/account/rent-payments${occupancyId ? `?occupancy=${occupancyId}` : ""}`}>
            {desktop}
          </FullPage>
        ) : (
          <PaymentRecordsScreen occupancyId={occupancyId} />
        )
      }
      desktop={desktop}
    />
  );
}
