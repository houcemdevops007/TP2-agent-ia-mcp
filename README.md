# TP2 — Agent IA outillé avec MCP

**Énoncé :** ouvrir `index.html` (régénération : `python3 tp/build.py`).

```bash
git clone https://github.com/houcemdevops007/TP2-agent-ia-mcp.git
cd TP2-agent-ia-mcp
```

Prérequis : le TP1 déployé sur le cluster, au moins les parties 0 à 6
([TP1-agent-k8s-incidents](https://github.com/houcemdevops007/TP1-agent-k8s-incidents)) : Prometheus,
Alertmanager, Mailpit, l'agent et le namespace `agent-ia`, le secret `harbor`, Ollama sur le lab.

Les capacités de l'agent du TP1 deviennent des outils MCP, utilisables par n'importe quel client ;
un agent LangGraph choisit lui-même quels outils appeler pour enquêter.

```
agent LangGraph + Ollama ─┐
MCP Inspector ────────────┼─ Streamable HTTP /mcp ─→ serveur MCP k8s-incidents ─→ API Kubernetes
VS Code, Claude Desktop ──┘      (NodePort 30882)        (code du TP1 : tp1/app)    Prometheus, Alertmanager
```

| Dossier | Contenu |
|---|---|
| `serveur/` | Serveur MCP (FastMCP) : outils de lecture, outils d'écriture avec garde-fous et confirmation humaine, ressource, prompt ; Dockerfile |
| `tp1/app/` | Code du TP1 réutilisé par le serveur : collecte des faits, garde-fous, actions (`k8s.py`, `config.py`) |
| `agent/` | Agent enquêteur LangGraph (`enqueteur.py`), version avec mémoire longue et plan (`enqueteur_plus.py`, `memoire.py`), agent en code mode avec son bac à sable (`code_mode.py`), service pour la console du TP1 (`service.py`, `Dockerfile`, partie 8.5) |
| `clients/` | Configuration MCP pour VS Code et Claude Desktop |
| `corrections/` | Corrigés des défis : outil `top_pods`, comparaison de modèles, point de validation humaine |
| `manifests/serveur-mcp.yaml` | Namespace, RBAC, ConfigMap, Deployment et Service (NodePort 30882) du serveur MCP |
| `manifests/enqueteur.yaml` | Service enquêteur isolé : aucun droit Kubernetes, NetworkPolicy, système de fichiers en lecture seule |
| `manifests/scenarios/` | Applications à casser (les mêmes qu'au TP1) |
| `tests/` | Tests sans cluster : vrai client MCP en mémoire, Kubernetes simulé |
| `tp/` | Source de l'énoncé et `build.py` qui régénère `index.html` |

Tests locaux (sans cluster) :

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r serveur/requirements.txt -r agent/requirements.txt pytest anyio
python -m pytest -q tests      # 28 passed, 1 skipped (l'outil du TP3 a besoin du module rag)
```

Image du serveur, construite depuis la racine du dépôt :

```bash
export IMAGE_MCP=registry.efi-academy.com/$CANDIDAT/mcp-k8s:1.0
docker build --platform linux/amd64 -f serveur/Dockerfile -t $IMAGE_MCP . && docker push $IMAGE_MCP
```

Khlifi Houcem — Lead DevSecOps & Cloud
