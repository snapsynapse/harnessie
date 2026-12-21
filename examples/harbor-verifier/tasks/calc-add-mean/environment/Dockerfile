# Both images are pinned by digest so the task environment is reproducible.
# Dependabot proposes digest updates for this directory.
FROM ghcr.io/astral-sh/uv:0.13.4@sha256:9f130421e930bfbdc563c00740466603f8723158e90297d07957c2294640262b AS uv

FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14

# uv installs the pinned harnessie release for the in-sandbox verifier form.
# The image carries it so tests/test.sh never downloads an installer.
COPY --from=uv /uv /uvx /usr/local/bin/

# bubblewrap is the OS sandbox `harnessie verify` needs to run its checks
# confined inside this container. Whether the container runtime lets
# bubblewrap create namespaces decides if that form can score; see the
# example README.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates bubblewrap \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
