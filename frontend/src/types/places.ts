/** A searchable place from the imported OpenStreetMap data. */
export interface Place {
  id: string;
  name: string;
  /** The name in the other language (Nepali under English), when OpenStreetMap has it. */
  secondary_name: string | null;
  kind: "area" | "junction" | "hospital" | "health" | "school" | "emergency" | "landmark" | "road" | "place" | string;
  label: string;
  lat: number;
  lon: number;
  distance_m: number | null;
}

export interface PlaceStatus { places: number; import_version: string | null; osm_base: string | null; attribution: string }

/** A start or end point chosen by the traveller: a search result, a map pick or their GPS position. */
export interface Stop { name: string; detail?: string | null; lat: number; lon: number; source: "search" | "map" | "gps" | "recent"; placeId?: string }
