#!/usr/bin/env python3
"""TN Rain data server.

Polls rain/gauge/river feeds, caches them, and serves gzipped JSON at /api/*.
Modelled on pachterlab/larain (BSD-2-Clause). Credits and original license in LICENSE.

Usage:
    python3 server.py          # listens on PORT (default 8787)
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import numpy as np

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

PORT = int(os.environ.get("PORT", "8787"))

# Bounding box: Tamil Nadu + Western Ghats + Palakkad
LAT_MIN, LAT_MAX = 8.0, 13.6
LON_MIN, LON_MAX = 75.5, 80.4

# Grid resolution in degrees (matches Open-Meteo's native ~0.25° IFS grid)
GRID_RES = 0.25

# Archive settings
ARCHIVE_DIR = Path(os.environ.get("ARCHIVE_DIR", "/opt/tnrain/archive"))
ARCHIVE_CAP_GB = float(os.environ.get("ARCHIVE_CAP_GB", "5"))

# Optional NASA EarthData credentials for IMERG (register at urs.earthdata.nasa.gov)
EARTHDATA_USER = os.environ.get("EARTHDATA_USER", "")
EARTHDATA_PASS = os.environ.get("EARTHDATA_PASS", "")

# Set TNRAIN_MOCK=1 for local dev: synthetic rain data, no outbound calls
MOCK_DATA = bool(os.environ.get("TNRAIN_MOCK"))

USER_AGENT = "TN Rain/0.1 (+https://github.com/hsubbiyan-lab/tnrain; contact: open an issue)"

# Poll intervals (seconds)
RAIN_POLL_INTERVAL = 1800        # 30 min — Open-Meteo updates hourly
FORECAST_POLL_INTERVAL = 3600    # 1 hour
GAUGE_POLL_INTERVAL = 300        # 5 min
RIVER_POLL_INTERVAL = 600        # 10 min
RAINVIEWER_POLL_INTERVAL = 300   # 5 min

# ---------------------------------------------------------------------------
# Grid geometry
# ---------------------------------------------------------------------------

LATS = list(np.arange(LAT_MIN, LAT_MAX + GRID_RES / 2, GRID_RES))
LONS = list(np.arange(LON_MIN, LON_MAX + GRID_RES / 2, GRID_RES))
NLAT = len(LATS)
NLON = len(LONS)

log = logging.getLogger("tnrain")

# ---------------------------------------------------------------------------
# Shared state (guarded by _lock)
# ---------------------------------------------------------------------------

_lock = threading.Lock()

_rain_cache: dict[str, Any] = {
    "ts": 0,
    "hours": [],
    "data": None,       # np.ndarray (nhours, nlat, nlon) float32 mm/h
    "source": "none",
    "error": None,
}

_forecast_cache: dict[str, Any] = {
    "ts": 0,
    "hours": [],
    "data": None,       # (nhours, nlat, nlon) float32 mm/h
    "source": "none",
    "error": None,
}

_gauge_cache: dict[str, Any] = {
    "ts": 0,
    "stations": [],
    "source": "none",
    "error": None,
}

_river_cache: dict[str, Any] = {
    "ts": 0,
    "stations": [],
    "source": "none",
    "error": None,
}

_rainviewer_cache: dict[str, Any] = {
    "ts": 0,
    "past": [],
    "nowcast": [],
    "error": None,
}

# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------


def _get(url: str, timeout: int = 20, headers: dict | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _get_json(url: str, timeout: int = 20) -> Any:
    return json.loads(_get(url, timeout))


# ---------------------------------------------------------------------------
# Mock data (TNRAIN_MOCK=1) — synthetic rain for local dev
# ---------------------------------------------------------------------------


def _make_mock_rain(past_days: int = 7, forecast_days: int = 2) -> dict[str, Any]:
    """Generate synthetic rain grid for local development. No network calls."""
    now = int(time.time())
    t0 = (now - past_days * 86400) // 3600 * 3600
    nhours = (past_days + forecast_days) * 24
    hours = [t0 + i * 3600 for i in range(nhours)]

    data = np.zeros((nhours, NLAT, NLON), dtype=np.float32)
    lats_arr = np.array(LATS)
    lons_arr = np.array(LONS)
    lon_grid, lat_grid = np.meshgrid(lons_arr, lats_arr)

    # (center_lat, center_lon, peak_hour, duration_h, peak_mm_h, sigma_deg)
    events = [
        (11.4, 76.6,  48, 24, 8.0, 0.8),   # Nilgiris
        (13.1, 80.3,  72, 18, 5.0, 0.6),   # Chennai
        (10.5, 77.0, 100, 36, 6.0, 0.9),   # Coimbatore
        (11.0, 76.2, 120, 12, 14.0, 0.5),  # Western Ghats intense
        ( 9.5, 77.5, 150, 20, 4.0, 0.7),   # Southern TN
        (12.0, 79.5,  90, 30, 3.0, 1.0),   # North TN plains
    ]
    rng = np.random.default_rng(42)
    for clat, clon, peak_h, dur, peak, sigma in events:
        spatial = np.exp(-((lat_grid - clat) ** 2 + (lon_grid - clon) ** 2) / (2 * sigma ** 2))
        half = dur / 2
        for h in range(nhours):
            t_off = abs(h - peak_h)
            if t_off < half:
                temporal = (1.0 - t_off / half) * rng.uniform(0.75, 1.25)
                data[h] += (spatial * peak * temporal).astype(np.float32)

    data = np.clip(data, 0, None).astype(np.float32)
    return {"hours": hours, "data": data}


# ---------------------------------------------------------------------------
# Open-Meteo rain grid
# ---------------------------------------------------------------------------

_OM_BASE = "https://api.open-meteo.com/v1/forecast"
_OM_ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"

_BATCH = 50  # max locations per Open-Meteo request (empirically safe)


def _fetch_openmeteo_grid(past_days: int = 7, forecast_days: int = 2) -> dict[str, Any]:
    """Fetch hourly precipitation for the full TN grid from Open-Meteo.

    Returns {"hours": [unix_ts, ...], "data": np.ndarray(nhours, nlat, nlon)}
    """
    # Build coordinate list
    coords = [(lat, lon) for lat in LATS for lon in LONS]  # nlat*nlon points

    all_times: list[int] | None = None
    # results[i] = precipitation array for coords[i], length = nhours
    results: list[list[float]] = [[] for _ in coords]

    for start in range(0, len(coords), _BATCH):
        batch = coords[start : start + _BATCH]
        lats_str = ",".join(f"{c[0]:.4f}" for c in batch)
        lons_str = ",".join(f"{c[1]:.4f}" for c in batch)

        params = {
            "latitude": lats_str,
            "longitude": lons_str,
            "hourly": "precipitation",
            "past_days": past_days,
            "forecast_days": forecast_days,
            "timezone": "UTC",
            "timeformat": "unixtime",
        }
        url = _OM_BASE + "?" + urllib.parse.urlencode(params)
        raw = _get_json(url, timeout=30)

        # Open-Meteo returns a list when multiple locations requested
        if isinstance(raw, dict):
            raw = [raw]

        for idx, item in enumerate(raw):
            if all_times is None:
                all_times = item["hourly"]["time"]
            results[start + idx] = item["hourly"]["precipitation"]

    if all_times is None:
        raise RuntimeError("No data returned from Open-Meteo")

    nhours = len(all_times)
    # Build 3-D array: (nhours, nlat, nlon)
    data = np.zeros((nhours, NLAT, NLON), dtype=np.float32)
    for idx, (lat, lon) in enumerate(coords):
        i_lat = round((lat - LAT_MIN) / GRID_RES)
        i_lon = round((lon - LON_MIN) / GRID_RES)
        vals = results[idx]
        n = min(nhours, len(vals))
        data[:n, i_lat, i_lon] = vals[:n]

    # Replace NaN / negative
    data = np.where(np.isfinite(data) & (data >= 0), data, 0.0)

    return {"hours": all_times, "data": data}


def _update_rain() -> None:
    while True:
        try:
            if MOCK_DATA:
                log.info("Mock mode: generating synthetic rain grid")
                result = _make_mock_rain(past_days=7, forecast_days=0)
                fcast = _make_mock_rain(past_days=0, forecast_days=2)
            else:
                log.info("Fetching Open-Meteo rain grid…")
                result = _fetch_openmeteo_grid(past_days=7, forecast_days=0)
                fcast = _fetch_openmeteo_grid(past_days=0, forecast_days=2)
            past_hours = result["hours"]
            past_data = result["data"]
            fc_hours = fcast["hours"]
            fc_data = fcast["data"]
            src = "mock" if MOCK_DATA else "open-meteo"

            with _lock:
                _rain_cache.update(
                    ts=int(time.time()),
                    hours=past_hours,
                    data=past_data,
                    source=src,
                    error=None,
                )
                _forecast_cache.update(
                    ts=int(time.time()),
                    hours=fc_hours,
                    data=fc_data,
                    source=src,
                    error=None,
                )
            _archive_rain(past_hours, past_data)
            log.info("Rain grid updated: %d hours, grid %dx%d", len(past_hours), NLAT, NLON)
        except Exception as exc:
            log.error("Rain update failed: %s", exc)
            with _lock:
                _rain_cache["error"] = str(exc)
        time.sleep(RAIN_POLL_INTERVAL)


# ---------------------------------------------------------------------------
# Chennai Flood Monitor gauges
# ---------------------------------------------------------------------------

_CFM_URL = "https://chennaifloodmonitor.tn.gov.in"


def _fetch_cfm_gauges() -> list[dict]:
    """Scrape Chennai Flood Monitor for ARG/AWS readings.

    The site may not expose a machine-readable API; we try JSON endpoints
    discovered via probe_sources.py. Falls back to empty list.
    """
    candidates = [
        f"{_CFM_URL}/api/stations",
        f"{_CFM_URL}/api/rain/latest",
        f"{_CFM_URL}/data/stations.json",
    ]
    for url in candidates:
        try:
            raw = _get_json(url, timeout=10)
            if isinstance(raw, list) and raw:
                return _normalise_cfm(raw)
            if isinstance(raw, dict) and "stations" in raw:
                return _normalise_cfm(raw["stations"])
        except Exception:
            continue
    return []


def _normalise_cfm(raw: list) -> list[dict]:
    out = []
    for s in raw:
        try:
            out.append({
                "id": str(s.get("id", s.get("station_id", ""))),
                "name": s.get("name", s.get("station_name", "unknown")),
                "lat": float(s.get("lat", s.get("latitude", 0))),
                "lon": float(s.get("lon", s.get("longitude", 0))),
                "rain_mm": float(s.get("rain", s.get("rainfall", s.get("value", 0))) or 0),
                "period": s.get("period", "1h"),
                "ts": int(s.get("ts", s.get("timestamp", time.time())) or time.time()),
                "source": "cfm",
            })
        except Exception:
            continue
    return [s for s in out if s["lat"] and s["lon"]]


# ---------------------------------------------------------------------------
# KSNDMC gauges (Karnataka — ~1,300 stations, openly accessible)
# ---------------------------------------------------------------------------

# KSNDMC_API_URL is left empty until probe_sources.py confirms the working
# endpoint from an India VM.  Set via env var once known.
# Candidates: https://ksndmc.org/sdmc/GetRainfallData
#             https://ksndmc.org/api/rainfall/latest
_KSNDMC_API_URL = os.environ.get("KSNDMC_API_URL", "")

# Nilgiris / Coimbatore / Western Ghats border stations we care about.
# KSNDMC covers districts: Mysuru, Chamarajanagar, Hassan, Kodagu (Coorg).
# These border TN Rain's bounding box and fill the data gap at the Ghats edge.
_KSNDMC_DISTRICTS = {"Mysuru", "Chamarajanagar", "Hassan", "Kodagu", "Dakshina Kannada"}


def _fetch_ksndmc_gauges() -> list[dict]:
    """Fetch KSNDMC rain gauge readings for Karnataka border districts.

    Returns stations within or adjacent to the TN Rain bounding box.
    Endpoint URL is set via KSNDMC_API_URL env var once confirmed by probe.
    """
    if not _KSNDMC_API_URL:
        return []
    try:
        raw = _get_json(_KSNDMC_API_URL, timeout=15)
    except Exception as exc:
        log.warning("KSNDMC fetch failed: %s", exc)
        return []

    stations_raw: list = []
    if isinstance(raw, list):
        stations_raw = raw
    elif isinstance(raw, dict):
        for key in ("stations", "data", "results", "gauges"):
            if isinstance(raw.get(key), list):
                stations_raw = raw[key]
                break

    out = []
    for s in stations_raw:
        try:
            lat = float(s.get("lat", s.get("latitude", s.get("Latitude", 0))) or 0)
            lon = float(s.get("lon", s.get("longitude", s.get("Longitude", 0))) or 0)
            # Keep only stations near our bounding box (expand west to 74.5 for Kodagu)
            if not (LAT_MIN - 0.5 <= lat <= LAT_MAX + 1.0 and 74.5 <= lon <= LON_MAX + 0.5):
                continue
            out.append({
                "id":      "ksndmc_" + str(s.get("id", s.get("station_id", s.get("StationId", "")))),
                "name":    s.get("name", s.get("station_name", s.get("StationName", "unknown"))),
                "lat":     lat,
                "lon":     lon,
                "rain_mm": float(s.get("rain", s.get("rainfall", s.get("Rainfall", 0))) or 0),
                "period":  s.get("period", "1h"),
                "ts":      int(s.get("ts", s.get("timestamp", time.time())) or time.time()),
                "source":  "ksndmc",
            })
        except Exception:
            continue
    return out


def _update_gauges() -> None:
    while True:
        try:
            cfm = _fetch_cfm_gauges()
            ksndmc = _fetch_ksndmc_gauges()
            stations = cfm + ksndmc
            sources = "+".join(filter(None, [
                "cfm" if cfm else "",
                "ksndmc" if ksndmc else "",
            ])) or "none"
            with _lock:
                _gauge_cache.update(
                    ts=int(time.time()),
                    stations=stations,
                    source=sources,
                    error=None if stations else "no machine-readable endpoint found",
                )
            if stations:
                log.info("Gauges updated: %d stations (%s)", len(stations), sources)
            else:
                log.warning("No gauge data — CFM and KSNDMC endpoints not found")
        except Exception as exc:
            log.error("Gauge update failed: %s", exc)
            with _lock:
                _gauge_cache["error"] = str(exc)
        time.sleep(GAUGE_POLL_INTERVAL)


# ---------------------------------------------------------------------------
# CWC river gauges
# ---------------------------------------------------------------------------

_CWC_FFS = "https://ffs.india-water.gov.in"


def _fetch_cwc_rivers() -> list[dict]:
    """Fetch CWC flood forecasting stations in our bounding box."""
    candidates = [
        f"{_CWC_FFS}/api/stations",
        f"{_CWC_FFS}/api/waterlevel/latest",
        f"{_CWC_FFS}/ffsinfo/waterlevel",
    ]
    for url in candidates:
        try:
            raw = _get_json(url, timeout=15)
            stations = raw if isinstance(raw, list) else raw.get("stations", [])
            if stations:
                return _normalise_cwc(stations)
        except Exception:
            continue
    return []


def _normalise_cwc(raw: list) -> list[dict]:
    out = []
    for s in raw:
        try:
            lat = float(s.get("lat", s.get("latitude", 0)))
            lon = float(s.get("lon", s.get("longitude", 0)))
            # Keep only stations in our bounding box
            if not (LAT_MIN <= lat <= LAT_MAX and LON_MIN <= lon <= LON_MAX):
                continue
            out.append({
                "id": str(s.get("id", s.get("stationId", ""))),
                "name": s.get("name", s.get("stationName", "unknown")),
                "river": s.get("river", s.get("riverName", "")),
                "lat": lat,
                "lon": lon,
                "level_m": float(s.get("level", s.get("waterLevel", s.get("wl", 0))) or 0),
                "warning_m": float(s.get("warning_level", s.get("wl_warning", 0)) or 0),
                "danger_m": float(s.get("danger_level", s.get("wl_danger", 0)) or 0),
                "ts": int(s.get("ts", s.get("timestamp", time.time())) or time.time()),
                "source": "cwc",
            })
        except Exception:
            continue
    return out


def _update_rivers() -> None:
    while True:
        try:
            stations = _fetch_cwc_rivers()
            with _lock:
                _river_cache.update(
                    ts=int(time.time()),
                    stations=stations,
                    source="cwc" if stations else "none",
                    error=None if stations else "no machine-readable endpoint found",
                )
            if stations:
                log.info("Rivers updated: %d stations", len(stations))
        except Exception as exc:
            log.error("River update failed: %s", exc)
            with _lock:
                _river_cache["error"] = str(exc)
        time.sleep(RIVER_POLL_INTERVAL)


# ---------------------------------------------------------------------------
# RainViewer radar tile listing
# ---------------------------------------------------------------------------

_RV_API = "https://api.rainviewer.com/public/weather-maps.json"


def _update_rainviewer() -> None:
    while True:
        try:
            rv = _get_json(_RV_API, timeout=10)
            past = [
                {"ts": f["time"], "path": f["path"]}
                for f in rv.get("radar", {}).get("past", [])
            ]
            nowcast = [
                {"ts": f["time"], "path": f["path"]}
                for f in rv.get("radar", {}).get("nowcast", [])
            ]
            with _lock:
                _rainviewer_cache.update(ts=int(time.time()), past=past, nowcast=nowcast, error=None)
            log.info("RainViewer: %d past + %d nowcast frames", len(past), len(nowcast))
        except Exception as exc:
            log.error("RainViewer update failed: %s", exc)
            with _lock:
                _rainviewer_cache["error"] = str(exc)
        time.sleep(RAINVIEWER_POLL_INTERVAL)


# ---------------------------------------------------------------------------
# Archive
# ---------------------------------------------------------------------------


def _archive_rain(hours: list[int], data: np.ndarray) -> None:
    if not ARCHIVE_DIR:
        return
    try:
        ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
        # One file per UTC day
        from datetime import datetime

        days: dict[str, dict] = {}
        for i, ts in enumerate(hours):
            day = datetime.fromtimestamp(ts, tz=UTC).strftime("%Y%m%d")
            if day not in days:
                days[day] = {"idxs": [], "hours": []}
            days[day]["idxs"].append(i)
            days[day]["hours"].append(ts)

        for day, info in days.items():
            path = ARCHIVE_DIR / f"rain_{day}.npz"
            if path.exists():
                continue
            slice_data = data[info["idxs"]]
            np.savez_compressed(
                path,
                hours=np.array(info["hours"], dtype=np.int64),
                data=slice_data.astype(np.float32),
                lats=np.array(LATS, dtype=np.float32),
                lons=np.array(LONS, dtype=np.float32),
            )
        _enforce_archive_cap()
    except Exception as exc:
        log.warning("Archive write failed: %s", exc)


def _enforce_archive_cap() -> None:
    files = sorted(ARCHIVE_DIR.glob("rain_*.npz"))
    total = sum(f.stat().st_size for f in files)
    cap = int(ARCHIVE_CAP_GB * 1024**3)
    while total > cap and files:
        f = files.pop(0)
        total -= f.stat().st_size
        f.unlink()
        log.info("Archive: removed %s", f.name)


# ---------------------------------------------------------------------------
# Response helpers
# ---------------------------------------------------------------------------


def _pack_grid(data: np.ndarray) -> str:
    """Pack float32 ndarray to base64 (little-endian)."""
    return base64.b64encode(data.astype("<f4").tobytes()).decode()


def _rain_response() -> bytes:
    with _lock:
        rc = dict(_rain_cache)
    if rc["data"] is None:
        return json.dumps({"error": rc.get("error", "not ready")}).encode()
    payload = {
        "ts": rc["ts"],
        "source": rc["source"],
        "bbox": [LAT_MIN, LON_MIN, LAT_MAX, LON_MAX],
        "nlat": NLAT,
        "nlon": NLON,
        "dlat": GRID_RES,
        "dlon": GRID_RES,
        "lat0": LAT_MIN,
        "lon0": LON_MIN,
        "hours": rc["hours"],
        "shape": list(rc["data"].shape),
        "data": _pack_grid(rc["data"]),
    }
    return gzip.compress(json.dumps(payload).encode(), compresslevel=6)


def _forecast_response() -> bytes:
    with _lock:
        fc = dict(_forecast_cache)
    if fc["data"] is None:
        return json.dumps({"error": fc.get("error", "not ready")}).encode()
    payload = {
        "ts": fc["ts"],
        "source": fc["source"],
        "bbox": [LAT_MIN, LON_MIN, LAT_MAX, LON_MAX],
        "nlat": NLAT,
        "nlon": NLON,
        "dlat": GRID_RES,
        "dlon": GRID_RES,
        "lat0": LAT_MIN,
        "lon0": LON_MIN,
        "hours": fc["hours"],
        "shape": list(fc["data"].shape),
        "data": _pack_grid(fc["data"]),
        "is_forecast": True,
    }
    return gzip.compress(json.dumps(payload).encode(), compresslevel=6)


def _status_response() -> bytes:
    now = int(time.time())
    with _lock:
        feeds = {
            "rain": {
                "last_update": _rain_cache["ts"],
                "age_s": now - _rain_cache["ts"],
                "source": _rain_cache["source"],
                "ok": _rain_cache["error"] is None and _rain_cache["data"] is not None,
                "error": _rain_cache["error"],
            },
            "forecast": {
                "last_update": _forecast_cache["ts"],
                "age_s": now - _forecast_cache["ts"],
                "source": _forecast_cache["source"],
                "ok": _forecast_cache["error"] is None and _forecast_cache["data"] is not None,
                "error": _forecast_cache["error"],
            },
            "gauges": {
                "last_update": _gauge_cache["ts"],
                "age_s": now - _gauge_cache["ts"],
                "source": _gauge_cache["source"],
                "count": len(_gauge_cache["stations"]),
                "ok": _gauge_cache["error"] is None,
                "error": _gauge_cache["error"],
            },
            "rivers": {
                "last_update": _river_cache["ts"],
                "age_s": now - _river_cache["ts"],
                "source": _river_cache["source"],
                "count": len(_river_cache["stations"]),
                "ok": _river_cache["error"] is None,
                "error": _river_cache["error"],
            },
            "rainviewer": {
                "last_update": _rainviewer_cache["ts"],
                "age_s": now - _rainviewer_cache["ts"],
                "frames": len(_rainviewer_cache["past"]) + len(_rainviewer_cache["nowcast"]),
                "ok": _rainviewer_cache["error"] is None,
                "error": _rainviewer_cache["error"],
            },
        }
    return json.dumps({"ts": now, "feeds": feeds}).encode()


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------

_CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, OPTIONS",
    "Access-Control-Max-Age": "86400",
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: D401
        log.debug(fmt, *args)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        for k, v in _CORS_HEADERS.items():
            self.send_header(k, v)
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0].rstrip("/")

        if path == "/api/rain":
            body = _rain_response()
            ct = "application/json"
            enc = "gzip" if body[:2] == b"\x1f\x8b" else None
            self._send(200, ct, body, encoding=enc)

        elif path == "/api/forecast":
            body = _forecast_response()
            ct = "application/json"
            enc = "gzip" if body[:2] == b"\x1f\x8b" else None
            self._send(200, ct, body, encoding=enc)

        elif path == "/api/gauges":
            with _lock:
                body = json.dumps({
                    "ts": _gauge_cache["ts"],
                    "stations": _gauge_cache["stations"],
                    "source": _gauge_cache["source"],
                    "error": _gauge_cache["error"],
                }).encode()
            self._send(200, "application/json", gzip.compress(body), encoding="gzip")

        elif path == "/api/rivers":
            with _lock:
                body = json.dumps({
                    "ts": _river_cache["ts"],
                    "stations": _river_cache["stations"],
                    "source": _river_cache["source"],
                    "error": _river_cache["error"],
                }).encode()
            self._send(200, "application/json", gzip.compress(body), encoding="gzip")

        elif path == "/api/rainviewer":
            with _lock:
                body = json.dumps(_rainviewer_cache).encode()
            self._send(200, "application/json", gzip.compress(body), encoding="gzip")

        elif path == "/api/status":
            self._send(200, "application/json", _status_response())

        else:
            self._send(404, "text/plain", b"Not Found")

    def _send(
        self,
        code: int,
        content_type: str,
        body: bytes,
        encoding: str | None = None,
    ) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if encoding:
            self.send_header("Content-Encoding", encoding)
        # ETag from first 8 bytes of sha256
        etag = hashlib.sha256(body[:256]).hexdigest()[:16]
        self.send_header("ETag", f'"{etag}"')
        for k, v in _CORS_HEADERS.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _start_poller(fn: Any, name: str) -> None:
    t = threading.Thread(target=fn, name=name, daemon=True)
    t.start()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    log.info(
        "TN Rain server — grid %dx%d (%.2f°), bbox %.1f-%.1fN %.1f-%.1fE",
        NLAT, NLON, GRID_RES,
        LAT_MIN, LAT_MAX, LON_MIN, LON_MAX,
    )

    _start_poller(_update_rain, "rain-poller")
    _start_poller(_update_gauges, "gauge-poller")
    _start_poller(_update_rivers, "river-poller")
    _start_poller(_update_rainviewer, "rainviewer-poller")

    httpd = HTTPServer(("", PORT), Handler)
    log.info("Listening on http://0.0.0.0:%d", PORT)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log.info("Shutting down")


if __name__ == "__main__":
    main()
