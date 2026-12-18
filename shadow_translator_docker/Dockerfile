ARG PYTHON_IMAGE=python:3.12-slim-trixie
FROM ${PYTHON_IMAGE} AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HOME=/data/huggingface
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates ffmpeg fonts-noto-core fonts-noto-cjk fontconfig libgomp1 libharfbuzz-bin \
    && fc-cache -fv \
    && fc-list :charset=1780 family | grep -Fq "Noto Sans Khmer" \
    && fc-list :charset=5982 family | grep -Fq "Noto Sans CJK" \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/shadow
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt "pytest>=8,<10"
COPY app app
COPY scripts scripts
CMD ["python", "-m", "app.desktop_worker"]
