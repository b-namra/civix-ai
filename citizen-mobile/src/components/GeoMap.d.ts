import type { ReactElement } from "react";
import type { HeatCell } from "../overview/model";

export interface MapLine {
  id: string;
  /** [lon, lat] points. */
  coordinates: number[][];
  color: string;
  width?: number;
  dashed?: boolean;
}
export interface MapPin {
  id: string;
  lat: number;
  lon: number;
  color: string;
  label?: string;
  /** A pin was tapped (only pins with an id from `pins`). */
  onPinPress?: (id: string) => void;
  /** A heat square was tapped. */
  onHeatPress?: (cellId: string) => void;
  /** The map stopped moving: the box now in view, [west, south, east, north]. */
  onView?: (box: [number, number, number, number]) => void;
}
export interface GeoMapProps {
  heat?: HeatCell[];
  lines?: MapLine[];
  pins?: MapPin[];
  user?: { lat: number; lon: number };
  /** [west, south, east, north]; the map moves there whenever `fitKey` changes. */
  fit?: [number, number, number, number] | null;
  fitKey?: string;
  /** Pad the fitted area at the bottom, so a sheet over the map does not cover it. */
  bottomPad?: number;
  onPress?: (at: { lat: number; lon: number }) => void;
  onLinePress?: (id: string, at: { lat: number; lon: number }) => void;
  label?: string;
  /** A pin was tapped (only pins with an id from `pins`). */
  onPinPress?: (id: string) => void;
  /** A heat square was tapped. */
  onHeatPress?: (cellId: string) => void;
  /** The map stopped moving: the box now in view, [west, south, east, north]. */
  onView?: (box: [number, number, number, number]) => void;
}
export declare function GeoMap(props: GeoMapProps): ReactElement;
