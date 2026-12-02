FROM python:3.13-slim

LABEL org.opencontainers.image.title="NetworkOverlap"
LABEL org.opencontainers.image.description="Real-time network speed, latency, and interface telemetry monitor"
LABEL org.opencontainers.image.source="https://github.com/muhzahjr07/networkoverlap"
LABEL org.opencontainers.image.licenses="MIT"

WORKDIR /app
RUN pip install --no-cache-dir psutil>=6.0.0
COPY win32_utils.py network_monitor.py cli.py ./

ENTRYPOINT ["python", "cli.py"]
