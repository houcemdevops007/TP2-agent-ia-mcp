# Service « enquêteur » (partie 8.5). Construit depuis la RACINE du dépôt :
#   docker build -f agent/Dockerfile -t $IMAGE_ENQUETEUR .
# Il ne contient ni le code du serveur MCP, ni kubectl, ni client Kubernetes : il ne parle qu'à MCP et à Ollama.
FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONPATH=/srv PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY agent/requirements.txt req-agent.txt
RUN pip install --no-cache-dir -r req-agent.txt
COPY agent ./agent
USER 65534
EXPOSE 8080
CMD ["uvicorn", "agent.service:app", "--host", "0.0.0.0", "--port", "8080"]
