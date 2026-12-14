"""Safe Leaflet HTML generator; kept independent from the optional Qt GUI runtime."""
from __future__ import annotations

import html
import json
import math
from urllib.parse import urlsplit


DEFAULT_TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
DEFAULT_ATTRIBUTION = "© OpenStreetMap contributors"


class MapConfigurationError(ValueError):
    pass


def validate_tile_url(tile_url: str) -> str:
    if not isinstance(tile_url, str) or not tile_url.strip():
        raise MapConfigurationError("Map tile URL must not be empty")
    value = tile_url.strip()
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.netloc:
        raise MapConfigurationError("Map tile URL must use HTTPS")
    for token in ("{z}", "{x}", "{y}"):
        if token not in value:
            raise MapConfigurationError(f"Map tile URL is missing {token}")
    remainder = value.replace("{z}", "").replace("{x}", "").replace("{y}", "")
    if "{" in remainder or "}" in remainder:
        raise MapConfigurationError("Unsupported placeholder in map tile URL")
    return value


def build_map_html(
    *,
    tile_url: str = DEFAULT_TILE_URL,
    attribution: str = DEFAULT_ATTRIBUTION,
    center: tuple[float, float] = (40.0, 50.0),
    zoom: int = 5,
    max_zoom: int = 19,
) -> str:
    url = validate_tile_url(tile_url)
    if not isinstance(attribution, str) or not attribution.strip() or len(attribution) > 500:
        raise MapConfigurationError("Map attribution must be non-empty and <= 500 characters")
    if len(center) != 2 or any(not math.isfinite(float(value)) for value in center):
        raise MapConfigurationError("Map center must contain two finite coordinates")
    latitude, longitude = map(float, center)
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise MapConfigurationError("Map center is outside geographic bounds")
    if isinstance(zoom, bool) or not isinstance(zoom, int) or not 1 <= zoom <= max_zoom:
        raise MapConfigurationError("Map zoom is outside allowed range")
    if isinstance(max_zoom, bool) or not isinstance(max_zoom, int) or not 1 <= max_zoom <= 22:
        raise MapConfigurationError("max_zoom must be an integer between 1 and 22")

    tile_json = json.dumps(url, ensure_ascii=True).replace("</", "<\\/")
    attribution_json = json.dumps(html.escape(attribution.strip()), ensure_ascii=False)
    center_json = json.dumps([latitude, longitude])
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"
 integrity="sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=" crossorigin="">
<style>
html, body, #map {{ height: 100%; width: 100%; margin: 0; padding: 0; background: #e8edf1; }}
.leaflet-container {{ font-family: sans-serif; }}
.leaflet-control-attribution {{ font-size: 10px; }}
.plane-div-icon {{ background: transparent; border: 0; }}
.plane-marker {{ width: 28px; height: 28px; display:flex; align-items:center; justify-content:center; color:#124b82; font-size:25px; line-height:28px; text-shadow:0 0 2px #fff, 1px 1px 2px #fff; transform-origin:50% 50%; }}
.flight-card-tooltip {{ background:rgba(255,255,255,.96); border:1px solid #315a7d; border-radius:5px; box-shadow:0 1px 5px rgba(0,0,0,.35); color:#172b3d; padding:4px 7px; white-space:normal; min-width:105px; max-width:190px; font-size:11px; line-height:1.35; }}
.flight-card-tooltip:before {{ display:none; }}
.flight-card-title {{ font-weight:700; color:#123e63; }}
.flight-card-row {{ white-space:nowrap; }}
#map-error {{ display:none; position:absolute; z-index:1000; top:12px; left:50%; transform:translateX(-50%); padding:8px 12px; background:#fff; border:1px solid #c44; border-radius:6px; color:#922; }}
</style>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"
 integrity="sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=" crossorigin=""></script>
<script src="qrc:///qtwebchannel/qwebchannel.js"></script>
</head>
<body>
<div id="map"></div><div id="map-error">Map library could not be loaded. Check internet access.</div>
<script>
(function() {{
  if (!window.L) {{ document.getElementById('map-error').style.display = 'block'; return; }}
  const map = L.map('map', {{ preferCanvas: true, zoomControl: true }}).setView({center_json}, {zoom});
  L.tileLayer({tile_json}, {{
    maxZoom: {max_zoom},
    attribution: {attribution_json},
    updateWhenIdle: true,
    keepBuffer: 2
  }}).addTo(map);

  const markers = new Map();
  const airportLayer = L.layerGroup().addTo(map);
  let selectedId = null;
  let trackLayer = null;
  function escapeHtml(value) {{
    return String(value ?? '').replace(/[&<>"']/g, ch => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[ch]));
  }}
  function styleFor(id) {{
    const selected = String(id) === selectedId;
    return {{ radius: selected ? 9 : 6, color: selected ? '#ffffff' : '#142d4e',
      weight: selected ? 3 : 1.5, fillColor: selected ? '#f0a43a' : '#2c83d5',
      fillOpacity: 0.95 }};
  }}
  function highlightFlight(id) {{
    selectedId = String(id);
    markers.forEach((marker, key) => marker.setZIndexOffset(key === selectedId ? 1000 : 0));
  }}
  function selectFlight(id) {{
    highlightFlight(id);
    if (window.fr24Bridge) window.fr24Bridge.selectFlight(selectedId);
  }}
  function flightIcon(track) {{
    const heading = Number.isFinite(Number(track)) ? ((Number(track) % 360) + 360) % 360 : 0;
    return L.divIcon({{ className:'plane-div-icon', iconSize:[28,28], iconAnchor:[14,14],
      html:'<div class="plane-marker" style="transform:rotate(' + heading + 'deg)"><svg viewBox="0 0 24 24" width="25" height="25" aria-hidden="true"><path d="M12 1.1c-.75 0-1.25.7-1.48 1.55L8.7 9.8 2.15 13.2c-.55.28-.9.84-.9 1.45v1.1l7.1-1.75-.9 5.25-2.15 1.55v1.2l6.7-1.65 6.7 1.65v-1.2l-2.15-1.55-.9-5.25 7.1 1.75v-1.1c0-.61-.35-1.17-.9-1.45L15.3 9.8l-1.82-7.15C13.25 1.8 12.75 1.1 12 1.1z" fill="currentColor" stroke="#fff" stroke-width=".7" stroke-linejoin="round"/></svg></div>' }});
  }}
  function flightCard(flight) {{
    const fields = Object.assign({{ callsign:true, speed:true, altitude:true, origin:true, destination:true,
      flight_number:false, aircraft_type:false, registration:false, icao24:false }}, flight.card_fields || {{}});
    const rows = [];
    const add = (enabled, label, value, suffix) => {{
      if (!enabled) return;
      const shown = value === null || value === undefined || value === '' ? '—' : escapeHtml(value);
      rows.push('<div class="flight-card-row">' + label + ': ' + shown + (shown !== '—' ? (suffix || '') : '') + '</div>');
    }};
    const callsign = flight.callsign || flight.flight_number || flight.fr24_id || 'Рейс';
    if (fields.callsign) rows.push('<div class="flight-card-title">' + escapeHtml(callsign) + '</div>');
    add(fields.flight_number, 'Рейс', flight.flight_number);
    add(fields.speed, 'Скорость', flight.speed, ' kt');
    add(fields.altitude, 'Высота', flight.altitude, ' ft');
    add(fields.origin, 'Вылет', flight.origin);
    add(fields.destination, 'Назначение', flight.destination);
    add(fields.aircraft_type, 'Тип', flight.aircraft_type);
    add(fields.registration, 'Регистрация', flight.registration);
    add(fields.icao24, 'ICAO24', flight.icao24);
    return '<div>' + rows.join('') + '</div>';
  }}
  window.fr24Map = {{
    updateFlights: function(items) {{
      const visibleIds = new Set();
      (items || []).forEach(flight => {{
        if (flight.fr24_id == null || flight.latitude == null || flight.longitude == null || !Number.isFinite(Number(flight.latitude)) || !Number.isFinite(Number(flight.longitude))) return;
        const id = String(flight.fr24_id);
        visibleIds.add(id);
        const point = [Number(flight.latitude), Number(flight.longitude)];
        let marker = markers.get(id);
        if (!marker) {{
          marker = L.marker(point, {{ icon:flightIcon(flight.track), keyboard:true, title:flight.callsign || id }}).addTo(map);
          marker.on('click', () => selectFlight(id));
          markers.set(id, marker);
        }} else {{
          marker.setLatLng(point);
          marker.setIcon(flightIcon(flight.track));
        }}
        const card = flightCard(flight);
        if (marker.getTooltip()) marker.setTooltipContent(card);
        else marker.bindTooltip(card, {{ permanent:true, direction:'right', className:'flight-card-tooltip', opacity:0.97, offset:[10,0] }});
      }});
      markers.forEach((marker, id) => {{
        if (!visibleIds.has(id)) {{ map.removeLayer(marker); markers.delete(id); }}
      }});
    }},
    selectFlight: selectFlight,
    setAirports: function(items) {{
      airportLayer.clearLayers();
      (items || []).forEach(airport => {{
        const lat = Number(airport.latitude), lon = Number(airport.longitude);
        if (!Number.isFinite(lat) || !Number.isFinite(lon) || lat < -90 || lat > 90 || lon < -180 || lon > 180) return;
        const code = airport.iata || airport.icao || airport.ident || '';
        const name = escapeHtml(airport.name || 'Airport');
        const city = escapeHtml(airport.municipality || '');
        const country = escapeHtml(airport.country || '');
        const marker = L.circleMarker([lat, lon], {{ radius: 4, color: '#183d2b', weight: 1, fillColor: '#55b879', fillOpacity: 0.9 }});
        marker.bindPopup('<b>' + name + '</b><br>' + escapeHtml(code) + '<br>' + city + (country ? ', ' + country : ''));
        marker.bindTooltip(escapeHtml(code || name));
        marker.on('click', () => {{
          const selection = String(airport.icao || airport.ident || airport.iata || airport.name || airport.municipality || '');
          if (window.fr24Bridge && selection) window.fr24Bridge.selectAirport(selection);
        }});
        marker.addTo(airportLayer);
      }});
    }},
    centerOnFlight: function(id, zoomLevel) {{
      const marker = markers.get(String(id));
      if (marker) map.setView(marker.getLatLng(), zoomLevel || Math.max(map.getZoom(), 8));
      highlightFlight(id);
    }},
    centerOnCoordinates: function(latitude, longitude, zoomLevel) {{
      if (!Number.isFinite(Number(latitude)) || !Number.isFinite(Number(longitude))) return;
      const lat = Number(latitude), lon = Number(longitude);
      if (lat < -90 || lat > 90 || lon < -180 || lon > 180) return;
      map.setView([lat, lon], zoomLevel || Math.max(map.getZoom(), 8), {{ animate: true }});
    }},
    removeFlight: function(id) {{
      const marker = markers.get(String(id));
      if (marker) {{ map.removeLayer(marker); markers.delete(String(id)); }}
    }},
    setTrack: function(points) {{
      if (trackLayer) map.removeLayer(trackLayer);
      const valid = (points || []).filter(p => Number.isFinite(Number(p.latitude)) && Number.isFinite(Number(p.longitude)))
        .map(p => [Number(p.latitude), Number(p.longitude)]);
      if (valid.length > 1) trackLayer = L.polyline(valid, {{ color: '#e28b24', weight: 3, opacity: 0.9 }}).addTo(map);
    }},
    clearTrack: function() {{ if (trackLayer) map.removeLayer(trackLayer); trackLayer = null; }},
    getView: function() {{ return {{ center: map.getCenter(), zoom: map.getZoom() }}; }}
  }};
  map.on('moveend zoomend', function() {{
    if (!window.fr24Bridge) return;
    const center = map.getCenter();
    window.fr24Bridge.updateView(center.lat, center.lng, map.getZoom());
  }});

  if (window.qt && window.qt.webChannelTransport && window.QWebChannel) {{
    new QWebChannel(qt.webChannelTransport, channel => {{ window.fr24Bridge = channel.objects.bridge; }});
  }}
}})();
</script>
</body>
</html>"""
