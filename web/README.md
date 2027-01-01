# Bumble Q's dashboard

A Next.js app. The [main README](../README.md) explains how to run everything with Docker.

To work on it, start the API with `docker compose up -d db api`, then:

```bash
npm ci
npm run dev
```

Requests to `/api` go to `API_URL` (default `http://localhost:8010`). Port 3000 must be free, so stop the `web` container first.
