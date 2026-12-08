import { RoomPassport } from "@/components/app/discovery/RoomPassport";

export const dynamic = "force-dynamic";

/** Public Room Passport for a shared room link (no sign-in needed). */
export default async function PublicRoomPassportPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return (
    <div className="mx-auto min-h-screen max-w-lg bg-white dark:bg-slate-950">
      <RoomPassport listingId={id} variant="public" />
    </div>
  );
}
