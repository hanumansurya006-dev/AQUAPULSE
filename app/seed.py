"""Bengaluru reference data: wards, flood hotspots, places, BMTC routes.

The hotspot list and coordinates are approximate public landmarks used for a
college demonstration, not official BBMP flood boundaries.
"""

from __future__ import annotations

import math

# ---------------------------------------------------------------- zones (wards)
# id, name, centre (lat, lon), radius_km, rainfall_factor
_ZONE_DEFS = [
    ("bommanahalli", "Bommanahalli (Silk Board)", 12.9080, 77.6220, 3.4, 1.06),
    ("bellandur", "Bellandur", 12.9300, 77.6800, 3.1, 1.04),
    ("mahadevapura", "Mahadevapura", 12.9850, 77.7000, 3.3, 0.98),
    ("hebbal", "Hebbal", 13.0350, 77.5970, 3.0, 1.02),
    ("yelahanka", "Yelahanka", 13.1000, 77.5960, 3.6, 0.94),
    ("central", "Central (Majestic / KR Circle)", 12.9680, 77.5800, 3.0, 1.00),
    ("whitefield", "Whitefield", 12.9700, 77.7450, 3.7, 0.92),
    ("south", "South (Jayanagar / BTM)", 12.9000, 77.5700, 3.6, 0.90),
    ("electronic-city", "Electronic City", 12.8700, 77.6600, 3.2, 0.96),
]


def zone_boundary(center: tuple[float, float], radius_km: float, points: int = 12) -> list[list[float]]:
    """Build an approximate ward polygon as a GeoJSON linear ring."""

    lat, lon = center
    ring: list[list[float]] = []
    for index in range(points):
        angle = 2 * math.pi * index / points
        wobble = 0.86 + 0.14 * ((index * 5) % 7) / 6
        dlat = (radius_km * wobble / 110.574) * math.sin(angle)
        dlon = (radius_km * wobble / (111.320 * math.cos(math.radians(lat)))) * math.cos(angle)
        ring.append([round(lon + dlon, 5), round(lat + dlat, 5)])
    ring.append(ring[0])
    return ring


ZONES: list[dict] = [
    {
        "id": zone_id,
        "name": name,
        "lat": lat,
        "lon": lon,
        "radius_km": radius,
        "rain_factor": rain_factor,
        "boundary": zone_boundary((lat, lon), radius),
    }
    for zone_id, name, lat, lon, radius, rain_factor in _ZONE_DEFS
]

ZONE_BY_ID = {zone["id"]: zone for zone in ZONES}

# ------------------------------------------------------------------- hotspots
# id, name, zone, lat, lon, elevation(1=low basin), drainage(1=poor), history(1=worst)
_HOTSPOT_DEFS = [
    ("silk-board", "Silk Board Junction", "bommanahalli", 12.9177, 77.6238, 0.92, 0.90, 0.95,
     "Outer Ring Road at Silk Board; Rajakaluve overflow and flyover underpass ponding."),
    ("agara", "Agara Lake Junction", "bommanahalli", 12.9224, 77.6408, 0.80, 0.78, 0.74,
     "Agara lake spillway backs up onto the ORR service road during cloudbursts."),
    ("madiwala", "Madiwala Market", "bommanahalli", 12.9226, 77.6094, 0.84, 0.70, 0.66,
     "Market drain choke points; knee-deep water after 30 minutes of heavy rain."),
    ("bellandur", "Bellandur ORR", "bellandur", 12.9260, 77.6762, 0.95, 0.92, 0.97,
     "Bellandur lake outlet crossing; chronic waterlogging on both carriageways."),
    ("marathahalli", "Marathahalli Bridge", "mahadevapura", 12.9580, 77.7010, 0.72, 0.80, 0.85,
     "Bridge underpass and service-road drains overflow into the main carriageway."),
    ("mahadevapura", "Mahadevapura Outer Ring Road", "mahadevapura", 12.9901, 77.6970, 0.88, 0.86, 0.80,
     "Low-lying ORR stretch beside the drain; ponding blocks the left lane."),
    ("kr-puram", "KR Puram Hanging Bridge", "mahadevapura", 13.0074, 77.6950, 0.66, 0.74, 0.60,
     "River-side approach floods when the lake chain discharges."),
    ("hebbal", "Hebbal Underpass", "hebbal", 13.0358, 77.5970, 0.90, 0.84, 0.90,
     "Underpass sump pumps are undersized; water rises within 20 minutes."),
    ("yelahanka", "Yelahanka Underpass", "yelahanka", 13.0946, 77.5908, 0.86, 0.92, 0.72,
     "Rail underpass with a single stormwater outlet; frequent full closure."),
    ("kr-circle", "KR Circle", "central", 12.9634, 77.5845, 0.78, 0.82, 0.70,
     "Heritage drain network surcharges; slow drainage around the circle."),
    ("majestic", "Majestic Underpass", "central", 12.9767, 77.5713, 0.74, 0.76, 0.64,
     "Bus-stand approach underpass collects runoff from the station apron."),
    ("whitefield-itpl", "Whitefield ITPL Main Road", "whitefield", 12.9698, 77.7500, 0.62, 0.68, 0.55,
     "Newer drains but large impervious area; lane flooding at the ITPL junction."),
    ("ecity-toll", "Electronic City Toll Gate", "electronic-city", 12.8456, 77.6603, 0.70, 0.72, 0.62,
     "Elevated expressway runoff discharged at the toll plaza service road."),
]

HOTSPOTS: list[dict] = [
    {
        "id": hotspot_id,
        "name": name,
        "zone_id": zone_id,
        "lat": lat,
        "lon": lon,
        "elevation_factor": elevation,
        "drainage_factor": drainage,
        "history_factor": history,
        "description": description,
    }
    for hotspot_id, name, zone_id, lat, lon, elevation, drainage, history, description in _HOTSPOT_DEFS
]

HOTSPOT_BY_ID = {spot["id"]: spot for spot in HOTSPOTS}

# ------------------------------------------------------- place gazetteer (BLR)
# name, aliases, lat, lon, area label
_PLACES = [
    ("Avalahalli (Yelahanka)", ["avalahalli", "avalahalli yelahanka", "avalhalli"], 13.0744, 77.5948, "North"),
    ("Yelahanka", ["yelahanka", "yelahanka new town", "yalahanka"], 13.1007, 77.5963, "North"),
    ("Yelahanka Underpass", ["yelahanka underpass", "yelahanka rail underpass"], 13.0946, 77.5908, "North"),
    ("Hebbal", ["hebbal", "hebbal flyover", "hebbal underpass"], 13.0358, 77.5970, "North"),
    ("Kempegowda International Airport", ["airport", "blr airport", "kempegowda airport", "kia"], 13.1986, 77.7066, "Devanahalli"),
    ("Majestic", ["majestic", "kempegowda bus station", "kbs", "majestic bus stand"], 12.9767, 77.5713, "Central"),
    ("KR Circle", ["kr circle", "k r circle", "krcircle", "cubbon park"], 12.9634, 77.5845, "Central"),
    ("KR Market", ["kr market", "city market", "kr market bus stand"], 12.9634, 77.5772, "Central"),
    ("Silk Board", ["silk board", "silk board junction", "silkboard", "silk board flyover"], 12.9177, 77.6238, "South-East"),
    ("Bellandur", ["bellandur", "bellandur orr", "bellandur lake"], 12.9260, 77.6762, "South-East"),
    ("Agara", ["agara", "agara lake", "agara junction"], 12.9224, 77.6408, "South-East"),
    ("Marathahalli", ["marathahalli", "marathahalli bridge", "marathalli"], 12.9580, 77.7010, "East"),
    ("Mahadevapura", ["mahadevapura", "mahadevpur"], 12.9901, 77.6970, "East"),
    ("KR Puram", ["kr puram", "k r puram", "krpuram", "hanging bridge"], 13.0074, 77.6950, "East"),
    ("Whitefield", ["whitefield", "itpl", "whitefield itpl"], 12.9698, 77.7500, "East"),
    ("Hoodi", ["hoodi", "hoodi circle"], 12.9910, 77.7150, "East"),
    ("Kadugodi", ["kadugodi", "kadugodi tree park"], 12.9950, 77.7600, "East"),
    ("Electronic City", ["electronic city", "ecity", "electronic city phase 1", "infosys ecity"], 12.8456, 77.6603, "South"),
    ("HSR Layout", ["hsr", "hsr layout", "hsr sector 2"], 12.9116, 77.6474, "South-East"),
    ("Koramangala", ["koramangala", "koramangala 5th block", "forum mall"], 12.9352, 77.6245, "South-East"),
    ("BTM Layout", ["btm", "btm layout", "btm 2nd stage"], 12.9166, 77.6101, "South"),
    ("Madiwala", ["madiwala", "madiwala market", "madiwala checkpost"], 12.9226, 77.6094, "South"),
    ("Jayanagar", ["jayanagar", "jayanagar 4th block"], 12.9250, 77.5938, "South"),
    ("JP Nagar", ["jp nagar", "j p nagar", "jp nagar 6th phase"], 12.9063, 77.5857, "South"),
    ("Banashankari", ["banashankari", "banashankari bda"], 12.9255, 77.5468, "South"),
    ("Basavanagudi", ["basavanagudi", "bull temple"], 12.9420, 77.5750, "South"),
    ("Indiranagar", ["indiranagar", "indira nagar", "100 feet road"], 12.9784, 77.6408, "East"),
    ("Domlur", ["domlur", "domlur flyover"], 12.9609, 77.6387, "East"),
    ("CV Raman Nagar", ["cv raman nagar", "c v raman nagar"], 12.9850, 77.6600, "East"),
    ("Ulsoor", ["ulsoor", "ulsoor lake"], 12.9816, 77.6206, "Central"),
    ("Frazer Town", ["frazer town", "frazer town mosque road"], 13.0007, 77.6130, "Central"),
    ("Malleshwaram", ["malleshwaram", "malleswaram"], 13.0031, 77.5643, "North-West"),
    ("Rajajinagar", ["rajajinagar", "rajaji nagar"], 12.9915, 77.5525, "West"),
    ("Yeshwantpur", ["yeshwantpur", "yeshwanthpur", "ypr"], 13.0238, 77.5511, "North-West"),
    ("Peenya", ["peenya", "peenya industrial area"], 13.0300, 77.5200, "North-West"),
    ("Vijayanagar", ["vijayanagar", "vijaya nagar"], 12.9720, 77.5350, "West"),
    ("Kengeri", ["kengeri", "kengeri bus terminal"], 12.9100, 77.4850, "West"),
    ("Hennur", ["hennur", "hennur road"], 13.0350, 77.6400, "North"),
    ("Nagawara", ["nagawara", "manyata tech park"], 13.0450, 77.6250, "North"),
    ("Sarjapur Road", ["sarjapur", "sarjapur road", "wipro corporate office"], 12.9010, 77.6870, "South-East"),
    ("Panathur", ["panathur", "panathur s cross"], 12.9357, 77.7044, "East"),
]

GAZETTEER: list[dict] = [
    {
        "name": name,
        "aliases": aliases,
        "lat": lat,
        "lon": lon,
        "area": area,
        "display": f"{name}, Bengaluru",
    }
    for name, aliases, lat, lon, area in _PLACES
]

# ---------------------------------------------------------------------- BMTC
STOPS: list[dict] = [
    {"id": "MAJ", "name": "Majestic (Kempegowda Bus Station)", "lat": 12.9767, "lon": 77.5713},
    {"id": "KBS", "name": "Shantinagar Bus Station", "lat": 12.9560, "lon": 77.5970},
    {"id": "AIR", "name": "Kempegowda Airport", "lat": 13.1986, "lon": 77.7066},
    {"id": "ECITY", "name": "Electronic City Phase 1", "lat": 12.8456, "lon": 77.6603},
    {"id": "SILK", "name": "Silk Board Junction", "lat": 12.9177, "lon": 77.6238},
    {"id": "MAD", "name": "Madiwala", "lat": 12.9226, "lon": 77.6094},
    {"id": "BTM", "name": "BTM Layout", "lat": 12.9166, "lon": 77.6101},
    {"id": "BELL", "name": "Bellandur", "lat": 12.9260, "lon": 77.6762},
    {"id": "AGA", "name": "Agara Junction", "lat": 12.9224, "lon": 77.6408},
    {"id": "MAR", "name": "Marathahalli Bridge", "lat": 12.9580, "lon": 77.7010},
    {"id": "MHD", "name": "Mahadevapura", "lat": 12.9901, "lon": 77.6970},
    {"id": "KRP", "name": "KR Puram", "lat": 13.0074, "lon": 77.6950},
    {"id": "WF", "name": "Whitefield (ITPL)", "lat": 12.9698, "lon": 77.7500},
    {"id": "HEB", "name": "Hebbal", "lat": 13.0358, "lon": 77.5970},
    {"id": "YEL", "name": "Yelahanka", "lat": 13.1007, "lon": 77.5963},
    {"id": "YPR", "name": "Yeshwantpur", "lat": 13.0238, "lon": 77.5511},
    {"id": "KRM", "name": "KR Market", "lat": 12.9634, "lon": 77.5772},
    {"id": "KRC", "name": "KR Circle", "lat": 12.9634, "lon": 77.5845},
    {"id": "BAN", "name": "Banashankari", "lat": 12.9255, "lon": 77.5468},
    {"id": "IND", "name": "Indiranagar", "lat": 12.9784, "lon": 77.6408},
    {"id": "DOM", "name": "Domlur", "lat": 12.9609, "lon": 77.6387},
    {"id": "KOR", "name": "Koramangala", "lat": 12.9352, "lon": 77.6245},
    {"id": "HSR", "name": "HSR Layout", "lat": 12.9116, "lon": 77.6474},
    {"id": "JAY", "name": "Jayanagar", "lat": 12.9250, "lon": 77.5938},
    {"id": "SHIV", "name": "Shivajinagar", "lat": 12.9860, "lon": 77.5980},
]

# id, short, long, class, stop ids, headway, start, end, in_vehicle_min
_ROUTE_DEFS = [
    ("kias-9", "KIA-9", "Majestic - Hebbal - Kempegowda Airport", "Vayu Vajra",
     ["MAJ", "HEB", "AIR"], 30, "04:30", "23:00", 65),
    ("kias-9a", "KIA-9A", "Shantinagar - Hebbal - Kempegowda Airport", "Vayu Vajra",
     ["KBS", "HEB", "AIR"], 45, "05:00", "22:30", 70),
    ("356", "356", "Electronic City - Silk Board - Majestic", "Ordinary",
     ["ECITY", "SILK", "MAD", "MAJ"], 20, "05:00", "23:00", 75),
    ("365", "365", "Electronic City - Silk Board - Majestic - Yeshwantpur", "Ordinary",
     ["ECITY", "SILK", "MAD", "MAJ", "YPR"], 30, "05:00", "23:00", 115),
    ("500d", "500D", "Silk Board - Bellandur - Marathahalli - KR Puram - Whitefield", "Ordinary",
     ["SILK", "BELL", "MAR", "KRP", "WF"], 15, "05:00", "23:00", 65),
    ("v500d", "V-500D", "Vajra AC: Silk Board - Bellandur - Marathahalli - Whitefield", "Vajra AC",
     ["SILK", "BELL", "MAR", "KRP", "WF"], 20, "05:30", "22:30", 58),
    ("335e", "335E", "Majestic - Indiranagar - KR Puram - Whitefield", "Ordinary",
     ["MAJ", "SHIV", "IND", "KRP", "WF"], 20, "05:00", "23:00", 70),
    ("314", "314", "KR Puram - Mahadevapura - Indiranagar - Majestic", "Ordinary",
     ["KRP", "MHD", "IND", "MAJ"], 15, "05:00", "23:00", 55),
    ("401k", "401K", "Yeshwantpur - Hebbal - Majestic - KR Market - Banashankari", "Ordinary",
     ["YPR", "HEB", "MAJ", "KRM", "BAN"], 20, "05:00", "23:00", 75),
    ("500k", "500K", "Hebbal - Majestic - KR Market - Banashankari", "Ordinary",
     ["HEB", "MAJ", "KRC", "KRM", "BAN"], 20, "05:00", "23:00", 60),
    ("285", "285", "Majestic - Hebbal - Yelahanka", "Ordinary",
     ["MAJ", "HEB", "YEL"], 25, "05:00", "22:30", 50),
    ("201", "201", "Majestic - Domlur - Koramangala - HSR Layout", "Ordinary",
     ["MAJ", "SHIV", "DOM", "KOR", "HSR"], 20, "05:00", "23:00", 48),
    ("333", "333", "Majestic - Koramangala - Marathahalli - Bellandur", "Ordinary",
     ["MAJ", "KOR", "MAR", "BELL"], 25, "05:15", "22:30", 55),
    ("600", "600", "Hebbal - KR Puram - Mahadevapura - Marathahalli", "Ordinary",
     ["HEB", "KRP", "MHD", "MAR"], 30, "05:30", "22:00", 60),
]

BUS_ROUTES: list[dict] = [
    {
        "id": route_id,
        "short_name": short,
        "long_name": long_name,
        "service_class": service_class,
        "stop_ids": stop_ids,
        "headway_minutes": headway,
        "service_start": start,
        "service_end": end,
        "in_vehicle_minutes": in_vehicle,
    }
    for route_id, short, long_name, service_class, stop_ids, headway, start, end, in_vehicle in _ROUTE_DEFS
]

FARES: list[dict] = [
    {"service_class": "Ordinary", "base_fare": 10.0, "per_stage": 4.0, "max_fare": 65.0},
    {"service_class": "Vajra AC", "base_fare": 20.0, "per_stage": 8.0, "max_fare": 120.0},
    {"service_class": "Vayu Vajra", "base_fare": 40.0, "per_stage": 15.0, "max_fare": 260.0},
]

CITY_WIDE_HOTSPOT = {"id": "city", "name": "Bengaluru", "lat": 12.9716, "lon": 77.5946}
