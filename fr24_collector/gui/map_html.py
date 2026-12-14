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
.plane-marker {{ width:42px; height:42px; position:relative; display:flex; align-items:center; justify-content:center; pointer-events:auto; }}
.plane-marker::after {{ content:''; display:none; position:absolute; inset:2px; border:2px dashed #ff9b32; border-radius:4px; filter:drop-shadow(0 0 2px #172b3d); pointer-events:none; }}
.plane-marker.selected::after {{ display:block; }}
.plane-body {{ width:34px; height:38px; overflow:visible; transform-origin:50% 50%; filter:drop-shadow(0 1px 2px rgba(0,0,0,.9)); pointer-events:none; }}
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
  let pendingFlightSelection = null;
  function sendFlightSelection(selection) {{
    if (window.fr24Bridge) {{
      window.fr24Bridge.selectFlight(selection.id, JSON.stringify(selection.flight || {{}}));
      pendingFlightSelection = null;
    }} else {{
      pendingFlightSelection = selection;
    }}
  }}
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
    markers.forEach((marker, key) => {{
      marker.setZIndexOffset(key === selectedId ? 1000 : 0);
      const flight = marker._fr24Flight || {{}};
      marker.setIcon(flightIcon(flight.track, key === selectedId));
    }});
  }}
  function selectFlight(id, flight) {{
    highlightFlight(id);
    sendFlightSelection({{ id:selectedId, flight:flight || {{}} }});
  }}
  function flightIcon(track, selected) {{
    const heading = Number.isFinite(Number(track)) ? ((Number(track) % 360) + 360) % 360 : 0;
    const selectedClass = selected ? ' selected' : '';
    const plane = '<svg class="plane-body" viewBox="-16 -24 32 48" aria-hidden="true" style="transform:rotate(' + heading + 'deg)">' +
      '<line x1="0" y1="-17" x2="0" y2="-24" stroke="#b07bff" stroke-width="1.5" stroke-linecap="round"/>' +
      '<polygon points="0,-16 2,-10 2,-4 12,5 12,2 2,-4 2,9 5,13 5,15 0,13 -5,15 -5,13 -2,9 -2,-4 -12,2 -12,5 -2,-4 -2,-10" fill="#F8C024" stroke="#4b3a0b" stroke-width=".8" stroke-linejoin="round"/>' +
      '</svg>';
    return L.divIcon({{ className:'plane-div-icon', iconSize:[42,42], iconAnchor:[21,21],
      html:'<div class="plane-marker' + selectedClass + '">' + plane + '</div>' }});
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
          marker = L.marker(point, {{ icon:flightIcon(flight.track, id === selectedId), keyboard:true, title:flight.callsign || id }}).addTo(map);
          marker.on('click', () => {{ selectFlight(id, marker._fr24Flight); marker.openTooltip(); }});
          markers.set(id, marker);
        }} else {{
          marker.setLatLng(point);
        }}
        marker._fr24Flight = flight;
        marker.setIcon(flightIcon(flight.track, id === selectedId));
        marker.setZIndexOffset(id === selectedId ? 1000 : 0);
        const card = flightCard(flight);
        if (marker.getTooltip()) marker.setTooltipContent(card);
        else marker.bindTooltip(card, {{ permanent:false, sticky:true, direction:'top', className:'flight-card-tooltip', opacity:0.97, offset:[0,-12] }});
      }});
      markers.forEach((marker, id) => {{
        if (!visibleIds.has(id)) {{ map.removeLayer(marker); markers.delete(id); }}
      }});
    }},
    selectFlight: selectFlight,
    fireFlightMarkerClick: function(id) {{
      const marker = markers.get(String(id));
      if (!marker) return false;
      marker.fire('click');
      return true;
    }},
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
          const catalogIndex = Number(airport._catalog_index);
          if (window.fr24Bridge && Number.isInteger(catalogIndex) && catalogIndex >= 0) {{
            window.fr24Bridge.selectAirport(catalogIndex);
          }}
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

  let bridgeInitializing = false;
  let bridgeReady = false;
  function initializeBridge(attempt) {{
    if (bridgeReady || bridgeInitializing) return;
    const transport = (typeof qt !== 'undefined' && qt.webChannelTransport) ? qt.webChannelTransport : null;
    if (typeof QWebChannel !== 'undefined' && transport) {{
      bridgeInitializing = true;
      new QWebChannel(transport, channel => {{
        window.fr24Bridge = channel.objects.bridge;
        bridgeReady = Boolean(window.fr24Bridge);
        bridgeInitializing = false;
        if (pendingFlightSelection) sendFlightSelection(pendingFlightSelection);
        window.fr24Bridge.mapReady();
      }});
      return;
    }}
    if (attempt < 50) window.setTimeout(() => initializeBridge(attempt + 1), 100);
  }}
  initializeBridge(0);
}})();
</script>
</body>
</html>"""
