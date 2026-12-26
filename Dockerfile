FROM python:3.13-slim-trixie
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SPARK_LOCAL_IP=127.0.0.1 \
    DELTA_JAR_DIR=/opt/delta HOME=/home/lakehouse
RUN apt-get update && apt-get install -y --no-install-recommends openjdk-21-jre-headless curl tini \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 lakehouse \
    && mkdir -p /opt/delta /work/data && chown lakehouse:lakehouse /work /work/data
WORKDIR /opt/delta
RUN curl --fail --retry 3 -o delta-spark_2.13-4.0.0.jar https://repo.maven.apache.org/maven2/io/delta/delta-spark_2.13/4.0.0/delta-spark_2.13-4.0.0.jar \
    && curl --fail --retry 3 -o delta-storage-4.0.0.jar https://repo.maven.apache.org/maven2/io/delta/delta-storage/4.0.0/delta-storage-4.0.0.jar \
    && echo "538511702aae0ef6973a6a70af3d4543c9009f8edbed786a00737e2d3cd7f04e  delta-spark_2.13-4.0.0.jar" | sha256sum -c - \
    && echo "9bdb9fb450f1e119eba53feb427f331b0d09072d26485b8273883ad72c9a2e1d  delta-storage-4.0.0.jar" | sha256sum -c -
WORKDIR /opt/package
COPY pyproject.toml LICENSE ./
COPY cricsheet_lakehouse/ ./cricsheet_lakehouse/
RUN pip install --no-cache-dir '.[spark]' && pip check
WORKDIR /work
COPY examples/advanced-replay.json ./examples/
COPY tests/ ./tests/
USER lakehouse
ENTRYPOINT ["/usr/bin/tini","--"]
CMD ["python","-m","cricsheet_lakehouse.operations","--help"]
