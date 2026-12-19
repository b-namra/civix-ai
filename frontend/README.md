# CIVIX AI frontend

Map-first urban intelligence interface for the existing Civix FastAPI/PostGIS backend.

## Run locally

```bash
cd frontend
copy .env.example .env.local
npm install
npm run dev
```

Open `http://localhost:3000`. Demo mode is enabled by default and uses typed Kathmandu Valley fixtures from `src/data/demo`. To use persisted backend incidents, set:

```env
NEXT_PUBLIC_CIVIX_DATA_MODE=live
NEXT_PUBLIC_CIVIX_API_URL=http://localhost:8000/api/v1
```

The `/route` page always uses the live road network from the API unless `NEXT_PUBLIC_CIVIX_DATA_MODE=demo` is set, in which case it shows the simulated flood-routing demo.

The browser never calls weather, hazard, hydrology, map-context, or traffic providers directly. Live data flows through Civix FastAPI and its normalized persistence layer.

## Current backend coverage

Live mode uses incident collection/detail, observation collection, and critical-facility collection APIs. The backend also exposes weather, hydrology, hazard, and GIS point-context endpoints. Collection APIs for traffic and UrbanState are not present yet; those surfaces continue to use typed demo adapters until matching repository/service-backed APIs are added.
