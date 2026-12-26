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

## First administrator on a hosted server

The first admin can only be created from localhost, or with the server's setup code:

1. In Render, open the service → **Environment**. Copy `NEXUS_SETUP_TOKEN` (add one yourself, at least 16 random characters, if it isn't there) and save.
2. Open `/account` on the live site, choose **First administrator**, and paste the code into **Setup code**.
3. Once the admin exists, the setup form disappears. You can delete `NEXUS_SETUP_TOKEN` afterwards.

## AI agent (optional)

Set `ANTHROPIC_API_KEY` in the service's Environment to turn on the AI agent in the assistant. It uses read-only tools scoped to what the signed-in user may see, cites every fact, and falls back to evidence mode if the API is unreachable. `NEXUS_AGENT_MODEL` overrides the model (default `claude-opus-5-5`).

## Vercel (with free Neon Postgres)

Vercel runs the app as a serverless function, so data lives in Postgres instead of a SQLite file.

1. vercel.com → **Add New → Project** → import `nexus-ai` from GitHub. Leave the framework as detected (FastAPI) and click **Deploy**. The first deploy fails until a database is connected; that's expected.
2. In the project, open **Storage → Create Database → Neon (Postgres)** → connect it to this project. Vercel adds `DATABASE_URL` automatically.
3. **Settings → Environment Variables**: add `NEXUS_SETUP_TOKEN` (16+ random characters). Optional: `ANTHROPIC_API_KEY` for the AI agent.
4. **Deployments → Redeploy**. Tables are created automatically on first start.
5. Open `/account` → **First administrator** and paste the setup code.
