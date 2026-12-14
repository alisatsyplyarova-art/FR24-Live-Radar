# FR24 Collector

Desktop radar for collecting FlightRadar24 LiveFeed data, displaying current aircraft on an interactive map, and maintaining a local flight/aircraft/track archive.

## Current desktop application

The active application is the new **FR24 Collector** (PySide6 + Leaflet), launched through `main.py`. The older research utilities and legacy radar scripts remain in the repository but are not the entry point for the new GUI.

### Radar screen

- Search and select an airport by name, city, IATA or ICAO code directly above the map; suggestions appear while typing.
- Airport choices are sorted alphabetically by city, then by airport name. Clicking an airport marker immediately fills the search field and selects it as the radar center.
- Aircraft use heading-rotated airplane icons. Always-visible map cards show configurable fields (callsign, speed, altitude, origin/destination, flight number, type, registration and ICAO24); choose visible fields in Settings.
- Selecting an airport recenters the map and updates the primary LiveFeed radar area.
- Airport markers on the map can also be clicked to select that airport as the radar center.
- Manual latitude/longitude entry updates both the map and the primary collection area.
- Live aircraft markers are refreshed from Collector flight-update events. Aircraft not seen for 120 seconds are removed from the live map.
- The airport catalog contains all OurAirports aerodrome types in Russia and large airports worldwide.

### Connect FlightRadar24 LiveFeed

The Collector needs a local HAR capture containing a valid request to:

`https://data-feed.flightradar24.com/fr24.feed.api.v1.Feed/LiveFeed`

1. Open the application and go to **Настройки**.
2. Select your local HAR file in **Локальный HAR-файл** and save settings.
3. Return to **Радар**, select an airport or enter coordinates, then click **Запустить сбор**.
4. The status bar reports LiveFeed cycles and the number of received aircraft.

If `www.flightradar24.com.har` is placed next to the executable, the application attempts to detect it automatically. Otherwise select it manually. A valid HAR file is private: do not commit it, upload it to public issue trackers, or share it with other people.

The request loader uses an allowlist of headers and deliberately discards Cookie and Authorization headers. The HAR file itself remains on the user's computer.

### Build and run from source

Install Python 3.12+ and the dependencies:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements-collector.txt -r requirements-gui.txt
python main.py
```

Windows executable builds are produced by the **Windows GUI build and smoke test** GitHub Actions workflow.

### Local data

Settings are stored in the user's application configuration directory (on Windows: `%LOCALAPPDATA%\FR24Collector\config\settings.json`). Flight, aircraft, track history, captures and logs are stored locally under the Collector data root. The new architecture uses ordinary files and directories; it does not require SQLite or another database.

## Legacy research tools

The repository root still contains earlier FR24 experiments such as `live_collector.py`, `fr24_radar.py`, decoder utilities and capture-analysis scripts. These are retained for compatibility and research. Use `main.py` for the current FR24 Collector GUI.

## Responsible use

Use FlightRadar24 in accordance with its terms and applicable laws. Do not publish HAR captures, cookies, authorization headers, account data, raw captures or personal configuration.
