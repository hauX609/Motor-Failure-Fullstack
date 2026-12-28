#!/usr/bin/env sh
set -eu

# Mirrors run_prod.sh's one-time setup, minus the parts (env-file
# swap, gunicorn install check) that don't apply inside a container
# with its own environment already injected and its own dependencies
# already installed at build time.
python3 database_setup.py

# Also mirrors run_prod.sh's background data generator -- without this,
# the one-time baseline seed is the only data any motor ever gets: new
# motors (created after startup) stay empty forever, and existing ones
# never accumulate new readings. `exec "$@"` below replaces this shell
# with gunicorn but keeps the same PID, so this background process stays
# a live child of it rather than being orphaned.
if [ "${RUN_DATA_GENERATOR:-true}" = "true" ]; then
    echo "Starting data generator in background"
    python3 data_generator.py &
else
    echo "RUN_DATA_GENERATOR set to false; skipping data generator"
fi

exec "$@"
