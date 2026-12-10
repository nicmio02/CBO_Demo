# FastAPI backend container
# The tests run on Python 3.14; the image matches them.
FROM python:3.14-slim

WORKDIR /app

RUN apt-get update && apt-get install -y \
    build-essential \
    curl \
    poppler-utils \
    && rm -rf /var/lib/apt/lists/*

# Exact versions, so a rebuild installs what the tests ran against.
COPY backend/requirements.lock.txt ./backend/requirements.lock.txt
RUN pip3 install --no-cache-dir -r backend/requirements.lock.txt

COPY . .

# Commit this image was built from, reported by /health (set by deploy.sh)
ARG GIT_SHA=unknown
ENV GIT_SHA=$GIT_SHA

ENV PYTHONPATH=/app

# Uploaded PDFs are parsed by C libraries, so the app runs unprivileged: a
# parser exploit can then neither change the code nor write outside the mounted
# folders. On the host, UID 1000 must own data/, uploads/ and extractions/
# (DEPLOYMENT.md).
RUN useradd --create-home --uid 1000 cbc
USER cbc

EXPOSE 8000

CMD sh -c "uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-8000}"
