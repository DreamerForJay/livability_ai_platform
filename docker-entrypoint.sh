#!/bin/sh
# Start the Streamlit frontend ("app", default) or the FastAPI backend ("api").
# Any other command is run as given, e.g. `docker run ... python -m pytest`.
set -e

case "$1" in
  app)
    exec python -m streamlit run app.py \
      --server.address=0.0.0.0 --server.port=8501 --server.headless=true
    ;;
  api)
    exec python -m uvicorn src.api.app:app --host 0.0.0.0 --port 8000
    ;;
  *)
    exec "$@"
    ;;
esac
