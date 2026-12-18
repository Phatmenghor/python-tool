ARG ENGINE=base
FROM python:3.12-slim-trixie AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HOME=/data/huggingface
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates ffmpeg fonts-noto-core fonts-noto-cjk fontconfig libgomp1 libharfbuzz-bin \
    && fc-cache -fv \
    && fc-list :charset=1780 family | grep -Fq "Noto Sans Khmer" \
    && fc-list :charset=5982 family | grep -Fq "Noto Sans CJK" \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/shadow
COPY worker/requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt "pytest>=8,<10"
RUN python -m pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu "torch==2.8.0" \
    && python -m pip install --no-cache-dir "transformers>=4.48,<5"

FROM ${ENGINE} AS portable
RUN apt-get update && apt-get install -y --no-install-recommends \
    xvfb x11vnc novnc websockify openbox x11-utils pcmanfm xdg-utils dbus-x11 \
    libegl1 libgl1 libopengl0 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 \
    libxcb-keysyms1 libxcb-image0 libxcb-render-util0 libxcb-xinerama0 \
    libxcb-shape0 libxcb-randr0 libxcb-sync1 libxcb-xfixes0 libxcb-xkb1 \
    libpulse0 libasound2t64 fonts-noto-extra fonts-noto-ui-core fonts-khmeros \
    && fc-cache -f && test -f /usr/share/novnc/vnc.html \
    && rm -rf /var/lib/apt/lists/*
COPY requirements-ui.txt .
RUN pip install --no-cache-dir -r requirements-ui.txt
RUN apt-get update && apt-get install -y --no-install-recommends libpipewire-0.3-0t64 && rm -rf /var/lib/apt/lists/*
COPY worker/app app
COPY worker/scripts scripts
COPY ui /opt/ui
COPY boot.sh /opt/boot.sh
RUN python -m scripts.verify_subtitle_render && python -c "import torch, faster_whisper, app.desktop_worker, PySide6.QtMultimediaWidgets"
CMD ["sh", "/opt/boot.sh"]
RUN mkdir -p /desktop/input /desktop/output && \
    SHADOW_PORTABLE=1 SHADOW_TRANSLATOR_DOCKER_PROJECT=/opt/shadow SHADOW_LOG_FILE=/dev/null \
    QT_QPA_PLATFORM=offscreen python /opt/ui/check_bundle.py
