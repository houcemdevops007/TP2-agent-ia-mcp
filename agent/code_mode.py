"""Agent enquêteur en « code mode » (TP2, partie 8) : le modèle écrit un script Python qui appelle les outils MCP.

Différence avec agent/enqueteur.py (ReAct) :
  - ReAct : le modèle demande UN appel d'outil, lit tout le résultat, en demande un autre… Chaque résultat
    complet repasse dans le contexte du modèle.
  - Code mode : le modèle reçoit les outils sous forme d'API Python (des fonctions documentées) et un seul
    outil, executer_code. Il écrit un script qui boucle, filtre et trie ; seul ce que le script affiche
    revient au modèle.

Où s'exécute le script : dans un processus Python séparé (bac_a_sable), sans variables d'environnement,
avec des limites de temps et de mémoire et une liste d'imports autorisés. Ce processus n'a pas de réseau
à lui : chaque appel d'outil passe par le parent, qui le relaie au serveur MCP s'il est en lecture seule.
Ce n'est PAS une frontière de sécurité complète (Python n'est pas fait pour ça) : en production, le bac
à sable tourne dans un conteneur jetable (voir l'énoncé, partie 8).

    python -m agent.code_mode --question "Quels sont les 3 pods qui redémarrent le plus, et pourquoi ?"
    python -m agent.code_mode --comparer --question "…"     # même question aux deux agents, tableau des coûts
"""
import argparse
import asyncio
import json
import keyword
import os
import subprocess
import sys
import textwrap
import time

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.errors import GraphRecursionError

from agent.enqueteur import ACTIONS, construire_graphe, couts, extraire_conclusion, modele_ollama, rappels_langfuse

TYPES = {"string": "str", "integer": "int", "number": "float", "boolean": "bool", "array": "list", "object": "dict"}
IMPORTS_AUTORISES = ("json", "re", "math", "statistics", "collections", "itertools", "datetime", "functools")
DUREE_MAX_S = int(os.environ.get("CODE_DUREE_MAX_S", "20"))
MEMOIRE_MAX_MO = int(os.environ.get("CODE_MEMOIRE_MAX_MO", "256"))
APPELS_MAX = int(os.environ.get("CODE_APPELS_MAX", "30"))       # appels d'outils par script
SORTIE_MAX = 4000                                                # caractères renvoyés au modèle par exécution
PREFIXE = "\x1eAPPEL "                                           # ligne réservée au protocole parent/enfant


# ================================================================= 1. l'API Python générée depuis MCP

def _parametres(schema: dict) -> list[tuple[str, str, object, bool]]:
    """(nom, type Python, défaut, obligatoire) pour chaque paramètre d'un outil, dans l'ordre du schéma."""
    requis = set(schema.get("required", []))
    res = []
    for nom, p in (schema.get("properties") or {}).items():
        if not nom.isidentifier() or keyword.iskeyword(nom):
            raise ValueError(f"nom de paramètre inutilisable en Python : {nom}")
        res.append((nom, TYPES.get(p.get("type"), "object"), p.get("default"), nom in requis))
    return sorted(res, key=lambda x: not x[3])  # les obligatoires d'abord


def generer_api(outils) -> tuple[str, str]:
    """Depuis les outils MCP (nom, description, inputSchema) : (signatures pour le prompt, code des fonctions).

    Les signatures sont tout ce que le modèle voit : quelques lignes par outil au lieu des schémas JSON complets.
    Le code des fonctions est exécuté dans le bac à sable ; chaque fonction appelle _appel(nom, arguments)."""
    signatures, code = [], []
    for t in outils:
        params = _parametres(t.inputSchema or {})
        args = ", ".join(f"{n}: {ty}" + ("" if req else f" = {d!r}") for n, ty, d, req in params)
        doc = " ".join((t.description or "").split())
        signatures.append(f"def {t.name}({args}):\n    \"\"\"{doc}\"\"\"")
        corps = "{" + ", ".join(f"{n!r}: {n}" for n, *_ in params) + "}"
        code.append(f"def {t.name}({args}):\n    return _appel({t.name!r}, {corps})")
    return "\n\n".join(signatures), "\n\n".join(code)


# ================================================================= 2. le bac à sable

ENFANT = r'''
import builtins, json, resource, sys
resource.setrlimit(resource.RLIMIT_AS, ({memoire}, {memoire}))
resource.setrlimit(resource.RLIMIT_CPU, ({duree}, {duree}))
resource.setrlimit(resource.RLIMIT_NOFILE, (16, 16))
_AUTORISES = {imports!r}
_import = builtins.__import__
def _import_filtre(nom, *a, **k):
    if nom.split(".")[0] not in _AUTORISES:
        raise ImportError(f"import interdit dans le bac à sable : {{nom}} (autorisés : {{', '.join(_AUTORISES)}})")
    return _import(nom, *a, **k)
_entree, _sortie = sys.stdin, sys.__stdout__
def _appel(outil, arguments):
    _sortie.write({prefixe!r} + json.dumps({{"outil": outil, "arguments": arguments}}) + "\n"); _sortie.flush()
    reponse = json.loads(_entree.readline())
    if reponse.get("erreur"):
        raise RuntimeError(reponse["erreur"])
    texte = reponse["resultat"]
    try:
        return json.loads(texte)          # la plupart des outils renvoient du JSON : le script reçoit des listes, des dict
    except ValueError:
        return texte
_globales = {{"__builtins__": dict(vars(builtins), __import__=_import_filtre, open=None, exec=None, eval=None,
                                    compile=None, input=None, breakpoint=None), "_appel": _appel}}
exec({api!r}, _globales)
exec(compile({script!r}, "<script>", "exec"), _globales)
'''


async def bac_a_sable(script: str, code_api: str, appeler_outil, autorises: set[str]) -> dict:
    """Exécute le script du modèle dans un processus séparé et relaie ses appels d'outils (lecture seule).

    appeler_outil(nom, arguments) -> str : l'appel MCP réel, fait par le parent.
    Retour : sortie affichée par le script (tronquée), appels faits, volume des résultats d'outils, erreur éventuelle."""
    source = ENFANT.format(memoire=MEMOIRE_MAX_MO * 1024 * 1024, duree=DUREE_MAX_S, imports=IMPORTS_AUTORISES,
                           prefixe=PREFIXE, api=code_api, script=script)
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-I", "-S", "-c", source, env={}, cwd="/tmp",
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, limit=2**22)
    sortie, appels, details, octets_outils, erreur = [], [], [], 0, None

    async def dialoguer():
        nonlocal octets_outils
        while line := await proc.stdout.readline():
            ligne = line.decode(errors="replace")
            if not ligne.startswith(PREFIXE):
                sortie.append(ligne)
                continue
            demande = json.loads(ligne[len(PREFIXE):])
            nom = demande["outil"]
            if nom not in autorises:
                reponse = {"erreur": f"outil non autorisé : {nom}"}
            elif len(appels) >= APPELS_MAX:
                reponse = {"erreur": f"plus de {APPELS_MAX} appels d'outils dans un même script"}
            else:
                appels.append(nom)
                try:
                    resultat = await appeler_outil(nom, demande["arguments"])
                    octets_outils += len(resultat)
                    details.append({"outil": nom, "arguments": demande["arguments"], "caracteres": len(resultat)})
                    reponse = {"resultat": resultat}
                except Exception as e:  # noqa: BLE001 — l'erreur de l'outil est rendue au script
                    reponse = {"erreur": f"{type(e).__name__}: {e}"}
            proc.stdin.write((json.dumps(reponse) + "\n").encode())
            await proc.stdin.drain()

    try:
        await asyncio.wait_for(dialoguer(), timeout=DUREE_MAX_S + 5)
        await asyncio.wait_for(proc.wait(), timeout=5)
    except asyncio.TimeoutError:
        proc.kill()
        erreur = f"script arrêté : plus de {DUREE_MAX_S} s"
    except asyncio.CancelledError:          # enquête arrêtée depuis la console : ne pas laisser le script derrière soi
        proc.kill()
        raise
    stderr = (await proc.stderr.read()).decode(errors="replace").strip()
    if proc.returncode and not erreur:
        erreur = stderr.splitlines()[-1] if stderr else f"code de sortie {proc.returncode}"
    texte = "".join(sortie)
    if len(texte) > SORTIE_MAX:
        texte = texte[:SORTIE_MAX] + f"\n[… sortie tronquée à {SORTIE_MAX} caractères : affichez moins]"
    return {"sortie": texte, "appels": appels, "details": details, "octets_outils": octets_outils, "erreur": erreur}


# ================================================================= 3. l'agent

SYSTEME = """Tu es un ingénieur SRE d'astreinte qui enquête sur un incident Kubernetes.
Tu n'as qu'un outil, executer_code(script) : il exécute un script Python dans un bac à sable où ces fonctions
sont déjà définies (elles interrogent le cluster en lecture seule et renvoient des listes, des dict ou du texte) :

{signatures}

Règles du bac à sable : imports autorisés {imports} ; pas de fichiers, pas de réseau ; {duree} s au plus.
Méthode :
1. Écris UN script qui fait tout le travail d'un coup : boucles, filtres, tris. N'affiche (print) que le résumé
   utile, jamais un résultat brut entier : tout ce que tu affiches te revient et coûte des tokens.
2. Si le script échoue, lis l'erreur et corrige-le. 4 exécutions au plus.
3. N'invente aucun fait : chaque affirmation vient de ce que tes scripts ont affiché.
Ta DERNIÈRE réponse, sans appel d'outil, est uniquement ce JSON :
{{"cause": "...", "preuves": ["fait 1 (fonction)", "fait 2 (fonction)"], "action": "une valeur parmi {actions}",
  "parametres": {{}}, "commande_manuelle": "kubectl ...", "runbook": null}}"""


async def outils_lecture_mcp(session) -> list:
    """Les définitions MCP des outils marqués readOnlyHint : le code mode n'expose jamais d'écriture."""
    return [t for t in (await session.list_tools()).tools if t.annotations and t.annotations.readOnlyHint]


async def enqueter_en_code(session, modele, consigne: str, max_etapes: int = 10, rappels=None, afficher=print,
                           evenement=None) -> dict:
    evenement = evenement or (lambda _: None)
    outils = await outils_lecture_mcp(session)
    autorises = {t.name for t in outils}
    signatures, code_api = generer_api(outils)
    evenement({"type": "api", "noms": sorted(autorises), "signatures": signatures})
    afficher(f"API générée : {', '.join(sorted(autorises))}")
    stats = {"executions": 0, "appels": 0, "octets_outils": 0, "octets_modele": 0}

    async def appeler_outil(nom, arguments):
        r = await session.call_tool(nom, arguments)
        texte = "".join(getattr(c, "text", "") for c in r.content)
        if r.isError:
            raise RuntimeError(texte)
        return texte

    async def executer_code(script: str) -> str:
        """Exécute un script Python dans le bac à sable ; renvoie ce qu'il affiche."""
        stats["executions"] += 1
        afficher("  ┌ script\n" + textwrap.indent(script.strip(), "  │ "))
        evenement({"type": "script", "numero": stats["executions"], "code": script.strip()})
        r = await bac_a_sable(script, code_api, appeler_outil, autorises)
        stats["appels"] += len(r["appels"])
        stats["octets_outils"] += r["octets_outils"]
        rendu = r["sortie"] + (f"\nERREUR : {r['erreur']}" if r["erreur"] else "")
        stats["octets_modele"] += len(rendu)
        evenement({"type": "sortie", "texte": r["sortie"], "erreur": r["erreur"], "appels": r["details"],
                   "caracteres_lus": r["octets_outils"], "caracteres_au_modele": len(rendu)})
        afficher(f"  └ {len(r['appels'])} appel(s) d'outils, {r['octets_outils']} caractères lus, "
                 f"{len(rendu)} renvoyés au modèle" + (f", erreur : {r['erreur']}" if r["erreur"] else ""))
        return rendu or "(le script n'a rien affiché : utilisez print)"

    outil = StructuredTool.from_function(coroutine=executer_code, name="executer_code",
                                         description="Exécute un script Python (API du cluster déjà définie) et renvoie ce qu'il affiche.")
    graphe = construire_graphe(modele, [outil])
    systeme = SYSTEME.format(signatures=signatures, imports=", ".join(IMPORTS_AUTORISES), duree=DUREE_MAX_S,
                             actions=list(ACTIONS))
    debut, etat_final, limite = time.time(), None, False
    try:
        async for etat in graphe.astream({"messages": [SystemMessage(systeme), HumanMessage(consigne)]},
                                         config={"recursion_limit": max_etapes, "callbacks": rappels or []},
                                         stream_mode="values"):
            etat_final = etat
    except GraphRecursionError:
        limite = True
        evenement({"type": "limite", "etapes": max_etapes})
        afficher(f"  ! limite de {max_etapes} étapes atteinte : conclusion forcée")
        messages = list(etat_final["messages"])
        if isinstance(messages[-1], AIMessage) and messages[-1].tool_calls:
            messages.pop()
        messages.append(HumanMessage("Limite atteinte. N'exécute plus de code : conclus avec le JSON demandé."))
        etat_final = {"messages": messages + [await modele.ainvoke(messages, config={"callbacks": rappels or []})]}
    conclusion = extraire_conclusion(etat_final["messages"][-1].content)
    if limite:
        conclusion["_limite_atteinte"] = True
    conclusion.update({"_executions": stats["executions"], "_appels_outils": stats["appels"],
                       "_caracteres_lus": stats["octets_outils"], "_caracteres_au_modele": stats["octets_modele"],
                       "_duree_s": round(time.time() - debut, 1), **couts(etat_final["messages"])})
    return conclusion


# ================================================================= 4. comparaison avec l'agent ReAct

async def comparer(session, fabrique_modele, consigne: str, rappels=None, evenement=None) -> dict:
    """La même consigne aux deux agents ; renvoie les deux conclusions (coûts dans les champs _…).
    evenement(agent, dict) : reçoit les étapes de chacun (service de la partie 8.5)."""
    suivre = (lambda agent: lambda e: evenement(agent, e)) if evenement else (lambda agent: None)
    from agent import enqueteur
    res_react = await enqueteur.enqueter(session, fabrique_modele(), consigne, 30, rappels, afficher=lambda *_: None,
                                         evenement=suivre("react"))
    res_code = await enqueter_en_code(session, fabrique_modele(), consigne, 10, rappels, afficher=lambda *_: None,
                                      evenement=suivre("code"))
    return {"react": res_react, "code": res_code}


def tableau(res: dict) -> str:
    lignes = [("", "ReAct (enqueteur)", "Code mode"),
              ("Action", res["react"].get("action"), res["code"].get("action")),
              ("Appels d'outils", res["react"].get("_appels_outils"), res["code"].get("_appels_outils")),
              ("Tours du modèle", res["react"].get("_tours"), res["code"].get("_tours")),
              ("Scripts exécutés", "—", res["code"].get("_executions")),
              ("Tokens entrée / sortie", "{entree} / {sortie}".format(**res["react"]["_tokens"]),
               "{entree} / {sortie}".format(**res["code"]["_tokens"])),
              ("Durée (s)", res["react"].get("_duree_s"), res["code"].get("_duree_s"))]
    return "\n".join(f"{a:<30} {str(b):<22} {c}" for a, b, c in lignes)


async def principal() -> None:
    from langchain_mcp_adapters.client import MultiServerMCPClient
    p = argparse.ArgumentParser(description="Agent enquêteur en code mode")
    p.add_argument("--mcp-url", default=os.environ.get("MCP_URL", "http://localhost:8080/mcp"))
    p.add_argument("--question", default="Quels sont les 3 pods en erreur qui redémarrent le plus, tous namespaces "
                                         "confondus, et quelle est la cause la plus probable pour le premier ?")
    p.add_argument("--comparer", action="store_true", help="poser la même question à l'agent ReAct, puis comparer")
    a = p.parse_args()
    client = MultiServerMCPClient({"k8s": {"transport": "streamable_http", "url": a.mcp_url}})
    async with client.session("k8s") as session:
        if a.comparer:
            res = await comparer(session, modele_ollama, a.question, rappels_langfuse())
            print(json.dumps(res, ensure_ascii=False, indent=2))
            print("\n" + tableau(res))
            return
        conclusion = await enqueter_en_code(session, modele_ollama(), a.question, rappels=rappels_langfuse())
    print("\n=== Conclusion ===")
    print(json.dumps(conclusion, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(principal())
