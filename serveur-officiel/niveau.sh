#!/usr/bin/env bash
# Change le niveau de sécurité du serveur MCP officiel : ./niveau.sh 1|2|3|4
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-}" in
  1) fichier=niveaux/1-par-defaut.toml;        compte=mcp-trop-large ;;
  2) fichier=niveaux/2-lecture-seule.toml;     compte=mcp-trop-large ;;
  3) fichier=niveaux/3-types-refuses.toml;     compte=mcp-trop-large ;;
  4) fichier=niveaux/4-moindre-privilege.toml; compte=mcp-lecture ;;
  *) echo "Usage : ./niveau.sh 1|2|3|4" >&2; exit 1 ;;
esac
kubectl -n mcp-officiel create configmap kubernetes-mcp-server --from-file=config.toml="$fichier" \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl -n mcp-officiel set serviceaccount deploy/kubernetes-mcp-server "$compte"
kubectl -n mcp-officiel rollout restart deploy/kubernetes-mcp-server     # le serveur relit sa configuration au démarrage
kubectl -n mcp-officiel rollout status deploy/kubernetes-mcp-server --timeout=180s
echo "Niveau $1 : $fichier, ServiceAccount $compte"
