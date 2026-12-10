# syntax=docker/dockerfile:1.7
FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /src
COPY pyproject.toml README.md ./
COPY src ./src
RUN python -m venv /venv && /venv/bin/pip install '.[k8s,openai]'

FROM python:3.12-slim AS runtime
LABEL org.opencontainers.image.source="https://github.com/afrisinc/cos-agent" \
      org.opencontainers.image.description="AFRISINC Chief of Staff agent"
ENV PATH=/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    COS_ENV=production COS_MEMORY_DIR=/memory COS_LOGBOOK_DIR=/data/logbook
RUN groupadd --gid 10001 cos && useradd --uid 10001 --gid cos --no-create-home --shell /usr/sbin/nologin cos
COPY --from=build /venv /venv
# Default memory baked in; in the cluster git-sync mounts the live copy over /memory.
COPY --chown=cos:cos memory /memory
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz').status==200 else 1)"
ENTRYPOINT ["cos-agent"]
CMD ["serve"]
