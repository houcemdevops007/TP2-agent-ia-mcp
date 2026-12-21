import os
import sys
import tempfile

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [RACINE, os.path.join(RACINE, "tp1")]  # serveur/, agent/, corrections/ et le code du TP1 (tp1/app)
os.environ.setdefault("BASE_SQLITE", tempfile.mktemp())
os.environ.setdefault("FICHIER_REGLAGES", tempfile.mktemp())
os.environ["MCP_ECRITURE"] = "true"
