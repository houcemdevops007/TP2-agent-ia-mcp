# TP2' — kubernetes-mcp-server, OpenAI et sécurité

Énoncé : `../serveur-officiel.html`. Même agent qu'au TP2 : seuls l'adresse MCP et le moteur LLM changent.

| Fichier | Rôle |
|---|---|
| `serveur-officiel.yaml` | Namespace `mcp-officiel`, deux identités (trop large, moindre privilège), Deployment, Service, NetworkPolicy |
| `niveaux/*.toml` | Configuration du serveur, du niveau 1 (par défaut) au niveau 4 (moindre privilège) |
| `niveau.sh` | `./niveau.sh 1\|2\|3\|4` : pose la configuration et l'identité, redémarre le serveur |
| `verifier.py` | Ce qu'un client peut vraiment lire ou écrire, sans modèle |
| `donnees-pieges.yaml` | Secret, ConfigMap et Deployment factices ; logs avec une injection de prompt |

Les niveaux 1 à 3 lisent tous les Secrets du cluster, volontairement : lab uniquement. Aucune clé OpenAI dans ce dépôt,
elle se saisit dans la console (page Paramètres).
