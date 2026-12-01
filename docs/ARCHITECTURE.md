# TN Rain — Architecture

> Adapted from [pachterlab/larain](https://github.com/pachterlab/larain) (BSD-2-Clause, Lior Pachter et al.).
> See LICENSE for the full copyright notice.

## Overview

TN Rain is a live rain and flood map for Tamil Nadu, Western Ghats and Palakkad (Kerala).
It follows the same architecture as LA Rain but adapts to Indian data sources, which are
coarser, slower, and more restricted than the NOAA MRMS radar data LA Rain relies on.

```
┌─────────────────────────────────────────────────────────────────┐
│  GitHub Pages (docs/)                                            │
│  MapLibre GL + OpenFreeMap tiles                                 │
│  Canvas rain overlay, time slider, gauge markers                 │
└───────────────────────┬─────────────────────────────────────────┘
                        │ HTTPS /api/*
┌───────────────────────▼─────────────────────────────────────────┐
│  Caddy (TLS termination, CORS, caching)                          │
├─────────────────────────────────────────────────────────────────┤
│  server.py  (Python 3.11, stdlib HTTP + numpy)                   │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │  Pollers (threads)                                       │    │
│  │  ├── Open-Meteo rain grid  (30 min)                      │    │
│  │  ├── Open-Meteo forecast   (60 min)                      │    │
│  │  ├── Chennai Flood Monitor (5 min)                       │    │
│  │  ├── CWC river gauges      (10 min)                      │    │
│  │  └── RainViewer frame list (5 min)                       │    │
│  ├── In-memory cache (all feeds)                            │    │
│  └── Archive on disk (/opt/tnrain/archive/, capped 5 GB)   │    │
└─────────────────────────────────────────────────────────────────┘
```

## What we copied from LA Rain

| LA Rain component | TN Rain equivalent | Changes |
|---|---|---|
| `server.py` structure | `server.py` | Completely rewritten data feeds; kept HTTP handler pattern and threading model |
| Canvas source + raster layer | `app.js` setupRainCanvas | Same MapLibre canvas source trick |
| Log-scale LUT | `app.js` buildLUT | Retuned colour stops for Indian rain intensities |
| Time slider | `app.js` setupSlider | Same exponential mapping (KP, KF, NOW_POS), adapted for ±7d/48h range |
| Play mode | `app.js` togglePlay | Identical approach |
| `docs/config.js` | `docs/config.js` | Same pattern, different domain |
| `deploy/` | `deploy/` | Same systemd + Caddy pattern |
| `tools/probe_sources.py` | New; inspired by LA Rain's ethos of probing sources first |
| CSS design system | `style.css` | Same glass-card system, same token names, adapted for TN branding |

## What is different from LA Rain

### No MRMS equivalent

LA Rain's core is NOAA MRMS: a 1 km radar rain-rate grid every 2 minutes.
India has no public equivalent. IMD publishes radar only as JPEG images.

**V1 substitution**: Open-Meteo provides free, hourly, 0.25° (~28 km) precipitation
grids from ECMWF IFS (forecast) and ERA5 (recent history). This is coarser and slower
(~1 hour latency for analysis, 0 for forecast) but completely open and reliable.

**Future upgrade path**: If NASA IMERG NRT becomes easily accessible (EarthData
registration + credential injection), we can replace the Open-Meteo historical grid
with IMERG Early run data (0.1°, every 30 min, ~4 h latency). `server.py` has the
structure for a drop-in swap.

### Gauge reality

Chennai Flood Monitor claims 117 ARG + 30 AWS + 185 water-level recorders, but its
machine-readable API is unverified. `server.py` tries multiple endpoint candidates.
If none work, the gauge layer is empty and the Sources panel shows an error.

IMD APIs require whitelisted server IPs. Register early via api.imd.gov.in.

### Bounding box

| Property | LA Rain | TN Rain |
|---|---|---|
| Bounding box | 33.25–34.95 N, 119.95–116.8 W | 8.0–13.6 N, 75.5–80.4 E |
| Area | ~220 × 190 km | ~615 × 540 km |
| Grid (0.25°) | — | 24 × 21 = 504 cells |
| Native rain data | MRMS 1 km GRIB2 | Open-Meteo 0.25° JSON |

### Hosting consideration

Indian government APIs (IMD, CWC) may block non-Indian IP addresses. Run
`tools/probe_sources.py` from both a US VM and an India-region VM (AWS ap-south-1,
Hetzner Bangalore, or DigitalOcean Bangalore) before choosing the hosting region.

## Data flow — rain grid

```
Open-Meteo /v1/forecast
  ?latitude=8.0,8.25,...   (504 coords, batched 50 at a time)
  &longitude=75.5,75.75,...
  &hourly=precipitation
  &past_days=7
  &forecast_days=0
  → list of 504 hourly series
  → assembled into np.ndarray (nhours, 24, 21)  float32 mm/h
  → stored in _rain_cache
  → served gzipped as /api/rain
      {"hours":[...], "data":"<base64 float32>", "shape":[168,24,21], ...}
```

## Frontend rendering

```
/api/rain → Float32Array (nhours × nlat × nlon)
  For selected time t:
    hi = closest hour index
    For each canvas pixel (px, py):
      latF = (H-1-py) / UP        (north → south)
      lonF = px / UP
      val  = bilinear(grid, hi, latF, lonF)
      pixel = LUT[log_scale(val)]
  canvas.putImageData(...)
  map canvas source plays one frame → MapLibre reprojects to Mercator
```

## API endpoints

| Endpoint | Content | Update |
|---|---|---|
| `GET /api/rain` | Past 7-day hourly grid, gzip JSON | 30 min |
| `GET /api/forecast` | Next 48-hour grid, gzip JSON | 60 min |
| `GET /api/gauges` | Chennai gauge readings, gzip JSON | 5 min |
| `GET /api/rivers` | CWC river levels, gzip JSON | 10 min |
| `GET /api/rainviewer` | RainViewer frame list, gzip JSON | 5 min |
| `GET /api/status` | Per-feed health, plain JSON | on request |

## Caching strategy

Caddy headers (see `deploy/Caddyfile`):
- `/api/rain`, `/api/forecast`: `Cache-Control: public, max-age=3600, immutable`
  (data changes at most hourly; ETag lets the browser revalidate cheaply)
- `/api/gauges`, `/api/rivers`, `/api/status`: `Cache-Control: public, max-age=30`

Cloudflare sits in front: immutable frames are cached at the edge for the full
`max-age`. Status and gauges bypass edge cache.

## V1 → V2 upgrade path

| Feature | V1 (now) | V2 (future) |
|---|---|---|
| Rain field | Open-Meteo 0.25°, 1 h lag | NASA IMERG 0.1°, 4 h lag (or GSMaP) |
| Radar overlay | RainViewer picture tiles | IMD real-time radar (if opened) |
| Gauges | Chennai Flood Monitor only | IMD AWS/ARG (after IP whitelisting) |
| Kerala | None | KSDMA 51-station AWS |
| Nilgiris | Standard grid | Landslide screening layer |
| Language | English | Tamil UI strings |
