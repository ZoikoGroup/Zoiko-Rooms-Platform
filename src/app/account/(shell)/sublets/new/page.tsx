import { AppViewSwitch } from "@/components/app/AppViewSwitch";
import { SubletRequestScreen } from "@/components/app/journey/SubletRequestScreen";

/** Screen 13 "Request to sublet". New route; on desktop it shows in a narrow column. */
export default async function NewSubletPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const { occupancy } = await searchParams;
  const occupancyId = typeof occupancy === "string" && /^\d+$/.test(occupancy) ? Number(occupancy) : undefined;
  const screen = <SubletRequestScreen occupancyId={occupancyId} />;
  return <AppViewSwitch app={screen} desktop={<div className="mx-auto max-w-lg">{screen}</div>} />;
}
