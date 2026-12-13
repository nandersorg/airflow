## Airflow Kubernetes Deployment

### Files

- `namespace.yaml` — Airflow namespace
- `airflow.yaml` — Airflow api-server deployment, service, and PVC
- `airflow.yaml` — Airflow api-server deployment, service, and configmap-backed DAG mounts
- `scheduler.yaml` — Airflow scheduler deployment
- `dag-processor.yaml` — Airflow DAG processor deployment
- `db-migrate.yaml` — metadata database migration job
- `quickdraw-serving-rbac.yaml` — least-privilege access for the Airflow service account to restart and monitor the QuickDraw serving deployment

The deploy workflow creates `airflow-dags` and `airflow-src` configmaps from the checked-in DAGs and local modules.
Airflow pods also set `AIRFLOW__CORE__HOSTNAME_CALLABLE=airflow.utils.net.get_host_ip_address` so served logs can resolve worker hostnames in Kubernetes.
All Airflow pods share `AIRFLOW__API_AUTH__JWT_SECRET` so the Execution API can authenticate task runners consistently. The api-server uses the browser-reachable LAN URL `http://192.168.68.102:32266` as `AIRFLOW__API__BASE_URL` for authentication redirects; scheduler and DAG-processor pods use the in-cluster service URL for API calls.
After each successful QuickDraw training run, the DAG restarts the serving deployment and waits for the rollout. This reloads the MLflow `champion` alias; the serving image is not rebuilt.

### Quick start

```bash
cd /home/nander/repos/airflow

# Apply manifests
microk8s kubectl apply -f k8s/namespace.yaml
microk8s kubectl apply -f k8s/db-migrate.yaml
microk8s kubectl wait --for=condition=complete job/airflow-db-migrate -n airflow --timeout=10m
microk8s kubectl wait --for=condition=complete job/airflow-admin-bootstrap -n airflow --timeout=10m
microk8s kubectl apply -f k8s/airflow.yaml -f k8s/scheduler.yaml -f k8s/dag-processor.yaml

# Check status
microk8s kubectl get pods -n airflow
microk8s kubectl get svc -n airflow

# Access api-server
microk8s kubectl port-forward -n airflow svc/airflow-webserver 3003:3003
```

Then open http://localhost:3003

For direct access from the home network, open http://192.168.68.102:32266.

### Notes

- api-server uses `LocalExecutor` (single-machine)
- Database uses PostgreSQL in Kubernetes; SQLite only for local single-process development
- Task logs are stored in the ignored project directory `logs/` on the MicroK8s node. The scheduler mounts it read/write and the api-server mounts it read-only at `/home/airflow/logs`, so the UI can read saved attempts even when Airflow no longer has a worker hostname. Before deployment, create the directory and make existing log paths writable/readable by supplemental group 1000:
  ```bash
  mkdir -p logs
  find logs -type d -exec chmod 2770 {} +
  find logs -type f -exec chmod 660 {} +
  ```
  This preserves logs across scheduler pod replacements, but not if the node or its disk is lost.
- Init containers copy the complete DAG and source ConfigMap contents into each pod's `emptyDir` folders; this avoids Airflow scanning Kubernetes' symlink-managed ConfigMap directories
- ConfigMap updates require workload restarts; deploy workflows restart workloads and verify local DAG parsing
- Ollama service accessed at `http://ollama-lb.gobble.svc.cluster.local:11434`
