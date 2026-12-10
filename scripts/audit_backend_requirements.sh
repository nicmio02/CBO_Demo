#!/bin/sh
# Checks the backend's locked package versions against the public vulnerability
# databases (PyPI and OSV) with pip-audit. Runs in a throwaway container, so
# nothing is installed into .venv. Exit code 1 means a known vulnerability.
set -eu
cd "$(dirname "$0")/.."
docker run --rm -v "$PWD/backend/requirements.lock.txt:/requirements.lock.txt:ro" python:3.14-slim sh -c \
    "pip install -q --root-user-action=ignore --disable-pip-version-check pip-audit >&2 \
     && pip-audit --requirement /requirements.lock.txt --no-deps --disable-pip --progress-spinner off"
