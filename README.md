# Kubernetes homework – OLL1PP

Two-tier web application (Nginx + Python) with a load generator, HPA and a Helm chart.

| | |
|---|---|
| Student | Timár Zsombor (OLL1PP) |
| Namespace | `oll1pp` |
| Cluster | shared course cluster, Kubernetes v1.30.14, 1 control plane + 4 workers, Helm v4.3.0 |
| Python image | `ghcr.io/timar-zsombi/python-homework` (tags `1.0`, `2.0`) |
| Ports | Python Service `5817`, Nginx NodePort `31747` |

```
python-app/    app.py, Dockerfile, requirements.txt
nginx/         index.html, nginx.conf
manifests/     plain Kubernetes manifests
helm/webapp/   Helm chart oll1ppHW
docs/          screenshots and full terminal outputs (timestamps in UTC)
deploy.sh      Helm install / upgrade script
.github/workflows/build-image.yml   builds the image on every GitHub release
```

## 1. Application overview

| Component | Image | Replicas | Role |
|---|---|---|---|
| `nginx-frontend` | `nginx:1.27` | 1 | static page, forwards `/api/*` and `/health` to the backend |
| `python-backend` | `python-homework`, `APP_MODE=server` | 2–5 (HPA) | Flask API |
| `python-load-generator` | `python-homework`, `APP_MODE=load-generator` | 1 | sends CPU-heavy requests to the backend |

The backend and the load generator use the same image. Backend endpoints: `/api/message` (fixed JSON message), `/api/info` (Pod hostname and version), `/api/compute?seconds=N` (prime search for N seconds, max. 15), `/health`.

## 2. Architecture

```mermaid
flowchart LR
    client["Browser"] -->|"NODE-IP:31747"| nsvc["Service nginx-frontend<br/>NodePort"]
    nsvc --> nginx["nginx-frontend<br/>1 replica"]
    nginx -->|"python-backend:5817"| psvc["Service python-backend<br/>ClusterIP"]
    lg["python-load-generator"] -->|"python-backend:5817/api/compute"| psvc
    psvc --> py["python-backend<br/>2–5 replicas"]
    hpa["HPA python-hpa"] -.->|scales| py
    ncm[("ConfigMap nginx-config")] -.-> nginx
    lcm[("ConfigMap load-generator-config")] -.-> lg
```

All components are in the `oll1pp` namespace. Nginx and the load generator reach the backend only through the Service name `python-backend`, never through Pod IPs. The NodePort is open on every node: in the tests Nginx ran on `node-2` and was reached through `node-1`.

## 3. Docker image creation

The Dockerfile uses the official `python:3.12-slim` image, installs `Flask` and `requests`, copies `app.py`, exposes port 5000 and starts the app. `APP_MODE` defaults to `server`.

The image is built by GitHub Actions (`.github/workflows/build-image.yml`) when a release is published: release `v1.0` → tag `1.0`, `v2.0` → tag `2.0`. Manual alternative:

```bash
docker build -t ghcr.io/timar-zsombi/python-homework:1.0 ./python-app
docker push ghcr.io/timar-zsombi/python-homework:1.0
```

## 4. Kubernetes deployment

`manifests/` contains the Namespace, the three Deployments, two Services, two ConfigMaps and the HPA. The Python Deployment has 2 replicas, readiness and liveness probes on `/health`, and a rolling update strategy with `maxSurge: 1`, `maxUnavailable: 0`.

```bash
kubectl apply -f manifests/
kubectl get pods,svc,hpa -n oll1pp -o wide
kubectl delete -f manifests/    # before the first Helm installation
```

Nginx gets `nginx.conf` and `index.html` from the ConfigMap. The backend address in `nginx.conf` is `${BACKEND_ADDRESS}`, which the official Nginx image fills in at start-up from an environment variable (`python-backend:5817`).

The Service distributed the requests between the two backend Pods, which ran on different nodes:

```
endpoints/python-backend   10.244.1.156:5000,10.244.2.168:5000
{"hostname":"python-backend-5c46f8d8cc-dr7f5","version":"1.0"}
{"hostname":"python-backend-5c46f8d8cc-m7b7f","version":"1.0"}
{"hostname":"python-backend-5c46f8d8cc-dr7f5","version":"1.0"}
```

### Updates

**Nginx page (ConfigMap).** `Page version: 1` was changed to `2` in the ConfigMap, then:

```
$ kubectl apply -f manifests/nginx-configmap.yaml
configmap/nginx-config configured
$ kubectl rollout restart deployment/nginx-frontend -n oll1pp
$ curl -s http://10.254.2.85:31747/ | grep "Page version"
  <p>Page version: 2</p>
```

**Python image 1.0 → 2.0.** `VERSION` and the `/api/message` text were changed, release `v2.0` built the new image, and the tag was changed in both Python Deployments. New Pods started one by one, and an old Pod stopped only after a new one was ready. The application answered during the whole rollout ([full output](docs/11-rolling-update.txt)):

```
22:24:30  {"hostname":"python-backend-5c46f8d8cc-m7b7f","version":"1.0"}
22:24:33  {"hostname":"python-backend-76bb97d7b8-7hvd7","version":"2.0"}
$ curl -s http://10.254.2.85:31747/api/message
{"application":"Kubernetes homework","message":"Hello from Python 2.0!"}
```

## 5. Load generation

The load generator reads its settings from the ConfigMap `load-generator-config` (`envFrom`): `BACKEND_URL`, `REQUEST_INTERVAL`, `COMPUTE_DURATION`, `CONCURRENT_REQUESTS` (initial values `http://python-backend:5817`, 1, 5, 3). It sends `CONCURRENT_REQUESTS` parallel requests to `/api/compute`, waits `REQUEST_INTERVAL` seconds and repeats, logging every result and error.

Environment variables are read at container start, so after a change the Deployment is restarted:

```bash
kubectl apply -f manifests/load-generator-configmap.yaml
kubectl rollout restart deployment/python-load-generator -n oll1pp
kubectl logs -n oll1pp deploy/python-load-generator | head -1
# INFO Load generator started: url=http://python-backend:5817/api/compute interval=15.0s duration=1.0s concurrent=1
```

| Experiment | Interval / duration / concurrency | Average CPU (of request) | Python replicas |
|---|---|---|---|
| Low | 15 s / 1 s / 1 | 20% | 2 |
| Medium | 12 s / 2 s / 1 | short peaks above 50% | 2 → 4 |
| High | 1 s / 10 s / 10 | 353–458% | 5 (maximum) |
| Back to low | 15 s / 1 s / 1 | 1–12% | 5 → 2 after ~5 min |

Medium load already caused scaling: one request keeps a Pod near its 500m limit for 2 seconds, and when a metrics sample catches that burst, the average goes above the target.

## 6. Resource management

| Component | CPU request / limit | Memory request / limit |
|---|---|---|
| Python backend | 100m / 500m | 128Mi / 256Mi |
| Nginx | 50m / 250m | 64Mi / 128Mi |
| Load generator | 50m / 200m | 64Mi / 128Mi |

High load ([no-load and node outputs](docs/17-top-final.txt)):

```
$ kubectl top pods -n oll1pp
python-backend-5c46f8d8cc-9kh85          468m   26Mi
python-backend-5c46f8d8cc-dr7f5          454m   26Mi
python-backend-5c46f8d8cc-hd2hc          417m   26Mi
python-backend-5c46f8d8cc-m7b7f          452m   26Mi
python-backend-5c46f8d8cc-p5ndn          161m   26Mi
python-load-generator-6c97465745-r4vb2   5m     27Mi
nginx-frontend-75f6c796bf-pp5zp          0m     7Mi
```

1. **Request vs. limit:** the request is reserved and guaranteed, and the scheduler uses it to choose a node. The limit is the maximum the container may use.
2. **CPU above the limit:** the container is throttled, not stopped. The backend Pods stayed below 500m, and the requests only became slower.
3. **Memory above the limit:** the container is killed (`OOMKilled`) and restarted, repeated restarts lead to `CrashLoopBackOff`. Not triggered here, the backend used ~26Mi.
4. **Why requests matter for HPA:** utilisation = usage / request. Without a request the HPA cannot compute a percentage (`<unknown>`).
5. **Who uses the CPU under high load:** the Python backend (~1.95 CPU for 5 Pods). The load generator used 5m, Nginx 0m, because the load generator calls the backend Service directly.

## 7. HPA

`python-hpa` (`autoscaling/v2`) scales `python-backend` between 2 and 5 replicas with a 50% CPU target, that is 50m per Pod. The HPA computes:

```
desiredReplicas = ceil(currentReplicas × currentUtilization / targetUtilization)
```

limited to 2–5. With 5 Pods at 458%: ⌈5 × 458 / 50⌉ = 46 → capped at 5. Scaling up is fast. Scaling down waits for the 5-minute stabilisation window, and the HPA keeps the highest recommendation of that period (`ScaleDownStabilized`).

Re-applying `python-deployment.yaml` (`replicas: 2`) while the HPA was active reset the replica count to 2, and the HPA scaled up again (the `x2` below). After that only changed files were applied, and the Helm chart avoids this conflict (section 9).

**A – minimum replicas (low load):** `cpu: 20%/50%`, 2 replicas.

**B – scale up, never above 5** ([full output](docs/06-high.txt)):

```
21:53:01  python-hpa   cpu: 458%/50%   2   5   5
  ScalingLimited  True  TooManyReplicas  the desired replica count is more than the maximum replica count
  SuccessfulRescale  New size: 3; reason: cpu resource utilization (percentage of request) above target
  SuccessfulRescale  New size: 4 (x2); reason: cpu resource utilization (percentage of request) above target
  SuccessfulRescale  New size: 5; reason: cpu resource utilization (percentage of request) above target
```

**C – scale down** after the load was set back to low at 21:55:50 ([full output](docs/07-scale-down.txt)):

```
21:56:34  python-hpa   cpu: 7%/50%   2   5   5
22:01:07  python-hpa   cpu: 9%/50%   2   5   5
22:01:22  python-hpa   cpu: 1%/50%   2   5   2
  SuccessfulRescale  New size: 2; reason: All metrics below target
```

## 8. Fault tolerance

**Python Pod deleted:** the replacement was created within 1 s and was ready after 7 s. The HPA stayed at 2, and requests through Nginx kept working ([output](docs/08-python-pod-delete.txt)).

**Nginx Pod deleted:** the replacement was ready after 4 s. With a single replica the page was unavailable for those 4 seconds (`HTTP 000`), unlike the backend with two replicas ([output](docs/09-nginx-pod-delete.txt)).

- **Deployment:** describes the desired state (Pod template, image, replicas) and performs rolling updates through new ReplicaSets, keeping a revision history.
- **ReplicaSet:** keeps the required number of matching Pods running, replacing missing ones.
- **Service:** a stable virtual IP and DNS name for a changing set of Pods selected by labels. It sends traffic only to ready Pods and spreads it between them.
- **Why deleting a Pod does not break the application:** the ReplicaSet recreates it, and meanwhile the Service sends traffic to the remaining Pods.
- **HPA replica count after deleting a Python Pod:** unchanged. The HPA sets the Deployment's desired count, deleting a Pod does not change it, and the ReplicaSet restores the missing Pod.

## 9. Helm

Chart `oll1ppHW` in `helm/webapp/`: `Chart.yaml`, `values.yaml` and eight templates (three Deployments, two Services, two ConfigMaps, the HPA). Every setting is in `values.yaml`: images and tags, replicas, ports, requests and limits, HPA settings, load generator parameters.

- The namespace comes from `{{ .Release.Namespace }}` and is created by `--create-namespace`.
- The Nginx ConfigMap reads `nginx/nginx.conf` and `nginx/index.html` with `.Files.Get`, so the page exists only once in the repository. `deploy.sh` copies the files into the chart (`helm/webapp/files/`, ignored by git), because Helm can only read files inside the chart.
- A `checksum/config` annotation restarts the Nginx and load generator Pods automatically when their ConfigMap changes.
- On upgrades the Python Deployment keeps the replica count set by the HPA (`lookup`).

`deploy.sh` checks for Helm, runs `helm upgrade --install webapp ./helm/webapp -n oll1pp --create-namespace --wait`, then prints the release status:

```bash
chmod +x deploy.sh   # once, after cloning
./deploy.sh
```

The assignment's script description mentions the namespace `webapp`, while the final requirements ask for the Neptun code, so everything uses `oll1pp`. The release name is `webapp`.

| Step | Result |
|---|---|
| A. `helm lint ./helm/webapp` | `1 chart(s) linted, 0 chart(s) failed` |
| B. `helm template webapp ./helm/webapp` | 8 resources rendered |
| C. `./deploy.sh` | `Installing it now`, `STATUS: deployed`, `REVISION: 1` |
| D. `helm list`, `helm get values --all` | release `webapp`, chart `oll1ppHW-1.0.0`, initial values 1 / 5 / 3 |
| E. `values.yaml` → 15 / 1 / 1, `./deploy.sh` | `has been upgraded`, `REVISION: 2`, load generator restarted automatically and logs `interval=15.0s duration=1.0s concurrent=1`, backend kept its 5 replicas |
| F. `helm uninstall`, then `./deploy.sh` | all release resources removed, namespace kept, reinstall `REVISION: 1` |

`helm uninstall` removes every resource of the release: Deployments with their ReplicaSets and Pods, Services, ConfigMaps, the HPA and the release history. **The namespace remains**, because it was created by `--create-namespace` outside the release, and so does `kube-root-ca.crt`, which Kubernetes creates in every namespace.

Outputs: [lint and template](docs/12-helm-lint-template.txt), [install](docs/13-helm-install.txt), [inspect](docs/14-helm-inspect.txt), [upgrade](docs/15-helm-upgrade.txt), [uninstall and reinstall](docs/16-helm-uninstall-reinstall.txt).

## 10. Test results

| # | Test | Result |
|---|---|---|
| 1–4 | Frontend, `/api/message`, `/api/info`, `/api/compute` | all work, two different backend hostnames (screenshots below) |
| 5 | Backend replicas | 2 Pods on different nodes |
| 6 | Resource consumption | `kubectl top` works (section 6) |
| 7–9 | Load increase, HPA, load decrease | 20% → 458% CPU, 2 → 5 → 2 replicas (section 7) |
| 10–11 | Delete Python / Nginx Pod | replaced in 7 s / 4 s (section 8) |
| 12 | Change a ConfigMap | page version 2, new load generator values (sections 4, 5) |
| 13 | Upgrade the Python image | rolling update 1.0 → 2.0 without outage (section 4) |
| 14–16 | Helm install, upgrade, uninstall | all successful (section 9) |

| `/api/message` | `/api/info` | `/api/compute` | after ConfigMap update |
|---|---|---|---|
| ![message](docs/01-frontend-message.png) | ![info](docs/02-frontend-info.png) | ![compute](docs/03-frontend-compute.png) | ![page version 2](docs/18-page-version-2.png) |

All outputs: [`docs/`](docs/).

**State of the repository:** the files show the state after the last experiments. The load generator values are 15 / 1 / 1 in `values.yaml` (Helm experiment E) and in `manifests/load-generator-configmap.yaml` (back-to-low step). The initial values 1 / 5 / 3 are in the git history. The manifests use image `2.0` (after the update experiment), the Helm chart uses `1.0`.
