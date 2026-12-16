# The image of the web page. It knows only the address of the API: no keys, no database.
# Build it from the project folder: docker compose build ui

FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv

COPY docker/constraints.txt docker/
RUN pip install --no-cache-dir -c docker/constraints.txt streamlit httpx

COPY .streamlit/ .streamlit/
COPY ui/ ui/

RUN useradd --no-create-home --uid 10001 page
USER page

# .streamlit/config.toml says 127.0.0.1. Inside a container that means "only this container",
# so nobody could open the page. docker-compose.yml keeps it private on your computer.
ENV STREAMLIT_SERVER_ADDRESS=0.0.0.0 STREAMLIT_SERVER_HEADLESS=true HOME=/tmp
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health')"]
CMD ["streamlit", "run", "ui/streamlit_app.py"]
