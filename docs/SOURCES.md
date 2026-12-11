# TN Rain — Data Source Probe Results

> Run this probe from an India-region server AND a US server to check geo-blocking.
> Indian government sites may block non-Indian addresses.

## India VM probe — 2026-12-11 (Prem)

Probed from an India-region VM. Cloud container probe (2026-12-01) failed for all
sources due to outbound proxy restrictions — results below are from India.

| Source | Status from India | Notes |
|--------|------------------|-------|
| Open-Meteo (forecast grid) | ✅ | Works globally, no key |
| IMD (all API v1 endpoints) | ✅ | Requires India-hosted server; registration needed |
| Chennai Flood Monitor (CFM) | ❌ | Site unreachable or no machine-readable API |
| CWC (FFS / AFF) | ❌ | All CWC data addresses failed |
| India-WRIS | ❌ | Failed |
| TN-SMART (RIMES) | ❌ | Failed |

**Key decision from probe:** Server must be India-hosted for IMD data.
**First live feed:** Open-Meteo (no key, no geo-block).

---

## Open-Meteo

| Source | Status | Latency | Notes |
|--------|--------|---------|-------|
| Open-Meteo single-point | ✅ (India) | — | Works from India VM |
| Open-Meteo multi-point (3 locs) | ✅ (India) | — | Comma-separated lat/lon arrays |

## NASA

| Source | Status | Latency | Notes |
|--------|--------|---------|-------|
| NASA GESDISC IMERG listing | ❌ | — | Expect 302→auth or 401 without EarthData cookie. Register at urs.earthdata.nasa.gov |

## JAXA

| Source | Status | Latency | Notes |
|--------|--------|---------|-------|
| JAXA GSMaP (fallback candidate) | ❌ | — | Check if hourly 0.1° Asia data is freely accessible |

## RainViewer

| Source | Status | Latency | Notes |
|--------|--------|---------|-------|
| RainViewer weather-maps API | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| RainViewer radar tile (sample) | ❌ | — | Picture tile — no numerical data |

## CWC

India VM result: ❌ All CWC data addresses (FFS, AFF, CWIS) failed. No machine-readable river-level data available. Deferred to V2.

| Source | Status | Latency | Notes |
|--------|--------|---------|-------|
| CWC FFS / AFF / CWIS | ❌ | — | Failed from India VM; no machine-readable API confirmed |

## India-WRIS

India VM result: ❌ Failed. No machine-readable API confirmed. Deferred to V2.

| Source | Status | Latency | Notes |
|--------|--------|---------|-------|
| India-WRIS homepage / API root | ❌ | — | Failed from India VM |

## IMD

India VM result: ✅ Works. Requires India-hosted server and registered API key.
Self-service registration at `city.imd.gov.in/citywx/api_request.php` (OTP form).

| Source | Status | Latency | Notes |
|--------|--------|---------|-------|
| IMD API v1: /api/v1/districtrainfall | ✅ (India, with key) | — | Per-district rainfall; needs API key from OTP registration |
| IMD API v1: /api/v1/staterainfall | ✅ (India, with key) | — | State-level totals |
| IMD API v1: /api/v1/state_district_rainfall_forecast | ✅ (India, with key) | — | District forecast |
| IMD district nowcast GIS | 🔍 unverified | — | mausam.imd.gov.in/responsive/districtWiseNowcastGIS.php; probe from India needed |
| IMD city weather JSON | 🔍 unverified | — | city.imd.gov.in/citywx/responsive/; probe from India needed |

## TN-SMART

India VM result: ❌ Failed. Daily PDFs only, not machine-readable. Deferred.

| Source | Status | Latency | Notes |
|--------|--------|---------|-------|
| TN-SMART RIMES | ❌ | — | Failed from India VM; daily PDF bulletins only |

## KSDMA

| Source | Status | Latency | Notes |
|--------|--------|---------|-------|
| KSDMA main | ❌ | — | 51 new AWS (2026), near-real-time, public access unknown |
| KSDMA online | ❌ | — | 51 new AWS (2026), near-real-time, public access unknown |

## Kerala

| Source | Status | Latency | Notes |
|--------|--------|---------|-------|
| Kerala Rain | ❌ | — | 51 new AWS (2026), near-real-time, public access unknown |

## OpenFreeMap

| Source | Status | Latency | Notes |
|--------|--------|---------|-------|
| OpenFreeMap style (dark) | ❌ | — | Free basemap, no key needed |

## AQI sources

Researched 2026-12-11. Tamil Nadu has ~34 CAAQM stations operated by TNPCB;
data is forwarded to CPCB and received back via the CPCB API. National count:
~562 CAAQMS, ~468 operational (CSE May 2025).

| Source | URL | Key needed | Notes |
|--------|-----|-----------|-------|
| CPCB Sameer dashboard (UI) | `app.cpcbccr.com/AQI` | No | HTML only; no official JSON API documented |
| CPCB aqi_all_Parameters | `app.cpcbccr.com/aqi_dashboard/aqi_all_Parameters` | No (unofficial) | Reverse-engineered POST from 2022; unconfirmed alive in 2025. Needs probe from India. |
| data.gov.in real-time AQI | `api.data.gov.in/resource/3b01bcb8-…/api` | Yes (free) | Official CPCB data; register at data.gov.in. Hourly, national, with state filter. |
| OpenAQ v3 | `api.openaq.org/v3/locations` | Yes (free) | Pulls CPCB data; `/v3/locations?coordinates=10.8,78.0&radius=400000` for TN. Register at openaq.org. |
| TNPCB AQI pages | `tnpcb.gov.in/aqi.php`, `/aqi_caaqms.php` | No | HTML pages; no machine-readable API found. 34 stations in TN. |
| WAQI/AQICN | `api.waqi.info` | Yes (free) | Third-party aggregator; covers some CPCB stations. `api.waqi.info/feed/geo:{lat};{lon}/?token=…` |

**Probe candidates added** to `tools/probe_sources.py` as `probe_aqi()` — run from India VM to confirm reachability.

**Recommended path for V1 AQI:**
1. Register at data.gov.in → get key → probe `api.data.gov.in` for TN stations
2. If that works, add `TNRAIN_DATAGOV_KEY` env var and ingest hourly
3. Fallback: OpenAQ v3 (also needs free key but stable REST API)

AQI is a **V2 feature** — not in V1 scope, which covers rain/flood only.

---

## Summary (India VM — 2026-12-11)

| Source | India result | V1 plan |
|--------|-------------|---------|
| Open-Meteo forecast | ✅ | **Live** — district aggregation built |
| IMD API v1 | ✅ (with key) | Register, then integrate |
| Chennai Flood Monitor | ❌ | Drop from V1; watch for public API |
| CWC river levels | ❌ | Drop from V1; deferred to V2 |
| India-WRIS | ❌ | Drop from V1; deferred to V2 |
| TN-SMART | ❌ | Drop from V1 (PDFs only) |
| NASA IMERG | ⏳ | Needs EarthData registration (US-hosted ok) |
| KSNDMC gauges | 🔍 | Probe endpoint from India; code ready |
| RainViewer radar | 🔍 | Tile overlay only; check terms |
| AQI (CPCB / OpenAQ) | 🔍 | Probe from India; V2 feature |

**Current live feed:** Open-Meteo district aggregation at `/api/districts` (no key, no geo-block).
