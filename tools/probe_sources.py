#!/usr/bin/env python3
"""Probe all TN Rain data sources for reachability, format, and latency.

Run from a machine in India AND from a US/EU cloud VM to check geo-blocking.
Results are written to docs/SOURCES.md.

Usage:
    python3 tools/probe_sources.py [--out docs/SOURCES.md]
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

USER_AGENT = "TN Rain probe/0.1 (+https://github.com/hsubbiyan-lab/tnrain)"

# ---------------------------------------------------------------------------
# Probe data model
# ---------------------------------------------------------------------------


@dataclass
class ProbeResult:
    name: str
    url: str
    ok: bool = False
    status: int = 0
    latency_ms: float = 0.0
    content_type: str = ""
    body_len: int = 0
    error: str = ""
    notes: str = ""
    sample: str = ""       # first 200 chars of body for format inspection


# ---------------------------------------------------------------------------
# HTTP helper
# ---------------------------------------------------------------------------


def probe_url(url: str, timeout: int = 15, method: str = "GET") -> ProbeResult:
    r = ProbeResult(name="", url=url)
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": USER_AGENT},
            method=method,
        )
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(4096)
            r.latency_ms = (time.perf_counter() - t0) * 1000
            r.status = resp.status
            r.ok = 200 <= resp.status < 400
            r.content_type = resp.headers.get("Content-Type", "")
            r.body_len = len(body)
            r.sample = body[:200].decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        r.status = exc.code
        r.error = str(exc)
    except urllib.error.URLError as exc:
        r.error = str(exc)
    except TimeoutError:
        r.error = f"timeout ({timeout}s)"
    except Exception as exc:
        r.error = str(exc)
    return r


# ---------------------------------------------------------------------------
# Individual source probes
# ---------------------------------------------------------------------------


def probe_openmeteo() -> list[ProbeResult]:
    """Open-Meteo — forecast + hourly rain for single point (Chennai)."""
    results = []

    # Single point forecast
    url = (
        "https://api.open-meteo.com/v1/forecast"
        "?latitude=13.0827&longitude=80.2707"
        "&hourly=precipitation&past_days=1&forecast_days=1"
        "&timezone=UTC&timeformat=unixtime"
    )
    r = probe_url(url)
    r.name = "Open-Meteo single-point"
    if r.ok:
        r.notes = "Free, no key, hourly precipitation, UTC times"
    results.append(r)

    # Multi-point: 3 points at once
    url2 = (
        "https://api.open-meteo.com/v1/forecast"
        "?latitude=13.0,11.0,9.0&longitude=80.2,78.0,77.0"
        "&hourly=precipitation&past_days=0&forecast_days=1"
        "&timezone=UTC&timeformat=unixtime"
    )
    r2 = probe_url(url2)
    r2.name = "Open-Meteo multi-point (3 locs)"
    r2.notes = "Test multiple lat/lon as comma-separated arrays"
    results.append(r2)

    return results


def probe_imerg() -> list[ProbeResult]:
    """NASA GPM IMERG — NRT early run, requires EarthData auth."""
    results = []

    # GES DISC listing (should return 403 or 401 without auth)
    url = (
        "https://gpm1.gesdisc.eosdis.nasa.gov"
        "/data/GPM_L3/GPM_3IMERGHH.07/2024/001/"
    )
    r = probe_url(url)
    r.name = "NASA GESDISC IMERG listing"
    r.notes = "Expect 302→auth or 401 without EarthData cookie. Register at urs.earthdata.nasa.gov"
    results.append(r)

    # JAXA GSMaP (potential fallback)
    url2 = "https://sharaku.eorc.jaxa.jp/GSMaP/index.htm"
    r2 = probe_url(url2)
    r2.name = "JAXA GSMaP (fallback candidate)"
    r2.notes = "Check if hourly 0.1° Asia data is freely accessible"
    results.append(r2)

    return results


def probe_rainviewer() -> list[ProbeResult]:
    """RainViewer — weather-maps API for frame list."""
    results = []

    url = "https://api.rainviewer.com/public/weather-maps.json"
    r = probe_url(url)
    r.name = "RainViewer weather-maps API"
    if r.ok:
        try:
            d = json.loads(r.sample)
            past = d.get("radar", {}).get("past", [])
            r.notes = f"OK — {len(past)} past frames found"
        except Exception:
            r.notes = "OK — could not parse sample"
    results.append(r)

    # Tile endpoint (one tile over Chennai region)
    tile_url = "https://tilecache.rainviewer.com/v2/radar/nowcast/256/7/90/55/4/1_1.png"
    rt = probe_url(tile_url)
    rt.name = "RainViewer radar tile (sample)"
    rt.notes = "Picture tile — no numerical data"
    results.append(rt)

    return results


def probe_cfm() -> list[ProbeResult]:
    """Chennai Flood Monitor — try known and guessed API endpoints."""
    base = "https://chennaifloodmonitor.tn.gov.in"
    candidates = [
        ("/",                           "Homepage"),
        ("/api/stations",               "API: stations list"),
        ("/api/rain/latest",            "API: latest rain"),
        ("/api/data/stations",          "API: data/stations"),
        ("/data/stations.json",         "Static: stations.json"),
        ("/api/gauge",                  "API: gauge"),
        ("/api/weather",                "API: weather"),
    ]
    results = []
    for path, label in candidates:
        r = probe_url(base + path)
        r.name = f"CFM {label}"
        r.notes = "Chennai Flood Monitor — 117 ARG, 30 AWS, 185 water recorders"
        results.append(r)
    return results


def probe_cwc() -> list[ProbeResult]:
    """CWC flood forecasting — ffs.india-water.gov.in and aff.india-water.gov.in."""
    results = []
    for base, label in [
        ("https://ffs.india-water.gov.in", "CWC FFS"),
        ("https://aff.india-water.gov.in", "CWC AFF"),
        ("https://cwc.gov.in",             "CWC main"),
    ]:
        for path in ["/", "/api/stations", "/api/waterlevel/latest", "/ffsinfo"]:
            r = probe_url(base + path)
            r.name = f"{label}: {path}"
            results.append(r)
    return results


def probe_india_wris() -> list[ProbeResult]:
    """India-WRIS — real-time water level telemetry."""
    results = []
    for url, label in [
        ("https://indiawris.gov.in/wris/",          "India-WRIS homepage"),
        ("https://indiawris.gov.in/wris/api/",       "India-WRIS API root"),
        ("https://cwis.gov.in/",                     "CWC CWIS"),
    ]:
        r = probe_url(url)
        r.name = label
        results.append(r)
    return results


def probe_imd() -> list[ProbeResult]:
    """IMD — various API and data endpoints."""
    results = []
    candidates = [
        ("https://mausam.imd.gov.in/",                      "IMD main"),
        ("https://dsp.imdpune.gov.in/",                     "IMD DSP (data portal)"),
        ("https://api.imd.gov.in/",                         "IMD API root"),
        ("https://api.imd.gov.in/public/api_reference.html","IMD public API reference (docs)"),
        # Confirmed endpoint paths from api_reference.html:
        # Registration via city.imd.gov.in/citywx/api_request.php (OTP form, no IP whitelist needed)
        ("https://api.imd.gov.in/api/v1/districtrainfall",  "IMD district rainfall (needs key)"),
        ("https://api.imd.gov.in/api/v1/staterainfall",     "IMD state rainfall (needs key)"),
        ("https://api.imd.gov.in/api/v1/state_district_rainfall_forecast",
                                                            "IMD 5-day state/district forecast (needs key)"),
        ("https://city.imd.gov.in/",                        "IMD city weather"),
        ("https://mausam.imd.gov.in/chennai/",              "IMD Chennai"),
        ("https://tnsmart.rimes.int/",                      "TN-SMART RIMES"),
        # District-wise nowcast GIS (3-6h warnings, all districts incl. TN)
        # The PHP page loads a GIS map; look for AJAX/JSON endpoints behind it.
        ("https://mausam.imd.gov.in/responsive/districtWiseNowcastGIS.php",
                                                            "IMD district nowcast GIS page"),
        ("https://mausam.imd.gov.in/responsive/json/district_nowcast.json",
                                                            "IMD district nowcast JSON (candidate)"),
        ("https://mausam.imd.gov.in/responsive/json/nowcast_district.json",
                                                            "IMD nowcast district JSON (candidate)"),
        ("https://mausam.imd.gov.in/responsive/api/districtWiseNowcast",
                                                            "IMD nowcast API (candidate)"),
        ("https://mausam.imd.gov.in/responsive/json/dist_warnlist_state.json",
                                                            "IMD district warn list JSON (candidate)"),
        # RSMC New Delhi — WMO cyclone centre for North Indian Ocean
        # Issues track/intensity advisories every 3h for Bay of Bengal cyclones.
        # Most TN cyclones (Nivar, Michaung, Jawad …) are tracked here.
        # Advisories are HTML/PDF; check for any machine-readable track endpoint.
        ("https://rsmcnewdelhi.imd.gov.in/",
                                                            "RSMC New Delhi main"),
        ("https://rsmcnewdelhi.imd.gov.in/images/bulletin/",
                                                            "RSMC bulletin directory"),
        ("https://rsmcnewdelhi.imd.gov.in/report/cyclone/Northern-Indian-Ocean/",
                                                            "RSMC NIO cyclone reports"),
        # city.imd.gov.in — city weather service (Chennai, Coimbatore, Madurai …)
        # Loads observed rainfall + 7-day forecast for hundreds of Indian cities.
        # Responsive portal often serves a single all-cities JSON without a key.
        ("https://city.imd.gov.in/citywx/responsive/",
                                                            "IMD city weather portal"),
        ("https://city.imd.gov.in/citywx/responsive/json/cityweather_all_in.json",
                                                            "IMD city weather all-India JSON (candidate)"),
        ("https://city.imd.gov.in/citywx/responsive/json/today_all.json",
                                                            "IMD city today all JSON (candidate)"),
        ("https://city.imd.gov.in/citywx/responsive/api/cityweather",
                                                            "IMD city weather API (candidate)"),
        ("https://city.imd.gov.in/citywx/responsive/json/citywx_all.json",
                                                            "IMD citywx all JSON (candidate)"),
    ]
    for url, label in candidates:
        r = probe_url(url)
        r.name = label
        results.append(r)
    return results


def probe_ksdma() -> list[ProbeResult]:
    """KSDMA — Kerala State Disaster Management Authority AWS."""
    results = []
    for url, label in [
        ("https://sdma.kerala.gov.in/",             "KSDMA main"),
        ("https://rain.kerala.gov.in/",             "Kerala Rain"),
        ("https://www.ksdmaonline.in/",             "KSDMA online"),
    ]:
        r = probe_url(url)
        r.name = label
        r.notes = "51 new AWS (2026), near-real-time, public access unknown"
        results.append(r)
    return results


def probe_ksndmc() -> list[ProbeResult]:
    """KSNDMC — Karnataka State Natural Disaster Monitoring Centre.

    Operates ~1,300 automatic rain gauges across Karnataka.  The portal is
    openly accessible (no login wall reported by researchers), but exact JSON
    API paths are undocumented.  Try a wide range of candidates so the India
    probe reveals the working path.
    """
    base = "https://ksndmc.org"
    base_www = "https://www.ksndmc.org"
    candidates = [
        (base + "/",                                    "KSNDMC homepage"),
        (base + "/sdmc/",                               "KSNDMC /sdmc/ portal"),
        (base + "/sdmc/rainfall_monitoring.aspx",       "KSNDMC rainfall monitoring page"),
        (base + "/sdmc/GetRainfallData",                "KSNDMC GetRainfallData (ASPX handler)"),
        (base + "/sdmc/GetStationData",                 "KSNDMC GetStationData"),
        (base + "/rainfall/",                           "KSNDMC /rainfall/"),
        (base + "/api/",                                "KSNDMC /api/ root"),
        (base + "/api/rainfall",                        "KSNDMC /api/rainfall"),
        (base + "/api/rainfall/latest",                 "KSNDMC /api/rainfall/latest"),
        (base + "/api/stations",                        "KSNDMC /api/stations"),
        (base + "/api/realtime",                        "KSNDMC /api/realtime"),
        (base_www + "/",                                "KSNDMC www homepage"),
        (base_www + "/sdmc/GetRainfallData",            "KSNDMC www GetRainfallData"),
        # KSNDMC sometimes exposes data via NRSC/Bhuvan integration
        ("https://bhuvan-app3.nrsc.gov.in/ksndmc/api/rainfall", "Bhuvan/KSNDMC rainfall"),
    ]
    results = []
    for url, label in candidates:
        r = probe_url(url)
        r.name = label
        r.notes = "KSNDMC: ~1300 gauges, Karnataka; look for JSON with station_id/rainfall_mm fields"
        results.append(r)
    return results


def probe_aqi() -> list[ProbeResult]:
    """AQI sources for Tamil Nadu — CPCB, TNPCB, OpenAQ, data.gov.in.

    TN has ~34 CAAQM stations operated by TNPCB; data is forwarded to CPCB.
    National count: ~562 CAAQMS, 468 operational (CSE May 2025).
    """
    results = []

    # ── CPCB Sameer dashboard (app.cpcbccr.com) ──────────────────────────────
    # Official UI: https://app.cpcbccr.com/AQI
    # 2022 reverse-engineered POST: /aqi_dashboard/aqi_all_Parameters
    # Try a GET first to confirm reachability; real data needs POST + base64 token.
    for url, label in [
        ("https://app.cpcbccr.com/AQI",                             "CPCB Sameer dashboard (UI)"),
        ("https://app.cpcbccr.com/aqi_dashboard/aqi_all_Parameters","CPCB aqi_all_Parameters (unofficial POST)"),
    ]:
        r = probe_url(url)
        r.name = label
        r.notes = (
            "CPCB/Sameer: ~468 CAAQM stations national; 34 in TN. "
            "No official JSON API; unofficial POST endpoint from 2022 — confirm still live."
        )
        results.append(r)

    # ── data.gov.in real-time AQI (needs free API key) ───────────────────────
    # Resource: "Real time Air Quality Index from various locations"
    # Resource ID: 3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69
    # Key: register at https://data.gov.in/user/register
    for url, label in [
        ("https://api.data.gov.in/resource/3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69/api?api-key=test&format=json&limit=5",
         "data.gov.in real-time AQI (needs key)"),
        ("https://data.gov.in/resource/real-time-air-quality-index-various-locations",
         "data.gov.in AQI resource page"),
    ]:
        r = probe_url(url)
        r.name = label
        r.notes = "Official CPCB data via data.gov.in; free API key required (register at data.gov.in)"
        results.append(r)

    # ── OpenAQ v3 ─────────────────────────────────────────────────────────────
    # Free API key from https://openaq.org/register
    # /v3/locations with coordinates filter for TN bounding box centre
    # (lat 10.8 lon 78.0 radius 400 km covers most of TN)
    for url, label in [
        ("https://api.openaq.org/v3/locations?coordinates=10.8,78.0&radius=400000&limit=100",
         "OpenAQ v3 locations (TN bbox, no key)"),
        ("https://api.openaq.org/v3/locations?country_id=IN&limit=10",
         "OpenAQ v3 locations India (no key)"),
    ]:
        r = probe_url(url)
        r.name = label
        r.notes = (
            "OpenAQ v3: free key at openaq.org; pulls CPCB data. "
            "No-key requests may work for listing but are rate-limited."
        )
        results.append(r)

    # ── TNPCB AQI pages ───────────────────────────────────────────────────────
    for url, label in [
        ("https://tnpcb.gov.in/aqi.php",        "TNPCB AQI page (HTML)"),
        ("https://tnpcb.gov.in/aqi_caaqms.php", "TNPCB CAAQMS AQI page (HTML)"),
        ("https://tnpcb.gov.in/airquality.php", "TNPCB air quality page"),
    ]:
        r = probe_url(url)
        r.name = label
        r.notes = "TNPCB: 34 CAAQM stations; data pushed to CPCB and received back via CPCB API. HTML scrape only."
        results.append(r)

    # ── WAQI / AQICN (third-party aggregator) ────────────────────────────────
    # Token-based API; covers some Indian CPCB stations.
    # https://aqicn.org/data-platform/api/ — test endpoint (no key)
    r = probe_url("https://api.waqi.info/feed/geo:13.08;80.27/?token=demo")
    r.name = "WAQI/AQICN (demo token, Chennai)"
    r.notes = "WAQI aggregates CPCB; demo token is throttled. Full token from aqicn.org/data-platform/api/"
    results.append(r)

    return results


def probe_openfreemap() -> list[ProbeResult]:
    """OpenFreeMap — basemap tiles."""
    results = []
    r = probe_url("https://tiles.openfreemap.org/styles/dark")
    r.name = "OpenFreeMap style (dark)"
    r.notes = "Free basemap, no key needed"
    results.append(r)
    return results


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------


def status_emoji(r: ProbeResult) -> str:
    if r.ok:
        return "✅"
    if r.status in (401, 403):
        return "🔒"
    if r.status >= 400:
        return f"❌ {r.status}"
    return "❌"


def format_latency(ms: float) -> str:
    if ms == 0:
        return "—"
    if ms < 1000:
        return f"{ms:.0f} ms"
    return f"{ms/1000:.1f} s"


def render_md(results: list[ProbeResult], meta: dict) -> str:
    lines = [
        "# TN Rain — Data Source Probe Results",
        "",
        f"Probed: {meta['ts']}  |  Host: {meta['hostname']}  |  IP: {meta['ip']}",
        "",
        "> Run this probe from an India-region server AND a US server to check geo-blocking.",
        "> Indian government sites may block non-Indian addresses.",
        "",
    ]

    sections: dict[str, list[ProbeResult]] = {}
    for r in results:
        sec = r.name.split(" ")[0] if " " in r.name else r.name
        # Group by first word
        for key in ["Open-Meteo", "NASA", "JAXA", "RainViewer", "CFM", "CWC", "India-WRIS",
                    "IMD", "KSDMA", "KSNDMC", "Kerala", "Bhuvan", "TN-SMART",
                    "CPCB", "TNPCB", "OpenAQ", "data.gov.in", "WAQI",
                    "OpenFreeMap"]:
            if r.name.startswith(key) or r.name.startswith("CFM") or key in r.name:
                sec = key
                break
        sections.setdefault(sec, []).append(r)

    for sec, rs in sections.items():
        lines += [f"## {sec}", ""]
        lines += ["| Source | Status | Latency | Notes |", "|--------|--------|---------|-------|"]
        for r in rs:
            status = status_emoji(r)
            lat    = format_latency(r.latency_ms)
            notes  = (r.notes or r.error or "")[:120]
            lines.append(f"| {r.name} | {status} | {lat} | {notes} |")
        lines.append("")

    # Summary
    ok  = sum(1 for r in results if r.ok)
    total = len(results)
    lines += [
        "## Summary",
        "",
        f"- {ok}/{total} endpoints reachable",
        "- See server.py for feed implementation status",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="docs/SOURCES.md", help="Output markdown file")
    ap.add_argument("--json", default="", help="Also write JSON results here")
    args = ap.parse_args()

    print("TN Rain source probe")
    print("=" * 60)

    all_results: list[ProbeResult] = []

    probers = [
        ("Open-Meteo",    probe_openmeteo),
        ("NASA IMERG",    probe_imerg),
        ("RainViewer",    probe_rainviewer),
        ("Chennai Flood Monitor", probe_cfm),
        ("CWC",           probe_cwc),
        ("India-WRIS",    probe_india_wris),
        ("IMD",           probe_imd),
        ("KSDMA",         probe_ksdma),
        ("KSNDMC",        probe_ksndmc),
        ("AQI",           probe_aqi),
        ("OpenFreeMap",   probe_openfreemap),
    ]

    for section, fn in probers:
        print(f"\n── {section} ──")
        try:
            results = fn()
            for r in results:
                icon = "✓" if r.ok else ("🔒" if r.status in (401, 403) else "✗")
                print(f"  {icon:3s} {r.name:50s} {r.status or '':>5}  {format_latency(r.latency_ms):>8}")
                if r.error and not r.ok:
                    print(f"       {r.error[:80]}")
            all_results.extend(results)
        except Exception as exc:
            print(f"  ERROR: {exc}")

    # Gather metadata
    try:
        ip = urllib.request.urlopen("https://api.ipify.org", timeout=5).read().decode()
    except Exception:
        ip = "unknown"

    meta = {
        "ts":       datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "hostname": socket.gethostname(),
        "ip":       ip,
    }

    # Write markdown
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    md = render_md(all_results, meta)
    out.write_text(md)
    print(f"\n✓ Written: {out}")

    # Write JSON
    if args.json:
        jout = Path(args.json)
        jout.write_text(json.dumps([
            dict(vars(r).items()) for r in all_results
        ], indent=2))
        print(f"✓ Written: {jout}")

    ok  = sum(1 for r in all_results if r.ok)
    total = len(all_results)
    print(f"\n{ok}/{total} endpoints reachable")
    sys.exit(0 if ok > 0 else 1)


if __name__ == "__main__":
    main()
