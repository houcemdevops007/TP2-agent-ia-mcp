"""Le service de la partie 8.5 : vraie API, vrai serveur MCP en mémoire, vrai bac à sable, modèle simulé."""
import asyncio
import json
from contextlib import asynccontextmanager

import httpx
import pytest
from langchain_core.messages import AIMessage
from mcp.shared.memory import create_connected_server_and_client_session

from agent import enqueteur, service
from serveur import serveur
from test_enqueteur import ModeleScripte
from test_serveur import cluster  # noqa: F401  (fixture)

CONCLUSION = json.dumps({"cause": "image introuvable", "preuves": ["ImagePullBackOff"], "action": "revenir_version_precedente",
                         "parametres": {}, "commande_manuelle": "kubectl -n demo rollout undo deploy/web", "runbook": None})
SCRIPT = 'for p in lister_pods_en_erreur("demo"):\n    print(p["pod"], p["raisons"])'


@pytest.fixture()
def anyio_backend():
    return "asyncio"


@pytest.fixture()
def api(cluster, monkeypatch):  # noqa: F811
    @asynccontextmanager
    async def session():
        async with create_connected_server_and_client_session(serveur.mcp) as s:
            yield s
    monkeypatch.setattr(service, "session_mcp", session)
    monkeypatch.setattr(service, "UNE_A_LA_FOIS", asyncio.Semaphore(1))
    service.ENQUETES.clear()
    service.TACHES.clear()
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=service.app), base_url="http://t")


async def attendre(api, id_):
    for _ in range(200):
        e = (await api.get(f"/api/enquetes/{id_}")).json()
        if e["fin"]:
            return e
        await asyncio.sleep(0.05)
    raise AssertionError("enquête jamais terminée")


@pytest.mark.anyio
async def test_comparer_les_deux_agents(api, monkeypatch):
    scripts = [
        [AIMessage("", tool_calls=[{"name": "lister_pods_en_erreur", "args": {"namespace": "demo"}, "id": "1"},
                                   {"name": "historique_deployment", "args": {"namespace": "demo", "deployment": "web"}, "id": "2"}]),
         AIMessage(CONCLUSION)],
        [AIMessage("", tool_calls=[{"name": "executer_code", "args": {"script": SCRIPT}, "id": "1"}]), AIMessage(CONCLUSION)]]
    monkeypatch.setattr(enqueteur, "modele_ollama", lambda nom: ModeleScripte(script=scripts.pop(0), vus=[], outils=[]))
    r = await api.post("/api/enquetes", json={"question": "Quels pods sont en panne ?", "mode": "comparer", "modele": "m:7b"})
    assert r.status_code == 202
    e = await attendre(api, r.json()["id"])
    assert e["etat"] == "terminee" and e["modele"] == "m:7b", e["erreur"]
    react = [x["type"] for x in e["evenements"] if x["agent"] == "react"]
    code = {x["type"]: x for x in e["evenements"] if x["agent"] == "code"}
    assert react == ["outils", "appel", "appel", "resultat", "resultat"]              # les DEUX résultats du même tour
    assert code["script"]["code"] == SCRIPT and "ImagePullBackOff" in code["sortie"]["texte"]
    assert code["sortie"]["appels"][0]["outil"] == "lister_pods_en_erreur"
    assert "def decrire_pod" in code["api"]["signatures"] and "redemarrer_deployment" not in code["api"]["noms"]
    assert e["resultats"]["react"]["_appels_outils"] == 2 and e["resultats"]["code"]["_executions"] == 1
    assert (await api.get("/api/enquetes")).json()[0]["etat"] == "terminee"


@pytest.mark.anyio
async def test_appel_ecrit_en_texte(api, monkeypatch):
    """qwen2.5-coder écrit parfois l'appel d'outil dans sa réponse : il est récupéré."""
    en_texte = "```json\n" + json.dumps({"name": "executer_code", "arguments": {"script": SCRIPT}}) + "\n```"
    monkeypatch.setattr(enqueteur, "modele_ollama", lambda nom: ModeleScripte(
        script=[AIMessage(en_texte), AIMessage(CONCLUSION)], vus=[], outils=[]))
    e = await attendre(api, (await api.post("/api/enquetes", json={"question": "Quels pods ?", "mode": "code"})).json()["id"])
    assert e["resultats"]["code"]["_executions"] == 1 and e["resultats"]["code"]["action"] == "revenir_version_precedente"
    m = AIMessage('{"name": "supprimer_tout", "arguments": {}} et ' + CONCLUSION)
    assert enqueteur.recuperer_appels(m, {"executer_code"}) is m                       # outil inconnu : rien n'est inventé


@pytest.mark.anyio
async def test_pannes_arret_et_file(api, monkeypatch):
    @asynccontextmanager
    async def mcp_absent():
        raise ExceptionGroup("groupe", [httpx.ConnectError("connexion refusée")])
        yield
    bon = service.session_mcp
    monkeypatch.setattr(service, "session_mcp", mcp_absent)
    e = await attendre(api, (await api.post("/api/enquetes", json={"question": "Quels pods ?"})).json()["id"])
    assert e["etat"] == "echec" and e["erreur"] == "ConnectError : connexion refusée"

    class ModeleLent(ModeleScripte):
        async def _agenerate(self, *a, **k):
            await asyncio.sleep(60)
    monkeypatch.setattr(service, "session_mcp", bon)
    monkeypatch.setattr(enqueteur, "modele_ollama", lambda nom: ModeleLent(script=[]))
    ids = [(await api.post("/api/enquetes", json={"question": f"Question {i}"})).json()["id"] for i in range(5)]
    await asyncio.sleep(0.3)
    assert [service.ENQUETES[i]["etat"] for i in ids] == ["en_cours"] + ["en_attente"] * 4
    assert (await api.post("/api/enquetes", json={"question": "Une de trop"})).status_code == 429
    for i in reversed(ids):
        await api.post(f"/api/enquetes/{i}/arreter")
    await asyncio.sleep(0.3)
    assert {service.ENQUETES[i]["etat"] for i in ids} == {"arretee"} and not service.TACHES
    assert (await api.post("/api/enquetes", json={"question": "Quels pods ?", "mode": "autre"})).status_code == 422
    assert (await api.get("/api/enquetes/inconnue")).status_code == 404
