"use client";

import { createContext, useContext, useMemo, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

export type MapLayer = "incidents" | "infrastructure" | "roads" | "weather" | "flood" | "traffic" | "boundaries";
interface WorkspaceState {
  selectedIncidentId?: string;
  setSelectedIncidentId: (id?: string) => void;
  layers: Record<MapLayer, boolean>;
  toggleLayer: (layer: MapLayer) => void;
  commandOpen: boolean;
  setCommandOpen: (open: boolean) => void;
}

const WorkspaceContext = createContext<WorkspaceState | null>(null);

export function Providers({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(() => new QueryClient({ defaultOptions: { queries: { retry: 1 } } }));
  const [selectedIncidentId, setSelectedIncidentId] = useState<string>();
  const [commandOpen, setCommandOpen] = useState(false);
  const [layers, setLayers] = useState<Record<MapLayer, boolean>>({ incidents: true, infrastructure: true, roads: true, weather: false, flood: false, traffic: false, boundaries: false });
  const value = useMemo(() => ({ selectedIncidentId, setSelectedIncidentId, layers, toggleLayer: (layer: MapLayer) => setLayers((current) => ({ ...current, [layer]: !current[layer] })), commandOpen, setCommandOpen }), [selectedIncidentId, layers, commandOpen]);
  return <QueryClientProvider client={queryClient}><WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider></QueryClientProvider>;
}

export function useWorkspace() {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("useWorkspace must be used within Providers");
  return value;
}
