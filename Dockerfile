# ResolveOps: one image, four services (api, ui, mock-api, portal) chosen by the compose `command`.
# .NET analogy: one published app image with several entry points.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY requirements-docker.txt .
RUN pip install -r requirements-docker.txt

# Application code and non-secret config only (.dockerignore keeps out .env, other_docs, results, data).
COPY resolveops ./resolveops
COPY devops_mock ./devops_mock
COPY config ./config
COPY certs ./certs
COPY scripts ./scripts
COPY eval ./eval

# Run as a non-root user
RUN useradd --create-home --uid 1000 app && mkdir -p /app/data /app/results && chown -R app /app
USER app

EXPOSE 8000 8501 8100 8502
CMD ["uvicorn", "resolveops.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
