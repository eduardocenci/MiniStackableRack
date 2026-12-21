# rack-power (mia) — soft shutdown in phases + WhatsApp with the phase chart + power-on
# for the mia rack on battery. Strategy: scripts/ups/mia-ups/README.md.
#
# Authoritative copy: scripts/raspberry-pi/mia-raspberrypi/docker/rack-power/
# Live build context:  mia-raspberrypi:~/rack-power/
# Debian's own python3 + python3-pil (no pip: the Pi's Docker is 32-bit arm, where
# Pillow has no wheels); fonts-dejavu-core for the chart; openssh-client for the
# forced-command keys. The offline tests run at build time.
FROM debian:bookworm-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-pil fonts-dejavu-core openssh-client tzdata \
 && rm -rf /var/lib/apt/lists/* \
 && useradd -u 1000 -m rackpower
WORKDIR /app
COPY nut.py chart.py rack_power.py test_rack_power.py /app/
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN python3 -W ignore test_rack_power.py
EXPOSE 8796
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8796/health', timeout=4)"
CMD ["python3", "/app/rack_power.py"]
