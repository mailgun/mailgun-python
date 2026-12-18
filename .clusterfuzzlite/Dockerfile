FROM gcr.io/oss-fuzz-base/base-builder-python@sha256:9916fa3d1ec93eec1b84decf5532027126e7c43db0d983d4d46bd84e323e4f79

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
