FROM python:3.13-alpine
WORKDIR /app
COPY server.py /app/server.py
ENV DATA_DIR=/data PORT=8080 PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=60s --timeout=5s CMD wget -qO- http://127.0.0.1:8080/api/health || exit 1
CMD ["python", "/app/server.py", "serve"]
