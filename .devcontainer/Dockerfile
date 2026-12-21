ARG VARIANT=3.14-trixie
FROM python:${VARIANT}

# Geospatial system libraries. libgdal-dev lets pip build packages such as fiona
# from source when there is no wheel for this Python version.
# chromium is for headless checks of the app, driven by Playwright.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        git \
        build-essential \
        gdal-bin \
        libgdal-dev \
        chromium \
        fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

# Non-root, so files created in the bind mount belong to the host user.
RUN useradd --create-home --uid 1000 --shell /bin/bash vscode \
    && install -d -o vscode -g vscode /home/vscode/.claude

# Only the requirements files are copied, so source edits don't invalidate the
# dependency layer. The build context is .devcontainer/.
COPY requirements.txt requirements-dev.txt /tmp/requirements/
RUN pip install --no-cache-dir -r /tmp/requirements/requirements-dev.txt

USER vscode

# DuckDB extensions are stored per user, so install as vscode.
RUN python -c "import duckdb; duckdb.sql('INSTALL spatial')"

WORKDIR /app
