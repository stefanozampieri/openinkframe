"""Open-Meteo weather + geocoding (no API key needed).

Cached for 1 hour — this is also what limits the dashboard to at most one
panel refresh per hour.
"""
import time

import requests

_cache = {"t": 0, "key": None, "data": None}


def geocode(city):
    r = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                     params={"name": city, "count": 1}, timeout=10)
    r.raise_for_status()
    res = (r.json().get("results") or [])
    if not res:
        return None
    hit = res[0]
    return {"name": hit["name"], "country": hit.get("country_code", ""),
            "lat": hit["latitude"], "lon": hit["longitude"]}


def forecast(lat, lon):
    key = (round(lat, 3), round(lon, 3))
    if _cache["data"] and _cache["key"] == key and time.time() - _cache["t"] < 3600:
        return _cache["data"]
    r = requests.get("https://api.open-meteo.com/v1/forecast", params={
        "latitude": lat, "longitude": lon,
        "current": "temperature_2m,apparent_temperature,weather_code,"
                   "relative_humidity_2m,wind_speed_10m,wind_direction_10m,"
                   "wind_gusts_10m",
        "hourly": "temperature_2m,apparent_temperature,precipitation_probability,"
                  "precipitation,wind_speed_10m,weather_code",
        "daily": "sunrise,sunset,weather_code,temperature_2m_max,"
                 "temperature_2m_min,uv_index_max",
        "timezone": "auto", "forecast_days": 3,
    }, timeout=10)
    r.raise_for_status()
    data = r.json()
    _cache.update(t=time.time(), key=key, data=data)
    return data


# WMO weather code -> (icon name, label); order = severity (worst last)
_TABLE = [
    ({0}, "sun", "Clear sky"),
    ({1, 2}, "partly", "Partly cloudy"),
    ({3}, "cloud", "Overcast"),
    ({45, 48}, "fog", "Fog"),
    ({51, 53, 55, 56, 57}, "rain", "Drizzle"),
    ({61, 63, 65, 66, 67, 80, 81, 82}, "rain", "Rain"),
    ({71, 73, 75, 77, 85, 86}, "snow", "Snow"),
    ({95, 96, 99}, "storm", "Thunderstorm"),
]


def describe(code):
    for codes, icon, label in _TABLE:
        if code in codes:
            return icon, label
    return "cloud", "-"


def severity(code):
    for rank, (codes, _, _) in enumerate(_TABLE):
        if code in codes:
            return rank
    return 2


def day_parts(data, day_index=0):
    """Aggregate hourly data into morning/midday/afternoon/evening blocks."""
    parts = [("MORNING", 6, 11), ("MIDDAY", 11, 14),
             ("AFTERNOON", 14, 18), ("EVENING", 18, 23)]
    hh = data["hourly"]
    date = data["daily"]["time"][day_index]
    out = []
    for label, h0, h1 in parts:
        idx = [i for i, t in enumerate(hh["time"])
               if t[:10] == date and h0 <= int(t[11:13]) < h1]
        if not idx:
            continue
        temps = [hh["temperature_2m"][i] for i in idx]
        code = max((hh["weather_code"][i] for i in idx), key=severity)
        out.append({
            "label": label,
            "tmin": round(min(temps)), "tmax": round(max(temps)),
            "wind": round(max(hh["wind_speed_10m"][i] for i in idx)),
            "rain_prob": max(hh["precipitation_probability"][i] or 0 for i in idx),
            "rain_mm": round(sum(hh["precipitation"][i] or 0 for i in idx), 1),
            "icon": describe(code)[0],
        })
    return out
