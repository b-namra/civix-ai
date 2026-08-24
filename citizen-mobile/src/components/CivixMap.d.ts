import type { ReactElement } from "react";
import type { CitizenIncident, Coordinate, HeatZone, MapMode } from "../types";

export interface CivixMapProps {
  incidents: CitizenIncident[];
  zones: HeatZone[];
  mode: MapMode;
  userLocation?: Coordinate;
  selectedZoneId?: string;
  saferRoute?: boolean;
  onZonePress: (zone: HeatZone) => void;
  onIncidentPress: (incident: CitizenIncident) => void;
}
export declare function CivixMap(props: CivixMapProps): ReactElement;
