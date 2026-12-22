"""Génère index.html (TP2) et serveur-officiel.html (TP2') : un contenu de tp/ dans le gabarit du TP1 (style, cases à cocher)."""
import pathlib

RACINE = pathlib.Path(__file__).resolve().parent.parent
gabarit = (RACINE / "tp/gabarit.html").read_text()
TITRE, CLE = "<title>TP2 — MCP et agent outillé</title>", "var cle='tp2-agent-ia-mcp'"
assert TITRE in gabarit and CLE in gabarit, "repères du gabarit introuvables"


def page(source: str, sortie: str, titre: str = TITRE, cle: str = CLE) -> None:
    html = gabarit.replace(TITRE, titre).replace(CLE, cle)
    (RACINE / sortie).write_text(html.replace("{{corps}}", (RACINE / "tp" / source).read_text()))
    print(sortie, "généré")


page("enonce.frag.html", "index.html")
page("serveur-officiel.frag.html", "serveur-officiel.html", "<title>TP2' — Serveur Kubernetes tout fait, OpenAI et sécurité</title>",
     "var cle='tp2-agent-ia-mcp-officiel'")
