"""Tests for server.py — grid math, packing, HTTP handler."""

from __future__ import annotations

import base64
import gzip
import json
import sys
import threading
import time
import unittest
import urllib.request
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import server


class TestGrid(unittest.TestCase):
    def test_grid_dimensions(self):
        assert server.NLAT > 0
        assert server.NLON > 0
        assert len(server.LATS) == server.NLAT
        assert len(server.LONS) == server.NLON

    def test_bbox(self):
        assert server.LATS[0] >= server.LAT_MIN - 0.01
        assert server.LATS[-1] <= server.LAT_MAX + 0.01
        assert server.LONS[0] >= server.LON_MIN - 0.01
        assert server.LONS[-1] <= server.LON_MAX + server.GRID_RES

    def test_grid_resolution(self):
        if server.NLAT > 1:
            diffs = [abs(server.LATS[i+1] - server.LATS[i]) for i in range(server.NLAT-1)]
            assert all(abs(d - server.GRID_RES) < 0.001 for d in diffs), diffs


class TestPackGrid(unittest.TestCase):
    def test_pack_roundtrip(self):
        arr = np.array([[1.5, 2.0], [0.0, 10.3]], dtype=np.float32)
        packed = server._pack_grid(arr)
        raw = base64.b64decode(packed)
        result = np.frombuffer(raw, dtype="<f4").reshape(arr.shape)
        np.testing.assert_allclose(result, arr, rtol=1e-5)

    def test_pack_zeros(self):
        arr = np.zeros((3, 4), dtype=np.float32)
        packed = server._pack_grid(arr)
        raw = base64.b64decode(packed)
        result = np.frombuffer(raw, dtype="<f4")
        assert (result == 0).all()


class TestNormaliseCfm(unittest.TestCase):
    def test_valid_stations(self):
        raw = [
            {"id": "S1", "name": "Adyar", "lat": 13.00, "lon": 80.25, "rain": 5.2, "period": "1h", "ts": 1700000000},
            {"station_id": "S2", "station_name": "T.Nagar", "latitude": 13.07, "longitude": 80.27, "rainfall": 0.0},
        ]
        result = server._normalise_cfm(raw)
        assert len(result) == 2
        assert result[0]["name"] == "Adyar"
        assert result[0]["rain_mm"] == 5.2
        assert result[1]["rain_mm"] == 0.0

    def test_missing_coords_filtered(self):
        raw = [{"id": "X", "name": "Bad", "lat": 0, "lon": 0, "rain": 1.0}]
        result = server._normalise_cfm(raw)
        assert result == []

    def test_malformed_ignored(self):
        raw = [{"name": "No coords"}, None, {}]
        result = server._normalise_cfm([r for r in raw if r])
        assert result == []


class TestNormaliseCwc(unittest.TestCase):
    def test_in_bbox(self):
        raw = [{
            "id": "R1", "name": "Mettur", "river": "Cauvery",
            "lat": 11.78, "lon": 77.80,
            "level": 65.5, "wl_warning": 60.0, "wl_danger": 70.0,
            "timestamp": 1700000000,
        }]
        result = server._normalise_cwc(raw)
        assert len(result) == 1
        assert result[0]["river"] == "Cauvery"
        assert result[0]["level_m"] == 65.5

    def test_outside_bbox_excluded(self):
        raw = [{
            "id": "R2", "name": "Faraway",
            "lat": 20.0, "lon": 70.0,  # outside TN bbox
            "level": 10.0,
        }]
        result = server._normalise_cwc(raw)
        assert result == []


class TestAqiCategory(unittest.TestCase):
    def test_boundaries(self):
        assert server._aqi_category(0.0)   == "good"
        assert server._aqi_category(12.0)  == "good"
        assert server._aqi_category(12.1)  == "moderate"
        assert server._aqi_category(35.4)  == "moderate"
        assert server._aqi_category(35.5)  == "usg"
        assert server._aqi_category(55.4)  == "usg"
        assert server._aqi_category(55.5)  == "unhealthy"
        assert server._aqi_category(150.4) == "unhealthy"
        assert server._aqi_category(150.5) == "very-unhealthy"
        assert server._aqi_category(300.0) == "very-unhealthy"

    def test_negative_treated_as_good(self):
        assert server._aqi_category(-1.0) == "good"


class TestStatusResponse(unittest.TestCase):
    def test_status_json(self):
        body = server._status_response()
        data = json.loads(body)
        assert "ts" in data
        assert "feeds" in data
        feeds = data["feeds"]
        for key in ("rain", "forecast", "gauges", "rivers", "rainviewer", "aqi"):
            assert key in feeds
            assert "ok" in feeds[key]
            assert "age_s" in feeds[key]


class TestHTTPHandler(unittest.TestCase):
    """Spin up the server on a random port and hit a few endpoints."""

    @classmethod
    def setUpClass(cls):
        cls.httpd = HTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def _get(self, path: str) -> tuple[int, bytes, dict]:
        url = f"http://127.0.0.1:{self.port}{path}"
        req = urllib.request.Request(url)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read(), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, b"", {}

    def test_status_ok(self):
        code, body, _ = self._get("/api/status")
        assert code == 200
        data = json.loads(body)
        assert "feeds" in data

    def test_rain_not_ready(self):
        code, body, headers = self._get("/api/rain")
        assert code == 200
        # May be gzipped
        if headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        data = json.loads(body)
        # Either has data or has an error message
        assert "data" in data or "error" in data

    def test_gauges_ok(self):
        code, body, headers = self._get("/api/gauges")
        assert code == 200
        if headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        data = json.loads(body)
        assert "stations" in data

    def test_rivers_ok(self):
        code, body, headers = self._get("/api/rivers")
        assert code == 200
        if headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        data = json.loads(body)
        assert "stations" in data

    def test_aqi_ok(self):
        code, body, headers = self._get("/api/aqi")
        assert code == 200
        if headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        data = json.loads(body)
        assert "stations" in data

    def test_404(self):
        code, _, _ = self._get("/api/doesnotexist")
        assert code == 404

    def test_cors_headers(self):
        code, _, headers = self._get("/api/status")
        assert "Access-Control-Allow-Origin" in headers
        assert headers["Access-Control-Allow-Origin"] == "*"


class TestOpenMeteoFetch(unittest.TestCase):
    """Mock Open-Meteo to verify grid assembly logic."""

    def _make_om_response(self, lats, lons, nhours=24):
        """Generate fake multi-location Open-Meteo response."""
        times = list(range(1700000000, 1700000000 + nhours * 3600, 3600))
        return [
            {
                "latitude": lat, "longitude": lon,
                "hourly": {
                    "time": times,
                    "precipitation": [float(i % 10) * 0.5 for i in range(nhours)],
                },
            }
            for lat, lon in zip(lats, lons, strict=True)
        ]

    @patch("server._get_json")
    def test_grid_assembly(self, mock_get):
        # Patch _get_json to return our fake response for every call
        # Build a minimal 2×2 grid override
        orig_lats = server.LATS
        orig_lons = server.LONS
        orig_nlat = server.NLAT
        orig_nlon = server.NLON

        try:
            # Temporarily shrink grid for speed
            server.LATS = [8.0, 8.25]
            server.LONS = [75.5, 75.75]
            server.NLAT = 2
            server.NLON = 2

            coords = [(lat, lon) for lat in server.LATS for lon in server.LONS]
            mock_get.return_value = self._make_om_response(
                [c[0] for c in coords], [c[1] for c in coords]
            )

            result = server._fetch_openmeteo_grid(past_days=0, forecast_days=1)

            assert len(result["hours"]) == 24
            assert result["data"].shape == (24, 2, 2)
            assert (result["data"] >= 0).all()
        finally:
            server.LATS = orig_lats
            server.LONS = orig_lons
            server.NLAT = orig_nlat
            server.NLON = orig_nlon


class TestKsndmcGauges(unittest.TestCase):
    """Unit tests for _fetch_ksndmc_gauges normalisation."""

    def test_returns_empty_when_no_url(self):
        orig = server._KSNDMC_API_URL
        try:
            server._KSNDMC_API_URL = ""
            result = server._fetch_ksndmc_gauges()
            assert result == []
        finally:
            server._KSNDMC_API_URL = orig

    @patch("server._get_json")
    def test_list_response_filtered_to_bbox(self, mock_get):
        mock_get.return_value = [
            # Inside expanded bbox (Kodagu)
            {"id": "1", "station_name": "Virajpet", "latitude": 12.1,
             "longitude": 75.8, "rainfall": 5.5, "timestamp": 1700000000},
            # Outside bbox entirely (North Karnataka)
            {"id": "2", "station_name": "Bidar", "latitude": 17.9,
             "longitude": 77.5, "rainfall": 1.0, "timestamp": 1700000000},
        ]
        orig = server._KSNDMC_API_URL
        try:
            server._KSNDMC_API_URL = "https://ksndmc.org/api/test"
            result = server._fetch_ksndmc_gauges()
            assert len(result) == 1
            assert result[0]["name"] == "Virajpet"
            assert result[0]["source"] == "ksndmc"
            assert result[0]["rain_mm"] == 5.5
        finally:
            server._KSNDMC_API_URL = orig

    @patch("server._get_json")
    def test_dict_response_unwrapped(self, mock_get):
        mock_get.return_value = {
            "stations": [
                {"id": "3", "name": "Madikeri", "lat": 12.4,
                 "lon": 75.7, "rain": 12.0, "ts": 1700000000},
            ]
        }
        orig = server._KSNDMC_API_URL
        try:
            server._KSNDMC_API_URL = "https://ksndmc.org/api/test"
            result = server._fetch_ksndmc_gauges()
            assert len(result) == 1
            assert result[0]["id"] == "ksndmc_3"
            assert result[0]["rain_mm"] == 12.0
        finally:
            server._KSNDMC_API_URL = orig

    @patch("server._get_json", side_effect=OSError("connection refused"))
    def test_network_error_returns_empty(self, _mock):
        orig = server._KSNDMC_API_URL
        try:
            server._KSNDMC_API_URL = "https://ksndmc.org/api/test"
            result = server._fetch_ksndmc_gauges()
            assert result == []
        finally:
            server._KSNDMC_API_URL = orig


class TestBuildDistrictData(unittest.TestCase):
    def _make_grid(self, nhours: int, value: float) -> np.ndarray:
        return np.full((nhours, server.NLAT, server.NLON), value, dtype=np.float32)

    def test_returns_one_entry_per_district(self):
        rain_hours = [1700000000 - i * 3600 for i in range(24, -1, -1)]
        fc_hours   = [1700000000 + i * 3600 for i in range(1, 49)]
        rain_data  = self._make_grid(len(rain_hours), 2.0)
        fc_data    = self._make_grid(len(fc_hours), 1.0)
        result = server._build_district_data(rain_hours, rain_data, fc_hours, fc_data)
        assert len(result) == len(server.TN_DISTRICTS)

    def test_rain_24h_sums_correctly(self):
        now = int(time.time())
        rain_hours = [now - (23 - i) * 3600 for i in range(24)]
        fc_hours   = [now + i * 3600 for i in range(1, 25)]
        rain_data  = self._make_grid(24, 1.5)   # 1.5 mm/h every hour
        fc_data    = self._make_grid(24, 0.5)
        result = server._build_district_data(rain_hours, rain_data, fc_hours, fc_data)
        d = next(r for r in result if r["id"] == "chennai")
        assert d["rain_24h"] == pytest.approx(24 * 1.5, rel=0.05)
        assert d["forecast_24h"] == pytest.approx(24 * 0.5, rel=0.05)

    def test_grid_indices_clamped(self):
        # Palakkad lon (76.65) is inside bbox — should not raise
        rain_hours = [1700000000]
        fc_hours   = [1700000100]
        rain_data  = self._make_grid(1, 0.0)
        fc_data    = self._make_grid(1, 0.0)
        result = server._build_district_data(rain_hours, rain_data, fc_hours, fc_data)
        palakkad = next(r for r in result if r["id"] == "palakkad")
        assert palakkad["rain_1h"] == 0.0

    def test_empty_hours_returns_zeros(self):
        result = server._build_district_data(
            [], np.zeros((0, server.NLAT, server.NLON), dtype=np.float32),
            [], np.zeros((0, server.NLAT, server.NLON), dtype=np.float32),
        )
        assert all(d["rain_1h"] == 0.0 and d["rain_24h"] == 0.0 for d in result)


if __name__ == "__main__":
    unittest.main()
