FROM python:3.12-slim
LABEL org.opencontainers.image.title="Samkørsel" \
      org.opencontainers.image.description="Selvhostet ugeplan til samkørsel med brugere, hold og invitationer" \
      org.opencontainers.image.licenses="MIT AND LicenseRef-SAEM-Design"
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATA_DIR=/data PORT=8080
RUN useradd -r -u 1000 app && mkdir /data && chown app /data
WORKDIR /app
COPY app/ /app/
USER app
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8080/api/healthz')" || exit 1
CMD ["python", "server.py"]
