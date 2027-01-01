FROM gcr.io/oss-fuzz-base/base-builder-python@sha256:305dcef4d002898941a92580ab0014cacecf6a6ea368abc9a9707cbf979e1c9d

# Install system dependencies if required
RUN apt-get update && apt-get install -y --no-install-recommends make build-essential \
    && rm -rf /var/lib/apt/lists/*

# Install hash-pinned testing and packaging dependencies
COPY .clusterfuzzlite/requirements.txt /tmp/cflite-requirements.txt
RUN pip3 install --no-cache-dir --require-hashes -r /tmp/cflite-requirements.txt \
    && rm -f /tmp/cflite-requirements.txt

# Copy project source into the container
COPY . "$SRC/mailgun-python"
WORKDIR "$SRC/mailgun-python"

# Copy the build script into the $SRC root
COPY .clusterfuzzlite/build.sh "$SRC/"

# hadolint ignore=DL3002
# checkov:skip=CKV_DOCKER_3:ClusterFuzzLite compile requires root to write /usr/lib/libFuzzingEngine.a
# nosemgrep: dockerfile.security.last-user-is-root.last-user-is-root
USER root
