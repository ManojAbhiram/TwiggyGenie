FROM node:22-bookworm-slim AS ui
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOST=0.0.0.0 PORT=8077
WORKDIR /srv/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && useradd -r -u 10001 -d /srv genie
COPY backend/app/ app/
COPY backend/migrations/ migrations/
COPY backend/alembic.ini ./
COPY data/ /srv/data/
COPY --from=ui /build/dist/ app/static/
RUN mkdir -p /srv/.local /srv/reports && chown genie /srv/.local /srv/reports
USER genie
EXPOSE 8077
HEALTHCHECK --interval=30s --timeout=6s --start-period=30s CMD python -c "import urllib.request,os;urllib.request.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/healthz',timeout=4)"
CMD ["sh", "-c", "python -m alembic upgrade head && python -m app.seed && exec python -m app"]
