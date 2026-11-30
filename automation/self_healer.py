
import os
import time

from kubernetes import client, config
from kubernetes.config.config_exception import ConfigException
from prometheus_client import Counter, Gauge, start_http_server

from automation.ai_analyzer import analyze_issue, AI_ENABLED


# ==========================================
# 1. KUBERNETES CONNECTION
# ==========================================

NAMESPACE = os.getenv("K8S_NAMESPACE", "self-healing-test")
APP_LABEL = os.getenv("K8S_APP_LABEL", "app=self-healing-test-app")
DEPLOYMENT_NAME = os.getenv(
    "K8S_DEPLOYMENT", "self-healing-test-app"
)

def connect_kubernetes():
    """Connect to AWS K3s or local Kind."""

    try:
        config.load_incluster_config()
        print("Connected using in-cluster Kubernetes configuration.")

    except ConfigException:
        context = os.getenv("KUBE_CONTEXT", "kind-kind")
        config.load_kube_config(context=context)
        print(f"Connected using local Kubernetes context: {context}")

    return client.CoreV1Api(), client.AppsV1Api()


# Kubernetes clients are initialized inside main(), not during import.
# This allows unit tests and CI runners to import this module without a cluster.
v1 = None
apps_v1 = None


# ==========================================
# 2. PROMETHEUS METRICS
# ==========================================

RECOVERY_ATTEMPTS = Counter(
    "self_healing_recovery_attempts_total",
    "Total number of recovery attempts"
)

RECOVERY_SUCCESS = Counter(
    "self_healing_recovery_success_total",
    "Total number of successful recoveries"
)

RECOVERY_FAILURES = Counter(
    "self_healing_recovery_failures_total",
    "Total number of failed recoveries"
)

UNHEALTHY_PODS = Gauge(
    "self_healing_unhealthy_pods",
    "Current number of unhealthy application Pods"
)

AI_ANALYSIS_ATTEMPTS = Counter(
    "self_healing_ai_analysis_attempts_total",
    "Total number of AI analysis attempts"
)

AI_ANALYSIS_SUCCESS = Counter(
    "self_healing_ai_analysis_success_total",
    "Total number of successful AI analyses"
)

AI_ANALYSIS_FAILURES = Counter(
    "self_healing_ai_analysis_failures_total",
    "Total number of failed AI analyses"
)


# ==========================================
# 3. RECOVERY POLICY
# ==========================================

RECOVERY_COOLDOWN = 60
MAX_RECOVERY_ATTEMPTS = 3

last_recovery_time = 0
pod_recovery_attempts = {}

ALLOWED_RECOVERY_REASONS = [
    "CrashLoopBackOff",
    "Failed",
    "NotReady"
]

analysed_pods = set()
pod_restart_counts = {}

previous_pod_names = set()
pending_removed_pod_names = set()
pending_removed_pod_times = {}

POD_REPLACEMENT_WINDOW = 120
pod_baseline_initialized = False


# ==========================================
# 4. AI FAILURE ANALYSIS
# ==========================================

def run_ai_analysis(pod_name, issue, logs):

    if not AI_ENABLED:
        print("AI analysis disabled. Kubernetes recovery remains active.")
        return None

    print("\nSending failure details to AI...")

    AI_ANALYSIS_ATTEMPTS.inc()

    try:
        analysis = analyze_issue(pod_name, issue, logs)

        if not analysis:
            raise ValueError("AI returned an empty response")

        AI_ANALYSIS_SUCCESS.inc()
        print("AI analysis completed successfully.")

        return analysis

    except Exception as error:
        AI_ANALYSIS_FAILURES.inc()
        print("AI analysis failed:", error)
        return None


# ==========================================
# 5. CHECK CONTAINER HEALTH
# ==========================================

def is_pod_ready(pod):

    if pod.status.phase != "Running":
        return False

    statuses = pod.status.container_statuses or []

    if not statuses:
        return False

    return all(container.ready for container in statuses)


def get_unhealthy_reason(pod):

    if pod.status.phase == "Failed":
        return "Failed"

    if pod.status.phase == "Running" and not is_pod_ready(pod):

        containers = pod.status.container_statuses or []

        for container in containers:

            if container.state.waiting:
                reason = container.state.waiting.reason

                if reason == "CrashLoopBackOff":
                    return reason

            if container.state.terminated:
                if container.state.terminated.exit_code != 0:
                    return "Failed"

        return "NotReady"

    return None


# ==========================================
# 6. DETECT CONTAINER RESTARTS
# ==========================================

def get_restart_count(pod):

    statuses = pod.status.container_statuses or []

    return sum(
        container.restart_count or 0
        for container in statuses
    )


def detect_container_restart(pod):

    pod_name = pod.metadata.name
    current_count = get_restart_count(pod)

    previous_count = pod_restart_counts.get(pod_name)

    if previous_count is None:
        pod_restart_counts[pod_name] = current_count
        return False

    if current_count < previous_count:
        pod_restart_counts[pod_name] = current_count
        return False

    pod_restart_counts[pod_name] = current_count

    if current_count > previous_count:

        difference = current_count - previous_count

        print(
            f"CONTAINER RESTART DETECTED: {pod_name} "
            f"({difference} new restart(s))"
        )

        return True

    return False


# ==========================================
# 7. DETECT POD REPLACEMENTS
# ==========================================

def detect_pod_replacements(current_pod_names):

    global previous_pod_names
    global pending_removed_pod_names
    global pending_removed_pod_times
    global pod_baseline_initialized

    current_pod_names = set(current_pod_names)
    current_time = time.monotonic()

    if not pod_baseline_initialized:

        previous_pod_names = current_pod_names.copy()
        pod_baseline_initialized = True

        print("Pod replacement baseline established.")
        return []

    expired_pods = [
        name for name in pending_removed_pod_names
        if current_time - pending_removed_pod_times.get(
            name, current_time
        ) > POD_REPLACEMENT_WINDOW
    ]

    for name in expired_pods:
        pending_removed_pod_names.discard(name)
        pending_removed_pod_times.pop(name, None)

    removed_pods = previous_pod_names - current_pod_names

    for name in sorted(removed_pods):
        pending_removed_pod_names.add(name)
        pending_removed_pod_times[name] = current_time
        print("OLD POD REMOVED:", name)

    new_pods = current_pod_names - previous_pod_names

    replacement_pods = []

    if new_pods and pending_removed_pod_names:

        for name in sorted(new_pods):
            print("POD REPLACEMENT DETECTED:", name)
            replacement_pods.append(name)

        pending_removed_pod_names.clear()
        pending_removed_pod_times.clear()

    previous_pod_names = current_pod_names.copy()

    return replacement_pods


# ==========================================
# 8. STABLE RECOVERY TRACKING KEY
# ==========================================

def get_recovery_key(pod):

    owners = pod.metadata.owner_references or []

    for owner in owners:

        if owner.kind in ["ReplicaSet", "StatefulSet", "DaemonSet"]:
            return f"{owner.kind}:{owner.uid}"

    return pod.metadata.name


# ==========================================
# 9. VERIFY DEPLOYMENT RECOVERY
# ==========================================

def verify_recovery(timeout=120):

    print("\nVerifying test application recovery...")

    start_time = time.monotonic()

    while time.monotonic() - start_time < timeout:

        deployment = apps_v1.read_namespaced_deployment(
            name=DEPLOYMENT_NAME,
            namespace=NAMESPACE
        )

        desired = deployment.spec.replicas or 1
        ready = deployment.status.ready_replicas or 0
        available = deployment.status.available_replicas or 0

        print(
            f"Deployment status: "
            f"{ready}/{desired} ready | "
            f"{available}/{desired} available"
        )

        if ready >= desired and available >= desired:
            print("SUCCESS: Test application recovered!")
            return True

        time.sleep(5)

    print("WARNING: Recovery verification timed out.")
    return False


# ==========================================
# 10. SAFE RECOVERY POLICY
# ==========================================

def recover_pod(pod, healthy_count, desired_replicas):

    global last_recovery_time

    current_time = time.monotonic()
    pod_name = pod.metadata.name

    reason = get_unhealthy_reason(pod)

    if reason not in ALLOWED_RECOVERY_REASONS:
        print("Recovery skipped. Reason not approved:", reason)
        return

    if pod.metadata.deletion_timestamp is not None:
        print("Recovery skipped: Pod is already terminating.")
        return

    recovery_key = get_recovery_key(pod)
    attempts_used = pod_recovery_attempts.get(recovery_key, 0)

    if attempts_used >= MAX_RECOVERY_ATTEMPTS:
        print("RECOVERY BLOCKED: Maximum attempts reached.")
        return

    if healthy_count < 1:
        print("SAFEGUARD: No healthy replica. Deletion blocked.")
        return

    if healthy_count >= desired_replicas:
        print("Recovery skipped: Desired replicas are healthy.")
        return

    if current_time - last_recovery_time < RECOVERY_COOLDOWN:
        print("Recovery skipped: Cooldown is active.")
        return

    pod_recovery_attempts[recovery_key] = attempts_used + 1

    print("\n========== SAFE RECOVERY ==========")
    print("Unhealthy Pod:", pod_name)
    print("Namespace:", NAMESPACE)
    print("Failure reason:", reason)
    print("Healthy replicas:", healthy_count)
    print(
        "Attempt:",
        pod_recovery_attempts[recovery_key],
        "/",
        MAX_RECOVERY_ATTEMPTS
    )

    RECOVERY_ATTEMPTS.inc()

    try:

        v1.delete_namespaced_pod(
            name=pod_name,
            namespace=NAMESPACE,
            grace_period_seconds=30
        )

        last_recovery_time = time.monotonic()
        analysed_pods.discard(pod_name)

        print("Recovery action submitted.")

        if verify_recovery():
            RECOVERY_SUCCESS.inc()
            print("Prometheus: Recovery success recorded.")
        else:
            RECOVERY_FAILURES.inc()
            print("Prometheus: Recovery failure recorded.")

    except Exception as error:

        RECOVERY_FAILURES.inc()
        print("Recovery action failed:", error)


# ==========================================
# 11. START SELF-HEALING ENGINE
# ==========================================

def main():

    global pod_restart_counts, v1, apps_v1

    # Connect only when the engine actually starts.
    # Importing this module for tests/CI must not require Kubernetes access.
    v1, apps_v1 = connect_kubernetes()

    start_http_server(8000, addr="0.0.0.0")

    print("\nAI SELF-HEALING ENGINE STARTED")
    print("AI enabled:", AI_ENABLED)
    print("Safe recovery enabled.")
    print("Container restart detection enabled.")
    print("Pod replacement detection enabled.")
    print("Maximum recovery attempts:", MAX_RECOVERY_ATTEMPTS)
    print("Recovery cooldown:", RECOVERY_COOLDOWN, "seconds")
    print("Monitoring namespace:", NAMESPACE)
    print("Monitoring deployment:", DEPLOYMENT_NAME)
    print("Prometheus metrics: port 8000")

    # ======================================
    # 12. CONTINUOUS MONITORING
    # ======================================

    while True:

        try:

            print("\n========== MONITORING CYCLE ==========")

            deployment = apps_v1.read_namespaced_deployment(
                name=DEPLOYMENT_NAME,
                namespace=NAMESPACE
            )

            desired_replicas = deployment.spec.replicas or 1

            pods = v1.list_namespaced_pod(
                namespace=NAMESPACE,
                label_selector=APP_LABEL
            )

            unhealthy_pods = []
            restart_detected_pods = []
            healthy_count = 0

            current_pod_names = {
                pod.metadata.name for pod in pods.items
            }

            replacement_pod_names = detect_pod_replacements(
                current_pod_names
            )

            for pod in pods.items:

                pod_name = pod.metadata.name
                status = pod.status.phase

                reason = get_unhealthy_reason(pod)

                print(f"Pod: {pod_name} | Status: {status}")

                restart_detected = detect_container_restart(pod)

                if is_pod_ready(pod):

                    healthy_count += 1
                    print("Health: READY")

                    if restart_detected:
                        restart_detected_pods.append(pod)
                        analysed_pods.discard(pod_name)

                else:

                    print("Health: NOT READY")

                    if reason:
                        print("Failure reason:", reason)

                    if reason in ALLOWED_RECOVERY_REASONS:
                        unhealthy_pods.append(pod)

                    if restart_detected:
                        analysed_pods.discard(pod_name)

            UNHEALTHY_PODS.set(len(unhealthy_pods))

            analysed_pods.intersection_update(current_pod_names)

            pod_restart_counts = {
                name: count
                for name, count in pod_restart_counts.items()
                if name in current_pod_names
            }

            print("Healthy replicas:", healthy_count)
            print("Desired replicas:", desired_replicas)
            print("Unhealthy Pods:", len(unhealthy_pods))

            # ==================================
            # AI FAILURE ANALYSIS
            # ==================================

            if AI_ENABLED:

                analysis_candidates = {}

                for pod in unhealthy_pods:
                    analysis_candidates[pod.metadata.name] = (
                        pod, get_unhealthy_reason(pod)
                    )

                for pod in restart_detected_pods:
                    analysis_candidates[pod.metadata.name] = (
                        pod, "ContainerRestart"
                    )

                for pod in pods.items:

                    if pod.metadata.name in replacement_pod_names:
                        analysis_candidates[pod.metadata.name] = (
                            pod, "PodReplacement"
                        )
                        analysed_pods.discard(pod.metadata.name)

                for pod_name, (pod, issue) in analysis_candidates.items():

                    if pod_name in analysed_pods:
                        continue

                    print("Collecting logs:", pod_name)

                    try:
                        logs = v1.read_namespaced_pod_log(
                            name=pod_name,
                            namespace=NAMESPACE,
                            tail_lines=50,
                            timestamps=True
                        )
                    except Exception as error:
                        logs = f"Unable to collect logs: {error}"

                    analysis = run_ai_analysis(
                        pod_name, issue, logs
                    )

                    if analysis:
                        analysed_pods.add(pod_name)

            else:
                print("AI disabled. Skipping AI analysis.")

            # ==================================
            # CHECK APPLICATION EVENTS
            # ==================================

            print("\nChecking application events...")

            pod_names = {
                pod.metadata.name for pod in pods.items
            }

            events = v1.list_namespaced_event(
                namespace=NAMESPACE
            )

            event_found = False

            for event in events.items:

                if (
                    event.type == "Warning"
                    and event.involved_object.kind == "Pod"
                    and event.involved_object.name in pod_names
                ):

                    event_found = True
                    print("Warning event:", event.reason)
                    print("Message:", event.message)

            if not event_found:
                print("No application warning events detected.")

            # ==================================
            # SAFE RECOVERY
            # ==================================

            if unhealthy_pods:

                recover_pod(
                    unhealthy_pods[0],
                    healthy_count,
                    desired_replicas
                )

            else:
                print("All test application Pods are healthy.")

            print("Monitoring cycle completed.")

        except Exception as error:
            print("Monitoring error:", error)

        print("Next monitoring cycle in 10 seconds...")
        time.sleep(10)


# ==========================================
# 13. RUN ENGINE
# ==========================================

if __name__ == "__main__":
    main()
