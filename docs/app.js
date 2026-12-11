/**
 * TN Rain — frontend application.
 * Modelled on pachterlab/larain (BSD-2-Clause). Credits in docs/index.html.
 *
 * Data flow:
 *   server /api/rain      → past 7-day hourly 0.25° grid (Open-Meteo)
 *   server /api/forecast  → next 48-hour grid (Open-Meteo IFS)
 *   server /api/districts → per-district rainfall summary (derived from grid)
 *   server /api/gauges    → Chennai Flood Monitor rain gauges
 *   server /api/rivers    → CWC river levels
 *   server /api/rainviewer → RainViewer radar frame list
 *   server /api/status    → feed health
 */

'use strict';

// ── Constants ────────────────────────────────────────────────────────────────

const API        = window.TNRAIN_API || '';
const BBOX_LAT   = [8.0, 13.6];    // [min, max] latitude
const BBOX_LON   = [75.5, 80.4];   // [min, max] longitude
const MAP_CENTER = [78.4, 10.8];   // [lon, lat]
const MAP_ZOOM   = 6.8;
const NOW_POS    = 0.65;           // fraction of slider where "now" sits
const KP         = 7.6;            // exponential stretch for past half
const KF         = 3.4;            // exponential stretch for future half
const T_PAST_S   = 7 * 86400;      // 7 days back (seconds)
const T_FORE_S   = 48 * 3600;      // 48 hours forward (seconds)
const UP         = 4;              // canvas upscale factor (pixels per grid cell)
const PLAY_MS    = 180;            // ms per step in play mode

// RainViewer tile template
const RV_TILE = (host, path, z, x, y) =>
  `${host}${path}/256/${z}/${x}/${y}/4/1_1.png`;

// ── State ────────────────────────────────────────────────────────────────────

const S = {
  map:          null,
  rainCanvas:   null,
  rainCtx:      null,
  lut:          null,

  rain:         null,   // { hours[], data: Float32Array, nlat, nlon, lat0, lon0, dlat, dlon }
  forecast:     null,   // same shape
  districts:    [],     // [{ id, name, lat, lon, rain_1h, rain_24h, forecast_24h }, ...]
  gauges:       [],
  rivers:       [],
  aqi:          [],     // [{ id, name, lat, lon, pm25, category, ts, source }, ...]
  rv:           { past: [], nowcast: [] },

  tOffset:      0,      // seconds from now (negative = past)
  mode:         'moment', // 'moment' | 'total'
  units:        'mm',
  theme:        'dark',
  panelOpen:    false,
  playing:      false,
  playTimer:    null,
  layers: {
    rain:        true,
    forecast:    true,
    rainviewer:  false,
    gauges:      true,
    rivers:      true,
    aqi:         false,
  },

  status: {},
};

// ── Colour lookup table ───────────────────────────────────────────────────────

function buildLUT() {
  // Stops: [mm/h, r, g, b, a]
  const stops = [
    [0.0,  0,   0,   0,   0  ],
    [0.05, 100, 190, 255, 60 ],
    [0.2,  80,  170, 240, 100],
    [0.5,  60,  200, 100, 140],
    [1.0,  120, 220, 60,  170],
    [2.0,  220, 230, 50,  185],
    [5.0,  255, 165, 30,  200],
    [10.0, 240, 80,  30,  210],
    [20.0, 200, 30,  30,  220],
    [50.0, 180, 20,  180, 230],
    [100,  255, 100, 255, 240],
  ];
  const N = 4096;
  const lut = new Uint8ClampedArray(N * 4);

  function valToIdx(v) {
    // log scale: idx = log(1 + v / 0.05) / log(1 + 100 / 0.05) * N
    return Math.min(N - 1, Math.round(Math.log1p(v / 0.05) / Math.log1p(100 / 0.05) * N));
  }

  for (let si = 0; si < stops.length - 1; si++) {
    const [v0, r0, g0, b0, a0] = stops[si];
    const [v1, r1, g1, b1, a1] = stops[si + 1];
    const i0 = valToIdx(v0);
    const i1 = valToIdx(v1);
    for (let i = i0; i <= i1; i++) {
      const t = i1 > i0 ? (i - i0) / (i1 - i0) : 0;
      lut[i * 4]     = r0 + (r1 - r0) * t;
      lut[i * 4 + 1] = g0 + (g1 - g0) * t;
      lut[i * 4 + 2] = b0 + (b1 - b0) * t;
      lut[i * 4 + 3] = a0 + (a1 - a0) * t;
    }
  }

  S.lut = { table: lut, N, valToIdx };
}

function rainToColor(mmh) {
  const { table, N, valToIdx } = S.lut;
  const i = valToIdx(mmh);
  return [table[i*4], table[i*4+1], table[i*4+2], table[i*4+3]];
}

// ── Grid helpers ─────────────────────────────────────────────────────────────

function decodeGrid(raw) {
  // raw is { hours[], data: base64 float32 LE, nlat, nlon, lat0, lon0, dlat, dlon, shape }
  const buf = Uint8Array.from(atob(raw.data), c => c.charCodeAt(0)).buffer;
  return {
    hours: raw.hours,
    data:  new Float32Array(buf),
    nlat:  raw.nlat,
    nlon:  raw.nlon,
    lat0:  raw.lat0,
    lon0:  raw.lon0,
    dlat:  raw.dlat,
    dlon:  raw.dlon,
    shape: raw.shape,  // [nhours, nlat, nlon]
  };
}

function getHourIdx(grid, ts) {
  // Find index of closest hour to ts (unix seconds)
  let best = 0, bestDist = Infinity;
  for (let i = 0; i < grid.hours.length; i++) {
    const d = Math.abs(grid.hours[i] - ts);
    if (d < bestDist) { bestDist = d; best = i; }
  }
  return best;
}

function gridValue(grid, hi, iLat, iLon) {
  // Value at hour index hi, lat index iLat, lon index iLon
  const [nh, nl, nlon] = grid.shape;
  if (hi < 0 || hi >= nh || iLat < 0 || iLat >= nl || iLon < 0 || iLon >= nlon) return 0;
  return grid.data[hi * nl * nlon + iLat * nlon + iLon];
}

function bilinear(grid, hi, latF, lonF) {
  // Bilinear interpolation at fractional grid indices (latF, lonF)
  const iLat0 = Math.floor(latF), iLon0 = Math.floor(lonF);
  const iLat1 = iLat0 + 1, iLon1 = iLon0 + 1;
  const tLat = latF - iLat0, tLon = lonF - iLon0;
  const v00 = gridValue(grid, hi, iLat0, iLon0);
  const v01 = gridValue(grid, hi, iLat0, iLon1);
  const v10 = gridValue(grid, hi, iLat1, iLon0);
  const v11 = gridValue(grid, hi, iLat1, iLon1);
  return v00*(1-tLat)*(1-tLon) + v01*(1-tLat)*tLon + v10*tLat*(1-tLon) + v11*tLat*tLon;
}

// ── Canvas rain layer ─────────────────────────────────────────────────────────

function setupRainCanvas() {
  const map = S.map;
  const grid = S.rain;
  if (!grid) return;

  const W = grid.nlon * UP;
  const H = grid.nlat * UP;

  if (!S.rainCanvas) {
    const c = document.createElement('canvas');
    c.width = W;
    c.height = H;
    S.rainCanvas = c;
    S.rainCtx = c.getContext('2d');

    // Register as MapLibre canvas source
    const coords = [
      [BBOX_LON[0], BBOX_LAT[1]],  // top-left  [lon, lat]
      [BBOX_LON[1], BBOX_LAT[1]],  // top-right
      [BBOX_LON[1], BBOX_LAT[0]],  // bottom-right
      [BBOX_LON[0], BBOX_LAT[0]],  // bottom-left
    ];
    map.addSource('rain-canvas', {
      type: 'canvas',
      canvas: c,
      coordinates: coords,
      animate: false,
    });
    map.addLayer({
      id:    'rain-layer',
      type:  'raster',
      source: 'rain-canvas',
      paint: {
        'raster-opacity':     0.85,
        'raster-resampling': 'linear',
      },
    });
  }

  paintRainCanvas();
}

function paintRainCanvas() {
  const grid = currentGrid();
  if (!grid || !S.rainCtx || !S.lut) return;

  const ctx = S.rainCtx;
  const W = grid.nlon * UP;
  const H = grid.nlat * UP;
  const idata = ctx.createImageData(W, H);
  const px = idata.data;

  const nowTs = Date.now() / 1000;
  const targetTs = nowTs + S.tOffset;

  if (S.mode === 'moment') {
    const hi = getHourIdx(grid, targetTs);
    for (let py = 0; py < H; py++) {
      // py=0 → north (lat max), py=H-1 → south (lat min)
      const latF = (H - 1 - py) / UP;
      for (let px2 = 0; px2 < W; px2++) {
        const lonF = px2 / UP;
        const val = bilinear(grid, hi, latF, lonF);
        const [r, g, b, a] = rainToColor(val);
        const off = (py * W + px2) * 4;
        px[off] = r; px[off+1] = g; px[off+2] = b; px[off+3] = a;
      }
    }
  } else {
    // Total mode: sum from start of window to targetTs
    const startTs = S.tOffset < 0 ? targetTs : nowTs - 86400; // default: last 24h for future
    const endTs = targetTs;
    for (let py = 0; py < H; py++) {
      const latF = (H - 1 - py) / UP;
      for (let px2 = 0; px2 < W; px2++) {
        const lonF = px2 / UP;
        let total = 0;
        for (let hi = 0; hi < grid.hours.length; hi++) {
          if (grid.hours[hi] >= startTs && grid.hours[hi] <= endTs) {
            total += bilinear(grid, hi, latF, lonF);
          }
        }
        const [r, g, b, a] = rainToColor(total / 10); // scale total for display
        const off = (py * W + px2) * 4;
        px[off] = r; px[off+1] = g; px[off+2] = b; px[off+3] = a;
      }
    }
  }

  ctx.putImageData(idata, 0, 0);

  // Notify MapLibre the canvas has updated
  const src = S.map.getSource('rain-canvas');
  if (src) {
    src.play();
    requestAnimationFrame(() => requestAnimationFrame(() => src.pause()));
  }
}

function currentGrid() {
  if (S.tOffset > 0 && S.forecast) return S.forecast;
  if (S.tOffset <= 0 && S.rain)    return S.rain;
  return S.rain || S.forecast;
}

// ── Map setup ────────────────────────────────────────────────────────────────

function initMap() {
  const theme = S.theme;
  const style = theme === 'dark'
    ? 'https://tiles.openfreemap.org/styles/dark'
    : 'https://tiles.openfreemap.org/styles/positron';

  S.map = new maplibregl.Map({
    container: 'map',
    style,
    center:    MAP_CENTER,
    zoom:      MAP_ZOOM,
    maxBounds: [[70, 4], [90, 20]],
    hash:      true,
    attributionControl: false,
  });

  S.map.addControl(new maplibregl.AttributionControl({ compact: true }), 'bottom-right');
  S.map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right');

  S.map.on('load', onMapLoad);
  S.map.on('mousemove', onMapMouseMove);
  S.map.on('mouseleave', () => { document.getElementById('hover-popup').style.display = 'none'; });
}

function onMapLoad() {
  buildLUT();
  if (S.rain) setupRainCanvas();
  if (S.layers.gauges) addGaugeLayer();
  if (S.layers.rivers) addRiverLayer();
  if (S.layers.rainviewer) addRainViewerLayer();
  if (S.layers.aqi && S.aqi.length) addAqiLayer();
}

// ── RainViewer layer ──────────────────────────────────────────────────────────

function addRainViewerLayer() {
  const rv = S.rv;
  if (!rv.past.length && !rv.nowcast.length) return;
  const frames = [...rv.past, ...rv.nowcast];
  const frame  = frames[frames.length - 1];
  if (!frame) return;

  const url = `https://tilecache.rainviewer.com${frame.path}/256/{z}/{x}/{y}/4/1_1.png`;

  if (S.map.getSource('rainviewer')) {
    S.map.getSource('rainviewer').setTiles([url]);
  } else {
    S.map.addSource('rainviewer', {
      type: 'raster',
      tiles: [url],
      tileSize: 256,
      attribution: '© RainViewer',
    });
    S.map.addLayer({
      id:    'rainviewer-layer',
      type:  'raster',
      source: 'rainviewer',
      paint: { 'raster-opacity': 0.7 },
    });
  }
}

function removeRainViewerLayer() {
  if (S.map.getLayer('rainviewer-layer')) S.map.removeLayer('rainviewer-layer');
  if (S.map.getSource('rainviewer'))      S.map.removeSource('rainviewer');
}

// ── Gauge layer ───────────────────────────────────────────────────────────────

function addGaugeLayer() {
  const geojson = {
    type: 'FeatureCollection',
    features: S.gauges.map(g => ({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [g.lon, g.lat] },
      properties: { name: g.name, rain_mm: g.rain_mm, period: g.period, id: g.id },
    })),
  };

  if (S.map.getSource('gauges')) {
    S.map.getSource('gauges').setData(geojson);
  } else {
    S.map.addSource('gauges', { type: 'geojson', data: geojson });
    S.map.addLayer({
      id: 'gauges-layer',
      type: 'circle',
      source: 'gauges',
      paint: {
        'circle-radius':       6,
        'circle-color':        ['interpolate', ['linear'], ['get', 'rain_mm'],
                                 0, '#6ec6ff', 10, '#4caf50', 50, '#ff9800', 100, '#f44336'],
        'circle-stroke-width': 1.5,
        'circle-stroke-color': '#ffffff',
        'circle-opacity':      0.9,
      },
    });
  }
}

// ── AQI layer ─────────────────────────────────────────────────────────────────

const AQI_COLORS = {
  'good':          '#27ae60',
  'moderate':      '#f1c40f',
  'usg':           '#e67e22',
  'unhealthy':     '#e74c3c',
  'very-unhealthy':'#8e44ad',
};

function addAqiLayer() {
  const geojson = {
    type: 'FeatureCollection',
    features: S.aqi.map(s => ({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [s.lon, s.lat] },
      properties: { name: s.name, pm25: s.pm25, category: s.category, id: s.id },
    })),
  };

  const color = ['match', ['get', 'category'],
    'good',           AQI_COLORS.good,
    'moderate',       AQI_COLORS.moderate,
    'usg',            AQI_COLORS.usg,
    'unhealthy',      AQI_COLORS.unhealthy,
    'very-unhealthy', AQI_COLORS['very-unhealthy'],
    '#aaaaaa',
  ];

  if (S.map.getSource('aqi')) {
    S.map.getSource('aqi').setData(geojson);
  } else {
    S.map.addSource('aqi', { type: 'geojson', data: geojson });
    S.map.addLayer({
      id: 'aqi-layer',
      type: 'circle',
      source: 'aqi',
      paint: {
        'circle-radius':       8,
        'circle-color':        color,
        'circle-stroke-width': 2,
        'circle-stroke-color': '#ffffff',
        'circle-opacity':      0.92,
      },
    });
    S.map.addLayer({
      id: 'aqi-label',
      type: 'symbol',
      source: 'aqi',
      layout: {
        'text-field':  ['concat', ['to-string', ['get', 'pm25']], ' µg'],
        'text-size':   9,
        'text-offset': [0, 1.6],
        'text-anchor': 'top',
      },
      paint: {
        'text-color':       '#ffffff',
        'text-halo-color':  'rgba(0,0,0,0.6)',
        'text-halo-width':  1,
      },
    });
  }
}

function removeAqiLayer() {
  if (S.map.getLayer('aqi-label'))  S.map.removeLayer('aqi-label');
  if (S.map.getLayer('aqi-layer'))  S.map.removeLayer('aqi-layer');
  if (S.map.getSource('aqi'))       S.map.removeSource('aqi');
}

// ── River layer ───────────────────────────────────────────────────────────────

function addRiverLayer() {
  const geojson = {
    type: 'FeatureCollection',
    features: S.rivers.map(r => ({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [r.lon, r.lat] },
      properties: {
        name: r.name, river: r.river,
        level_m: r.level_m, warning_m: r.warning_m, danger_m: r.danger_m,
        id: r.id,
      },
    })),
  };

  const color = [
    'case',
    ['>=', ['get', 'level_m'], ['get', 'danger_m']], '#d63031',
    ['>=', ['get', 'level_m'], ['get', 'warning_m']], '#f0a500',
    '#338ced',
  ];

  if (S.map.getSource('rivers')) {
    S.map.getSource('rivers').setData(geojson);
  } else {
    S.map.addSource('rivers', { type: 'geojson', data: geojson });
    S.map.addLayer({
      id: 'rivers-layer',
      type: 'circle',
      source: 'rivers',
      paint: {
        'circle-radius':       8,
        'circle-color':        color,
        'circle-stroke-width': 2,
        'circle-stroke-color': '#ffffff',
        'circle-opacity':      0.9,
      },
    });
    S.map.addLayer({
      id: 'rivers-label',
      type: 'symbol',
      source: 'rivers',
      layout: {
        'text-field':  ['get', 'name'],
        'text-size':   10,
        'text-offset': [0, 1.5],
        'text-anchor': 'top',
      },
      paint: {
        'text-color':       '#ffffff',
        'text-halo-color':  'rgba(0,0,0,0.6)',
        'text-halo-width':  1,
      },
    });
  }
}

// ── Hover popup ───────────────────────────────────────────────────────────────

function onMapMouseMove(e) {
  const popup = document.getElementById('hover-popup');
  const { lng, lat } = e.lngLat;

  // Check if cursor is in our bounding box
  if (lat < BBOX_LAT[0] || lat > BBOX_LAT[1] || lng < BBOX_LON[0] || lng > BBOX_LON[1]) {
    popup.style.display = 'none';
    return;
  }

  const grid = currentGrid();
  if (!grid || !S.layers.rain) { popup.style.display = 'none'; return; }

  const nowTs = Date.now() / 1000;
  const targetTs = nowTs + S.tOffset;
  const hi = getHourIdx(grid, targetTs);

  const latF = (lat - grid.lat0) / grid.dlat;
  const lonF = (lng - grid.lon0) / grid.dlon;
  const val = bilinear(grid, hi, latF, lonF);

  const display = S.units === 'in' ? (val / 25.4).toFixed(2) + ' in/h' : val.toFixed(1) + ' mm/h';

  document.getElementById('popup-val').textContent = display;
  document.getElementById('popup-title').textContent =
    S.tOffset > 3600 ? 'Forecast rain' : 'Rain rate';
  document.getElementById('popup-sub').textContent =
    `${lat.toFixed(2)}°N, ${lng.toFixed(2)}°E`;

  const { x, y } = e.point;
  popup.style.left = (x + 12) + 'px';
  popup.style.top  = (y - 40) + 'px';
  popup.style.display = 'block';

  // Also check gauges/rivers/aqi
  const features = S.map.queryRenderedFeatures(
    [e.point.x, e.point.y],
    { layers: ['gauges-layer', 'rivers-layer', 'aqi-layer'] }
  );
  if (features.length) {
    const f = features[0];
    const p = f.properties;
    if (f.layer.id === 'gauges-layer') {
      document.getElementById('popup-title').textContent = p.name;
      const rain = S.units === 'in' ? (p.rain_mm / 25.4).toFixed(2) + ' in' : p.rain_mm.toFixed(1) + ' mm';
      document.getElementById('popup-val').textContent = rain;
      document.getElementById('popup-sub').textContent = `Gauge (${p.period})`;
    } else if (f.layer.id === 'rivers-layer') {
      document.getElementById('popup-title').textContent = `${p.river || ''} at ${p.name}`;
      document.getElementById('popup-val').textContent = p.level_m.toFixed(2) + ' m';
      document.getElementById('popup-sub').textContent =
        `Warning: ${p.warning_m}m · Danger: ${p.danger_m}m`;
    } else if (f.layer.id === 'aqi-layer') {
      document.getElementById('popup-title').textContent = p.name;
      document.getElementById('popup-val').textContent = `${p.pm25} µg/m³ PM2.5`;
      const catLabels = { good: 'Good', moderate: 'Moderate', usg: 'Unhealthy for Sensitive Groups', unhealthy: 'Unhealthy', 'very-unhealthy': 'Very Unhealthy' };
      document.getElementById('popup-sub').textContent = catLabels[p.category] || p.category;
    }
  }
}

// ── Time slider ───────────────────────────────────────────────────────────────

function posToTime(pos) {
  // pos 0..1 → time offset in seconds from now
  if (pos <= NOW_POS) {
    // past: exponential stretch
    const p = pos / NOW_POS;  // 0..1
    return -T_PAST_S * (Math.exp(KP * p) - 1) / (Math.exp(KP) - 1);
  } else {
    // future
    const p = (pos - NOW_POS) / (1 - NOW_POS);
    return T_FORE_S * (Math.exp(KF * p) - 1) / (Math.exp(KF) - 1);
  }
}

function timeToPos(tOff) {
  if (tOff <= 0) {
    const frac = Math.log1p(-tOff * (Math.exp(KP)-1) / T_PAST_S) / KP;
    return Math.max(0, Math.min(NOW_POS, frac * NOW_POS));
  } else {
    const frac = Math.log1p(tOff * (Math.exp(KF)-1) / T_FORE_S) / KF;
    return Math.max(NOW_POS, Math.min(1, NOW_POS + frac * (1 - NOW_POS)));
  }
}

function formatTimeOffset(tOff) {
  const abs = Math.abs(tOff);
  if (abs < 60) return 'Now';
  const h = Math.floor(abs / 3600);
  const m = Math.floor((abs % 3600) / 60);
  const sign = tOff < 0 ? '−' : '+';
  if (h === 0) return `${sign}${m}m`;
  return m > 0 ? `${sign}${h}h ${m}m` : `${sign}${h}h`;
}

function formatAbsTime(tOff) {
  const d = new Date((Date.now() / 1000 + tOff) * 1000);
  return d.toLocaleString('en-IN', {
    month: 'short', day: 'numeric',
    hour: '2-digit', minute: '2-digit',
    timeZone: 'Asia/Kolkata',
  }) + ' IST';
}

function setupSlider() {
  const track  = document.getElementById('track');
  const handle = document.getElementById('handle');
  const bubble = document.getElementById('time-bubble');
  const fill   = document.getElementById('rail-fill');
  const readout = document.getElementById('time-readout');

  function getTrackWidth() { return track.getBoundingClientRect().width; }

  function setPos(pos) {
    const p = Math.max(0, Math.min(1, pos));
    S.tOffset = posToTime(p);
    const pct = p * 100;
    handle.style.left = pct + '%';
    bubble.style.left = pct + '%';
    fill.style.width  = pct + '%';
    bubble.textContent = formatAbsTime(S.tOffset);
    readout.textContent = Math.abs(S.tOffset) < 60
      ? 'Now'
      : (S.tOffset < 0 ? '← ' : '→ ') + formatTimeOffset(S.tOffset);
    if (S.tOffset > 0) {
      readout.innerHTML = formatTimeOffset(S.tOffset) +
        ' &nbsp;<span class="forecast-badge">FORECAST</span>';
    }
    onTimeChange();
  }

  function posFromEvent(e) {
    const rect = track.getBoundingClientRect();
    const clientX = e.touches ? e.touches[0].clientX : e.clientX;
    return (clientX - rect.left) / rect.width;
  }

  track.addEventListener('pointerdown', (e) => {
    track.classList.add('dragging');
    track.setPointerCapture(e.pointerId);
    setPos(posFromEvent(e));
  });
  track.addEventListener('pointermove', (e) => {
    if (!track.classList.contains('dragging')) return;
    setPos(posFromEvent(e));
  });
  track.addEventListener('pointerup', () => {
    track.classList.remove('dragging');
  });

  track.addEventListener('keydown', (e) => {
    const step = e.shiftKey ? 0.005 : 0.02;
    if (e.key === 'ArrowLeft')  setPos(timeToPos(S.tOffset) - step);
    if (e.key === 'ArrowRight') setPos(timeToPos(S.tOffset) + step);
  });

  // Initialise handle position at "Now"
  setPos(NOW_POS);
}

function onTimeChange() {
  if (S.map && S.map.isStyleLoaded() && S.rain) paintRainCanvas();
  if (S.map && S.layers.rainviewer) updateRainViewerFrame();
  updateStatTiles();
}

// ── Play mode ────────────────────────────────────────────────────────────────

function setupPlayBtn() {
  const btn = document.getElementById('play-btn');
  btn.addEventListener('click', togglePlay);
}

function togglePlay() {
  S.playing = !S.playing;
  document.getElementById('play-btn').textContent = S.playing ? '⏸' : '▶';
  if (S.playing) stepPlay();
  else if (S.playTimer) { clearTimeout(S.playTimer); S.playTimer = null; }
}

function stepPlay() {
  if (!S.playing) return;
  const curPos = timeToPos(S.tOffset);
  let next = curPos + 0.015;
  if (next > 1) next = 0;
  const track = document.getElementById('track');
  // Trigger slider update
  const rect = track.getBoundingClientRect();
  const fakeX = rect.left + next * rect.width;
  // Update state directly
  S.tOffset = posToTime(next);
  const pct = next * 100;
  document.getElementById('handle').style.left = pct + '%';
  document.getElementById('rail-fill').style.width  = pct + '%';
  document.getElementById('time-bubble').textContent = formatAbsTime(S.tOffset);
  const readout = document.getElementById('time-readout');
  if (S.tOffset > 0) {
    readout.innerHTML = formatTimeOffset(S.tOffset) +
      ' &nbsp;<span class="forecast-badge">FORECAST</span>';
  } else {
    readout.textContent = Math.abs(S.tOffset) < 60
      ? 'Now'
      : '← ' + formatTimeOffset(S.tOffset);
  }
  onTimeChange();
  S.playTimer = setTimeout(stepPlay, PLAY_MS);
}

// ── Mode button ───────────────────────────────────────────────────────────────

function setupModeBtn() {
  const btn = document.getElementById('mode-btn');
  btn.addEventListener('click', () => {
    S.mode = S.mode === 'moment' ? 'total' : 'moment';
    btn.textContent = S.mode === 'moment' ? 'Total' : 'Moment';
    btn.classList.toggle('active', S.mode === 'total');
    if (S.map && S.map.isStyleLoaded()) paintRainCanvas();
  });
}

// ── RainViewer frame management ───────────────────────────────────────────────

function updateRainViewerFrame() {
  if (!S.layers.rainviewer) return;
  const frames = [...S.rv.past, ...S.rv.nowcast];
  if (!frames.length) return;

  const targetTs = Date.now() / 1000 + S.tOffset;
  let best = frames[0];
  let bestDist = Infinity;
  for (const f of frames) {
    const d = Math.abs(f.ts - targetTs);
    if (d < bestDist) { bestDist = d; best = f; }
  }

  const url = `https://tilecache.rainviewer.com${best.path}/256/{z}/{x}/{y}/4/1_1.png`;
  const src = S.map.getSource('rainviewer');
  if (src) src.setTiles([url]);
}

// ── Stat tiles ────────────────────────────────────────────────────────────────

function updateStatTiles() {
  const grid = S.rain;
  if (!grid) return;

  const nowTs = Date.now() / 1000;
  const hi1h  = getHourIdx(grid, nowTs - 3600);
  const hi24h = getHourIdx(grid, nowTs - 86400);
  const hiNow = getHourIdx(grid, nowTs);

  function avgGrid(hi) {
    let sum = 0, n = 0;
    for (let i = 0; i < grid.nlat * grid.nlon; i++) {
      sum += grid.data[hi * grid.nlat * grid.nlon + i];
      n++;
    }
    return n ? sum / n : 0;
  }

  function totalGrid(h0, h1) {
    let sum = 0, n = 0;
    for (let hi = h0; hi <= h1; hi++) {
      for (let i = 0; i < grid.nlat * grid.nlon; i++) {
        sum += grid.data[hi * grid.nlat * grid.nlon + i];
        n++;
      }
    }
    return n ? sum / (h1 - h0 + 1) : 0;
  }

  const avg1h  = avgGrid(hi1h);
  const avg24h = totalGrid(hi24h, hiNow);
  const unit = S.units === 'in' ? 'in' : 'mm';
  const factor = S.units === 'in' ? 1/25.4 : 1;

  document.getElementById('tile-last1h').textContent  = (avg1h * factor).toFixed(1);
  document.getElementById('tile-last24h').textContent = (avg24h * factor).toFixed(1);

  const nGauges = S.gauges.length;
  document.getElementById('tile-gauges').textContent = nGauges || '—';

  if (S.gauges.length) {
    const peak = Math.max(...S.gauges.map(g => g.rain_mm));
    document.getElementById('tile-peak').textContent = (peak * factor).toFixed(1);
    document.getElementById('tile-peak-label').textContent = unit + '/h';
    const pctCrit = peak > 100 ? 'crit' : peak > 50 ? 'warn' : '';
    document.getElementById('bar-peak').className = 'bar ' + pctCrit;
  }
}

// ── Sources panel ─────────────────────────────────────────────────────────────

function updateSourcesPanel() {
  const st = S.status;
  if (!st.feeds) return;

  const names = { rain: 'Rain field', forecast: 'Forecast', districts: 'District summary', gauges: 'Rain gauges', rivers: 'River levels', rainviewer: 'Radar tiles', aqi: 'Air quality (PM2.5)' };
  const rows = Object.entries(st.feeds).map(([k, v]) => {
    const cls = v.ok ? 'ok' : v.error ? 'err' : 'none';
    const age = v.age_s < 120 ? `${v.age_s}s ago` : v.age_s < 7200 ? `${Math.round(v.age_s/60)}m ago` : `${Math.round(v.age_s/3600)}h ago`;
    return `<div class="src-row">
      <span class="src-dot ${cls}"></span>
      <span class="src-name">${names[k] || k}</span>
      <span class="src-age">${v.ok ? age : (v.error || 'no data')}</span>
    </div>`;
  }).join('');

  document.getElementById('src-list').innerHTML = rows;

  // Top status dot
  const anyErr = Object.values(st.feeds).some(f => !f.ok);
  const allGood = Object.values(st.feeds).every(f => f.ok);
  const dot = document.getElementById('status-dot');
  dot.className = allGood ? 'ok' : anyErr ? 'err' : 'warn';
}

// ── Gauge/river panel lists ───────────────────────────────────────────────────

function updateGaugeList() {
  const el = document.getElementById('gauge-list');
  if (!S.gauges.length) {
    el.innerHTML = '<div style="color:var(--text-2);font-size:12px;padding:12px 0">No gauge data available — Chennai Flood Monitor endpoint not found.</div>';
    return;
  }
  const sorted = [...S.gauges].sort((a, b) => b.rain_mm - a.rain_mm).slice(0, 30);
  el.innerHTML = sorted.map(g => {
    const cls = g.rain_mm > 100 ? 'crit' : g.rain_mm > 50 ? 'warn' : '';
    return `<div class="src-row">
      <span class="src-dot ${cls || 'ok'}"></span>
      <span class="src-name">${g.name}</span>
      <span class="src-age" style="font-variant-numeric:tabular-nums">${g.rain_mm.toFixed(1)} mm</span>
    </div>`;
  }).join('');
}

function updateRiverList() {
  const el = document.getElementById('river-list');
  if (!S.rivers.length) {
    el.innerHTML = '<div style="color:var(--text-2);font-size:12px;padding:12px 0">No river data available — CWC endpoint not found.</div>';
    return;
  }
  el.innerHTML = S.rivers.map(r => {
    const pct = r.danger_m > 0 ? r.level_m / r.danger_m : 0;
    const cls = pct >= 1 ? 'err' : pct >= 0.75 ? 'warn' : 'ok';
    return `<div class="src-row">
      <span class="src-dot ${cls}"></span>
      <span class="src-name">${r.river ? r.river + ' @ ' : ''}${r.name}</span>
      <span class="src-age">${r.level_m.toFixed(2)} m</span>
    </div>`;
  }).join('');
}

function updateDistrictList() {
  const el = document.getElementById('district-list');
  if (!el) return;
  if (!S.districts.length) {
    el.innerHTML = '<div style="color:var(--text-2);font-size:12px;padding:12px 0">Loading district data…</div>';
    return;
  }
  const unit   = S.units === 'in' ? 'in' : 'mm';
  const factor = S.units === 'in' ? 1 / 25.4 : 1;
  const sorted = [...S.districts].sort((a, b) => b.rain_24h - a.rain_24h);
  el.innerHTML = sorted.map(d => {
    const cls = d.rain_24h > 115 ? 'severe' : d.rain_24h > 65 ? 'heavy' : '';
    const v1h  = (d.rain_1h      * factor).toFixed(1);
    const v24h = (d.rain_24h     * factor).toFixed(1);
    const vf   = (d.forecast_24h * factor).toFixed(1);
    return `<div class="district-row ${cls}">
      <span class="dname">${d.name}</span>
      <span class="dval">${v1h}</span>
      <span class="dval">${v24h}</span>
      <span class="dfore">${vf}</span>
    </div>`;
  }).join('');
}

// ── API polling ───────────────────────────────────────────────────────────────

async function fetchJSON(path) {
  const resp = await fetch(API + path, { headers: { 'Accept-Encoding': 'gzip' } });
  if (!resp.ok) throw new Error(`${path}: ${resp.status}`);
  return resp.json();
}

async function pollRain() {
  try {
    const raw = await fetchJSON('/api/rain');
    if (raw.error) return;
    S.rain = decodeGrid(raw);
    if (S.map && S.map.isStyleLoaded()) setupRainCanvas();
    updateStatTiles();
  } catch (e) { console.warn('rain poll:', e); }
  setTimeout(pollRain, 5 * 60 * 1000);
}

async function pollDistricts() {
  try {
    const data = await fetchJSON('/api/districts');
    if (data.error) return;
    S.districts = data.districts || [];
    updateDistrictList();
  } catch (e) { console.warn('districts poll:', e); }
  setTimeout(pollDistricts, 30 * 60 * 1000);
}

async function pollForecast() {
  try {
    const raw = await fetchJSON('/api/forecast');
    if (raw.error) return;
    S.forecast = decodeGrid(raw);
  } catch (e) { console.warn('forecast poll:', e); }
  setTimeout(pollForecast, 15 * 60 * 1000);
}

async function pollGauges() {
  try {
    const data = await fetchJSON('/api/gauges');
    S.gauges = data.stations || [];
    if (S.map && S.map.isStyleLoaded() && S.layers.gauges) addGaugeLayer();
    updateGaugeList();
    updateStatTiles();
  } catch (e) { console.warn('gauges poll:', e); }
  setTimeout(pollGauges, 5 * 60 * 1000);
}

async function pollRivers() {
  try {
    const data = await fetchJSON('/api/rivers');
    S.rivers = data.stations || [];
    if (S.map && S.map.isStyleLoaded() && S.layers.rivers) addRiverLayer();
    updateRiverList();
  } catch (e) { console.warn('rivers poll:', e); }
  setTimeout(pollRivers, 10 * 60 * 1000);
}

async function pollRainViewer() {
  try {
    const data = await fetchJSON('/api/rainviewer');
    S.rv = { past: data.past || [], nowcast: data.nowcast || [] };
    if (S.map && S.map.isStyleLoaded() && S.layers.rainviewer) addRainViewerLayer();
  } catch (e) { console.warn('rainviewer poll:', e); }
  setTimeout(pollRainViewer, 5 * 60 * 1000);
}

async function pollAqi() {
  try {
    const data = await fetchJSON('/api/aqi');
    S.aqi = data.stations || [];
    if (S.map && S.map.isStyleLoaded() && S.layers.aqi) addAqiLayer();
  } catch (e) { console.warn('aqi poll:', e); }
  setTimeout(pollAqi, 60 * 60 * 1000);
}

async function pollStatus() {
  try {
    S.status = await fetchJSON('/api/status');
    updateSourcesPanel();
  } catch (e) { console.warn('status poll:', e); }
  setTimeout(pollStatus, 30 * 1000);
}

// ── UI controls ───────────────────────────────────────────────────────────────

function setupControls() {
  // Panel
  document.getElementById('btn-panel').addEventListener('click', () => {
    S.panelOpen = !S.panelOpen;
    document.getElementById('panel').classList.toggle('open', S.panelOpen);
    document.getElementById('btn-panel').classList.toggle('active', S.panelOpen);
  });

  // Units
  document.getElementById('btn-units').addEventListener('click', () => {
    S.units = S.units === 'mm' ? 'in' : 'mm';
    document.getElementById('btn-units').textContent = S.units;
    updateStatTiles();
    updateDistrictList();
    savePrefs();
  });

  // Theme
  document.getElementById('btn-theme').addEventListener('click', toggleTheme);

  // Tabs
  document.querySelectorAll('.tab').forEach(tab => {
    tab.addEventListener('click', () => {
      document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
      document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
      tab.classList.add('active');
      document.getElementById('tab-' + tab.dataset.tab).classList.add('active');
    });
  });

  // Layer toggles
  const toggles = {
    'tog-rain':        'rain',
    'tog-forecast':    'forecast',
    'tog-rainviewer':  'rainviewer',
    'tog-gauges':      'gauges',
    'tog-rivers':      'rivers',
    'tog-aqi':         'aqi',
  };
  for (const [id, layer] of Object.entries(toggles)) {
    const el = document.getElementById(id);
    el.checked = S.layers[layer];
    el.addEventListener('change', () => {
      S.layers[layer] = el.checked;
      onLayerToggle(layer, el.checked);
    });
  }
}

function onLayerToggle(layer, on) {
  const map = S.map;
  if (!map || !map.isStyleLoaded()) return;

  if (layer === 'rain') {
    const vis = on ? 'visible' : 'none';
    if (map.getLayer('rain-layer')) map.setLayoutProperty('rain-layer', 'visibility', vis);
  }
  if (layer === 'forecast' && S.forecast) {
    // Switch canvas source when toggling forecast
    paintRainCanvas();
  }
  if (layer === 'rainviewer') {
    if (on) addRainViewerLayer(); else removeRainViewerLayer();
  }
  if (layer === 'gauges') {
    const vis = on ? 'visible' : 'none';
    if (map.getLayer('gauges-layer')) map.setLayoutProperty('gauges-layer', 'visibility', vis);
  }
  if (layer === 'rivers') {
    const vis = on ? 'visible' : 'none';
    if (map.getLayer('rivers-layer')) map.setLayoutProperty('rivers-layer', 'visibility', vis);
    if (map.getLayer('rivers-label')) map.setLayoutProperty('rivers-label', 'visibility', vis);
  }
  if (layer === 'aqi') {
    if (on) addAqiLayer(); else removeAqiLayer();
  }
  savePrefs();
}

// ── Theme ─────────────────────────────────────────────────────────────────────

function toggleTheme() {
  S.theme = S.theme === 'dark' ? 'light' : 'dark';
  applyTheme();
  savePrefs();
}

function applyTheme() {
  document.documentElement.dataset.theme = S.theme === 'light' ? 'light' : '';
  if (S.map) {
    const style = S.theme === 'dark'
      ? 'https://tiles.openfreemap.org/styles/dark'
      : 'https://tiles.openfreemap.org/styles/positron';
    S.map.setStyle(style);
    S.map.once('style.load', () => {
      if (S.rain) setupRainCanvas();
      if (S.layers.gauges) addGaugeLayer();
      if (S.layers.rivers) addRiverLayer();
      if (S.layers.rainviewer) addRainViewerLayer();
      if (S.layers.aqi && S.aqi.length) addAqiLayer();
    });
  }
}

// ── Keyboard shortcuts ────────────────────────────────────────────────────────

function setupKeyboard() {
  document.addEventListener('keydown', (e) => {
    if (e.target.tagName === 'INPUT') return;
    switch (e.key.toUpperCase()) {
      case 'P': document.getElementById('btn-panel').click(); break;
      case 'U': document.getElementById('btn-units').click(); break;
      case 'D': toggleTheme(); break;
      case 'M': document.getElementById('mode-btn').click(); break;
      case ' ': e.preventDefault(); togglePlay(); break;
    }
  });
}

// ── Prefs persistence ─────────────────────────────────────────────────────────

function savePrefs() {
  try {
    localStorage.setItem('tnrain_prefs', JSON.stringify({
      units: S.units,
      theme: S.theme,
      layers: S.layers,
    }));
  } catch {}
}

function loadPrefs() {
  try {
    const p = JSON.parse(localStorage.getItem('tnrain_prefs') || '{}');
    if (p.units)  S.units  = p.units;
    if (p.theme)  S.theme  = p.theme;
    if (p.layers) Object.assign(S.layers, p.layers);
  } catch {}
}

// ── URL sharing ───────────────────────────────────────────────────────────────

function applyURLParams() {
  const p = new URLSearchParams(location.search);
  if (p.get('units')) S.units = p.get('units');
  if (p.get('theme')) S.theme = p.get('theme');
  if (p.get('mode'))  S.mode  = p.get('mode');
}

// ── Init ──────────────────────────────────────────────────────────────────────

function init() {
  loadPrefs();
  applyURLParams();
  applyTheme();

  // Apply prefs to UI
  document.getElementById('btn-units').textContent = S.units;
  if (S.theme === 'light') document.documentElement.dataset.theme = 'light';

  setupControls();
  setupSlider();
  setupPlayBtn();
  setupModeBtn();
  setupKeyboard();
  initMap();

  // Start data polling
  pollRain();
  pollForecast();
  pollDistricts();
  pollGauges();
  pollRivers();
  pollRainViewer();
  pollAqi();
  pollStatus();
}

document.addEventListener('DOMContentLoaded', init);
