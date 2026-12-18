#!/bin/bash
set -eu
cd "$(dirname "$0")"
export PATH="/usr/local/bin:/opt/homebrew/bin:$HOME/.docker/bin:$PATH"
set -o pipefail
mkdir -p data
./start.sh start 2>&1 | tee data/startup.log
