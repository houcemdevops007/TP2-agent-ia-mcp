# TP2 — Agent IA outillé avec MCP

**Énoncé :** ouvrir `index.html`, puis l'annexe TP2' `serveur-officiel.html` (régénération : `python3 tp/build.py`).

```bash
git clone https://github.com/houcemdevops007/TP2-agent-ia-mcp.git
cd TP2-agent-ia-mcp
```

Le TP commence par un volume persistant pour l'historique des incidents, puis par la mise à jour de l'agent et de la
console (images `agent-ia:2.0` et `agent-ia-console:2.0`,
construites depuis le dépôt du TP1) ; le serveur MCP vient ensuite.

Prérequis : le TP1 déployé sur le cluster, parties 0 à 6 et 9 (la console)
([TP1-agent-k8s-incidents](https://github.com/houcemdevops007/TP1-agent-k8s-incidents)) : Prometheus,
Alertmanager, Mailpit, l'agent et le namespace `agent-ia`, le secret `harbor`, Ollama sur le lab.

C'est le même agent qu'au TP1, avec une capacité de plus : quand une alerte arrive, il choisit lui-même les outils
d'un serveur MCP pour enquêter (boucle LangGraph), puis propose une action comme avant. Le module est dans le dépôt
du TP1 (`agent/app/enquete.py`) et s'active dans la console (énoncé, partie 3.2).

```
agent LangGraph + Ollama ─┐
MCP Inspector ────────────┼─ Streamable HTTP /mcp ─→ serveur MCP k8s-incidents ─→ API Kubernetes
VS Code, Claude Desktop ──┘      (NodePort 30882)        (code du TP1 : tp1/app)    Prometheus, Alertmanager
```

| Dossier | Contenu |
|---|---|
| `serveur/` | Serveur MCP (FastMCP) : outils de lecture, dont `lire_ressource`, générique mais borné (`ressources.py`), et `decrire_objet` pour tout ce qui n'est pas un pod (`objets.py`), outils d'écriture avec garde-fous et confirmation humaine, ressource, prompt ; Dockerfile |
| `tp1/app/` | Code du TP1 réutilisé par le serveur : collecte des faits, garde-fous, actions (`k8s.py`, `config.py`) |
| `agent/` | La boucle LangGraph seule, pour l'apprendre dans le terminal (`enqueteur.py`), version avec mémoire longue et plan (`enqueteur_plus.py`, `memoire.py`), agent en code mode avec son bac à sable (`code_mode.py`), service pour la console du TP1 (`service.py`, `Dockerfile`, partie 8.5) |
| `evaluation/` | Partie 3.5, le harness d'évaluation : 12 pannes enregistrées, note de l'agent, effet de chaque pièce retirée (`python -m evaluation.evaluer --help`) |
| `manifests/objets/` | Partie 3.4 : règles d'alerte et sonde pour les Services, nœuds, volumes, Deployments, tâches et certificats (pannes : `manifests/scenarios/10-` à `15-`) |
| `serveur-officiel/` | TP2' : `kubernetes-mcp-server` (serveur tout fait) sur le même agent, avec un modèle OpenAI : manifeste, quatre niveaux de sécurité, `niveau.sh`, `verifier.py`, données pièges |
| `clients/` | Configuration MCP pour VS Code et Claude Desktop |
| `corrections/` | Corrigés des défis : outil `top_pods`, comparaison de modèles, point de validation humaine |
| `manifests/serveur-mcp.yaml` | Namespace, RBAC, ConfigMap, Deployment et Service (NodePort 30882) du serveur MCP |
| `manifests/enqueteur.yaml` | Service enquêteur isolé : aucun droit Kubernetes, NetworkPolicy, système de fichiers en lecture seule |
| `manifests/scenarios/` | Applications à casser (celles du TP1, plus une panne de stockage) |
| `tests/` | Tests sans cluster : vrai client MCP en mémoire, Kubernetes simulé |
| `tp/` | Source de l'énoncé et `build.py` qui régénère `index.html` |

Tests locaux (sans cluster) :

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r serveur/requirements.txt -r agent/requirements.txt pytest anyio
python -m pytest -q tests      # 58 passed, 1 skipped (l'outil du TP3 a besoin du module rag)
```

Image du serveur, construite depuis la racine du dépôt :

```bash
export IMAGE_MCP=registry.efi-academy.com/$CANDIDAT/mcp-k8s:1.0
docker build --platform linux/amd64 -f serveur/Dockerfile -t $IMAGE_MCP . && docker push $IMAGE_MCP
```

Khlifi Houcem — Lead DevSecOps & Cloud
