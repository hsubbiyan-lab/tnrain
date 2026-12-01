# TN Rain: live rain and flood map for Tamil Nadu, Western Ghats and Palakkad

Working name `tnrain`. Owner: Hem. This file is the project brief and handoff for Claude Code. Read it fully before writing code.

## Goal
A public, free, live map of rain and flooding across all of Tamil Nadu plus the Western Ghats and Palakkad (Kerala). Time slider from past days to short-term forecast, rain gauges, river levels, alerts. Same spirit as LA Rain.

Reference implementation to study first: https://github.com/pachterlab/larain (BSD-2-Clause). Read its README, `server.py`, `docs/`, `docs/config.js`, `deploy/`. Reuse is allowed. Keep their LICENSE notice and credit them in our README and About panel.

## Architecture to mirror
- Frontend: static site, plain JS + MapLibre GL, basemap = OpenStreetMap data via OpenFreeMap tiles. Rain field drawn into our own canvas so hover/click read real values. Served from GitHub Pages (`docs/`).
- Data server: small Python service that polls each feed on its own schedule, crops to our bounding box, packs grids compactly, serves gzipped JSON at `/api/*`, and exposes `/api/status` with per-feed health. Systemd service + Caddy, Cloudflare in front (immutable frames cached long, manifests cached ~15 s).
- Archive: keep full-precision ingested data on disk with a size cap, for later analysis.
- Shareable URLs (`?t=`, `#zoom/lat/lon`, units, theme), keyboard shortcuts, light/dark.

## The key difference from LA Rain
LA Rain's core is NOAA MRMS: a free 1 km radar rain-rate grid every 2 minutes. India has no public equivalent. IMD publishes radar as images, not data. So V1 uses coarser, slower satellite rain plus model forecasts, and treats gauges as the ground truth. Do not promise radar-grade nowcasting in V1.

## Proposed bounding box (confirm in first session)
Roughly lat 8.0 to 13.6 N, lon 75.5 to 80.4 E. Covers Tamil Nadu, Nilgiris/Coimbatore, Palakkad and the southern Western Ghats. Make the box a single config value.

## Data sources: status as of 2026-12-01
Verified means found in official docs or reliable reports. Unverified means must be probed in code before relying on it.

| Layer | Source | Status / notes |
|---|---|---|
| Rain field, past | NASA GPM IMERG Early (half-hourly, ~10 km, ~4 h latency); Late/Final for corrected totals | Verified to exist; open on AWS and via NASA PPS (registration for PPS GeoTIFF). NRT runs have had outages: build a fallback (candidate: JAXA GSMaP, unverified). |
| Radar overlay | RainViewer tiles (IMD-derived, ~5 min) | Picture tiles only, no values. Check their current API terms before shipping. |
| Forecast | Open-Meteo (GFS/ECMWF/ICON) | Free for non-commercial use, no key. 15-minute high-res data is North America only, so expect hourly here. Respect fair use; cache. |
| Rain gauges, Chennai | Chennai Flood Monitor (chennaifloodmonitor.tn.gov.in): 117 ARG, 30 AWS, 185 water-level recorders | Chennai basin only. Public API unverified; may need scraping. |
| Rain gauges, statewide | IMD AWS/ARG (data via dsp.imdpune.gov.in registration; IMD APIs need IP whitelisting via api.imd.gov.in / city.imd.gov.in); IMD Chennai daily bulletins (mausam.imd.gov.in/chennai/mcdata/*.pdf); TN-SMART (tnsmart.rimes.int, daily rainfall PDFs) | Bulletins and TN-SMART are daily PDFs, not live. Register for IMD API access early (needs a fixed server IP). |
| Gauges, Kerala | KSDMA (51 new AWS, 2026, near-real-time; public access unknown), IMD Kerala AWS/ARG, Kerala-WRIS | Probe for public endpoints. |
| River gauges | CWC flood forecasting (ffs.india-water.gov.in), 7-day advisory (aff.india-water.gov.in), India-WRIS live telemetry | Warning/danger/HFL levels available per site. Probe machine-readable access. Cauvery & Southern River Organisation (Coimbatore) covers Noyyal, Bhavani, Amaravathy sites. |
| Alerts | IMD district warnings (official API needs whitelisting); community endpoint on DataMeet is unofficial | Prefer official. |
| Dropped from LA Rain | CHP road incidents, FEMA flood zones, NIFC burn scars | No equivalent found. Possible later: Chennai traffic, India-WRIS flood layers. |

Radar facts for context: IMD operates three DWRs in Tamil Nadu (two at Chennai, one at Karaikal); a Coimbatore radar is proposed; Kochi (S-band) and Thiruvananthapuram (C-band) cover Kerala; a Wayanad X-band is under installation. Kochi's operational status has been reported inconsistently.

## Hotspot worth featuring
Nilgiris (Ooty): Avalanche, Upper Bhavani and neighbours get extreme rain and landslides. A rain-plus-landslide-risk view for the Western Ghats is the standout feature after V1.

## V1 scope (take what we can get)
1. Repo, CI, config, bounding box, basemap, time slider, units, theme.
2. IMERG ingestion: past 7 days into a gridded canvas layer, with "Total" and "Moment" modes.
3. Open-Meteo forecast layer (hourly, up to ~48 h), clearly labelled as model output.
4. RainViewer radar overlay.
5. Gauges: Chennai Flood Monitor if machine-readable; otherwise IMD/TN-SMART daily bulletins parsed into a daily-totals gauge layer, labelled "daily".
6. River levels from CWC where machine-readable.
7. `/api/status` and an in-app Sources panel showing each feed's last update and health.
8. Disclaimer: "Not for life-safety decisions. Follow official IMD / state warnings."

Later: IMD API integration, KSDMA data, landslide screening for the Ghats, nowcast if radar data becomes available, Tamil language UI, TV mode.

## First session tasks (in order)
1. Clone and read pachterlab/larain. Summarise what to copy vs rewrite in `docs/ARCHITECTURE.md`.
2. Write `tools/probe_sources.py`: for every source above, test reachability, response format, latency and update cadence. Run it from the dev machine AND from a cloud VM in India and one in the US. Record results in `docs/SOURCES.md`. Indian government sites may block or throttle non-Indian addresses (LA Rain's CHP source required a US server for this reason), so hosting region is a real decision.
3. From the probe results, finalise V1 layers and update this file.
4. Scaffold server and frontend, then build layers one at a time, each with tests and a fallback.

## Engineering standards
- Python 3.11+, typed, `ruff` + `pytest`, GitHub Actions CI. Keep dependencies small (numpy, plus a GRIB/NetCDF/GeoTIFF reader as needed).
- Each feed is isolated: one failing source never breaks the others. Stale data is shown as stale, never as live.
- Be a good citizen to government and third-party sites: identify with a User-Agent and contact, rate limit, cache, honour robots.txt and terms. Prefer official registration and APIs over scraping.
- Attribute every provider in the UI. Data belongs to its providers. Our code license: BSD-2-Clause, matching the reference.
- No secrets in the repo. Config via env vars.

## Open questions for Hem
- Project name: decided, `tnrain` (display name "TN Rain"). The GitHub repo is being renamed from `new-project` to `tnrain`. Public vs private still open.
- Hosting: India-region VM vs US, decided after the probe results.
- Non-commercial only? Open-Meteo's free tier and some data terms depend on that.
- Language: English first, Tamil later?
