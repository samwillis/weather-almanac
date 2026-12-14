import { defineConfig } from "@neon/config/v1";

export default defineConfig({
  aiGateway: true,
  buckets: { "weather-reports": { access: "private" } },
  functions: {
    weather: {
      name: "Weather Almanac",
      source: ".",
      runtime: "python314",
      entrypoint: "weather.asgi:application",
      build: "python manage.py collectstatic --noinput",
      env: {
        DJANGO_SECRET_KEY: process.env.DJANGO_SECRET_KEY!,
        DJANGO_ALLOWED_HOSTS:
          process.env.DJANGO_ALLOWED_HOSTS ?? ".neon.tech,localhost,127.0.0.1",
        DJANGO_CSRF_TRUSTED_ORIGINS:
          process.env.DJANGO_CSRF_TRUSTED_ORIGINS ?? "https://*.neon.tech",
        MPLCONFIGDIR: "/tmp/weather-matplotlib",
        MPLBACKEND: "Agg",
        OPENBLAS_NUM_THREADS: "1",
        OMP_NUM_THREADS: "1",
      },
    },
  },
});
