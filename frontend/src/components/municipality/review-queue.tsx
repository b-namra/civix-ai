"use client";

import { percentText, priorityText } from "@/lib/scores";
import { Clock, Filter, Search, X } from "lucide-react";
import { useMemo, useState } from "react";
import { useWorkspace } from "@/app/providers";
import type { Incident } from "@/types";
import { stateWord } from "@/lib/staff-labels";
import { useLang } from "@/lib/i18n";

export function ReviewQueue({ incidents }: { incidents: Incident[] }) {
  const { queueOpen, setQueueOpen, setSelectedIncidentId } = useWorkspace();
  const lang = useLang();
  const [query, setQuery] = useState("");
  const [band, setBand] = useState("ALL");
  const [renderedAt] = useState(() => Date.now());
  const rows = useMemo(() => incidents.filter((item) => (band === "ALL" || band === "CRITICAL" && item.severity === "critical" || band === "HIGH" && item.severity === "high" || band === "STANDARD" && !["critical", "high"].includes(item.severity)) && `${item.title} ${item.ward} ${item.category}`.toLowerCase().includes(query.toLowerCase())), [band, incidents, query]);
  if (!queueOpen) return null;
  return <div className="queue-scrim" role="presentation" onClick={() => setQueueOpen(false)}><aside className="review-queue" aria-label="AI review queue" onClick={(event) => event.stopPropagation()}><header><div><span>Human review</span><h2>AI review queue</h2></div><button onClick={() => setQueueOpen(false)} className="icon-button" aria-label="Close review queue"><X /></button></header><div className="queue-tools"><label><Search /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search ward, category or incident" /></label><div><Filter size={15} />{["ALL", "CRITICAL", "HIGH", "STANDARD"].map((item) => <button className={band === item ? "active" : ""} onClick={() => setBand(item)} key={item}>{item}</button>)}</div></div><div className="queue-list">{rows.map((incident) => <button key={incident.id} onClick={() => { setSelectedIncidentId(incident.id); setQueueOpen(false); }}><span className={`queue-severity ${incident.severity}`}>{incident.severity}</span><div><strong>{incident.title}</strong><p>{incident.ward} · {incident.category.replaceAll("_", " ")}</p><small>{incident.publicState ? stateWord(lang, incident.publicState) : ""} · {incident.confidence == null ? percentText(null) : `${percentText(incident.confidence)} confidence`}</small></div><time><Clock />{Math.max(1, Math.round((renderedAt - new Date(incident.updatedAt).getTime()) / 60000))}m SLA age</time></button>)}</div><footer><strong>{rows.length} requiring attention</strong><span>Low-consequence items continue through policy-controlled automation.</span></footer></aside></div>;
}
