# TN Rain 🌧

**Live rain and flood map for Tamil Nadu, Western Ghats and Palakkad.**

A public, free map showing precipitation, river levels, rain gauges and short-term
forecasts across Tamil Nadu (India), inspired by and adapted from
[pachterlab/larain](https://github.com/pachterlab/larain) (BSD-2-Clause, Lior Pachter et al.).

## Quick start (local dev)

```bash
./run.sh
# Then open: python3 -m http.server 8080 --directory docs
# Browse to: http://localhost:8080
```

Requires Python 3.11+ and pip.

## Layers

| Layer | Source | Update |
|---|---|---|
| Rain field (past 7 d) | Open-Meteo ERA5/IFS, 0.25° | 30 min |
| Forecast (+48 h) | Open-Meteo IFS | 60 min |
| Radar overlay | RainViewer picture tiles | 5 min |
| Rain gauges | Chennai Flood Monitor (117 ARG, 30 AWS) | 5 min |
| River levels | CWC flood forecasting | 10 min |

> **Not for life-safety decisions. Follow official IMD / state warnings.**

## Controls

| Key | Action |
|---|---|
| `P` | Toggle sources panel |
| `U` | Toggle mm / in |
| `D` | Toggle dark / light theme |
| `M` | Toggle Moment / Total mode |
| `Space` | Play / pause |
| `←` / `→` | Step time slider |

Shareable URLs: use `?units=in&theme=light` and the map hash (`#zoom/lat/lon`).

## Architecture

```
docs/          → Static frontend (GitHub Pages)
server.py      → Python data aggregation server
tools/         → probe_sources.py, backfill helpers
deploy/        → systemd unit, Caddyfile
tests/         → pytest
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for a full write-up including
what was reused from LA Rain vs. rewritten.

## Data sources

- [Open-Meteo](https://open-meteo.com) — free forecast & reanalysis grids, no key needed
- [RainViewer](https://www.rainviewer.com) — radar picture tiles
- [Chennai Flood Monitor](https://chennaifloodmonitor.tn.gov.in) — TN rain gauges
- [CWC FFS](https://ffs.india-water.gov.in) — river flood forecasting
- [OpenFreeMap](https://openfreemap.org) / [OpenStreetMap](https://www.openstreetmap.org/copyright) — basemap

## Deployment

See `deploy/` for the systemd unit and Caddyfile. Run `tools/probe_sources.py`
from your target server region before deploying — Indian government APIs may
block non-Indian IP addresses.

## Development

```bash
pip install ruff pytest numpy requests scipy
ruff check .
pytest tests/ -v
```

## License

BSD 2-Clause — same as the reference implementation.

Portions derived from [pachterlab/larain](https://github.com/pachterlab/larain)
© Lior Pachter et al., used under BSD-2-Clause.
Full text in [LICENSE](LICENSE).

## Credits

Built on the shoulders of [LA Rain](https://github.com/pachterlab/larain) by the
Pachter Lab. All data providers listed above. Map engine: MapLibre GL.
