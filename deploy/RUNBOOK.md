# TN Rain — India Server Runbook

Steps for someone in India to pull the repo, start the server with live data, verify each
feed, and run the source probes. Run from an Ubuntu 22.04 or 24.04 instance with a fixed
public IP.

---

## Choosing a host

A fixed India-region IP is important: IMD's API requires IP whitelisting (India-only).
Recommended options, ranked by cost:

| Provider | Region | Cost/mo | RAM | Fixed IP | Notes |
|---|---|---|---|---|---|
| **Oracle Cloud Free** | Mumbai / Hyderabad | **$0** forever | up to 24 GB (ARM A1) | ✅ | Best deal. India capacity sometimes exhausted — Hyderabad slightly easier to claim. Choose India as home region at signup (permanent). Needs credit card for verification. |
| Vultr | Mumbai, Bangalore, Delhi | ~$5 | 1 GB | ✅ | Straightforward KVM, hourly billing, plain Ubuntu. Three India cities. |
| DigitalOcean | Bangalore (BLR1) | ~$6 | 1 GB | ✅ | Bangalore DC launched Oct 2024. Well-documented. 512 MB plan too tight for numpy. |
| AWS Free Tier | Mumbai (ap-south-1) | $0 for 12 mo, then ~$8–10 | 1 GB (t3.micro) | ✅ (Elastic IP) | Good for a year of dev. Billing jumps after free tier. |
| GCP | Mumbai (asia-south1) | ~$7 | 1 GB | ✅ | Always-free e2-micro is US-only; $300 trial credit works but expires. |

**Recommendation:** Try Oracle Cloud Free (Hyderabad) first. If capacity is unavailable,
use Vultr Mumbai ($5/mo) or DigitalOcean Bangalore ($6/mo).

---

## Prerequisites

```bash
sudo apt-get update
sudo apt-get install -y python3.11 python3.11-venv git caddy curl
```

Caddy is available in Ubuntu's default repos from 22.04.  If `apt-get install caddy`
returns "package not found" use the Caddy PPA:

```bash
sudo apt-get install -y debian-keyring debian-archive-keyring apt-transport-https
curl -1sLf 'https://dl.cloudflare.com/cloudflare/stable/gpg.key' \
  | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudflare.com/cloudflare/stable/debian.sources' \
  | sudo tee /etc/apt/sources.list.d/caddy-stable.sources
sudo apt-get update && sudo apt-get install caddy
```

---

## 1 — Clone the repo

```bash
sudo mkdir -p /opt/tnrain
sudo git clone https://github.com/hsubbiyan-lab/tnrain.git /opt/tnrain
cd /opt/tnrain
```

For later updates:

```bash
cd /opt/tnrain && sudo git pull
```

---

## 2 — Create the system user

```bash
sudo useradd --system --no-create-home --shell /usr/sbin/nologin tnrain
sudo chown -R tnrain:tnrain /opt/tnrain
```

---

## 3 — Python virtualenv and dependencies

```bash
cd /opt/tnrain
sudo -u tnrain python3.11 -m venv .venv
sudo -u tnrain .venv/bin/pip install -r requirements.txt
```

Packages installed: `numpy`, `requests`, `h5py`, `scipy`.

---

## 4 — Archive directory

```bash
sudo mkdir -p /opt/tnrain/archive
sudo chown tnrain:tnrain /opt/tnrain/archive
```

---

## 5 — Start the server (manual test, no systemd yet)

This runs with live Open-Meteo data (no `TNRAIN_MOCK`):

```bash
cd /opt/tnrain
sudo -u tnrain env PORT=8787 ARCHIVE_DIR=/opt/tnrain/archive \
  .venv/bin/python3 server.py
```

Expected log output within the first 60 seconds:

```
INFO  TN Rain server starting on :8787
INFO  Rain grid updated: 48 hours, grid 23x21, 39 districts
INFO  Forecast updated: 48 hours
INFO  RainViewer frames: 12
```

If you see only "starting" and nothing after 90 s, check outbound HTTPS to
`api.open-meteo.com` (port 443).

---

## 6 — Verify each endpoint

With the server running on port 8787:

```bash
# Health / feed status
curl -s http://localhost:8787/api/status | python3 -m json.tool | head -40

# Rain grid (gzip compressed; -I shows Content-Encoding: gzip)
curl -s -I http://localhost:8787/api/rain

# Full rain grid (pipe through gunzip)
curl -s http://localhost:8787/api/rain | gunzip | python3 -m json.tool | head -20

# Forecast grid
curl -s http://localhost:8787/api/forecast | gunzip | python3 -m json.tool | head -10

# District summary (the new V1 layer)
curl -s http://localhost:8787/api/districts | gunzip | python3 -c "
import json,sys
d=json.load(sys.stdin)
top5=sorted(d['districts'],key=lambda x:x['rain_24h'],reverse=True)[:5]
for r in top5: print(f\"{r['name']:20s} 1h={r['rain_1h']:5.1f}mm 24h={r['rain_24h']:6.1f}mm fc={r['forecast_24h']:6.1f}mm\")
"
```

**What you expect to see from `/api/status`:**

```json
{
  "rain":     {"ok": true, "source": "open-meteo", "age_s": <number>},
  "forecast": {"ok": true, "source": "open-meteo", "age_s": <number>},
  "districts":{"ok": true, "source": "open-meteo", "age_s": <number>},
  "rainviewer":{"ok": true, ...},
  "gauges":   {"ok": false, ...},
  "rivers":   {"ok": false, ...}
}
```

`gauges` and `rivers` will show `ok: false` until those sources are wired up — that is expected.

---

## 7 — Run the source probes

This tells you which government APIs respond from India vs not:

```bash
cd /opt/tnrain
sudo -u tnrain .venv/bin/python3 tools/probe_sources.py --out /tmp/probe-india.md
cat /tmp/probe-india.md
```

Paste the results table into a GitHub issue or share with Hem so we can decide which
sources to wire up next. Key things to watch:

| Source | Hoping to see | Action if fails |
|---|---|---|
| `open-meteo.com` | ✅ 200, JSON | Unlikely — no IP restriction |
| `api.imd.gov.in` | ✅ 200 (needs key) | Register at city.imd.gov.in |
| `ffs.india-water.gov.in` (CWC) | ✅ 200 | Probe format; often HTML |
| `app.cpcbccr.com` (AQI, V2) | check status | Unofficial endpoint |
| `data.gov.in` (AQI V2) | ✅ 200 | Needs free API key |

---

## 8 — IMD API registration (needed before IMD gauges go live)

1. Go to `city.imd.gov.in/citywx/api_request.php`
2. Fill out the OTP form with the server's public IP address
3. Wait 1–3 business days for IP whitelisting confirmation
4. Set the key: `export TNRAIN_IMD_KEY=<key>` in `/etc/tnrain/secrets.env`
5. Uncomment `EnvironmentFile=/etc/tnrain/secrets.env` in `deploy/tnrain.service`

---

## 9 — data.gov.in API key (needed for AQI layer, V2)

1. Register at `https://data.gov.in/user/register`
2. Request access to resource `3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69` (real-time AQI)
3. Set `export TNRAIN_DATAGOV_KEY=<key>` in `/etc/tnrain/secrets.env`

---

## 10 — Install as a systemd service

```bash
sudo cp /opt/tnrain/deploy/tnrain.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now tnrain
sudo systemctl status tnrain
```

Watch logs:

```bash
sudo journalctl -u tnrain -f
```

---

## 11 — Configure Caddy

The `deploy/Caddyfile` is set up for `api.tnrain.in`.  Replace the hostname if needed,
then:

```bash
sudo cp /opt/tnrain/deploy/Caddyfile /etc/caddy/Caddyfile
# Edit hostname if needed:
# sudo nano /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

Point `api.tnrain.in` DNS A record to this server's IP, then verify:

```bash
curl -s https://api.tnrain.in/api/status | python3 -m json.tool | head -20
```

Caddy auto-provisions TLS via Let's Encrypt — first request may take a few seconds.

---

## 12 — Update the frontend to point at the live server

In `docs/app.js`, find the `API_BASE` constant and change it from the mock value
(empty string or localhost) to `https://api.tnrain.in`.  Commit and push; GitHub Pages
serves it within seconds.

---

## Caddyfile cache headers reference

| Path pattern | Cache-Control | Rationale |
|---|---|---|
| `/api/rain/*`, `/api/forecast/*` | `max-age=3600, immutable` | Hourly frames don't change |
| `/api/status`, `/api/gauges`, `/api/rivers` | `max-age=30` | Near-live feeds |
| `/api/districts` | add to `@status` block | Regenerated each rain poll (~30 min) |

To add `/api/districts` to the short-cache rule, edit the Caddyfile `@status` path:

```
@status path /api/status /api/gauges /api/rivers /api/districts
```

---

## Troubleshooting

| Symptom | Check |
|---|---|
| `ModuleNotFoundError: numpy` | Did you use `.venv/bin/python3`, not system python? |
| Rain grid never updates | `curl -s https://api.open-meteo.com/v1/forecast?latitude=11&longitude=78&hourly=precipitation` from the VM |
| `Connection refused` on 8787 | `sudo systemctl status tnrain` — service may have crashed |
| Caddy 502 | Service not running; check `journalctl -u tnrain` |
| `EnvironmentFile not found` | Create `/etc/tnrain/secrets.env` (can be empty) and uncomment the line |

---

## Checklist

- [ ] Python 3.11 venv + deps installed
- [ ] `tnrain` user exists, owns `/opt/tnrain`
- [ ] Manual run shows "Rain grid updated" in logs
- [ ] All four endpoints return 200 (`/api/status`, `/api/rain`, `/api/forecast`, `/api/districts`)
- [ ] `probe_sources.py` results sent to Hem
- [ ] systemd service enabled and running
- [ ] Caddy configured and TLS live at `api.tnrain.in`
- [ ] IMD API registration submitted
- [ ] `docs/app.js` `API_BASE` updated and deployed
