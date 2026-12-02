# TN Rain — Data Source Probe Results

Probed: 2026-12-01 23:44 UTC  |  Host: vm  |  IP: unknown

> Run this probe from an India-region server AND a US server to check geo-blocking.
> Indian government sites may block non-Indian addresses.

## Open-Meteo

| Source | Status | Latency | Notes |
|--------|--------|---------|-------|
| Open-Meteo single-point | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| Open-Meteo multi-point (3 locs) | ❌ | — | Test multiple lat/lon as comma-separated arrays |
| CFM Homepage | ❌ | — | Chennai Flood Monitor — 117 ARG, 30 AWS, 185 water recorders |
| CFM API: stations list | ❌ | — | Chennai Flood Monitor — 117 ARG, 30 AWS, 185 water recorders |
| CFM API: latest rain | ❌ | — | Chennai Flood Monitor — 117 ARG, 30 AWS, 185 water recorders |
| CFM API: data/stations | ❌ | — | Chennai Flood Monitor — 117 ARG, 30 AWS, 185 water recorders |
| CFM Static: stations.json | ❌ | — | Chennai Flood Monitor — 117 ARG, 30 AWS, 185 water recorders |
| CFM API: gauge | ❌ | — | Chennai Flood Monitor — 117 ARG, 30 AWS, 185 water recorders |
| CFM API: weather | ❌ | — | Chennai Flood Monitor — 117 ARG, 30 AWS, 185 water recorders |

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

| Source | Status | Latency | Notes |
|--------|--------|---------|-------|
| CWC FFS: / | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| CWC FFS: /api/stations | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| CWC FFS: /api/waterlevel/latest | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| CWC FFS: /ffsinfo | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| CWC AFF: / | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| CWC AFF: /api/stations | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| CWC AFF: /api/waterlevel/latest | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| CWC AFF: /ffsinfo | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| CWC main: / | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| CWC main: /api/stations | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| CWC main: /api/waterlevel/latest | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| CWC main: /ffsinfo | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| CWC CWIS | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |

## India-WRIS

| Source | Status | Latency | Notes |
|--------|--------|---------|-------|
| India-WRIS homepage | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| India-WRIS API root | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |

## IMD

| Source | Status | Latency | Notes |
|--------|--------|---------|-------|
| IMD main | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| IMD DSP (data portal) | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| IMD API (needs IP whitelist) | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| IMD city weather | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |
| IMD Chennai | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |

## TN-SMART

| Source | Status | Latency | Notes |
|--------|--------|---------|-------|
| TN-SMART RIMES | ❌ | — | <urlopen error Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)> |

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

## Summary

- 0/38 endpoints reachable
- See server.py for feed implementation status
