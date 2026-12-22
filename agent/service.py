"""Les deux agents enquêteurs derrière une petite API, pour les voir travailler dans la console du TP1 (partie 8.5).

La console n'exécute rien : elle envoie la question ici, puis relit l'enquête toutes les 2 secondes.
Le script écrit par le modèle tourne donc dans CE pod, qui n'a ni jeton Kubernetes, ni droits, ni secret.

    POST /api/enquetes               {"question": "…", "mode": "react" | "code" | "comparer", "modele": "qwen2.5:7b"}
    GET  /api/enquetes/{id}          les étapes déjà faites et, à la fin, les conclusions
    POST /api/enquetes/{id}/arreter
    GET  /api/enquetes               les dernières enquêtes ; GET /api/modeles : les modèles d'Ollama
"""
import asyncio
import os
import time
import uuid
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from agent import code_mode, enqueteur

MCP_URL = os.environ.get("MCP_URL", "http://mcp-k8s.agent-ia.svc:8080/mcp")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://172.16.3.60:11434")
MODELE = os.environ.get("OLLAMA_MODELE", "qwen2.5:7b")
DUREE_MAX_S = int(os.environ.get("ENQUETE_DUREE_MAX_S", "1200"))   # une enquête sur CPU peut durer plusieurs minutes
EN_ATTENTE_MAX = 5
GARDEES = 20                                                        # enquêtes gardées en mémoire (perdues au redémarrage)
TEXTE_MAX = 4000                                                    # caractères gardés par texte affiché

ENQUETES: dict[str, dict] = {}
TACHES: dict[str, asyncio.Task] = {}
UNE_A_LA_FOIS = asyncio.Semaphore(1)                                # Ollama sur CPU ne sert bien qu'un client à la fois


class Demande(BaseModel):
    question: str = Field(min_length=5, max_length=1000)
    mode: str = Field(default="code", pattern="^(react|code|comparer)$")
    modele: str = Field(default="", pattern=r"^[\w./:-]{0,100}$")


@asynccontextmanager
async def session_mcp():
    from langchain_mcp_adapters.client import MultiServerMCPClient
    client = MultiServerMCPClient({"k8s": {"transport": "streamable_http", "url": MCP_URL}})
    async with client.session("k8s") as session:
        yield session


def _court(valeur):
    if isinstance(valeur, str) and len(valeur) > TEXTE_MAX:
        return valeur[:TEXTE_MAX] + f"\n[… {len(valeur) - TEXTE_MAX} caractères de plus]"
    return valeur


def _cause(e: BaseException) -> str:
    """Les clients MCP emballent leurs erreurs dans des groupes : on descend jusqu'à la vraie cause."""
    while isinstance(e, BaseExceptionGroup) and e.exceptions:
        e = e.exceptions[0]
    return f"{type(e).__name__} : {str(e)[:400]}"


async def _executer(enquete: dict) -> None:
    def noter(agent: str, e: dict) -> None:
        enquete["evenements"].append({"t": time.time(), "agent": agent, **{k: _court(v) for k, v in e.items()}})

    question, mode = enquete["question"], enquete["mode"]
    muet, rappels = (lambda *_: None), enqueteur.rappels_langfuse()
    try:
        async with UNE_A_LA_FOIS:
            enquete.update(etat="en_cours", debut=time.time())
            async with asyncio.timeout(DUREE_MAX_S), session_mcp() as session:
                fabrique = lambda: enqueteur.modele_ollama(enquete["modele"])  # noqa: E731
                if mode == "comparer":
                    enquete["resultats"] = await code_mode.comparer(session, fabrique, question, rappels, noter)
                elif mode == "code":
                    enquete["resultats"]["code"] = await code_mode.enqueter_en_code(
                        session, fabrique(), question, rappels=rappels, afficher=muet, evenement=lambda e: noter("code", e))
                else:
                    enquete["resultats"]["react"] = await enqueteur.enqueter(
                        session, fabrique(), question, 30, rappels, afficher=muet, evenement=lambda e: noter("react", e))
        enquete["etat"] = "terminee"
    except asyncio.CancelledError:
        enquete["etat"] = "arretee"
    except TimeoutError:
        enquete.update(etat="echec", erreur=f"enquête arrêtée : plus de {DUREE_MAX_S} s")
    except Exception as e:  # noqa: BLE001 — serveur MCP ou Ollama injoignable : on le montre dans la console
        enquete.update(etat="echec", erreur=_cause(e))
    finally:
        enquete["fin"] = time.time()
        TACHES.pop(enquete["id"], None)


app = FastAPI(title="Agent enquêteur MCP")


@app.get("/sante")
def sante() -> dict:
    return {"ok": True, "modele": MODELE, "mcp": MCP_URL}


@app.get("/api/modeles")
async def modeles() -> dict:
    try:
        async with httpx.AsyncClient(timeout=6) as c:
            r = await c.get(f"{OLLAMA_URL.rstrip('/')}/api/tags")
            r.raise_for_status()
        noms = sorted(m["name"] for m in r.json().get("models", []) if "embed" not in m["name"])
        return {"defaut": MODELE, "modeles": noms}
    except (httpx.HTTPError, ValueError) as e:
        return {"defaut": MODELE, "modeles": [], "erreur": f"Ollama injoignable : {type(e).__name__}"}


@app.post("/api/enquetes", status_code=202)
async def lancer(d: Demande) -> dict:
    if len(TACHES) >= EN_ATTENTE_MAX:
        raise HTTPException(429, f"{EN_ATTENTE_MAX} enquêtes déjà en attente : réessayez plus tard")
    enquete = {"id": uuid.uuid4().hex[:12], "question": d.question.strip(), "mode": d.mode, "modele": d.modele or MODELE,
               "etat": "en_attente", "creee": time.time(), "debut": None, "fin": None,
               "evenements": [], "resultats": {}, "erreur": None}
    ENQUETES[enquete["id"]] = enquete
    for vieille in [i for i in ENQUETES if i not in TACHES and i != enquete["id"]][:max(0, len(ENQUETES) - GARDEES)]:
        ENQUETES.pop(vieille)
    TACHES[enquete["id"]] = asyncio.create_task(_executer(enquete))
    return {"id": enquete["id"]}


@app.get("/api/enquetes")
def lister() -> list[dict]:
    champs = ("id", "question", "mode", "modele", "etat", "creee", "debut", "fin")
    return [{c: e[c] for c in champs} for e in reversed(ENQUETES.values())]


def _trouver(id_: str) -> dict:
    if id_ not in ENQUETES:
        raise HTTPException(404, "enquête inconnue (le service garde les 20 dernières, jusqu'à son redémarrage)")
    return ENQUETES[id_]


@app.get("/api/enquetes/{id_}")
def lire(id_: str) -> dict:
    return _trouver(id_)


@app.post("/api/enquetes/{id_}/arreter")
async def arreter(id_: str) -> dict:
    enquete = _trouver(id_)
    if tache := TACHES.get(id_):
        if enquete["etat"] == "en_attente":       # une tâche annulée avant son premier pas n'exécute même pas son « finally »
            enquete.update(etat="arretee", fin=time.time())
            TACHES.pop(id_, None)
        tache.cancel()
    return {"id": id_, "arret_demande": True}
