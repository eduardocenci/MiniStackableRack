# tv-painel — go2rtc + the Python compositor that draws the bg TV page.
# go2rtc's image already ships ffmpeg 8 and Python 3 (/usr/local/bin/python3);
# the Python libraries come from pip (musllinux wheels).
FROM alexxit/go2rtc:1.9.14
RUN python3 -m pip install --no-cache-dir --break-system-packages \
        numpy==2.3.5 pillow==12.0.0 matplotlib==3.10.7 requests==2.32.5 \
    || python3 -m pip install --no-cache-dir numpy==2.3.5 pillow==12.0.0 matplotlib==3.10.7 requests==2.32.5
COPY app/ /app/
COPY go2rtc.yaml /config/go2rtc.yaml
ENV MPLCONFIGDIR=/tmp/mpl
