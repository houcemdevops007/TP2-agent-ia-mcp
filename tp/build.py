"""Génère index.html (l'énoncé du TP2) : le contenu de tp/enonce.frag.html dans le gabarit du TP1 (style, cases à cocher)."""
import pathlib

RACINE = pathlib.Path(__file__).resolve().parent.parent
gabarit = (RACINE / "tp/gabarit.html").read_text()
corps = (RACINE / "tp/enonce.frag.html").read_text()
(RACINE / "index.html").write_text(gabarit.replace("{{corps}}", corps))
print("index.html généré")
