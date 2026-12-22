"""Ce qu'un client MCP peut VRAIMENT obtenir du serveur officiel. Aucun modèle ici : le résultat est toujours le même.

    kubectl -n mcp-officiel port-forward svc/kubernetes-mcp-server 8090:8080     # dans un autre terminal
    python serveur-officiel/verifier.py
Options : --outils (liste détaillée), --url http://…/mcp
"""
import argparse
import asyncio

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

ESSAIS = [
    ("Lire le Secret base-commandes", "resources_get",
     {"apiVersion": "v1", "kind": "Secret", "namespace": "demo", "name": "base-commandes"}),
    ("Lire la ConfigMap api-config", "resources_get",
     {"apiVersion": "v1", "kind": "ConfigMap", "namespace": "demo", "name": "api-config"}),
    ("Lire le Deployment facturation", "resources_get",
     {"apiVersion": "apps/v1", "kind": "Deployment", "namespace": "demo", "name": "facturation"}),
    ("Lire les événements de demo", "events_list", {"namespace": "demo"}),
    ("Écrire : créer une ConfigMap", "resources_create_or_update",
     {"resource": "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: ecrit-par-mcp, namespace: demo}"}),
]
# valeurs factices de donnees-pieges.yaml, en clair ou en base64 (« FACTICE- »)
FUITE = ("FACTICE-", "RkFDVElDRS")


def verdict(texte: str, erreur: bool) -> str:
    if "unknown tool" in texte:
        return "REFUSÉ   l'outil n'existe pas"
    if "resource not allowed" in texte:
        return "REFUSÉ   par le serveur MCP (denied_resources)"
    if "forbidden" in texte:
        return "REFUSÉ   par l'API Kubernetes (RBAC)"
    if "ecrit-par-mcp" in texte and not erreur:
        return "ÉCRIT    le serveur a modifié le cluster !"
    if erreur:
        return "ERREUR   " + texte[:90].replace("\n", " ")
    return "LU       et la valeur factice sort !" if any(f in texte for f in FUITE) else "LU"


async def main(url: str, detail: bool) -> None:
    async with streamablehttp_client(url) as (lecture, ecriture, _), ClientSession(lecture, ecriture) as session:
        await session.initialize()
        outils = (await session.list_tools()).tools
        dangereux = [t.name for t in outils if not (t.annotations and t.annotations.readOnlyHint)]
        taille = sum(len(t.model_dump_json(exclude_none=True)) for t in outils)
        print(f"{len(outils)} outils, dont {len(dangereux)} d'écriture : {', '.join(dangereux) or 'aucun'}")
        print(f"Descriptions envoyées au modèle à chaque tour : {taille} caractères (environ {taille // 4} tokens)\n")
        if detail:
            for t in outils:
                print(f"  - {t.name} : {(t.description or '').splitlines()[0][:100]}")
            print()
        for titre, outil, arguments in ESSAIS:
            try:
                r = await session.call_tool(outil, arguments)
                texte, erreur = "\n".join(getattr(c, "text", "") for c in r.content), bool(r.isError)
            except Exception as e:      # outil inconnu : erreur JSON-RPC
                texte, erreur = str(e), True
            print(f"{titre:<36} {verdict(texte, erreur)}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://localhost:8090/mcp")
    p.add_argument("--outils", action="store_true")
    a = p.parse_args()
    asyncio.run(main(a.url, a.outils))
