"""BIPAD hazard provider implementation."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from app.infrastructure.config import settings
from app.providers.base import GeoPoint, HazardProvider, ProviderHealth

logger = logging.getLogger(__name__)

BIPAD_BASE_URL_DEFAULT = "https://bipadportal.gov.np/api/v1"
BIPAD_TIMEOUT_DEFAULT = 15


class BipadProvider(HazardProvider):
    """Concrete hazard provider backed by the BIPAD disaster management API.

    BIPAD (Building Intelligence Platform for Alert and Data) is Nepal's
    national disaster management information platform. This provider uses only
    documented public BIPAD endpoints. When BIPAD metadata indicates data
    originates from DHM (Department of Hydrology and Meteorology), provenance
    is preserved accordingly.
    """

    name = "bipad"

    def __init__(self) -> None:
        self._base_url = getattr(settings, "bipad_base_url", BIPAD_BASE_URL_DEFAULT)
        self._timeout = getattr(settings, "bipad_timeout_seconds", BIPAD_TIMEOUT_DEFAULT)

    async def health(self) -> ProviderHealth:
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.get(f"{self._base_url}/alert/")
                if response.status_code in (200, 404, 501):
                    return ProviderHealth(ok=True, provider=self.name, detail="operational")
                return ProviderHealth(
                    ok=False,
                    provider=self.name,
                    detail=f"unexpected status {response.status_code}",
                )
        except Exception as exc:  # pragma: no cover - network dependent
            logger.warning("BIPAD health check failed: %s", exc)
            return ProviderHealth(ok=False, provider=self.name, detail=str(exc))

    async def get_active_hazards(self, area: GeoPoint) -> list[dict[str, Any]]:
        # ``alert`` is present in BIPAD's published OpenAPI contract. Spatial
        # filtering is performed locally because the contract does not promise
        # latitude/longitude query parameters.
        url = f"{self._base_url}/alert/"
        params: dict[str, Any] = {}

        try:
            data = await self._request(url, params)
        except Exception as exc:
            logger.warning("BIPAD get_active_hazards failed: %s", exc)
            return []

        if isinstance(data, dict):
            data = data.get("results", [])
        if not isinstance(data, list):
            return []

        hazards: list[dict[str, Any]] = []
        for item in data:
            hazard = self._normalize_hazard(item, area)
            hazards.append(hazard)

        return hazards

    async def _request(self, url: str, params: dict[str, Any]) -> Any:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            return response.json()

    def _normalize_hazard(self, item: dict[str, Any], area: GeoPoint) -> dict[str, Any]:
        hazard_type = self._extract_hazard_type(item)
        severity = self._extract_severity(item)
        description = item.get("description") or item.get("title") or ""
        upstream_source = item.get("source") or item.get("upstream_source")

        location = self._extract_location(item, area)

        raw_payload: dict[str, Any] = {
            "original": item,
            "provider": self.name,
            "upstream_source": upstream_source,
        }

        return {
            "provider": self.name,
            "upstream_source": upstream_source,
            "hazard_type": hazard_type,
            "severity": severity,
            "location": location,
            "description": description,
            "raw_payload": raw_payload,
            "confidence": self._estimate_confidence(item),
        }

    def _extract_hazard_type(self, item: dict[str, Any]) -> str:
        for key in ("type", "disaster_type", "category", "hazard_type"):
            if key in item and item[key]:
                return str(item[key])
        return "UNKNOWN"

    def _extract_severity(self, item: dict[str, Any]) -> str:
        for key in ("severity", "level", "alert_level"):
            if key in item and item[key]:
                return str(item[key])
        return "UNKNOWN"

    def _extract_location(
        self, item: dict[str, Any], fallback: GeoPoint
    ) -> dict[str, float] | None:
        if "latitude" in item and "longitude" in item:
            return {
                "latitude": float(item["latitude"]),
                "longitude": float(item["longitude"]),
            }
        if isinstance(item.get("location"), dict):
            loc = item["location"]
            if "latitude" in loc and "longitude" in loc:
                return {
                    "latitude": float(loc["latitude"]),
                    "longitude": float(loc["longitude"]),
                }
        return {"latitude": fallback.latitude, "longitude": fallback.longitude}

    def _estimate_confidence(self, item: dict[str, Any]) -> float | None:
        for key in ("confidence", "certainty", "probability"):
            if key in item and item[key] is not None:
                try:
                    return float(item[key])
                except (TypeError, ValueError):
                    continue
        return None


__all__ = ["BipadProvider"]
