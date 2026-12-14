import { RoomPassport } from "@/components/app/discovery/RoomPassport";

/** Room Passport (app design); the same screen is used on the desktop website. */
export default async function RoomPassportPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <RoomPassport listingId={id} />;
}
