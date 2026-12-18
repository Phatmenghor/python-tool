#!/bin/sh
set -eu
rm -f /tmp/ready
mkdir -p "$HOME"
python -m scripts.verify_subtitle_render
python scripts/cache_khmer_tts.py
Xvfb "$DISPLAY" -screen 0 1600x960x24 -nolisten tcp -noreset &
for attempt in $(seq 1 50); do
    if xdpyinfo >/dev/null 2>&1; then break; fi
    sleep 0.2
done
xdpyinfo >/dev/null
openbox &
umask 077
python -c 'import secrets; print(secrets.token_urlsafe(6))' > /tmp/vnc-password
x11vnc -display "$DISPLAY" -forever -shared -localhost -rfbport 5900 -passwdfile /tmp/vnc-password -quiet -noxdamage &
websockify --web=/usr/share/novnc 6080 127.0.0.1:5900 &
umask 022
python /opt/ui/main.py &
ui=$!
for attempt in $(seq 1 60); do
    kill -0 "$ui"
    if xwininfo -root -tree | grep -q '"Shadow Translator"' && python -c 'import socket; socket.create_connection(("127.0.0.1",5900),2).close()'; then
        touch /tmp/ready
        echo "Shadow Translator is ready"
        wait "$ui"
        exit $?
    fi
    sleep 1
done
echo "The desktop did not open" >&2
exit 1
