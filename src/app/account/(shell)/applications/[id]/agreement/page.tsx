import { notFound } from "next/navigation";
import { AppViewSwitch } from "@/components/app/AppViewSwitch";
import { AgreementScreen } from "@/components/app/journey/AgreementScreen";

/** Screen 10 "Review agreement" for one application. */
export default async function AgreementPage({ params }: { params: Promise<{ id: string }> }) {
  const id = Number((await params).id);
  if (!Number.isInteger(id) || id <= 0) notFound();
  const screen = <AgreementScreen applicationId={id} />;
  return <AppViewSwitch app={screen} desktop={<div className="mx-auto max-w-lg">{screen}</div>} />;
}
