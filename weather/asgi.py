import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "weather.settings")
os.environ.setdefault("MPLCONFIGDIR", "/tmp/weather-matplotlib")
os.environ.setdefault("MPLBACKEND", "Agg")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")

from django.core.asgi import get_asgi_application

application = get_asgi_application()
