# AI Self-Healing DevOps System

An AI-powered DevOps monitoring and automated recovery system designed to detect unhealthy Kubernetes pods, perform safe recovery actions, and monitor system health through Prometheus and Grafana.

## Project Overview

The AI Self-Healing DevOps System helps improve application reliability by continuously monitoring Kubernetes workloads and automatically recovering from certain pod failures.

It combines containerization, Kubernetes orchestration, automated recovery, monitoring, and AI-based issue analysis.

## Key Features

- **Automated Pod Recovery:** Detects unhealthy Kubernetes pods and performs controlled recovery.
- **Safe Recovery Logic:** Checks healthy replicas before deleting an unhealthy pod.
- **AI-Based Analysis:** Uses Ollama with the Llama 3.2 model for issue analysis when AI is enabled.
- **Monitoring:** Exposes recovery and AI metrics for Prometheus.
- **Grafana Dashboard:** Visualizes recovery activity and system metrics.
- **Flask Dashboard:** Displays pod status, incidents, overview, and AI analysis history.
- **Docker Support:** Packages the application into a Docker image.
- **Kubernetes Deployment:** Runs the system on a K3s Kubernetes cluster hosted on AWS EC2.

## Technologies Used

| Technology | Purpose |
|---|---|
| Python | Core development |
| Flask | Web dashboard |
| Docker | Containerization |
| Kubernetes (K3s) | Container orchestration |
| AWS EC2 | Cloud hosting |
| Prometheus | Metrics collection |
| Grafana | Monitoring dashboards |
| Ollama / Llama 3.2 | AI-based issue analysis |
| Git & GitHub | Version control |

## System Architecture

1. Kubernetes runs the application workloads.
2. The Self-Healer Engine monitors pod health.
3. When an eligible failure is detected, the engine checks recovery conditions.
4. It safely deletes an unhealthy pod when a healthy replica is available.
5. Kubernetes creates a replacement pod.
6. Prometheus collects recovery metrics.
7. Grafana displays monitoring information.
8. The Flask dashboard provides system status and incident information.
9. When enabled and available, Ollama analyzes issues and stores AI analysis history.

## Project Structure

```text
ai-self-healing-devops/
├── app/
│   ├── app.py
│   ├── static/
│   └── templates/
├── automation/
│   ├── ai_analyzer.py
│   └── self_healer.py
├── backups/
│   └── grafana-dashboard.json
├── k8s/
├── monitoring/
├── tests/
├── Dockerfile
├── requirements.txt
└── README.md
```

## Deployment Environment

- Cloud Platform: AWS EC2
- Operating System: Ubuntu
- Kubernetes Distribution: K3s
- Container Image: `gorishali/ai-self-healing-devops:v4`
- Monitoring: Prometheus and Grafana

## Testing and Validation

The recovery workflow was tested by making a test application pod unhealthy.

The Self-Healer detected the unhealthy pod, verified that a healthy replica was available, initiated recovery, and Kubernetes created a replacement pod.

Prometheus successfully recorded the recovery metric:

```text
self_healing_recovery_attempts_total 1
self_healing_recovery_success_total 1
self_healing_recovery_failures_total 0
```

## Future Improvements

- Integrate secure remote AI analysis between AWS and Ollama.
- Add email and alert notifications.
- Improve dashboard visualizations.
- Add more failure detection scenarios.
- Implement GitHub Actions CI/CD automation.
- Improve persistent storage for monitoring and AI history.

## Author

**Gorish Ali**

GitHub: [gorishali555-web](https://github.com/gorishali555-web)

Project Repository: [AI Self-Healing DevOps](https://github.com/gorishali555-web/ai-self-healing-devops)