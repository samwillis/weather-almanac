"""Settings for numerical and HTTP unit tests, with no external services."""
import os

os.environ.setdefault("DJANGO_SECRET_KEY", "weather-almanac-tests-only")
os.environ.setdefault("DATABASE_URL", "postgresql://localhost/weather_almanac_tests")

from .settings import *  # noqa: F403

DATABASES = {"default": {"ENGINE": "django.db.backends.dummy"}}
ALLOWED_HOSTS = ["testserver", "localhost", "127.0.0.1"]
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
