import logging
import re

import requests
from flask import current_app

logger = logging.getLogger(__name__)

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
MAX_LOCATION_CHARS = 80

WEATHER_KEYWORDS = (
    "weather",
    "forecast",
    "temperature",
    "how hot",
    "how cold",
    "rain",
    "snow",
    "humidity",
    "wind",
)
# Words that trail a location in a question but are not part of its name.
LOCATION_NOISE = {
    "today", "tonight", "now", "right", "currently", "current",
    "this", "week", "weekend", "tomorrow", "please",
}

# WMO weather interpretation codes used by Open-Meteo.
WEATHER_CODES = {
    0: "clear",
    1: "mainly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "foggy",
    48: "depositing rime fog",
    51: "light drizzle",
    53: "moderate drizzle",
    55: "dense drizzle",
    56: "light freezing drizzle",
    57: "dense freezing drizzle",
    61: "light rain",
    63: "moderate rain",
    65: "heavy rain",
    66: "light freezing rain",
    67: "heavy freezing rain",
    71: "light snow",
    73: "moderate snow",
    75: "heavy snow",
    77: "snow grains",
    80: "light rain showers",
    81: "moderate rain showers",
    82: "violent rain showers",
    85: "light snow showers",
    86: "heavy snow showers",
    95: "a thunderstorm",
    96: "a thunderstorm with light hail",
    99: "a thunderstorm with heavy hail",
}


class WeatherFallbackError(RuntimeError):
    """Live weather data could not be retrieved."""


WEATHER_PATTERN = re.compile(
    r"\b(?:" + "|".join(re.escape(word) for word in WEATHER_KEYWORDS) + r")\b",
    re.IGNORECASE,
)


def is_weather_query(prompt):
    return bool(WEATHER_PATTERN.search(prompt or ""))


def _clean_location(value):
    value = " ".join((value or "").split())

    # A question often continues after the place name ("... in Tel Aviv,
    # Israel. Find the latest ..."). Stop at the first clause boundary so the
    # geocoder receives a place name, not a sentence.
    value = re.split(r"[?!;\n]", value, maxsplit=1)[0]
    value = re.split(
        r"\.\s+(?=(?:find|include|if|explain|give|show|tell|compare|make|"
        r"use|provide|return|report|do|please)\b)",
        value,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]

    value = value.strip(" .,;:!?\"'")
    if value.lower().startswith("the "):
        value = value[4:]

    words = value.split()
    while words and words[-1].lower() in LOCATION_NOISE:
        words.pop()
    value = " ".join(words).strip(" .,;:!?\"'")
    return value[:MAX_LOCATION_CHARS]


def extract_location(prompt):
    """Best-effort location extraction from a weather question."""
    if not is_weather_query(prompt):
        return None

    match = re.search(
        r"\b(?:in|for|at|near)\s+([A-Za-z][A-Za-z .,'\-]{1,70})",
        prompt or "",
        re.IGNORECASE,
    )
    if match:
        location = _clean_location(match.group(1))
        if location:
            return location

    # Fallback: proper nouns in the prompt (e.g. "Tel Aviv weather").
    tokens = re.findall(r"[A-Za-z][A-Za-z'\-]+", prompt or "")
    proper = [
        token
        for token in tokens
        if token[:1].isupper() and token.lower() not in LOCATION_NOISE
    ]
    return _clean_location(" ".join(proper)) or None


def _format_number(value):
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number.is_integer():
        return str(int(number))
    return f"{number:.1f}"


class WeatherFallbackService:
    @staticmethod
    def _geocode(location, timeout):
        response = requests.get(
            GEOCODE_URL,
            params={
                "name": location,
                "count": 1,
                "language": "en",
                "format": "json",
            },
            timeout=timeout,
        )
        response.raise_for_status()
        results = (response.json() or {}).get("results") or []
        if not results:
            return None

        top = results[0]
        if top.get("latitude") is None or top.get("longitude") is None:
            return None

        return {
            "name": top.get("name") or location,
            "country": top.get("country") or "",
            "latitude": top["latitude"],
            "longitude": top["longitude"],
        }

    @staticmethod
    def _forecast(location, timeout):
        response = requests.get(
            FORECAST_URL,
            params={
                "latitude": location["latitude"],
                "longitude": location["longitude"],
                "timezone": "auto",
                "forecast_days": 1,
                "current": (
                    "temperature_2m,apparent_temperature,"
                    "relative_humidity_2m,weather_code,wind_speed_10m"
                ),
                "daily": (
                    "temperature_2m_max,temperature_2m_min,"
                    "precipitation_probability_max"
                ),
            },
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json() or {}

    @staticmethod
    def generate_response(prompt):
        """Return a grounded answer from Open-Meteo for weather questions."""
        if not current_app.config.get("WEATHER_FALLBACK_ENABLED", False):
            raise WeatherFallbackError("Weather fallback is disabled.")

        if not is_weather_query(prompt):
            raise WeatherFallbackError("Not a weather question.")

        location_query = extract_location(prompt)
        if not location_query:
            raise WeatherFallbackError("No location found in the question.")

        timeout = current_app.config.get("WEATHER_FALLBACK_TIMEOUT", 10)

        try:
            location = WeatherFallbackService._geocode(
                location_query, timeout
            )
            if location is None:
                raise WeatherFallbackError("Location was not recognised.")

            data = WeatherFallbackService._forecast(location, timeout)
        except WeatherFallbackError:
            raise
        except Exception as error:
            logger.warning(
                "Weather fallback failed (%s)", type(error).__name__
            )
            raise WeatherFallbackError(
                "Live weather data is unavailable."
            ) from error

        current = data.get("current") or {}
        daily = data.get("daily") or {}
        place = ", ".join(
            part for part in (location["name"], location["country"]) if part
        )

        temperature = _format_number(current.get("temperature_2m"))
        feels_like = _format_number(current.get("apparent_temperature"))
        humidity = _format_number(current.get("relative_humidity_2m"))
        wind = _format_number(current.get("wind_speed_10m"))
        high = _format_number((daily.get("temperature_2m_max") or [None])[0])
        low = _format_number((daily.get("temperature_2m_min") or [None])[0])
        rain = _format_number(
            (daily.get("precipitation_probability_max") or [None])[0]
        )
        condition = WEATHER_CODES.get(current.get("weather_code"))
        observed_at = current.get("time")

        if temperature is None:
            raise WeatherFallbackError("Weather data was incomplete.")

        summary = f"Right now in {place} it is {temperature}°C"
        if feels_like is not None:
            summary += f" (feels like {feels_like}°C)"
        if condition:
            summary += f", {condition}"
        details = []
        if humidity is not None:
            details.append(f"humidity {humidity}%")
        if wind is not None:
            details.append(f"wind {wind} km/h")
        if details:
            summary += ", with " + " and ".join(details)
        summary += "."

        forecast = []
        if high is not None:
            forecast.append(f"a high of {high}°C")
        if low is not None:
            forecast.append(f"a low of {low}°C")
        if forecast:
            summary += " Today's forecast: " + " and ".join(forecast)
            if rain is not None:
                summary += f", with a {rain}% chance of rain"
            summary += "."

        summary += " (Source: Open-Meteo"
        if observed_at:
            summary += f", observed {observed_at}"
        summary += ".)"

        return {
            "success": True,
            "provider": "open-meteo",
            "model": "open-meteo-forecast",
            "answer": summary,
            "grounded": True,
            "sources": [{
                "title": f"Open-Meteo forecast for {place}",
                "url": "https://open-meteo.com/",
                "domain": "open-meteo.com",
            }],
            "search_queries": [location_query],
            "search_provider": "open-meteo",
        }
