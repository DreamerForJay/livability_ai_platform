# One image for both services; docker-compose.yml picks the command.
#   Streamlit (default): docker run -p 8501:8501 --env-file .env livability-ai-platform
#   FastAPI:             docker run -p 8000:8000 --env-file .env livability-ai-platform api
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

# Runtime data only: processed tables plus the unsimplified district boundaries used by geocoding.
COPY data/processed/ data/processed/
COPY data/raw/districts.geojson.gz data/raw/districts.geojson.gz
COPY src/ src/
COPY app.py api.py docker-entrypoint.sh ./

RUN chmod +x docker-entrypoint.sh \
    && useradd --create-home --uid 1000 appuser \
    && chown -R appuser /app
USER appuser

EXPOSE 8501 8000
ENTRYPOINT ["./docker-entrypoint.sh"]
CMD ["app"]
