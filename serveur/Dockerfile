# Serveur MCP « k8s-incidents ». Construit depuis la RACINE du dépôt :
#   docker build -f serveur/Dockerfile -t $IMAGE_MCP .
# Il réutilise le code du TP1 (tp1/app : collecte des faits, garde-fous, actions).
FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONPATH=/srv PYTHONUNBUFFERED=1
COPY serveur/requirements.txt req-mcp.txt
RUN pip install --no-cache-dir -r req-mcp.txt
COPY tp1/app ./app
COPY serveur ./serveur
USER 65534
EXPOSE 8080
CMD ["python", "-m", "serveur.serveur"]
