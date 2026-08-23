# Civix AI — Phase 0B Live Data Architecture

> Concrete provider implementations, data gateway, persistence-first ingestion,
> scheduling abstraction, and environment API endpoints.

## 1. Provider contracts

All external data providers implement the abstract contracts defined in
`app/providers/base.py`. Concrete providers live in `app/providers/` and are
completely independent of the domain layer. The application layer depends only
on the abstract contracts.

### WeatherProvider
- `get_current_conditions(lat, lon)` → normalized current weather dict
- `get_forecast(lat, lon, hours)` → normalized forecast dict
- `health()` → `ProviderHealth`

### HazardProvider
- `get_active_hazards(area: GeoPoint)` → list of normalized hazard dicts
- `health()` → `ProviderHealth`

## 2. Actual APIs/endpoints used

### Open-Meteo
- **Base URL**: `https://api.open-meteo.com/v1` (configurable via `OPENMETEO_BASE_URL`)
- **Current conditions**: `GET /forecast`
  - Query params: `latitude`, `longitude`, `current=<fields>`, `timezone=auto`
- **Forecast**: `GET /forecast`
  - Query params: `latitude`, `longitude`, `hourly=<fields>`, `forecast_hours=<N>`, `timezone=auto`

### BIPAD
- **Base URL**: `https://bipad.gov.np/api/v1` (configurable via `BIPAD_BASE_URL`)
- **Active hazards**: `GET /disasters`
  - Query params: `latitude`, `longitude`, `status=active`
- Only documented public endpoints are used. HTML scraping is explicitly avoided.

## 3. Provenance model

Every normalized snapshot carries:
- `provider` — the Civix provider name (e.g. `open-meteo`, `bipad`)
- `upstream_source` — the original data source if known (e.g. `DHM` when indicated by BIPAD metadata)
- `observed_at` — when the upstream measurement/observation occurred
- `fetched_at` — when Civix retrieved the data
- `raw_payload` — verbatim upstream response (JSONB)
- `freshness` — computed freshness state and evaluation timestamp (JSONB)

BIPAD data is never falsely labeled as direct DHM API access. When BIPAD
metadata indicates DHM as the upstream source, `upstream_source` is set to `DHM`
but `provider` remains `bipad`.

## 4. Normalization rules

Provider-specific field names are mapped to Civix canonical keys:

| Open-Meteo field | Civix key |
| --- | --- |
| `temperature_2m` | `temperature_c` |
| `relative_humidity_2m` | `humidity_percent` |
| `precipitation` | `precipitation_mm` |
| `rain` | `rain_mm` |
| `wind_speed_10m` | `wind_speed_ms` |
| `wind_direction_10m` | `wind_direction_deg` |
| `visibility` | `visibility_km` |
| `precipitation_probability` | `precipitation_probability_percent` |
| `soil_moisture_0_1cm` | `soil_moisture_percent` |

Missing fields are silently dropped from the normalized payload. No `None`
values are inserted for absent fields.

## 5. Freshness strategy

`FreshnessPolicy` defines explicit max-age thresholds (in seconds):
- `weather_observation_max_age_seconds`: 600 (10 minutes)
- `weather_forecast_max_age_seconds`: 3600 (1 hour)
- `hydrology_max_age_seconds`: 900 (15 minutes)
- `hazard_max_age_seconds`: 300 (5 minutes)

Freshness states:
- `FRESH` — age is within the policy threshold
- `STALE` — age exceeds the threshold
- `UNAVAILABLE` — no timestamp available

## 6. Caching/persistence semantics

External APIs are **not** called per frontend request. The persistence-first
model is:

1. **Scheduler** triggers periodic ingestion jobs via the `DataGateway`
2. **Gateway** calls providers, normalizes data, and persists snapshots
3. **API routes** read normalized snapshots from the database

This ensures:
- No provider rate-limit issues from frontend traffic
- Consistent data across concurrent requests
- Full auditability of when data was fetched and from whom

## 7. Failure behavior

Providers are called with retry logic (configurable retries for rate limits and
5xx errors). Failures are handled at multiple levels:

- **Provider layer**: timeout, 429, 5xx, malformed JSON → exception or empty result
- **Gateway layer**: provider failure → `None` or empty list; stale DB data may be
  returned as a fallback with explicit stale metadata
- **API layer**: no data → 404 with descriptive message; never crashes

No secrets or sensitive configuration are logged.

## 8. Known limitations

- Spatial queries for weather/hazard endpoints use the latest snapshot overall
  rather than strict proximity filtering (scheduler-based refresh assumes
  relevant locations are ingested).
- BIPAD endpoint paths are based on publicly documented patterns; exact response
  schemas may differ and are handled gracefully.
- Hydrology data from BIPAD is limited to what BIPAD exposes; direct DHM API
  access is a future enhancement.

## 9. Why scraping is not used

Scraping HTML is fragile, violates terms of service for most platforms, and
breaks without notice. Phase 0B uses only documented, public APIs. If a provider
does not offer a programmatic API, it is represented as unsupported rather than
scraped.

## 10. How future DHM direct access would be added

To add direct DHM access:

1. Create `app/providers/dhm.py` implementing `HydrologyProvider`
2. Register it in the `DataGateway` alongside BIPAD
3. BIPAD provenance would remain intact; DHM data would carry `provider="dhm"`
   and `upstream_source="DHM"`
4. The `IngestionScheduler` would register a DHM-specific job
5. No changes to domain models, API routes, or provider contracts would be
   required
