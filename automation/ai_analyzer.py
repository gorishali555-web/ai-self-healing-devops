import json
import os
from datetime import datetime, timezone
from pathlib import Path


MODEL_NAME = "llama3.2:3b"

AI_ENABLED = os.getenv("AI_ENABLED", "true").lower() in (
    "true", "1", "yes"
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
HISTORY_FILE = PROJECT_ROOT / "data" / "ai_history.json"


def save_analysis(pod_name, issue, logs, analysis):
    """Save AI analysis to JSON history."""

    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)

    try:
        if HISTORY_FILE.exists():
            with HISTORY_FILE.open("r", encoding="utf-8") as file:
                history = json.load(file)
        else:
            history = []

        if not isinstance(history, list):
            history = []

    except (json.JSONDecodeError, OSError):
        history = []

    history.append({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "pod_name": pod_name,
        "issue": issue,
        "logs": logs,
        "analysis": analysis
    })

    history = history[-100:]

    temp_file = HISTORY_FILE.with_suffix(".tmp")

    with temp_file.open("w", encoding="utf-8") as file:
        json.dump(history, file, indent=4, ensure_ascii=False)

    temp_file.replace(HISTORY_FILE)

    print("AI analysis saved to:", HISTORY_FILE)


def analyze_issue(pod_name, issue, logs):
    """Analyze Kubernetes issues using Ollama when enabled."""

    if not AI_ENABLED:
        print("AI analysis is disabled in this environment.")
        return None

    print("\nConnecting to local AI...")

    try:
        import ollama

        response = ollama.chat(
            model=MODEL_NAME,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are an experienced DevOps troubleshooting "
                        "assistant. Analyze Kubernetes pod issues and logs. "
                        "Explain the issue, identify possible causes, and "
                        "recommend safe diagnostic and recovery steps. "
                        "Never execute infrastructure actions. "
                        "If information is insufficient, say so clearly."
                    )
                },
                {
                    "role": "user",
                    "content": (
                        f"Pod Name: {pod_name}\n"
                        f"Issue: {issue}\n"
                        f"Application Logs:\n{logs}\n\n"
                        "Provide:\n"
                        "1. Issue explanation\n"
                        "2. Possible root cause\n"
                        "3. Recommended safe solution\n"
                        "4. Verification steps"
                    )
                }
            ]
        )

        analysis = response["message"]["content"]

        if not analysis:
            raise ValueError("Ollama returned an empty response.")

        print("\n========== AI ANALYSIS REPORT ==========")
        print(analysis)
        print("========================================\n")

        save_analysis(pod_name, issue, logs, analysis)

        return analysis

    except Exception as error:
        print("AI analysis unavailable:", error)
        return None
