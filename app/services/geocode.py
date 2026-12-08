"""Geocoding biased to Bengaluru.

Local gazetteer matches win so the demo is instant and works offline.  When a
query is not recognised, Nominatim is used with the city viewbox and an
Indian language ``Accept-Language`` header.
"""

from __future__ import annotations

import difflib
import logging
import re
import unicodedata
from typing import Any

from app.cache import JsonCache
from app.config import Settings
from app.http_client import UpstreamClient
from app.seed import CITY_WIDE_HOTSPOT, GAZETTEER
from app.timeutil import iso_utc

logger = logging.getLogger("aquapulse.geocode")

GEOCODE_CACHE_SEC = 600

# Common spoken/written names in the languages offered by the microphone.
LOCAL_NAMES: dict[str, list[str]] = {
    "Yelahanka": ["ಯಲಹಂಕ", "येलहंका", "யலஹங்கா", "యెలహంక"],
    "Yelahanka Underpass": ["ಯಲಹಂಕ ಅಂಡರ್‌ಪಾಸ್"],
    "Hebbal": ["ಹೆಬ್ಬಾಳ", "हेब्बल", "ஹெப்பால்", "హెబ్బల్"],
    "Majestic": ["ಮೆಜೆಸ್ಟಿಕ್", "मजेस्टिक", "மெஜெஸ்டிக்", "మెజెస్టిక్"],
    "Silk Board": ["ಸಿಲ್ಕ್ ಬೋರ್ಡ್", "सिल्क बोर्ड", "சில்க் போர்டு", "సిల్క్ బోర్డ్"],
    "Bellandur": ["ಬೆಳ್ಳಂದೂರು", "बेलंदूर", "பெல்லந்தூர்", "బెల్లందూర్"],
    "Marathahalli": ["ಮಾರತ್ತಹಳ್ಳಿ", "मराठाहल्ली", "மாரத்தஹள்ளி", "మరాఠాహళ్ళి"],
    "Whitefield": ["ವೈಟ್‌ಫೀಲ್ಡ್", "व्हाइटफील्ड", "வொயிட்ஃபீல்ட்", "వైట్‌ఫీల్డ్"],
    "Kempegowda International Airport": ["ವಿಮಾನ ನಿಲ್ದಾಣ", "हवाई अड्डा", "விமான நிலையம்", "విమానాశ్రయం"],
    "KR Circle": ["ಕೆಆರ್ ಸರ್ಕಲ್", "केआर सर्कल"],
    "Avalahalli (Yelahanka)": ["ಅವಲಹಳ್ಳಿ", "अवलहल्ली"],
    "Electronic City": ["ಎಲೆಕ್ಟ್ರಾನಿಕ್ ಸಿಟಿ", "इलेक्ट्रॉनिक सिटी"],
    "Koramangala": ["ಕೋರಮಂಗಲ", "कोरमंगला"],
    "Indiranagar": ["ಇಂದಿರಾನಗರ", "इंदिरानगर"],
    "Banashankari": ["ಬನಶಂಕರಿ", "बनशंकरी"],
    "Yeshwantpur": ["ಯಶವಂತಪುರ", "यशवंतपुर"],
    "KR Market": ["ಕೆಆರ್ ಮಾರ್ಕೆಟ್", "केआर मार्केट"],
}

LANGUAGE_TAGS = {"en": "en-IN", "kn": "kn-IN", "hi": "hi-IN", "ta": "ta-IN", "te": "te-IN"}


def normalise(text: str) -> str:
    value = unicodedata.normalize("NFKD", (text or "").strip().casefold())
    value = re.sub(r"[^\w\s\u0900-\u0DFF]", " ", value)
    return re.sub(r"\s+", " ", value).strip()


class GeocodeService:
    def __init__(self, settings: Settings, client: UpstreamClient, cache: JsonCache) -> None:
        self.settings = settings
        self.client = client
        self.cache = cache
        self.last_error: str | None = None

    # ------------------------------------------------------------------- local
    def _place(self, entry: dict, *, source: str, score: float = 100.0) -> dict:
        return {
            "name": entry["name"],
            "display_name": entry.get("display") or f"{entry['name']}, Bengaluru",
            "lat": entry["lat"],
            "lon": entry["lon"],
            "area": entry.get("area"),
            "source": source,
            "score": round(score, 1),
        }

    def local_matches(self, query: str) -> list[dict]:
        needle = normalise(query)
        if not needle:
            return []

        scored: list[tuple[float, dict]] = []
        for entry in GAZETTEER:
            aliases = [entry["name"], *entry["aliases"], *LOCAL_NAMES.get(entry["name"], [])]
            best = 0.0
            for alias in aliases:
                candidate = normalise(alias)
                if not candidate:
                    continue
                if candidate == needle:
                    best = max(best, 100.0)
                elif candidate.startswith(needle) or needle in candidate:
                    best = max(best, 92.0 - min(10, abs(len(candidate) - len(needle))))
                else:
                    ratio = difflib.SequenceMatcher(None, needle, candidate).ratio()
                    if ratio >= 0.68:
                        best = max(best, ratio * 88)
            if best:
                scored.append((best, entry))

        scored.sort(key=lambda item: (-item[0], item[1]["name"]))
        seen: set[str] = set()
        results = []
        for score, entry in scored:
            if entry["name"] in seen:
                continue
            seen.add(entry["name"])
            results.append(self._place(entry, source="local", score=score))
            if len(results) >= 5:
                break
        return results

    # ----------------------------------------------------------------- external
    async def nominatim(self, query: str, lang: str = "en") -> list[dict]:
        cache_key = f"geocode:{normalise(query)}:{lang}"
        cached, age = await self.cache.get(cache_key)
        if cached is not None and age is not None and age <= GEOCODE_CACHE_SEC:
            return cached

        min_lon, min_lat, max_lon, max_lat = self.settings.city_bbox
        try:
            payload = await self.client.get_json(
                f"{self.settings.nominatim_base_url}/search",
                params={
                    "q": f"{query}, Bengaluru, Karnataka",
                    "format": "jsonv2",
                    "limit": 6,
                    "countrycodes": "in",
                    "addressdetails": 1,
                    "viewbox": f"{min_lon},{max_lat},{max_lon},{min_lat}",
                    "bounded": 0,
                },
                headers={"Accept-Language": LANGUAGE_TAGS.get(lang, "en-IN")},
                retries=0,
            )
        except Exception as exc:
            self.last_error = str(exc)
            logger.warning("Nominatim failed for %r: %s", query, exc)
            return []

        results = []
        for item in payload if isinstance(payload, list) else []:
            try:
                lat = float(item["lat"])
                lon = float(item["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            inside = min_lat <= lat <= max_lat and min_lon <= lon <= max_lon
            results.append(
                {
                    "name": (item.get("name") or item.get("display_name", "").split(",")[0]) or query,
                    "display_name": item.get("display_name", f"{query}, Bengaluru"),
                    "lat": lat,
                    "lon": lon,
                    "area": "Bengaluru" if inside else "Outside city",
                    "source": "nominatim",
                    "score": 80.0 if inside else 55.0,
                    "inside_city": inside,
                }
            )
        results.sort(key=lambda item: (not item.get("inside_city", True), -item["score"]))
        results = results[:5]
        await self.cache.set(cache_key, results)
        return results

    # -------------------------------------------------------------------- query
    async def search(self, query: str, lang: str = "en") -> dict:
        query = (query or "").strip()
        if len(query) < 2:
            return {
                "query": query,
                "lang": lang,
                "results": [],
                "source": "none",
                "degraded": False,
                "message": "Type at least two characters.",
            }

        local = self.local_matches(query)
        if local and local[0]["score"] >= 78:
            return {
                "query": query,
                "lang": lang,
                "results": local,
                "source": "local",
                "degraded": False,
                "message": "Matched the Bengaluru place gazetteer.",
            }

        external = await self.nominatim(query, lang)
        if external:
            combined = local + [item for item in external if normalise(item["name"]) != normalise(local[0]["name"] if local else "")]
            return {
                "query": query,
                "lang": lang,
                "results": combined[:6],
                "source": "local+nominatim",
                "degraded": False,
                "message": "Resolved with OpenStreetMap Nominatim.",
            }

        return {
            "query": query,
            "lang": lang,
            "results": local,
            "source": "local" if local else "none",
            "degraded": self.last_error is not None,
            "message": "No match found. Try a landmark or area name such as Hebbal or Silk Board.",
        }

    async def resolve(self, text: str, lang: str = "en") -> dict:
        """Resolve free text (or ``lat,lon``) to one place or raise LookupError."""

        text = (text or "").strip()
        if not text:
            raise LookupError("Empty location")

        if re.fullmatch(r"-?\d{1,2}\.\d+\s*,\s*-?\d{1,3}\.\d+", text):
            lat_text, lon_text = [part.strip() for part in text.split(",")]
            lat, lon = float(lat_text), float(lon_text)
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise LookupError("Coordinates out of range")
            return {
                "name": f"{lat:.4f}, {lon:.4f}",
                "display_name": f"Pinned location ({lat:.4f}, {lon:.4f})",
                "lat": lat,
                "lon": lon,
                "area": "Pinned",
                "source": "coords",
                "score": 100.0,
            }

        response = await self.search(text, lang)
        if not response["results"]:
            raise LookupError(f"Could not find “{text}” in Bengaluru")
        best = response["results"][0]
        if best.get("inside_city") is False:
            logger.info("Resolved %r outside the city bbox", text)
        return best

    def suggest(self, limit: int = 10) -> list[dict]:
        popular = {
            "Avalahalli (Yelahanka)",
            "Yelahanka",
            "Silk Board",
            "Bellandur",
            "Hebbal",
            "Majestic",
            "Marathahalli",
            "Whitefield",
            "Electronic City",
            "Kempegowda International Airport",
            "KR Circle",
            "Agara",
        }
        entries = [entry for entry in GAZETTEER if entry["name"] in popular]
        return [self._place(entry, source="local", score=100.0) for entry in entries[:limit]]


def city_center() -> dict:
    return {
        "name": CITY_WIDE_HOTSPOT["name"],
        "display_name": "Bengaluru city centre",
        "lat": CITY_WIDE_HOTSPOT["lat"],
        "lon": CITY_WIDE_HOTSPOT["lon"],
        "area": "Central",
        "source": "default",
        "score": 100.0,
    }


def generated_at() -> str:
    return iso_utc()
