# Deploying NEXUS AI

The app is one FastAPI process with a SQLite file, so it needs a host that runs a container and keeps a disk.

## Render (easiest)
1. Push this folder to a GitHub repository.
2. In Render choose **New > Blueprint** and pick the repository. `render.yaml` creates the web service and a 1 GB disk at `/var/lib/nexus`.
3. Open the URL Render gives you, then **Set up account** to create the first admin.

The disk needs a paid plan (Starter). On a free plan, remove the `disk` block: the app works, but data resets on every restart.

## Any Docker host (Railway, Fly.io, a VPS)
```
docker build -t nexus-ai .
docker run -p 8000:8000 -v nexus-data:/var/lib/nexus nexus-ai
```
Mount a volume at `/var/lib/nexus` so the database survives restarts. Put the app behind HTTPS.

## Notes
- Migrations run automatically on start.
- `--proxy-headers` is on so sign-in works behind the host's HTTPS proxy.
- The local AI assistant model is optional and not included; the assistant falls back to evidence lookup.
