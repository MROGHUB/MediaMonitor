FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8585 DATA_DIR=/data
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
RUN mkdir /data && chown 1000:1000 /data
VOLUME /data
EXPOSE 8585
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/healthz'%os.environ['PORT'],timeout=4)"
# Starts as root only to fix /data ownership, then runs as PUID:PGID.
CMD ["python", "-m", "app.entrypoint"]
