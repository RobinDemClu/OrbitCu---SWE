# OrbitCu documentation

The **project report** (goal, science, results, how to use the code) is
[`latex/orbitcu_report.pdf`](latex/orbitcu_report.pdf).

The **infrastructure** documents below describe how OrbitCu is packaged,
tested, scheduled, stored and secured. Each one separates what exists and was
tested from what is planned. The overall status is in
[IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md).

| Start here if you want to… | Document |
|---|---|
| Deploy OrbitCu, step by step | [deployment.md](deployment.md) |
| Know what is implemented, tested, missing | [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) |
| See the final validation (Phase 12): every check and its result | [VALIDATION.md](VALIDATION.md) |
| Read the final report: what was built, test results, limits, costs, next steps | [FINAL_REPORT.md](FINAL_REPORT.md) |
| Understand the design and its decisions | [ARCHITECTURE.md](ARCHITECTURE.md) |
| See what the infrastructure is built on (audit of the code) | [INFRASTRUCTURE_AUDIT.md](INFRASTRUCTURE_AUDIT.md) |
| Set up Python, Docker or Kind on a laptop | [ENVIRONMENT_SETUP.md](ENVIRONMENT_SETUP.md) |
| Build and run the container image | [DOCKER.md](DOCKER.md) |
| Understand CI, image publishing and releases | [CI_CD.md](CI_CD.md) |
| Run it on Kubernetes | [KUBERNETES.md](KUBERNETES.md) |
| Store satellite data durably, back it up, recover it | [STORAGE.md](STORAGE.md) |
| Operate the daily run: backfills, validation, runbooks, troubleshooting | [OPERATIONS.md](OPERATIONS.md) |
| Handle keys and secrets; security controls | [SECURITY.md](SECURITY.md) |

File names: the storage document is `STORAGE.md`, in capitals like the other
reference documents. There is deliberately no second `storage.md`: on Windows
and macOS, which the team uses, two files whose names differ only in case
collide in a Git checkout.
