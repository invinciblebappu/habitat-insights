# Build from the repository root:  docker build -f server/Dockerfile -t habitat-server .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    HABITAT_SCHEMA_DIR=/app/contracts/schemas

RUN useradd --create-home --uid 10001 habitat
WORKDIR /app

COPY contracts/ contracts/
COPY tools/ tools/
COPY server/ server/
RUN pip install ./tools ./server

USER habitat
WORKDIR /app/server
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
CMD ["sh", "-c", "alembic upgrade head && uvicorn habitat_server.main:app --host 0.0.0.0 --port 8000 --proxy-headers"]
