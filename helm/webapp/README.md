# oll1ppHW Helm chart

Deploys the Nginx frontend, the Python backend with its HPA, and the load generator.

    ./deploy.sh

All settings are in `values.yaml`. `deploy.sh` copies `nginx/nginx.conf` and `nginx/index.html` into `files/` before every deployment, because Helm can only read files inside the chart directory.
