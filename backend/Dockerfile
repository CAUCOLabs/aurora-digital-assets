FROM python:3.12-alpine@sha256:cacea6413405af7efdaae645a67f890109dc8a3b5f138162491a2e56e87306a8

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apk upgrade --no-cache

WORKDIR /app

COPY requirements.lock.txt .

RUN python -m pip install --only-binary=:all: \
        pip==26.3.1 setuptools==84.1.0 \
    && python -m pip install --only-binary=:all: \
        -r requirements.lock.txt \
    && python -m pip check \
    && python -m pip uninstall -y pip setuptools \
    && test ! -x /usr/local/bin/pip \
    && test ! -x /usr/local/bin/pip3

RUN addgroup -S -g 10001 aurora \
    && adduser -S -D -H -u 10001 -G aurora aurora

COPY --chown=10001:10001 app ./app

RUN mkdir -p /app/data \
    && chown 10001:10001 /app /app/data

USER 10001:10001

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3).close()"]

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
