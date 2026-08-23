"""Provider abstraction layer.

This module defines the abstract contracts that all external data providers
must satisfy. Concrete providers (weather, hydrology, hazard, map context,
traffic) are intentionally **not** implemented in Phase 0A — only the
interfaces and a small amount of shared structure live here.

Design rules enforced by this layer:

* The core domain never depends on any concrete provider. It depends only on
  these abstract contracts, which live in ``app/providers`` (a sibling of the
  domain, consumed by the application/infrastructure layers).
* Provider-specific payloads are normalized into the core domain or into the
  normalized snapshot models (``WeatherSnapshot`` etc.). No provider-specific
  fields leak into the core domain models.
* Every provider exposes a ``health()`` check so the platform can monitor the
  availability of external dependencies.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from geoalchemy2.elements import WKBElement
from geoalchemy2.shape import to_shape
from shapely.geometry import Point


@dataclass(frozen=True)
class ProviderHealth:
    """Normalized health status returned by :meth:`BaseProvider.health`."""

    ok: bool
    provider: str
    detail: str = ""
    checked_at: datetime = field(default_factory=lambda: datetime.now(tz=UTC))


@dataclass(frozen=True)
class GeoPoint:
    """Plain latitude/longitude pair used by provider method signatures.

    Providers receive and return simple geographic coordinates rather than
    PostGIS ``WKBElement`` objects, keeping the provider contracts independent
    of the persistence layer.
    """

    latitude: float
    longitude: float

    def to_point(self) -> Point:
        return Point(self.longitude, self.latitude)

    @classmethod
    def from_wkb(cls, element: WKBElement) -> GeoPoint:
        point = to_shape(element)
        return cls(latitude=point.y, longitude=point.x)


class BaseProvider(ABC):
    """Common contract for all external data providers."""

    #: Human-readable provider identifier; concrete classes must override.
    name: str = "base"

    @abstractmethod
    async def health(self) -> ProviderHealth:
        """Return a :class:`ProviderHealth` describing provider availability."""
        raise NotImplementedError


class WeatherProvider(BaseProvider):
    """Contract for weather data providers (current conditions + forecast)."""

    name = "weather"

    @abstractmethod
    async def get_current_conditions(self, lat: float, lon: float) -> dict[str, Any]:
        """Return current weather conditions near ``(lat, lon)``."""
        raise NotImplementedError

    @abstractmethod
    async def get_forecast(self, lat: float, lon: float, hours: int) -> dict[str, Any]:
        """Return a forecast for ``(lat, lon)`` spanning ``hours`` ahead."""
        raise NotImplementedError


class HydrologyProvider(BaseProvider):
    """Contract for hydrology station providers (water levels, flow, etc.)."""

    name = "hydrology"

    @abstractmethod
    async def get_station(self, station_id: str) -> dict[str, Any]:
        """Return static/metadata information about a station."""
        raise NotImplementedError

    @abstractmethod
    async def get_latest_level(self, station_id: str) -> dict[str, Any]:
        """Return the most recent reading for a station."""
        raise NotImplementedError

    @abstractmethod
    async def get_recent_levels(self, station_id: str) -> list[dict[str, Any]]:
        """Return recent readings (time series) for a station."""
        raise NotImplementedError


class HazardProvider(BaseProvider):
    """Contract for hazard/alert providers (floods, landslides, storms, ...)."""

    name = "hazard"

    @abstractmethod
    async def get_active_hazards(self, area: GeoPoint) -> list[dict[str, Any]]:
        """Return active hazards relevant to the given area center."""
        raise NotImplementedError


class MapContextProvider(BaseProvider):
    """Contract for map/road-context providers."""

    name = "map_context"

    @abstractmethod
    async def get_road_context(self, lat: float, lon: float) -> dict[str, Any]:
        """Return road/segment context around ``(lat, lon)``."""
        raise NotImplementedError

    @abstractmethod
    async def get_nearby_critical_facilities(
        self, lat: float, lon: float, radius_m: float
    ) -> list[dict[str, Any]]:
        """Return critical facilities within ``radius_m`` metres of a point."""
        raise NotImplementedError


class TrafficProvider(BaseProvider):
    """Contract for real-time traffic-state providers."""

    name = "traffic"

    @abstractmethod
    async def get_traffic_state(self, lat: float, lon: float) -> dict[str, Any]:
        """Return current traffic state around ``(lat, lon)``."""
        raise NotImplementedError


__all__ = [
    "BaseProvider",
    "WeatherProvider",
    "HydrologyProvider",
    "HazardProvider",
    "MapContextProvider",
    "TrafficProvider",
    "ProviderHealth",
    "GeoPoint",
]
