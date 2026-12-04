import { AppViewSwitch } from "@/components/app/AppViewSwitch";
import { ApplyToRentScreen } from "@/components/app/journey/ApplyToRentScreen";

/** Screen 9 "Apply to rent". New route; on desktop the same steps show in a narrow column. */
export default async function ApplyToRentPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const screen = <ApplyToRentScreen listingId={decodeURIComponent(id)} />;
  return <AppViewSwitch app={screen} desktop={<div className="mx-auto max-w-lg">{screen}</div>} />;
}
