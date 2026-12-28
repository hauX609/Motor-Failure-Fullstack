FROM python:3.10-slim

# shap and tensorflow both need a C/C++ toolchain to build/import their
# native extensions on slim images.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN chmod +x docker-entrypoint.sh \
    && cp docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

RUN useradd --create-home --uid 1000 appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 5001

ENTRYPOINT ["docker-entrypoint.sh"]
# Shell form (run via `sh -c`) so $PORT is expanded at container start, not
# baked in at build time -- hosts like Render assign their own PORT and
# require the process to bind to it; docker-compose (no PORT set) falls
# back to 5001 unchanged.
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT:-5001} --workers ${GUNICORN_WORKERS:-3} --threads ${GUNICORN_THREADS:-2} --timeout ${GUNICORN_TIMEOUT:-120} --access-logfile - --error-logfile - app:app"]
