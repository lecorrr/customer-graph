# Two images from one lock file. `app` is what runs in Azure: the API, and the refresh that has its
# Spark steps done by Fabric. `demo` adds Spark and the invented company, so that everything runs
# on one machine.
ARG UBUNTU=ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09
ARG UV=astral/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f

FROM ${UV} AS uv

FROM ${UBUNTU} AS base
# Tesseract from this release is the one whose reading of scans was measured (evals/results/scans.md).
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates poppler-utils tesseract-ocr \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 10001 --create-home app
ENV LANG=C.UTF-8 PYTHONUNBUFFERED=1 PATH=/app/.venv/bin:/usr/local/bin:/usr/bin:/bin
WORKDIR /app

FROM base AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python UV_PYTHON_PREFERENCE=only-managed UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1
COPY .python-version pyproject.toml uv.lock README.md LICENSE ./
COPY lakehouse/pyproject.toml lakehouse/
COPY simulators/pyproject.toml simulators/
RUN uv sync --locked --no-dev --no-install-workspace
COPY src src
RUN uv sync --locked --no-dev --no-editable
# The model that turns texts into vectors is part of the image. Its hash is checked after the download.
RUN python -c "from pathlib import Path; from customer_graph.graph import download_model; download_model(Path('models/all-MiniLM-L6-v2'))"

FROM build AS build-demo
RUN uv sync --locked --no-dev --group spark --no-install-workspace --all-packages
COPY lakehouse/src lakehouse/src
COPY simulators/src simulators/src
RUN uv sync --locked --no-dev --group spark --no-editable --all-packages

FROM base AS app
COPY --from=build /opt/python /opt/python
COPY --from=build /app/.venv .venv
COPY --from=build /app/models models
COPY config config
ENV CG_EMBEDDING_MODEL=/app/models/all-MiniLM-L6-v2 CG_ACCESS_RULES=/app/config/access.json CG_DATA_DIR=/data CG_LOG_FORMAT=json
RUN mkdir /data && chown app:app /data
USER 10001:10001
EXPOSE 8000
ENTRYPOINT ["customer-graph"]
CMD ["serve", "--host", "0.0.0.0"]

FROM app AS demo
USER root
RUN apt-get update \
 && apt-get install -y --no-install-recommends openjdk-21-jre-headless \
 && rm -rf /var/lib/apt/lists/*
COPY --from=build-demo /app/.venv .venv
# Delta's Java libraries are fetched here and not when the demo starts.
RUN python -c "from customer_lakehouse.lake import local_session; local_session(cores=1).stop()" \
 && cp /root/.ivy2*/jars/*.jar .venv/lib/python3.13/site-packages/pyspark/jars/ && rm -rf /root/.ivy2* \
 && python -c "from customer_lakehouse.lake import has_delta; assert has_delta()"
USER 10001:10001
