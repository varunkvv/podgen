# Deploying podgen (free)

## Option A — Hugging Face Spaces (recommended, free)

Spaces are git repos, separate from GitHub, so this is a one-time push:

1. Create a free account at https://huggingface.co/join
2. New Space: https://huggingface.co/new-space — name `podgen`,
   **Docker** SDK, **Public**, free CPU.
3. Push this repo to the Space:

   ```bash
   git remote add hf https://huggingface.co/spaces/<your-username>/podgen
   git push hf main
   ```

   (This GitHub repo already carries the Spaces front-matter in
   `README.md` and a `Dockerfile` on port 7860, so it builds as-is.)
4. In the Space → **Settings → Variables and secrets**, add a **secret**
   named `ELEVENLABS_API_KEY` with your ElevenLabs key. Optionally add
   `TAGGER_API_KEY` if you use the LLM auto-tagger.
5. The Space builds and serves at
   `https://<your-username>-podgen.hf.space`

Notes: free Spaces sleep after inactivity (first request wakes them,
~a minute). Disk is ephemeral on the free tier — shows and music are
re-created in the config screen after a restart, or upgrade the Space
to persistent storage and set `PODGEN_DATA_DIR=/data`.

## Option B — Render (free)

1. https://render.com → New → **Blueprint** → connect this GitHub repo.
   `render.yaml` in the repo root defines the service.
2. Set `ELEVENLABS_API_KEY` (and optionally `TAGGER_API_KEY`) in the
   service's Environment tab.
3. Free services sleep when idle and have ephemeral disks (same caveat
   as above).

## Option C — anywhere Docker runs

```bash
docker build -t podgen .
docker run -p 7860:7860 -e ELEVENLABS_API_KEY=sk_... podgen
```
