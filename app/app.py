
import os
import json
from pathlib import Path

from flask import Flask, jsonify, render_template, Response
from prometheus_client import Counter, generate_latest, CONTENT_TYPE_LATEST

from kubernetes import client, config
from kubernetes.config.config_exception import ConfigException
from kubernetes.client.exceptions import ApiException


app = Flask(__name__)

# ==========================================
# CONFIGURATION
# ==========================================

PROJECT_ROOT = Path(__file__).resolve().parent.parent
AI_HISTORY_FILE = PROJECT_ROOT / "data" / "ai_history.json"

NAMESPACE = os.getenv("K8S_NAMESPACE", "self-healing-test")

DEPLOYMENT_NAME = os.getenv(
    "K8S_DEPLOYMENT",
    "self-healing-test-app"
)

APP_LABEL = os.getenv(
    "K8S_APP_LABEL",
    "app=self-healing-test-app"
)

# ==========================================
# PROMETHEUS METRICS
# ==========================================

REQUEST_COUNT = Counter(
    "flask_requests_total",
    "Total number of Flask requests",
    ["endpoint"]
)

# ==========================================
# KUBERNETES CONNECTION
# ==========================================

core_v1 = None
apps_v1 = None
k8s_connection_error = None


def connect_kubernetes():

    global core_v1, apps_v1, k8s_connection_error

    try:
        try:
            config.load_incluster_config()
            print("Connected using in-cluster Kubernetes config.")

        except ConfigException:
            config.load_kube_config(context="kind-kind")
            print("Connected using local Kubernetes config.")

        core_v1 = client.CoreV1Api()
        apps_v1 = client.AppsV1Api()

        k8s_connection_error = None

    except Exception as error:
        core_v1 = None
        apps_v1 = None
        k8s_connection_error = str(error)

        print("Kubernetes connection failed:", error)


connect_kubernetes()


# ==========================================
# HOME PAGE
# ==========================================

@app.route("/")
def home():

    REQUEST_COUNT.labels(endpoint="/").inc()

    return render_template("index.html")


# ==========================================
# HEALTH CHECK
# ==========================================

@app.route("/health")
def health():

    REQUEST_COUNT.labels(endpoint="/health").inc()

    return jsonify({
        "status": "healthy",
        "application": "AI Self-Healing DevOps"
    })


# ==========================================
# KUBERNETES OVERVIEW API
# ==========================================

@app.route("/api/overview")
def overview():

    REQUEST_COUNT.labels(endpoint="/api/overview").inc()

    if apps_v1 is None or core_v1 is None:
        return jsonify({
            "status": "unavailable",
            "error": k8s_connection_error
        }), 503

    try:
        deployment = apps_v1.read_namespaced_deployment(
            name=DEPLOYMENT_NAME,
            namespace=NAMESPACE
        )

        pods = core_v1.list_namespaced_pod(
            namespace=NAMESPACE,
            label_selector=APP_LABEL
        )

        desired = deployment.spec.replicas or 0
        ready = deployment.status.ready_replicas or 0

        running = 0
        unhealthy = 0

        for pod in pods.items:

            if pod.status.phase == "Running":
                running += 1

            is_ready = any(
                condition.type == "Ready" and condition.status == "True"
                for condition in (pod.status.conditions or [])
            )

            if not is_ready:
                unhealthy += 1

        return jsonify({
            "status": "connected",
            "deployment": DEPLOYMENT_NAME,
            "namespace": NAMESPACE,
            "desired_replicas": desired,
            "ready_replicas": ready,
            "running_pods": running,
            "total_pods": len(pods.items),
            "unhealthy_pods": unhealthy
        })

    except ApiException as error:

        return jsonify({
            "status": "error",
            "error": error.reason,
            "kubernetes_status": error.status
        }), 502

    except Exception as error:

        return jsonify({
            "status": "error",
            "error": str(error)
        }), 500


# ==========================================
# PODS API
# ==========================================

@app.route("/api/pods")
def get_pods():

    REQUEST_COUNT.labels(endpoint="/api/pods").inc()

    if core_v1 is None:
        return jsonify({
            "status": "unavailable",
            "error": k8s_connection_error
        }), 503

    try:
        pods = core_v1.list_namespaced_pod(
            namespace=NAMESPACE,
            label_selector=APP_LABEL
        )

        result = []

        for pod in pods.items:

            ready = any(
                condition.type == "Ready" and condition.status == "True"
                for condition in (pod.status.conditions or [])
            )

            result.append({
                "name": pod.metadata.name,
                "status": pod.status.phase,
                "ready": ready,
                "restarts": sum(
                    container.restart_count
                    for container in (pod.status.container_statuses or [])
                ),
                "created": (
                    pod.metadata.creation_timestamp.isoformat()
                    if pod.metadata.creation_timestamp else None
                )
            })

        return jsonify({
            "status": "success",
            "pods": result
        })

    except ApiException as error:

        return jsonify({
            "status": "error",
            "error": error.reason
        }), 502


# ==========================================
# KUBERNETES EVENTS API
# ==========================================

@app.route("/api/incidents")
def get_incidents():

    REQUEST_COUNT.labels(endpoint="/api/incidents").inc()

    if core_v1 is None:
        return jsonify({
            "status": "unavailable",
            "error": k8s_connection_error
        }), 503

    try:
        events = core_v1.list_namespaced_event(
            namespace=NAMESPACE
        )

        result = []

        for event in events.items:

            if event.type == "Warning":

                result.append({
                    "reason": event.reason,
                    "message": event.message,
                    "object": event.involved_object.name,
                    "count": event.count,
                    "time": (
                        event.last_timestamp.isoformat()
                        if event.last_timestamp else None
                    )
                })

        result.sort(
            key=lambda item: item["time"] or "",
            reverse=True
        )

        return jsonify({
            "status": "success",
            "incidents": result[:20]
        })

    except ApiException as error:

        return jsonify({
            "status": "error",
            "error": error.reason
        }), 502


# ==========================================
# AI ANALYSIS HISTORY API
# ==========================================

@app.route("/api/ai-history")
def get_ai_history():

    REQUEST_COUNT.labels(endpoint="/api/ai-history").inc()

    try:
        if not AI_HISTORY_FILE.exists():
            return jsonify({
                "status": "success",
                "total": 0,
                "history": []
            })

        with AI_HISTORY_FILE.open("r", encoding="utf-8") as file:
            history = json.load(file)

        if not isinstance(history, list):
            raise ValueError("AI history file must contain a JSON list.")

        return jsonify({
            "status": "success",
            "total": len(history),
            "history": history[::-1]
        })

    except (json.JSONDecodeError, OSError, ValueError) as error:

        return jsonify({
            "status": "error",
            "error": str(error),
            "history": []
        }), 500


# ==========================================
# PROMETHEUS METRICS
# ==========================================

@app.route("/metrics")
def metrics():

    REQUEST_COUNT.labels(endpoint="/metrics").inc()

    return Response(
        generate_latest(),
        mimetype=CONTENT_TYPE_LATEST
    )


# ==========================================
# APPLICATION START
# ==========================================

if __name__ == "__main__":

    app.run(
        host="0.0.0.0",
        port=5000,
        debug=False
    )
