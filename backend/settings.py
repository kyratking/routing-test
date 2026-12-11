import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

DEBUG = os.environ.get("DEBUG", "1") == "1"
SECRET_KEY = os.environ.get("SECRET_KEY") or ("dev-only-not-secret" if DEBUG else "")
if not SECRET_KEY:
    raise ImproperlyConfigured("Set SECRET_KEY when DEBUG is 0.")
ALLOWED_HOSTS = os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
INSTALLED_APPS = ["planner"]
# CommonMiddleware first so ALLOWED_HOSTS also guards the files WhiteNoise serves.
MIDDLEWARE = ["django.middleware.common.CommonMiddleware", "whitenoise.middleware.WhiteNoiseMiddleware"]
ROOT_URLCONF = "planner.urls"
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
USE_TZ = True
TIME_ZONE = "UTC"
# The built frontend (npm run build), served at / next to the API.
WHITENOISE_ROOT = Path(__file__).resolve().parent.parent / "frontend" / "dist"
WHITENOISE_INDEX_FILE = True
LOGGING = {"version": 1, "disable_existing_loggers": False,
           "handlers": {"console": {"class": "logging.StreamHandler"}, "null": {"class": "logging.NullHandler"}},
           "root": {"handlers": ["console"], "level": "WARNING"},
           # Scanners send forged Host headers constantly; the 400 is enough, skip the traceback.
           "loggers": {"django.security.DisallowedHost": {"handlers": ["null"], "propagate": False}}}
