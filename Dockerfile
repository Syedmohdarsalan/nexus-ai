FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATABASE_URL=sqlite:////var/lib/nexus/nexus.db NEXUS_TRUST_PROXY=1
WORKDIR /srv/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ .
COPY data/ /srv/data/
RUN mkdir -p /var/lib/nexus
EXPOSE 8000
# NEXUS_TRUST_PROXY makes the app read https and the real client address from the host proxy safely.
CMD alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --no-proxy-headers --no-server-header
