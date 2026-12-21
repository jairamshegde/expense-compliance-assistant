# Deploy

The live demo runs on a free [Render](https://render.com) web service with a free
[Neon](https://neon.com) Postgres database, both in US East (N. Virginia). `render.yaml` describes
the service; the `Dockerfile` builds the web client and the API into one image.

1. **Neon:** create a project in AWS US East (N. Virginia). Set the compute to a fixed 0.25 CU,
   so the free monthly hours last. Copy the **direct** connection string, not the pooled one.
2. **Provider accounts:** give each tier's API key a hard spending cap. The code limits turns and
   daily tokens, but only the provider can stop a leaked key.
3. **Render:** New → Blueprint, then pick this repository. Render reads `render.yaml` and asks for
   the secret values: `DATABASE_URL` (the Neon string), a new `JWT_SECRET`, both passwords (the
   presenter's at least 24 random characters), both API keys, and `VITE_DEMO_PASSWORD`, which
   must equal `DEMO_PASSWORD`. Leave the three `FALLBACK_*` values empty, or set all three.
4. Each push to `main` deploys again. On start, the container applies migrations and creates or
   updates the two accounts (`scripts/start.sh`).

On the free plan the service sleeps after 15 idle minutes, and the next visit takes about a
minute to load. Conversations and pending approvals are kept in Postgres, so a restart loses
nothing.

## What `render.yaml` fixes

The Blueprint sets the non-secret values, so they don't drift between deploys: the models and
providers for each tier, `API_DOCS=false`, `TRUSTED_PROXY_HOPS=3`, `CURRENT_EMPLOYEE_ID` and
`VITE_DEMO_USERNAME`. Every secret is `sync: false`, so Render asks for it once and never reads it
from the repository. There is no `OPENAI_API_KEY`: each tier uses its own key.

## Client address

The login limits count logins per visitor address. On Render a request passes through Cloudflare
and two proxies behind it, and each appends to `X-Forwarded-For`. The visitor's address is the
third entry from the right, so `TRUSTED_PROXY_HOPS=3`. Entries further left come from the visitor
and are ignored, so a faked header can't get past the limits. If the proxy chain changes, measure
it again before changing the value.
