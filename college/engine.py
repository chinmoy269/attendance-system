import math
from django.conf import settings
from django.core import signing
from django.utils import timezone


def accuracy_limit(radius):
    return settings.GPS_ACCURACY_METRES or radius


def coordinates(data, radius):
    try:
        lat, lon, accuracy = (float(data[k]) for k in ("lat", "lon", "accuracy"))
    except (KeyError, ValueError, TypeError):
        raise ValueError("Allow location access and try again.")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180 and math.isfinite(accuracy) and accuracy > 0):
        raise ValueError("Location is invalid or too imprecise. Check location services and retry.")
    limit = accuracy_limit(radius)
    if accuracy > limit:
        raise ValueError(f"Location is too imprecise ({math.ceil(accuracy)} m). Need {limit} m accuracy or better. Please retry.")
    return lat, lon


def distance_metres(lecture, data):
    lat, lon = coordinates(data, lecture.radius)
    if lecture.latitude is None or lecture.longitude is None:
        raise ValueError("Classroom location unavailable. Ask the instructor to check the session.")
    a, b = map(math.radians, (lecture.latitude, lat))
    delta = math.radians(lon - lecture.longitude)
    h = math.sin((a-b)/2)**2 + math.cos(a)*math.cos(b)*math.sin(delta/2)**2
    return 12742000 * math.asin(math.sqrt(min(1, h)))


def rotation(lecture):
    elapsed = (timezone.now() - lecture.started).total_seconds()
    return divmod(elapsed, lecture.qr_seconds)


def token(lecture, index=None):
    if index is None:
        index, _ = rotation(lecture)
    return signing.Signer(salt="attendance.qr", sep="!").sign(f"{lecture.pk}.{int(index)}.{lecture.generation}")


def decode(value):
    try:
        pk, index, generation = signing.Signer(salt="attendance.qr", sep="!").unsign(value).split(".")
        return int(pk), int(index), int(generation)
    except (ValueError, signing.BadSignature):
        return None, None, None
