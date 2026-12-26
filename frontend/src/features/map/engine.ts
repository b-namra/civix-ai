import maplibregl, { type Map as MapLibreMap } from "maplibre-gl";
import { Protocol } from "pmtiles";
import { buildMapStyle, MAP_ATTRIBUTION, PMTILES_PATH, VALLEY_BOUNDS, VALLEY_CENTER, type MapTheme, type TilesState } from "./style";

export { basemapMessage, type TilesState } from "./style";

let protocolAdded = false;

/** Let MapLibre read tiles straight out of the single .pmtiles file with HTTP range requests. */
export function ensurePmtilesProtocol() {
  if (protocolAdded) return;
  const protocol = new Protocol();
  maplibregl.addProtocol("pmtiles", protocol.tile);
  protocolAdded = true;
}

/**
 * Is the tile file there? A one-byte range request. `missing` is an answer from the server
 * that the file is not there; `unreachable` is no answer at all (offline, or a hosted file
 * whose server does not allow this site to read it).
 */
export async function checkTiles(url = PMTILES_PATH): Promise<TilesState> {
  const controller = new AbortController();
  try {
    const response = await fetch(url, { headers: { Range: "bytes=0-0" }, signal: controller.signal });
    controller.abort(); // a server that ignores Range would otherwise send the whole file
    return response.ok ? "ok" : "missing";
  } catch {
    return "unreachable";
  }
}

export { preferredTheme } from "./style";

/** A MapLibre map on the self-hosted Kathmandu vector tiles, limited to the valley. */
export function createCivixMap(container: HTMLElement, options: { theme: MapTheme; center?: [number, number]; zoom?: number; interactive?: boolean }): MapLibreMap {
  ensurePmtilesProtocol();
  const [west, south, east, north] = VALLEY_BOUNDS;
  const map = new maplibregl.Map({
    container,
    style: buildMapStyle({ theme: options.theme, origin: window.location.origin }),
    center: options.center ?? VALLEY_CENTER,
    zoom: options.zoom ?? 13,
    minZoom: 10,
    maxZoom: 19,
    maxPitch: 70,
    maxBounds: [[west - 0.15, south - 0.15], [east + 0.15, north + 0.15]],
    attributionControl: false,
    interactive: options.interactive ?? true,
    dragRotate: true,
    pitchWithRotate: true,
    touchPitch: true,
  });
  // The credit stays visible: never collapsed into an "i" button.
  map.addControl(new maplibregl.AttributionControl({ compact: false, customAttribution: MAP_ATTRIBUTION }), "bottom-left");
  return map;
}
