# rack-power (bnu) — authoritative copy: scripts/raspberry-pi/bnu-raspberrypi/docker/rack-power/
FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends openssh-client \
 && rm -rf /var/lib/apt/lists/* \
 && useradd -u 1000 -m rack
WORKDIR /app
COPY rack_power.py test_rack_power.py /app/
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN python3 test_rack_power.py
HEALTHCHECK --interval=60s --timeout=5s --start-period=20s \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8796/health', timeout=4)"
CMD ["python3", "/app/rack_power.py"]
