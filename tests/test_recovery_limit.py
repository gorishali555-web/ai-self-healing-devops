
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import automation.self_healer as healer


class TestRecoveryLimit(unittest.TestCase):

    def setUp(self):

        healer.pod_recovery_attempts.clear()
        healer.last_recovery_time = 0

        self.fake_pod = SimpleNamespace(
            metadata=SimpleNamespace(
                name="fake-test-pod",
                deletion_timestamp=None,
                owner_references=[
                    SimpleNamespace(
                        kind="ReplicaSet",
                        uid="test-replicaset-123"
                    )
                ]
            ),
            status=SimpleNamespace(
                phase="Running",
                container_statuses=[
                    SimpleNamespace(
                        state=SimpleNamespace(
                            waiting=SimpleNamespace(
                                reason="CrashLoopBackOff"
                            ),
                            terminated=None
                        ),
                        ready=False
                    )
                ]
            )
        )

        self.mock_api = Mock()

    def test_maximum_three_recovery_attempts(self):

        # Use a fixed clock so the test does not depend on
        # the actual system uptime in GitHub Actions.
        fixed_time = healer.RECOVERY_COOLDOWN + 1000

        with patch.object(healer, "v1", self.mock_api), \
             patch.object(healer, "verify_recovery", return_value=True), \
             patch.object(healer.time, "monotonic", return_value=fixed_time):

            # First three attempts should be allowed
            for attempt in range(3):

                healer.last_recovery_time = 0

                healer.recover_pod(
                    self.fake_pod,
                    healthy_count=1,
                    desired_replicas=2
                )

            self.assertEqual(
                self.mock_api.delete_namespaced_pod.call_count,
                3
            )

            # Fourth attempt should be blocked
            healer.last_recovery_time = 0

            healer.recover_pod(
                self.fake_pod,
                healthy_count=1,
                desired_replicas=2
            )

            self.assertEqual(
                self.mock_api.delete_namespaced_pod.call_count,
                3
            )

            self.assertEqual(
                healer.pod_recovery_attempts["ReplicaSet:test-replicaset-123"],
                3
            )

        print("\nSUCCESS: Maximum recovery limit test passed!")


if __name__ == "__main__":
    unittest.main()
