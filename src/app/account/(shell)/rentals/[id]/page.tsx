import { notFound } from "next/navigation";
import { AppViewSwitch } from "@/components/app/AppViewSwitch";
import { RentalRecordScreen } from "@/components/app/journey/RentalRecordScreen";
import { RentalTransactionRecord } from "@/components/user/RentalTransactionRecord";

/** Screen 11 "Rental record" for one tenancy. Desktop shows the website's transaction record. */
export default async function RentalRecordPage({ params }: { params: Promise<{ id: string }> }) {
  const id = Number((await params).id);
  if (!Number.isInteger(id) || id <= 0) notFound();
  return <AppViewSwitch app={<RentalRecordScreen occupancyId={id} />} desktop={<RentalTransactionRecord occupancyId={id} role="renter" />} />;
}
