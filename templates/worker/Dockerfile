ARG UMP_WORKER_BASE
FROM ${UMP_WORKER_BASE}
WORKDIR /worker
COPY app.py manifest.json ./
USER 999:999
CMD ["python", "-m", "uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080", "--no-proxy-headers", "--limit-concurrency", "8"]
