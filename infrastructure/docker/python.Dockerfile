FROM python:3.12-slim AS runtime
COPY --from=ghcr.io/astral-sh/uv:0.11.28 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy \
    PLAYWRIGHT_BROWSERS_PATH=/opt/browsers \
    FASTEMBED_CACHE_PATH=/opt/embeddings
# Playwright's bundled Node driver needs libatomic1, which the slim image does not include.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home bugpilot

# Third-party dependencies, Chromium and the embedding model change rarely. Installing them before
# copying application source keeps ordinary rebuilds fast.
COPY pyproject.toml uv.lock ./
COPY packages/core/pyproject.toml packages/core/pyproject.toml
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/worker/pyproject.toml apps/worker/pyproject.toml
COPY apps/cli/pyproject.toml apps/cli/pyproject.toml
COPY evals/pyproject.toml evals/pyproject.toml
RUN uv sync --frozen --all-packages --no-dev --no-install-workspace
RUN .venv/bin/playwright install --with-deps chromium && rm -rf /var/lib/apt/lists/*
# Download now so that a first run neither needs the network nor spends its time budget on it.
RUN .venv/bin/python -c "from fastembed import TextEmbedding; TextEmbedding('sentence-transformers/all-MiniLM-L6-v2')" \
    && chmod -R a+rX /opt/embeddings /opt/browsers

COPY packages/core packages/core
COPY apps/api apps/api
COPY apps/worker apps/worker
COPY apps/cli apps/cli
# Only the evaluator receives private labels. Keep them out of every runtime layer.
COPY evals/src/bugpilot_evals/*.py evals/src/bugpilot_evals/gates.json evals/src/bugpilot_evals/
COPY evals/src/bugpilot_evals/apps evals/src/bugpilot_evals/apps
COPY evals/src/bugpilot_evals/rag evals/src/bugpilot_evals/rag
COPY evals/src/bugpilot_evals/datasets/development evals/src/bugpilot_evals/datasets/development
COPY evals/src/bugpilot_evals/datasets/validation evals/src/bugpilot_evals/datasets/validation
COPY evals/src/bugpilot_evals/datasets/adversarial evals/src/bugpilot_evals/datasets/adversarial
COPY infrastructure infrastructure
COPY alembic.ini ./
RUN uv sync --frozen --all-packages --no-dev
# Named volumes copy ownership from the image directory they are first mounted over.
RUN install -d -o bugpilot -g bugpilot /data /data/artifacts \
    && install -d -o bugpilot -g bugpilot -m 700 /data/sessions
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER bugpilot

# The test suite, with the same browser, libraries and user as the services.
FROM runtime AS tests
USER root
COPY evals/src/bugpilot_evals/datasets/holdout evals/src/bugpilot_evals/datasets/holdout
RUN uv sync --frozen --all-packages
COPY tests tests
RUN chown bugpilot /app
USER bugpilot
CMD ["pytest", "-q", "-p", "no:cacheprovider"]
