"""Application configuration.

Centralizes all runtime settings using ``pydantic-settings``. Secrets are never
hard-coded; they are read from the environment or a local ``.env`` file which is
excluded from version control (see ``.gitignore``).

The canonical connection string is ``DATABASE_URL``. For convenience it can be
derived from the individual ``POSTGRES_*`` variables when ``DATABASE_URL`` is not
explicitly provided.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the Civix platform."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    #: Explicit async SQLAlchemy URL. If unset, built from POSTGRES_* below.
    database_url: str | None = Field(default=None, alias="DATABASE_URL")

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_user: str = "civix"
    postgres_password: str = "civix"
    postgres_db: str = "civix"

    #: Schema used for PostGIS/domain tables.
    db_schema: str = "public"

    #: CORS configuration.
    cors_allow_origins: list[str] = Field(default_factory=lambda: ["*"])
    cors_allow_credentials: bool = False
    cors_allow_methods: list[str] = Field(default_factory=lambda: ["*"])
    cors_allow_headers: list[str] = Field(default_factory=lambda: ["*"])

    #: ``production`` turns on the start-up checks in ``app/infrastructure/production.py``:
    #: the API refuses to start with default passwords, an open CORS list or demo data.
    civix_env: Literal["development", "test", "production"] = "development"

    #: Application metadata.
    app_name: str = "Civix AI Platform"
    api_v1_prefix: str = "/api/v1"

    #: The one password login (officials, citizens, mobile). Official accounts
    #: come from an administrator; citizens can sign up. Sessions expire after this long.
    official_session_hours: float = 8.0
    #: Wrong passwords in a row before the account is locked for a while.
    official_login_max_failures: int = 5
    official_login_lockout_minutes: int = 15
    #: Sign-in and sign-up attempts per network address per window, counted in Redis.
    signin_attempts_per_address: int = 20
    signin_window_seconds: int = 300
    #: ``scripts/create_dev_official.py`` refuses to run unless this is true.
    #: Never set it on a real deployment.
    allow_dev_officials: bool = False

    #: Optional CSV/JSON file with road_stretch_risk rows (road_stretch_id, risk,
    #: confidence, assessed). When unset the road_stretch_risk table is read instead.
    road_risk_table_file: str | None = None

    #: Where reports are accepted, as (west, south, east, north) in degrees: the
    #: Kathmandu Valley box the boundaries were fetched for. Once boundaries are
    #: loaded, a report outside this box or outside every municipality is refused.
    #: Set as JSON, e.g. SERVICE_AREA_BBOX='[85.18, 27.57, 85.56, 27.83]'.
    service_area_bbox: tuple[float, float, float, float] = (85.18, 27.57, 85.56, 27.83)

    #: Upload/object storage and background processing.
    max_upload_bytes: int = 25 * 1024 * 1024
    allowed_upload_mime_types: list[str] = Field(
        default_factory=lambda: ["image/jpeg", "image/png", "video/mp4"]
    )
    redis_url: str = "redis://localhost:6379/0"
    #: How long a web request waits for Redis to connect, and then to answer, before
    #: it treats Redis as down (rate limits, trips, live alerts). No retries.
    redis_request_timeout_seconds: float = 1.0
    s3_endpoint_url: str = "http://localhost:9000"
    s3_bucket_private: str = "civix-private"
    s3_bucket_public: str = "civix-public"
    s3_access_key: str | None = None
    s3_secret_key: str | None = None

    #: Routing parameters. These are operational defaults, not scientifically
    #: calibrated safety coefficients.
    #: Demo mode swaps the imported OpenStreetMap network for an 8-point
    #: simulated network. It must be switched on explicitly.
    routing_demo_mode: bool = False
    #: Time zone used for times written into messages (closure end times).
    display_timezone: str = "Asia/Kathmandu"
    routing_max_snap_distance_m: float = 500.0
    #: Seconds between checks for a newer imported road network.
    routing_network_refresh_seconds: float = 60.0
    #: Folder for the prepared copy of the road network (rebuilt only when a new import
    #: arrives). Empty turns the copy off. Road closures never come from it.
    routing_network_cache_dir: str = ".cache/civix"
    routing_default_evidence_ttl_minutes: int = 120
    #: Another stretch counts as the same physical road as a closed stretch when
    #: at least ``routing_overlap_min_length_m`` of it lies within
    #: ``routing_overlap_tolerance_m`` of the closed line, on the same level,
    #: ignoring the first ``routing_overlap_junction_clearance_m`` around the
    #: closed stretch's junctions.
    routing_overlap_tolerance_m: float = 3.0
    routing_overlap_min_length_m: float = 10.0
    routing_overlap_junction_clearance_m: float = 10.0
    #: Roads whose access for the chosen vehicle is unknown stay usable, but
    #: cost this many times more so known roads are preferred.
    routing_unknown_access_cost_factor: float = 2.0
    #: Roads tagged narrower than this (metres) are treated as closed to cars.
    routing_min_car_width_m: float = 2.5
    #: Area imported by scripts/build_kathmandu_routing_data.py (Kathmandu Valley).
    routing_import_bounds: dict[str, float] = Field(
        default_factory=lambda: {
            "west": 85.18,
            "south": 27.57,
            "east": 85.56,
            "north": 27.83,
        }
    )
    #: Extent of the simulated demo risk grid only.
    routing_bounds: dict[str, float] = Field(
        default_factory=lambda: {
            "west": 85.26,
            "south": 27.65,
            "east": 85.40,
            "north": 27.75,
        }
    )
    routing_condition_multipliers: dict[str, float] = Field(
        default_factory=lambda: {
            "PASSABLE": 0.92,
            "SHALLOW": 2.5,
            "DIFFICULT": 6.0,
            "DANGEROUS": 15.0,
            "IMPASSABLE": 1_000_000.0,
        }
    )
    #: ESTIMATED free-flow car speeds by OSM highway class (``*_link`` uses its
    #: parent class). They are not measured Kathmandu traffic speeds.
    routing_default_speeds_kph: dict[str, float] = Field(
        default_factory=lambda: {
            "motorway": 60.0,
            "trunk": 50.0,
            "primary": 40.0,
            "secondary": 35.0,
            "tertiary": 30.0,
            "residential": 22.0,
            "service": 15.0,
            "unclassified": 20.0,
            "living_street": 10.0,
            "road": 20.0,
            "track": 10.0,
        }
    )
    #: ESTIMATED motorbike speeds where they differ from the car table.
    routing_motorcycle_speeds_kph: dict[str, float] = Field(
        default_factory=lambda: {"path": 10.0, "track": 12.0, "service": 15.0}
    )
    #: ESTIMATED walking speeds.
    routing_foot_speed_kph: float = 4.5
    routing_steps_speed_kph: float = 2.5
    #: Live rerouting. A faster route is offered only when it saves at least
    #: this many seconds AND this share of the remaining trip. A blocked road
    #: ahead is always reported, whatever the gain.
    reroute_min_gain_seconds: float = 120.0
    reroute_min_gain_fraction: float = 0.10
    #: How often open trips are re-checked even without a new road update
    #: (closures that start or end on their own, and trip progress).
    live_trip_check_seconds: float = 30.0
    #: Open trips are forgotten after this long without the page asking.
    live_trip_idle_minutes: float = 360.0
    #: Where open trips live. ``redis`` (default) keeps them out of process memory;
    #: ``memory`` is for tests and local tools only.
    trip_store: Literal["redis", "memory"] = "redis"

    #: Limits on road reports (POST /routing/evidence), counted per signed-in account
    #: and per network address over ``report_rate_window_seconds``.
    reports_per_account: int = 20
    reports_per_address: int = 40
    report_rate_window_seconds: int = 3600
    #: Limits on POST /places/describe, counted in points (not requests) per signed-in
    #: account, or per network address when signed out, over the window. The staff list
    #: shows up to 100 incidents and sends their points in one call; answers are kept in
    #: the browser for 10 minutes, so 2,000 points in 10 minutes is about 20 full pages
    #: of new incidents. An address is shared by many phones on one mobile network, so
    #: it gets more. Counted in the same store as the report limits.
    places_describe_points_per_account: int = 2000
    places_describe_points_per_address: int = 4000
    places_describe_window_seconds: int = 600
    #: Where the report counters live. ``redis`` is shared by every API process;
    #: ``memory`` is for tests and local tools only.
    rate_limit_store: Literal["redis", "memory"] = "redis"
    #: Secret for the keyed hashes of reporters' network addresses and device ids.
    #: Set it in production; without it a fixed, public salt is used.
    report_hash_secret: str | None = None
    #: Live rain. A Celery job fetches recent rainfall for each cell of a grid over
    #: ``routing_bounds`` from Open-Meteo (keyless; free for non-commercial use; data
    #: CC BY 4.0) and stores the accumulated totals. Routing ignores rain older than
    #: ``rain_feed_max_age_minutes`` or when the last fetch failed.
    rain_source_url: str = "https://api.open-meteo.com/v1/forecast"
    rain_grid_cell_deg: float = 0.025
    rain_ingest_minutes: float = 15.0
    rain_feed_max_age_minutes: float = 90.0
    rain_request_timeout_seconds: float = 20.0
    #: The overview's rain forecast (next 24 h, Open-Meteo, same grid). Kept this long.
    rain_forecast_url: str = "https://api.open-meteo.com/v1/forecast"
    rain_forecast_cache_minutes: float = 30.0
    rain_forecast_timeout_seconds: float = 10.0
    #: GET /overview: answers are cached this long, and its heatmap uses this cell size.
    overview_cache_seconds: float = 60.0
    overview_heatmap_cell_m: float = 350.0
    #: Sign-up without a municipality uses this one (e.g. "KMC" in the demo). None: required.
    default_municipality_code: str | None = None
    #: Duplicate reports: an optional learned matcher, as "package.module:attribute"
    #: (see ``LearnedMatcher`` in app/application/fusion.py). Unset: rules only.
    duplicate_matcher: str | None = None
    #: The text matcher's sentence model (sentence-transformers name; downloaded at
    #: runtime into the Hugging Face cache, never into git) and the raw cosine at which
    #: report texts count as corroborating (set from scripts/eval_duplicate_matcher.py).
    duplicate_text_model: str = "intfloat/multilingual-e5-small"
    duplicate_text_threshold: float = 0.88
    #: Where scripts/fetch_replay_rain.py saves historical rain for replay scenarios
    #: (fetched data, not kept in git).
    replay_rain_dir: str = "data/replay-rain"
    #: How long a signed link to an after-photo works.
    after_photo_url_seconds: int = 300
    #: Photo AI: path to a road-damage detector exported to ONNX (never in git). Unset:
    #: photo AI is off and reports say their photos were not assessed.
    civix_damage_model: str | None = None
    #: Detections at or below this score are dropped. Unset: the model's own
    #: ``recommended_min_confidence`` from its ``.json``, else 0.25.
    photo_ai_min_confidence: float | None = None
    #: Boxes of one class that overlap more than this are merged (Ultralytics' default).
    photo_ai_nms_iou: float = 0.7
    #: How often the worker looks for new report photos, and how many per run.
    photo_ai_poll_seconds: float = 30.0
    photo_ai_batch: int = 20
    #: Alerts: how often the worker looks for road changes and rain to alert about.
    alerts_poll_seconds: float = 30.0
    #: How often the job scores new or changed incidents (suggested severity and priority).
    priority_suggest_poll_seconds: float = 60.0
    #: Where live alerts travel between the worker and API processes. ``redis`` (default)
    #: uses ``redis_url``; ``memory`` only reaches listeners in the same process (tests).
    alert_stream_store: Literal["redis", "memory"] = "redis"
    #: Phone push. ``none``: off. ``log``: write each push to the log. ``expo``: send
    #: through Expo's push service to the devices people registered.
    alerts_push_provider: Literal["none", "log", "expo"] = "none"
    #: CIVIX_PUSH=expo (or log, none) chooses the push provider too, and wins when set.
    civix_push: Literal["none", "log", "expo"] | None = None
    #: Expo push service. The access token is only needed when the Expo project has
    #: "enhanced push security" on; keep it in the environment, never in git.
    expo_push_url: str = "https://exp.host/--/api/v2/push/send"
    expo_access_token: str | None = None
    expo_timeout_seconds: float = 10.0
    #: CAP feed: the sender id and name in every message (``/alerts/cap.xml``).
    cap_sender: str = "civix-ai.local"
    cap_sender_name: str = "Civix AI (official road and incident alerts)"
    #: How many reverse proxies in front of the API append to X-Forwarded-For.
    #: 0 means the header is ignored and the socket address is used.
    trusted_proxy_hops: int = 0
    #: How often the road-update cache is reloaded from the database, so a
    #: second API process sees updates made in another one.
    road_updates_refresh_seconds: float = 15.0
    #: Furthest ahead a planned closure may start.
    road_updates_max_lead_days: int = 90
    flood_grid_cell_m: float = 400.0
    flood_risk_weights: dict[str, float] = Field(
        default_factory=lambda: {
            "rainfall": 0.50,
            "station_signal": 0.20,
            "river_proximity": 0.18,
            "static_susceptibility": 0.12,
        }
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def effective_database_url(self) -> str:
        """Return the async Postgres/PostGIS URL to use.

        Prefers an explicit ``DATABASE_URL``; otherwise constructs one from the
        ``POSTGRES_*`` variables using the ``asyncpg`` driver.
        """
        if self.database_url:
            return self.database_url
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def sync_database_url(self) -> str:
        """Synchronous equivalent used by Alembic (prefers psycopg)."""
        url = self.effective_database_url
        if url.startswith("postgresql+asyncpg://"):
            return url.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)
        if url.startswith("postgresql+psycopg://"):
            return url
        return url.replace("postgresql://", "postgresql+psycopg://", 1)


@lru_cache
def get_settings() -> Settings:
    """Return a cached :class:`Settings` instance."""
    return Settings()


settings = get_settings()
