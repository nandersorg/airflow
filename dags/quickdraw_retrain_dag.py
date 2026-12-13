import datetime
import logging
import time

import pendulum
from airflow import DAG
from airflow.providers.cncf.kubernetes.operators.pod import (
    KubernetesPodOperator,
)
from airflow.providers.standard.operators.python import PythonOperator
from kubernetes import client as kube_client
from kubernetes import config as kube_config
from kubernetes.client import models as k8s

logger = logging.getLogger(__name__)

default_args = {
    "owner": "nander",
    "start_date": pendulum.datetime(2026, 1, 1, tz="Europe/Amsterdam"),
    "retries": 1,
    "retry_delay": datetime.timedelta(minutes=5),
}

# Mount your cluster's MinIO secrets to provide storage backend access
minio_secret_env = [
    k8s.V1EnvVar(
        name="MINIO_ROOT_USER",
        value_from=k8s.V1EnvVarSource(
            secret_key_ref=k8s.V1SecretKeySelector(
                name="mlflow-minio-secret", key="MINIO_ROOT_USER"
            )
        ),
    ),
    k8s.V1EnvVar(
        name="MINIO_ROOT_PASSWORD",
        value_from=k8s.V1EnvVarSource(
            secret_key_ref=k8s.V1SecretKeySelector(
                name="mlflow-minio-secret", key="MINIO_ROOT_PASSWORD"
            )
        ),
    ),
]


def restart_quickdraw_serving():
    kube_config.load_incluster_config()
    apps_api = kube_client.AppsV1Api()
    deployment_name = "quickdraw-serving"
    namespace = "ml-serving"

    deployment = apps_api.patch_namespaced_deployment(
        name=deployment_name,
        namespace=namespace,
        body={
            "spec": {
                "template": {
                    "metadata": {
                        "annotations": {
                            "kubectl.kubernetes.io/restartedAt": (
                                datetime.datetime.now(datetime.UTC).isoformat()
                            )
                        }
                    }
                }
            }
        },
    )
    if deployment.spec is None or deployment.metadata is None:
        raise RuntimeError(
            f"Kubernetes returned incomplete deployment {deployment_name}"
        )

    desired_replicas = deployment.spec.replicas
    generation = deployment.metadata.generation
    if desired_replicas is None or desired_replicas < 1:
        raise RuntimeError(
            f"Deployment {deployment_name} has no desired replicas"
        )
    if generation is None:
        raise RuntimeError(f"Deployment {deployment_name} has no generation")

    deadline = (
        time.monotonic() + datetime.timedelta(minutes=10).total_seconds()
    )
    while True:
        current = apps_api.read_namespaced_deployment_status(
            name=deployment_name, namespace=namespace
        )
        status = current.status
        metadata = current.metadata
        if (
            metadata is not None
            and metadata.generation is not None
            and metadata.generation >= generation
            and status is not None
            and status.observed_generation is not None
            and status.observed_generation >= generation
            and status.updated_replicas == desired_replicas
            and status.available_replicas == desired_replicas
            and status.replicas == desired_replicas
        ):
            logger.info(
                "Deployment %s rollout completed",
                deployment_name,
            )
            return

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(
                f"Timed out waiting for deployment {deployment_name} "
                "to finish its rollout"
            )
        time.sleep(min(5, remaining))


with DAG(
    "quickdraw_weekly_retrain",
    default_args=default_args,
    schedule="0 0 * * *",
    catchup=False,
    max_active_runs=1,
    tags=["mlops", "quickdraw"],
) as dag:
    """
    Daily automated retraining pipeline orchestrating isolated workloads
    within the ml-serving namespace on MicroK8s.
    """

    # Cluster internal DNS endpoints to route traffic without leaving the node
    mlflow_uri = "http://mlflow.ml-serving.svc.cluster.local:5000"
    minio_uri = "http://minio.ml-serving.svc.cluster.local:9000"

    run_quickdraw_training = KubernetesPodOperator(
        task_id="run_quickdraw_training",
        name="quickdraw-training-worker",
        namespace="ml-serving",
        # Pulls the stable training target built by GitHub Actions
        image="localhost:32000/quickdraw-training:latest",
        cmds=["python", "train.py"],
        # Strict resource boundaries to prevent host RAM/Swap starvation
        container_resources=k8s.V1ResourceRequirements(
            requests={"memory": "1Gi", "cpu": "1"},
            limits={"memory": "4Gi", "cpu": "2"},
        ),
        env_vars=[
            k8s.V1EnvVar(name="MLFLOW_TRACKING_URI", value=mlflow_uri),
            k8s.V1EnvVar(name="MLFLOW_S3_ENDPOINT_URL", value=minio_uri),
            k8s.V1EnvVar(name="PYTHONUNBUFFERED", value="1"),
            *minio_secret_env,
        ],
        is_delete_operator_pod=True,
        in_cluster=True,
        get_logs=True,
    )

    restart_serving = PythonOperator(
        task_id="restart_quickdraw_serving",
        python_callable=restart_quickdraw_serving,
        execution_timeout=datetime.timedelta(minutes=12),
    )

    run_quickdraw_training >> restart_serving
