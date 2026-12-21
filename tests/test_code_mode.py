"""Code mode : API générée depuis le serveur MCP, bac à sable, agent qui écrit un script (modèle simulé)."""
import json

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from mcp.shared.memory import create_connected_server_and_client_session

from agent import code_mode
from serveur import serveur
from test_enqueteur import ModeleScripte
from test_serveur import cluster  # noqa: F401  (fixture)


@pytest.fixture()
def anyio_backend():
    return "asyncio"


async def _api(session):
    outils = await code_mode.outils_lecture_mcp(session)
    signatures, code = code_mode.generer_api(outils)

    async def appeler(nom, arguments):
        r = await session.call_tool(nom, arguments)
        return r.content[0].text
    return outils, signatures, code, appeler


@pytest.mark.anyio
async def test_api_generee_lecture_seule(cluster):  # noqa: F811
    async with create_connected_server_and_client_session(serveur.mcp) as session:
        outils, signatures, code, _ = await _api(session)
    noms = {t.name for t in outils}
    assert "lister_pods_en_erreur" in noms and "redemarrer_deployment" not in noms   # MCP_ECRITURE=true, mais lecture seule
    assert "def lister_pods_en_erreur(namespace: str = ''):" in signatures
    assert "def decrire_pod(namespace: str, pod: str):" in signatures
    assert "return _appel('decrire_pod', {'namespace': namespace, 'pod': pod})" in code


@pytest.mark.anyio
async def test_script_filtre_avant_le_modele(cluster):  # noqa: F811
    script = """
pods = lister_pods_en_erreur("demo")
for p in pods:
    historique = historique_deployment(p["namespace"], "web")
    print(p["pod"], p["raisons"], len(json.dumps(historique)) > 0)
"""
    async with create_connected_server_and_client_session(serveur.mcp) as session:
        _, _, code, appeler = await _api(session)
        r = await code_mode.bac_a_sable("import json\n" + script, code, appeler,
                                        {"lister_pods_en_erreur", "historique_deployment"})
    assert r["erreur"] is None and r["appels"] == ["lister_pods_en_erreur", "historique_deployment"]
    assert r["sortie"].strip() == "web-2-abc ['ImagePullBackOff'] True"
    assert r["octets_outils"] > len(r["sortie"])          # le modèle ne reçoit que le résumé


@pytest.mark.anyio
@pytest.mark.parametrize("script, message", [
    ("import os\nprint(os.listdir('/'))", "import interdit"),
    ("open('/etc/passwd')", "NoneType"),                                   # open désactivé
    ("_appel('redemarrer_deployment', {'namespace': 'demo', 'deployment': 'web'})", "outil non autorisé"),
    ("x = 1 +", "SyntaxError"),
])
async def test_bac_a_sable_refuse(cluster, script, message):  # noqa: F811
    async with create_connected_server_and_client_session(serveur.mcp) as session:
        _, _, code, appeler = await _api(session)
        r = await code_mode.bac_a_sable(script, code, appeler, {"lister_pods_en_erreur"})
    assert r["erreur"] and message in r["erreur"]


@pytest.mark.anyio
async def test_bac_a_sable_temps_limite(cluster, monkeypatch):  # noqa: F811
    monkeypatch.setattr(code_mode, "DUREE_MAX_S", 1)
    async with create_connected_server_and_client_session(serveur.mcp) as session:
        _, _, code, appeler = await _api(session)
        r = await code_mode.bac_a_sable("while True:\n    pass", code, appeler, set())
    assert r["erreur"]                                      # tué par la limite CPU ou le délai


@pytest.mark.anyio
async def test_agent_code_mode(cluster):  # noqa: F811
    script = ('pods = lister_pods_en_erreur("")\n'
              'top = sorted(pods, key=lambda p: -p["redemarrages"])[:3]\n'
              'for p in top:\n    print(p["namespace"], p["pod"], p["raisons"])\n'
              'print(historique_deployment("demo", "web"))')
    modele = ModeleScripte(script=[
        AIMessage("", tool_calls=[{"name": "executer_code", "args": {"script": script}, "id": "1"}]),
        AIMessage(json.dumps({"cause": "image nginx:9.9 introuvable", "preuves": ["ImagePullBackOff (lister_pods_en_erreur)"],
                              "action": "revenir_version_precedente", "parametres": {},
                              "commande_manuelle": "kubectl -n demo rollout undo deploy/web", "runbook": None})),
    ], vus=[], outils=[])
    journal = []
    async with create_connected_server_and_client_session(serveur.mcp) as session:
        c = await code_mode.enqueter_en_code(session, modele, "Quels pods redémarrent le plus ?", afficher=journal.append)
    assert modele.outils == ["executer_code"]                         # un seul outil présenté au modèle
    assert c["action"] == "revenir_version_precedente" and c["_executions"] == 1 and c["_appels_outils"] == 2
    retour = [m for m in modele.vus[-1] if isinstance(m, ToolMessage)][0].content
    assert "demo web-2-abc ['ImagePullBackOff']" in retour and "nginx:1.27" in retour
    assert "def decrire_pod" in modele.vus[0][0].content               # l'API est dans le prompt système
    assert any("appel(s) d'outils" in l for l in journal)
