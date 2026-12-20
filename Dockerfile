FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY Poems ./Poems
COPY PoemReciter.py wsgi.py ./
COPY poem_reciter ./poem_reciter

ARG APP_UID=1000
ARG APP_GID=1000
RUN mkdir -p /app/data \
    && groupadd --gid "${APP_GID}" yuanyuanyu \
    && useradd --no-log-init --uid "${APP_UID}" --gid "${APP_GID}" --create-home yuanyuanyu \
    && chown -R yuanyuanyu:yuanyuanyu /app
USER yuanyuanyu

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD ["python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"]

CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "4", "--timeout", "120", "--access-logfile", "-", "wsgi:app"]

