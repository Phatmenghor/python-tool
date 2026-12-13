ARG PYTHON_IMAGE=python:3.12-slim-bookworm
FROM ${PYTHON_IMAGE} AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HOME=/data/huggingface
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates ffmpeg fonts-noto-core fontconfig libgomp1 \
    && fc-cache -fv && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/shadow
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY app app
COPY web web
COPY scripts scripts
EXPOSE 8080
CMD ["python", "-m", "app.server"]

FROM base AS nllb
RUN python -m pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu "torch>=2.6,<3" \
    && python -m pip install --no-cache-dir "transformers>=4.48,<5"
