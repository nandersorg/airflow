import unittest
from types import SimpleNamespace
from unittest.mock import patch

from dags.quickdraw_retrain_dag import dag, restart_quickdraw_serving


class QuickDrawServingRestartTests(unittest.TestCase):
    @patch("dags.quickdraw_retrain_dag.kube_config.load_incluster_config")
    @patch("dags.quickdraw_retrain_dag.kube_client.AppsV1Api")
    def test_restart_waits_for_deployment_rollout(
        self, apps_api_class, load_incluster_config
    ):
        apps_api = apps_api_class.return_value
        apps_api.patch_namespaced_deployment.return_value = SimpleNamespace(
            spec=SimpleNamespace(replicas=1),
            metadata=SimpleNamespace(generation=3),
        )
        apps_api.read_namespaced_deployment_status.side_effect = [
            SimpleNamespace(
                metadata=SimpleNamespace(generation=3),
                status=SimpleNamespace(
                    observed_generation=2,
                    updated_replicas=0,
                    available_replicas=0,
                    replicas=1,
                ),
            ),
            SimpleNamespace(
                metadata=SimpleNamespace(generation=3),
                status=SimpleNamespace(
                    observed_generation=3,
                    updated_replicas=1,
                    available_replicas=1,
                    replicas=1,
                ),
            ),
        ]

        with patch("dags.quickdraw_retrain_dag.time.sleep") as sleep:
            restart_quickdraw_serving()

        load_incluster_config.assert_called_once_with()
        sleep.assert_called_once_with(5)
        apps_api.patch_namespaced_deployment.assert_called_once()
        patch_args = apps_api.patch_namespaced_deployment.call_args.kwargs
        self.assertEqual(patch_args["name"], "quickdraw-serving")
        self.assertEqual(patch_args["namespace"], "ml-serving")
        self.assertIn(
            "kubectl.kubernetes.io/restartedAt",
            patch_args["body"]["spec"]["template"]["metadata"]["annotations"],
        )
        self.assertEqual(
            apps_api.read_namespaced_deployment_status.call_count, 2
        )

    def test_serving_restart_runs_after_training(self):
        task = dag.get_task("restart_quickdraw_serving")
        self.assertEqual(task.upstream_task_ids, {"run_quickdraw_training"})


class QuickDrawScheduleTests(unittest.TestCase):
    def test_schedule_uses_amsterdam_local_midnight(self):
        self.assertEqual(dag.timezone.name, "Europe/Amsterdam")
        self.assertEqual(dag.schedule, "0 0 * * *")

    def test_training_uses_live_mlflow_and_minio_services(self):
        task = dag.get_task("run_quickdraw_training")
        env_vars = {
            env_var.name: env_var.value
            for env_var in task.env_vars
            if env_var.value is not None
        }

        self.assertEqual(
            env_vars["MLFLOW_TRACKING_URI"],
            "http://mlflow.ml-serving.svc.cluster.local:5000",
        )
        self.assertEqual(
            env_vars["MLFLOW_S3_ENDPOINT_URL"],
            "http://minio.ml-serving.svc.cluster.local:9000",
        )


if __name__ == "__main__":
    unittest.main()
