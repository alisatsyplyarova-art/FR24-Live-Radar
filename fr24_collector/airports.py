"""Airport catalog: major world hubs plus the full OurAirports Russia dataset."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from urllib.request import Request, urlopen

OURAIRPORTS_URL = "https://raw.githubusercontent.com/davidmegginson/ourairports-data/main/airports.csv"

# ICAO, IATA, name, city, country, latitude, longitude, type
WORLD_MAJOR = [
    ("KATL","ATL","Hartsfield-Jackson Atlanta International Airport","Atlanta","USA",33.6407,-84.4277,"large_airport"),
    ("KORD","ORD","Chicago O'Hare International Airport","Chicago","USA",41.9742,-87.9073,"large_airport"),
    ("KJFK","JFK","John F. Kennedy International Airport","New York","USA",40.6413,-73.7781,"large_airport"),
    ("KLAX","LAX","Los Angeles International Airport","Los Angeles","USA",33.9416,-118.4085,"large_airport"),
    ("KDFW","DFW","Dallas/Fort Worth International Airport","Dallas","USA",32.8998,-97.0403,"large_airport"),
    ("EGLL","LHR","Heathrow Airport","London","United Kingdom",51.4700,-0.4543,"large_airport"),
    ("LFPG","CDG","Charles de Gaulle Airport","Paris","France",49.0097,2.5479,"large_airport"),
    ("EDDF","FRA","Frankfurt Airport","Frankfurt","Germany",50.0379,8.5622,"large_airport"),
    ("EHAM","AMS","Amsterdam Airport Schiphol","Amsterdam","Netherlands",52.3105,4.7683,"large_airport"),
    ("LEMD","MAD","Adolfo Suárez Madrid-Barajas Airport","Madrid","Spain",40.4983,-3.5676,"large_airport"),
    ("LIRF","FCO","Leonardo da Vinci–Fiumicino Airport","Rome","Italy",41.8003,12.2389,"large_airport"),
    ("OMDB","DXB","Dubai International Airport","Dubai","UAE",25.2532,55.3657,"large_airport"),
    ("OTHH","DOH","Hamad International Airport","Doha","Qatar",25.2731,51.6081,"large_airport"),
    ("OERK","RUH","King Khalid International Airport","Riyadh","Saudi Arabia",24.9576,46.6988,"large_airport"),
    ("VIDP","DEL","Indira Gandhi International Airport","Delhi","India",28.5562,77.1000,"large_airport"),
    ("VABB","BOM","Chhatrapati Shivaji Maharaj International Airport","Mumbai","India",19.0896,72.8656,"large_airport"),
    ("WSSS","SIN","Singapore Changi Airport","Singapore","Singapore",1.3644,103.9915,"large_airport"),
    ("VHHH","HKG","Hong Kong International Airport","Hong Kong","Hong Kong",22.3080,113.9185,"large_airport"),
    ("RJTT","HND","Tokyo Haneda Airport","Tokyo","Japan",35.5494,139.7798,"large_airport"),
    ("RJAA","NRT","Narita International Airport","Tokyo","Japan",35.7720,140.3929,"large_airport"),
    ("RKSI","ICN","Incheon International Airport","Seoul","South Korea",37.4602,126.4407,"large_airport"),
    ("ZBAA","PEK","Beijing Capital International Airport","Beijing","China",40.0799,116.6031,"large_airport"),
    ("ZSPD","PVG","Shanghai Pudong International Airport","Shanghai","China",31.1443,121.8083,"large_airport"),
    ("YSSY","SYD","Sydney Kingsford Smith Airport","Sydney","Australia",-33.9399,151.1753,"large_airport"),
    ("YMML","MEL","Melbourne Airport","Melbourne","Australia",-37.6690,144.8410,"large_airport"),
    ("FAOR","JNB","O. R. Tambo International Airport","Johannesburg","South Africa",-26.1367,28.2411,"large_airport"),
    ("SBGR","GRU","São Paulo/Guarulhos International Airport","São Paulo","Brazil",-23.4356,-46.4731,"large_airport"),
    ("SAEZ","EZE","Ministro Pistarini International Airport","Buenos Aires","Argentina",-34.8222,-58.5358,"large_airport"),
    ("CYYZ","YYZ","Toronto Pearson International Airport","Toronto","Canada",43.6777,-79.6248,"large_airport"),
    ("MMMX","MEX","Mexico City International Airport","Mexico City","Mexico",19.4363,-99.0721,"large_airport"),
    ("UUEE","SVO","Sheremetyevo International Airport","Moscow","Russia",55.9726,37.4146,"large_airport"),
    ("UUDD","DME","Domodedovo International Airport","Moscow","Russia",55.4088,37.9063,"large_airport"),
    ("ULLI","LED","Pulkovo Airport","Saint Petersburg","Russia",59.8003,30.2625,"large_airport"),
    ("USSS","SVX","Koltsovo Airport","Yekaterinburg","Russia",56.7431,60.8027,"large_airport"),
    ("UNNT","OVB","Novosibirsk Tolmachevo Airport","Novosibirsk","Russia",55.0126,82.6507,"large_airport"),
    ("UWWW","KUF","Kurumoch International Airport","Samara","Russia",53.5049,50.1643,"large_airport"),
    ("URSS","AER","Sochi International Airport","Sochi","Russia",43.4499,39.9566,"large_airport"),
    ("UBBB","GYD","Heydar Aliyev International Airport","Baku","Azerbaijan",40.4675,50.0467,"large_airport"),
]

def _record(row: dict) -> dict:
    return {
        "icao": row.get("icao", ""), "iata": row.get("iata", ""),
        "name": row.get("name", ""), "municipality": row.get("municipality", ""),
        "country": row.get("country", ""), "latitude": float(row["latitude"]),
        "longitude": float(row["longitude"]), "type": row.get("type", ""),
    }

def bundled_airports() -> list[dict]:
    return [
        {"icao": a[0], "iata": a[1], "name": a[2], "municipality": a[3],
         "country": a[4], "latitude": a[5], "longitude": a[6], "type": a[7]}
        for a in WORLD_MAJOR
    ]

def _sort_airports(items: list[dict]) -> list[dict]:
    """Sort airports by city and then by airport name, ignoring case."""
    return sorted(items, key=lambda item: (
        str(item.get("municipality") or "").strip().casefold(),
        str(item.get("name") or "").strip().casefold(),
        str(item.get("country") or "").strip().casefold(),
    ))


def _unique_airports(items: list[dict]) -> list[dict]:
    unique = {}
    for item in items:
        key = item.get("icao") or item.get("ident") or (
            item.get("name"), item.get("latitude"), item.get("longitude")
        )
        unique[key] = item
    return list(unique.values())


def load_airports(cache_path: str | Path) -> list[dict]:
    path = Path(cache_path)
    if not path.exists():
        return _sort_airports(bundled_airports())
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return _sort_airports(_unique_airports(
                bundled_airports() + [item for item in data if isinstance(item, dict)]
            ))
    except (OSError, json.JSONDecodeError):
        pass
    return _sort_airports(bundled_airports())

def download_airport_catalog(cache_path: str | Path, timeout: int = 30) -> list[dict]:
    request = Request(OURAIRPORTS_URL, headers={"User-Agent": "FR24Collector/0.1"})
    with urlopen(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(raw))
    records = []
    for row in reader:
        airport_type = row.get("type", "")
        country_code = row.get("iso_country", "")
        is_russian_airport = country_code == "RU" and airport_type in {
            "large_airport", "medium_airport", "small_airport", "heliport", "seaplane_base"
        }
        is_world_major = airport_type == "large_airport"
        if not (is_russian_airport or is_world_major):
            continue
        try:
            item = _record({
                "icao": row.get("ident", "") if len(row.get("ident", "")) == 4 else "",
                "iata": row.get("iata_code", ""), "name": row.get("name", ""),
                "municipality": row.get("municipality", ""),
                "country": "Russia" if country_code == "RU" else row.get("iso_country", ""),
                "latitude": row.get("latitude_deg"), "longitude": row.get("longitude_deg"),
                "type": row.get("type", ""),
            })
        except (TypeError, ValueError):
            continue
        item["ident"] = row.get("ident", "")
        records.append(item)
    records.sort(key=lambda item: (item["country"], item["municipality"], item["name"]))
    records = _unique_airports(bundled_airports() + records)
    path = Path(cache_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    return _sort_airports(records)


def download_russian_airports(cache_path: str | Path, timeout: int = 30) -> list[dict]:
    """Backward-compatible alias for the expanded airport catalog downloader."""
    return download_airport_catalog(cache_path, timeout=timeout)
