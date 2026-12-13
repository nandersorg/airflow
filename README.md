# Airflow Pipelines

Apache Airflow orchestration for ML and data pipelines, running on MicroK8s with shared Ollama service.

## ⚠️ Security Setup (REQUIRED for Public Repo)

Before deploying, you **must** add these secrets to your GitHub repository:

### GitHub Repository Secrets

Navigate to **Settings → Secrets and variables → Actions** and add:

| Secret Name | Description | Example |
|---|---|---|
| `AIRFLOW_DATABASE_URL` | Database connection string | Use PostgreSQL for Kubernetes: `postgresql://airflow:password@postgres.postgresql.svc.cluster.local:5432/postgres` |
| `AIRFLOW_RESULTS_DATABASE_URL` | Shared analytics/news results database | `postgresql://ml_platform:password@postgres.postgresql.svc.cluster.local:5432/ml_platform` |
| `AIRFLOW_ADMIN_USERNAME` | Airflow UI admin username | `admin` |
| `AIRFLOW_ADMIN_PASSWORD` | Airflow UI admin password | A strong random password |
| `AIRFLOW_API_JWT_SECRET` | Shared Airflow API JWT signing secret | A long random secret shared by all Airflow pods |

The deploy workflow publishes the DAGs and local Python modules into `airflow-dags` and `airflow-src`, and it also sets a shared API JWT secret so task execution and served logs work across all Airflow pods.

**For SQLite (local development only):**
```
sqlite:////home/airflow/airflow.db
```

**For PostgreSQL (GitHub Actions / Kubernetes):**
```
postgresql://airflow:<password>@postgres.postgresql.svc.cluster.local:5432/postgres
```

See PostgreSQL repo for shared database setup.

## Structure

- `dags/` — Airflow DAG definitions
- `src/` — Reusable Python modules (scrapers, analyzers, etc.)
- `k8s/` — Kubernetes manifests for Airflow deployment
- `docker/` — Custom Airflow image definition

## Quick Start

### Local development

```bash
pip install -r requirements.txt
export AIRFLOW_HOME=$PWD
export AIRFLOW__DATABASE__SQL_ALCHEMY_CONN=sqlite:////$(pwd)/airflow.db
airflow db migrate
airflow api-server -p 3003
airflow scheduler
airflow dag-processor
```

Then open http://localhost:3003

### Deploy to MicroK8s

1. **Add `AIRFLOW_DATABASE_URL`, `AIRFLOW_ADMIN_USERNAME`, and `AIRFLOW_ADMIN_PASSWORD` secrets to GitHub** (see Security Setup above)

2. **Deploy via GitHub Actions:**
   ```bash
   git push origin main
   # or manually trigger from GitHub UI: Actions → Deploy Airflow → Run workflow
   ```

3. **Or deploy manually:**
   ```bash
   microk8s kubectl apply -f k8s/namespace.yaml

   # Create secret
    microk8s kubectl create secret generic airflow-secret \
       --from-literal=DATABASE_URL="postgresql://airflow:<password>@postgres.postgresql.svc.cluster.local:5432/postgres" \
       --namespace=airflow

    # Create admin user secret
    microk8s kubectl create secret generic airflow-admin-secret \
       --from-literal=USERNAME="admin" \
       --from-literal=PASSWORD="<strong-password>" \
       --namespace=airflow

    # Apply the migration job first, then the workloads
    microk8s kubectl apply -f k8s/db-migrate.yaml
    microk8s kubectl wait --for=condition=complete job/airflow-db-migrate -n airflow --timeout=10m
    microk8s kubectl wait --for=condition=complete job/airflow-admin-bootstrap -n airflow --timeout=10m
    microk8s kubectl apply -f k8s/airflow.yaml -f k8s/scheduler.yaml -f k8s/dag-processor.yaml
   ```

4. **Access Airflow:**
   ```bash
   microk8s kubectl port-forward -n airflow svc/airflow-webserver 3003:3003
   # Open http://localhost:3003
   ```

## DAGs

### `news_sentiment`

Scrapes NOS.nl RSS feed, extracts article titles and descriptions, and runs sentiment analysis via the Ollama service in the `gobble` namespace.

Schedule: Daily at 06:00 UTC

**Dependencies:**
- `requests` — HTTP requests
- `beautifulsoup4` — RSS/HTML parsing
- `psycopg2-binary` — PostgreSQL driver used by `src/storage.py` for sentiment results
- Airflow 3.4 uses Psycopg 3 by default for its metadata database
- Running Ollama service at `http://ollama-lb.gobble.svc.cluster.local:11434`

### `quickdraw_weekly_retrain`

Retrains the QuickDraw model and refreshes the serving deployment after a
successful training run.

Schedule: Daily at 00:00 Europe/Amsterdam time (including daylight-saving
changes).

## Configuration

### Environment Variables

All configuration uses environment variables (no hardcoded values):

```bash
# Airflow
AIRFLOW__DATABASE__SQL_ALCHEMY_CONN   # Database connection (from secret)
AIRFLOW__CORE__DAGS_FOLDER            # DAGs location
AIRFLOW__CORE__LOAD_EXAMPLES          # Load example DAGs
AIRFLOW__CORE__EXECUTOR               # Executor (LocalExecutor)
RESULTS_DATABASE_URL                  # Shared PostgreSQL target for sentiment rows

# Ollama
OLLAMA_HOST                           # Ollama service address

# News Sentiment
NOS_BASE_URL                          # NOS.nl URL (default: https://nos.nl)
SENTIMENT_MODEL                       # Ollama model (default: gemma2:2b)
```

Local development: See `.env.example` for template.

## Pre-commit hooks

```bash
pre-commit install
pre-commit run --all-files
```

Validates YAML syntax and prevents secret commits.
