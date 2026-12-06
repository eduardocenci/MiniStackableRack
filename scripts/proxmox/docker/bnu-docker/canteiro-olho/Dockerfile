FROM python:3.12-slim
ENV CACTUS_TELEMETRY=0 PYTHONUNBUFFERED=1 TZ=America/Sao_Paulo
RUN pip install --no-cache-dir cactus-compute==4.3.1 pillow tzdata
# Baixa o motor e os pesos do Mirage (22 MB) na construção: em uso o container não precisa da internet.
RUN python -c "import cactus; cactus.Mirage()"
WORKDIR /app
COPY olho.py painel.html ./
EXPOSE 8797
CMD ["python", "olho.py"]
