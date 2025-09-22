from fastapi import FastAPI, Query, HTTPException
from pydantic import BaseModel
import requests, math

app = FastAPI(title="Nearest Hospitals API", version="1.1.0")

HEADERS = {"User-Agent": "HospitalFinder/1.1 (contact: you@example.com)"}

class Hospital(BaseModel):
    name: str
    distance_km: float
    lat: float
    lon: float
    address_display: str

class ResponseModel(BaseModel):
    input_location: str
    resolved_lat: float
    resolved_lon: float
    resolved_display_name: str
    results: list[Hospital]

def haversine_km(lat1, lon1, lat2, lon2):
    R = 6371.0088
    from math import radians, sin, cos, asin, sqrt
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat/2)**2 + cos(radians(lat1))*cos(radians(lat2))*sin(dlon/2)**2
    return 2 * R * asin(sqrt(a))

def uniform_place_display(address: dict):
    city = address.get("city") or address.get("town") or address.get("village")            or address.get("municipality") or address.get("suburb") or ""
    state = address.get("state") or address.get("region") or address.get("province") or ""
    country = address.get("country") or ""
    parts = [p for p in [city, state, country] if p]
    return ", ".join(parts) if parts else (address.get("display_name") or "Unknown")

def geocode_location(q: str):
    if "," in q:
        a, b = q.split(",", 1)
        try:
            lat, lon = float(a.strip()), float(b.strip())
            r = requests.get("https://nominatim.openstreetmap.org/reverse",
                             params={"lat": lat, "lon": lon, "format": "json", "zoom": 12, "addressdetails": 1},
                             headers=HEADERS, timeout=15)
            disp = uniform_place_display(r.json().get("address", {})) if r.ok else "Coordinates"
            return lat, lon, disp
        except ValueError:
            pass
    r = requests.get("https://nominatim.openstreetmap.org/search",
                     params={"q": q, "format": "json", "addressdetails": 1, "limit": 1},
                     headers=HEADERS, timeout=15)
    r.raise_for_status()
    data = r.json()
    if not data:
        raise HTTPException(status_code=404, detail="Location not found.")
    item = data[0]
    lat, lon = float(item["lat"]), float(item["lon"])
    address = item.get("address", {})
    display = uniform_place_display(address)
    return lat, lon, display

def overpass_hospitals(lat: float, lon: float, radius_m: int = 10000):
    q = f"""
    [out:json][timeout:25];
    (
      node["amenity"="hospital"](around:{radius_m},{lat},{lon});
      way["amenity"="hospital"](around:{radius_m},{lat},{lon});
      relation["amenity"="hospital"](around:{radius_m},{lat},{lon});
    );
    out center tags;
    """
    r = requests.post("https://overpass-api.de/api/interpreter", data=q, headers=HEADERS, timeout=60)
    r.raise_for_status()
    return r.json().get("elements", [])

def extract_name(tags: dict):
    return tags.get("name") or tags.get("official_name") or tags.get("name:en") or "Unnamed Hospital"

def format_address(tags: dict, lat: float, lon: float):
    parts = [tags.get(k) for k in ["addr:housenumber","addr:street","addr:suburb","addr:city","addr:state","addr:country"] if tags.get(k)]
    if parts:
        return ", ".join(parts)
    try:
        r = requests.get("https://nominatim.openstreetmap.org/reverse",
                         params={"lat": lat, "lon": lon, "format":"json", "zoom": 14, "addressdetails":1},
                         headers=HEADERS, timeout=10)
        if r.ok:
            return uniform_place_display(r.json().get("address", {}))
    except Exception:
        pass
    return "Address unavailable"

@app.get("/nearest-hospitals", response_model=ResponseModel)
def nearest_hospitals(
    location: str = Query(..., description="Address/landmark or 'lat,lon'"),
    radius_m: int = Query(10000, ge=1000, le=20000),
    max_results: int = Query(5, ge=1, le=10)
):
    lat, lon, resolved_display = geocode_location(location)
    elements = overpass_hospitals(lat, lon, radius_m)
    items = []
    for el in elements:
        tags = el.get("tags", {})
        c = el.get("center") or {}
        hlat = el.get("lat") or c.get("lat")
        hlon = el.get("lon") or c.get("lon")
        if hlat is None or hlon is None:
            continue
        dist = haversine_km(lat, lon, float(hlat), float(hlon))
        if dist <= radius_m/1000.0 + 1e-9:
            items.append({
                "name": extract_name(tags),
                "distance_km": round(dist, 3),
                "lat": float(hlat),
                "lon": float(hlon),
                "address_display": format_address(tags, float(hlat), float(hlon)),
            })
    items.sort(key=lambda x: x["distance_km"])
    items = items[:max_results]
    return {
        "input_location": location,
        "resolved_lat": lat,
        "resolved_lon": lon,
        "resolved_display_name": resolved_display,
        "results": items
    }
