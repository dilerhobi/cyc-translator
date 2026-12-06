# Çeviri hattının GitHub Actions çalıştırıcı imajı. Özel içerik (domain/, prompts/) İMAJDA YOK: çalışırken R2'den alınır.
FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/dilerhobi/cyc-translator"
ENV DEBIAN_FRONTEND=noninteractive PIP_NO_CACHE_DIR=1 PYTHONUNBUFFERED=1 PATH=/opt/venv/bin:$PATH
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-venv pandoc git ca-certificates \
      libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
      fonts-liberation fonts-dejavu-core fonts-droid-fallback \
    && rm -rf /var/lib/apt/lists/*
COPY requirements-runner.txt /tmp/requirements-runner.txt
RUN python3 -m venv /opt/venv && pip install -r /tmp/requirements-runner.txt
