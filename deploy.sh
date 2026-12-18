#!/usr/bin/env bash
# Installs or upgrades the whole application with Helm.
set -euo pipefail
cd "$(dirname "$0")"

RELEASE=webapp
NAMESPACE=oll1pp
CHART=./helm/webapp

if ! command -v helm >/dev/null 2>&1; then
  echo "Helm is not installed: https://helm.sh/docs/intro/install/" >&2
  exit 1
fi

# The chart can only read files from its own directory.
mkdir -p "$CHART/files"
cp nginx/nginx.conf nginx/index.html "$CHART/files/"

helm upgrade --install "$RELEASE" "$CHART" \
  --namespace "$NAMESPACE" \
  --create-namespace \
  --wait --timeout 3m

helm status "$RELEASE" --namespace "$NAMESPACE"
