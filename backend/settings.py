import os
from pathlib import Path

# Tiny .env reader so the HERE key stays out of the code; real environment variables win.
_env = Path(__file__).with_name(".env")
if _env.exists():
    for _line in _env.read_text().splitlines():
        _k, _sep, _v = _line.partition("=")
        if _sep and not _k.lstrip().startswith("#"):
            os.environ.setdefault(_k.strip(), _v.strip().strip("\"'"))
HERE_API_KEY = os.environ.get("HERE_API_KEY", "")

SECRET_KEY = "dev-only-not-secret"
DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
INSTALLED_APPS = ["planner"]
MIDDLEWARE = []
ROOT_URLCONF = "planner.urls"
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
USE_TZ = True
