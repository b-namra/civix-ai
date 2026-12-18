# Self-hosted map assets

Everything the map needs is served from this folder, so the map works without any outside map service.

- `kathmandu.pmtiles` (not in Git): Kathmandu Valley vector tiles cut from a Protomaps daily build
  (bbox 85.18,27.57,85.56,27.83). It lives on the `data/osm-map` branch as `map-data/kathmandu.pmtiles`;
  copy it here. See `docs/map-experience.md`.
- `fonts/`: glyphs for Noto Sans Regular, Medium and Italic, and the pre-shaped
  "Noto Sans Devanagari Regular v1" glyphs that Protomaps uses for Nepali names.
  From https://github.com/protomaps/basemaps-assets, SIL Open Font License (`fonts/OFL.txt`).
- `sprites/v4/`: Protomaps light and dark icon sheets, from the same repository,
  derived from MIT-licensed tangrams/icons.

Map data © OpenStreetMap contributors (ODbL). Tiles built with Protomaps.
