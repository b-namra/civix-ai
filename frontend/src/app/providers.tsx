"use client";

import { createContext, useContext, useMemo, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeScope } from "@/components/ui/theme-scope";
import { DecorativeIcons } from "@/components/ui/decorative-icons";

export type MapLayer = "incidents" | "pressure" | "priority" | "density" | "roads" | "rainfall" | "water" | "hazards" | "infrastructure" | "boundaries" | "unverified" | "verified" | "assigned" | "alerts" | "restrictions" | "routing";
export type OperatorRole = "SYSTEM_ADMIN" | "MUNICIPAL_ADMIN" | "REVIEWER" | "OPERATOR" | "VIEWER";
interface WorkspaceState {
  selectedIncidentId?: string;
  setSelectedIncidentId: (id?: string) => void;
  layers: Record<MapLayer, boolean>;
  toggleLayer: (layer: MapLayer) => void;
  commandOpen: boolean;
  setCommandOpen: (open: boolean) => void;
  publicPreview: boolean;
  setPublicPreview: (enabled: boolean) => void;
  queueOpen: boolean;
  setQueueOpen: (open: boolean) => void;
  role: OperatorRole;
  setRole: (role: OperatorRole) => void;
}

const WorkspaceContext = createContext<WorkspaceState | null>(null);

export function Providers({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(() => new QueryClient({ defaultOptions: { queries: { retry: 1 } } }));
  const [selectedIncidentId, setSelectedIncidentId] = useState<string>();
  const [commandOpen, setCommandOpen] = useState(false);
  const [layers, setLayers] = useState<Record<MapLayer, boolean>>({ incidents: true, pressure: true, priority: false, density: false, roads: true, rainfall: false, water: false, hazards: false, infrastructure: false, boundaries: false, unverified: true, verified: true, assigned: true, alerts: true, restrictions: true, routing: false });
  const [publicPreview, setPublicPreview] = useState(false);
  const [queueOpen, setQueueOpen] = useState(false);
  const [role, setRole] = useState<OperatorRole>("MUNICIPAL_ADMIN");
  const value = useMemo(() => ({ selectedIncidentId, setSelectedIncidentId, layers, toggleLayer: (layer: MapLayer) => setLayers((current) => ({ ...current, [layer]: !current[layer] })), commandOpen, setCommandOpen, publicPreview, setPublicPreview, queueOpen, setQueueOpen, role, setRole }), [selectedIncidentId, layers, commandOpen, publicPreview, queueOpen, role]);
  return <QueryClientProvider client={queryClient}><WorkspaceContext.Provider value={value}><ThemeScope /><DecorativeIcons />{children}</WorkspaceContext.Provider></QueryClientProvider>;
}

export function useWorkspace() {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("useWorkspace must be used within Providers");
  return value;
}
