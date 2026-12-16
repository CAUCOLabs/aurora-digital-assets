FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update \
    && apt-get upgrade -y \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.lock.txt .

RUN python -m pip install pip==26.3.1 setuptools==84.1.0 \
    && python -m pip install -r requirements.lock.txt \
    && python -m pip check

RUN groupadd --gid 10001 aurora \
    && useradd --uid 10001 --gid 10001 \
       --no-create-home aurora

COPY --chown=10001:10001 app ./app

RUN mkdir -p /app/data \
    && chown 10001:10001 /app /app/data

USER 10001:10001

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3).close()"]

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
