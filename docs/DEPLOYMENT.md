# Deployment on Google Cloud

This is a tested container setup with an untested cloud recipe: the images run in Docker Compose, while the commands below have not been executed against a real project.

| Part | Where | Why |
| --- | --- | --- |
| `web` | Cloud Run service behind Identity-Aware Proxy | ProvenQuery has no login of its own |
| `api` | Cloud Run service, internal ingress | Stateless. Needs a request timeout of 3600 s for event streams |
| `worker` | Cloud Run worker pool with exactly one instance | Pulls jobs, serves no traffic, and experiments must not overlap |
| Metadata | Cloud SQL for PostgreSQL 16 with the `vector` extension | Backups matter here |
| Redis | Memorystore | Job queue and live ticks |
| Sandbox | A Compute Engine VM with `postgres:16` and `infra/postgres/sandbox.conf` | Timings need stable hardware, local SSD and `fsync = off`, which Cloud SQL does not offer. Nothing on it needs a backup |

```bash
export PROJECT=your-project REGION=us-central1
REPO=$REGION-docker.pkg.dev/$PROJECT/provenquery
gcloud artifacts repositories create provenquery --repository-format=docker --location=$REGION
gcloud builds submit backend  --tag $REPO/backend
gcloud builds submit frontend --tag $REPO/web

# One secret each: PQ_SECRET_KEY, PQ_API_TOKEN, PQ_APP_DSN, PQ_SANDBOX_DSN
openssl rand -hex 32 | tr -d '\n' | gcloud secrets create PQ_SECRET_KEY --data-file=-

SECRETS=PQ_SECRET_KEY=PQ_SECRET_KEY:latest,PQ_API_TOKEN=PQ_API_TOKEN:latest,PQ_APP_DSN=PQ_APP_DSN:latest,PQ_SANDBOX_DSN=PQ_SANDBOX_DSN:latest
VARS=PQ_ENVIRONMENT=production,PQ_LOG_JSON=true,PQ_REDIS_URL=redis://10.0.0.3:6379/0
NET="--network=default --subnet=default --vpc-egress=private-ranges-only"

gcloud run jobs deploy migrate --image=$REPO/backend --region=$REGION $NET --command=provenquery --args=migrate --set-secrets=$SECRETS --set-env-vars=$VARS --execute-now
gcloud run deploy api --image=$REPO/backend --region=$REGION $NET --port=8000 --ingress=internal --timeout=3600 --set-secrets=$SECRETS --set-env-vars=$VARS
gcloud run worker-pools deploy worker --image=$REPO/backend --region=$REGION $NET --instances=1 --cpu=1 --memory=1Gi --command=provenquery --args=worker --set-secrets=$SECRETS --set-env-vars=$VARS
gcloud run deploy web --image=$REPO/web --region=$REGION $NET --iap --no-allow-unauthenticated --timeout=3600 \
  --set-env-vars=PQ_API_URL=https://YOUR-API-URL --set-secrets=PQ_API_TOKEN=PQ_API_TOKEN:latest
```

Before the first use:

1. Run `infra/postgres/init-sandbox.sh` on the VM and allow port 5432 only from the Cloud Run subnet.
2. Leave `PQ_SOURCE_OWNER_DSN` unset. Dataset generation is disabled in production anyway.
3. Give each source database a role with SELECT only, preferably on a read replica, and add it under Connections. The first snapshot reads whole tables.
4. A snapshot contains the source's data. Treat the sandbox VM with the same care as the source, or snapshot an anonymised copy.
