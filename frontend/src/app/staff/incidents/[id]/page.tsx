import { IncidentDetail } from "@/components/incidents/incident-detail";
export default async function Page({ params }: { params: Promise<{ id: string }> }) { const { id } = await params; return <IncidentDetail id={id} />; }
