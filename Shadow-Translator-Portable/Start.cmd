@echo off
setlocal
cd /d "%~dp0"
if not exist input mkdir input
if not exist output mkdir output
docker info >nul 2>&1 || goto fail
docker compose build translator || goto fail
docker compose up -d --wait ollama || goto fail
docker compose exec -T ollama ollama show qwen3:8b >nul 2>&1 || docker compose exec -T ollama ollama pull qwen3:8b
if errorlevel 1 goto fail
docker compose up -d --wait --wait-timeout 5400 translator || goto fail
for /f %%p in ('docker compose exec -T translator cat /tmp/vnc-password') do set "PASS=%%p"
if not defined PASS goto fail
start "" "http://127.0.0.1:6080/vnc.html#autoconnect=true&resize=scale&password=%PASS%"
exit /b 0
:fail
echo Check that Docker Desktop is running with Linux containers and inspect the messages above.
docker compose logs --tail=40 translator
pause
exit /b 1
