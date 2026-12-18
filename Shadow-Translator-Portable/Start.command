#!/bin/bash
set -eo pipefail
cd "$(dirname "$0")"
sh ./start.sh 2>&1 | tee startup.log
