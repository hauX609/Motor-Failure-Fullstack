#!/usr/bin/env sh
set -eu

# Mirrors run_prod.sh's one-time setup, minus the parts (env-file
# swap, gunicorn install check) that don't apply inside a container
# with its own environment already injected and its own dependencies
# already installed at build time.
python3 database_setup.py

exec "$@"
