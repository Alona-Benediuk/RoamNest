
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from math import radians, sin, cos, sqrt, atan2


PHOTON_API_URL = "https://photon.komoot.io/api/"


class AddressNotFoundError(Exception):
    """The address was not found by Photon."""


class GeocodingServiceError(Exception):
    """Photon service is unavailable or returned an invalid response."""


def get_coordinates(address, city, country):
    """
    Convert an address into latitude and longitude using Photon.
    Returns (latitude, longitude).
    """

    query = ", ".join(
        part.strip()
        for part in (address, city, country)
        if part and part.strip()
    )

    if not query:
        raise AddressNotFoundError("Address is empty.")

    params = urlencode({
        "q": query,
        "limit": 1,
    })

    request = Request(
        f"{PHOTON_API_URL}?{params}",
        headers={
            "User-Agent": "RoamNest/1.0 (property geocoding)"
        },
    )

    try:
        with urlopen(request, timeout=10) as response:
            data = json.loads(response.read().decode("utf-8"))

    except (HTTPError, URLError, TimeoutError, OSError):
        raise GeocodingServiceError(
            "Address search service is temporarily unavailable."
        )

    except (json.JSONDecodeError, UnicodeDecodeError):
        raise GeocodingServiceError(
            "Invalid response from address search service."
        )

    features = data.get("features", [])

    if not features:
        raise AddressNotFoundError(
            "The specified address could not be found."
        )

    try:
        coordinates = features[0]["geometry"]["coordinates"]

        longitude = float(coordinates[0])
        latitude = float(coordinates[1])

    except (KeyError, IndexError, TypeError, ValueError):
        raise GeocodingServiceError(
            "Invalid coordinates received from Photon."
        )

    if not (
        -90 <= latitude <= 90
        and -180 <= longitude <= 180
    ):
        raise GeocodingServiceError(
            "Received coordinates are outside valid ranges."
        )

    return latitude, longitude


def get_city_center_coordinates(city, country):
    """
    Get city center coordinates using Photon.
    Returns (latitude, longitude).
    """

    query = ", ".join(
        part.strip()
        for part in (city, country)
        if part and part.strip()
    )

    if not query:
        raise AddressNotFoundError("City is empty.")

    params = urlencode({
        "q": query,
        "limit": 5,
    })

    request = Request(
        f"{PHOTON_API_URL}?{params}",
        headers={
            "User-Agent": "RoamNest/1.0 (city center geocoding)"
        },
    )

    try:
        with urlopen(request, timeout=10) as response:
            data = json.loads(response.read().decode("utf-8"))

    except (HTTPError, URLError, TimeoutError, OSError):
        raise GeocodingServiceError(
            "City search service is temporarily unavailable."
        )

    except (json.JSONDecodeError, UnicodeDecodeError):
        raise GeocodingServiceError(
            "Invalid response from city search service."
        )

    features = data.get("features", [])

    city_features = [
        feature
        for feature in features
        if feature.get("properties", {}).get("osm_key") == "place"
        and feature.get("properties", {}).get("osm_value")
        in {"city", "town", "village", "municipality"}
    ]

    if not city_features:
        raise AddressNotFoundError(
            "The specified city could not be found."
        )

    try:
        coordinates = city_features[0]["geometry"]["coordinates"]

        longitude = float(coordinates[0])
        latitude = float(coordinates[1])

    except (KeyError, IndexError, TypeError, ValueError):
        raise GeocodingServiceError(
            "Invalid city coordinates received from Photon."
        )

    if not (
        -90 <= latitude <= 90
        and -180 <= longitude <= 180
    ):
        raise GeocodingServiceError(
            "City coordinates are outside valid ranges."
        )

    return latitude, longitude


def calculate_distance(latitude1, longitude1, latitude2, longitude2):
    """
    Calculate straight-line distance between two coordinates.
    Returns distance in kilometers.
    """

    earth_radius = 6371.0

    latitude1 = radians(float(latitude1))
    longitude1 = radians(float(longitude1))
    latitude2 = radians(float(latitude2))
    longitude2 = radians(float(longitude2))

    latitude_difference = latitude2 - latitude1
    longitude_difference = longitude2 - longitude1

    a = (
        sin(latitude_difference / 2) ** 2
        + cos(latitude1)
        * cos(latitude2)
        * sin(longitude_difference / 2) ** 2
    )

    c = 2 * atan2(sqrt(a), sqrt(1 - a))

    return round(earth_radius * c, 2)