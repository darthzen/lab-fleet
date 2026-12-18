# Resilio Sync on SUSE BCI. Resilio stopped publishing Docker images after 2.8.1
# (resilio/sync:latest, 2024-06-03), so we build from the official Linux tarball.
# Built in-cluster by kaniko (lab-image-build skill) into
#   registry.ash4d.com/ash4d-lab/resilio-sync:<RSLSYNC_VERSION>
#
# The CDN "stable" URL is unversioned, so the build pins the tarball by sha256 and
# fails if the CDN has moved on. To bump: download the tarball, confirm the version
# with `LC_ALL=C tr -c '[:print:]' '\n' < rslsync | grep -xE '[0-9]+\.[0-9]+\.[0-9]+'`, update both ARGs.
ARG BCI=registry.suse.com/bci/bci-base:16.0

FROM ${BCI} AS fetch
ARG RSLSYNC_VERSION=3.1.3
ARG RSLSYNC_SHA256=4c4ebf8cdf992682843cd13baee307cc569615dfe1e4ba3c5061734bd7117e9b
RUN zypper -n in --no-recommends curl tar gzip \
 && curl -fsSL -o /tmp/rs.tgz https://download-cdn.resilio.com/stable/linux/x64/0/resilio-sync_x64.tar.gz \
 && echo "${RSLSYNC_SHA256}  /tmp/rs.tgz" | sha256sum -c - \
 && tar -xzf /tmp/rs.tgz -C /tmp rslsync \
 && LC_ALL=C tr -c '[:print:]' '\n' < /tmp/rslsync | grep -qx "${RSLSYNC_VERSION}"

FROM ${BCI}
ARG RSLSYNC_VERSION=3.1.3
LABEL org.opencontainers.image.title="resilio-sync" \
      org.opencontainers.image.version="${RSLSYNC_VERSION}" \
      org.opencontainers.image.source="https://github.com/darthzen/lab-fleet/tree/main/13-resilio/image"
COPY --from=fetch /tmp/rslsync /usr/bin/rslsync
# Same layout and ports as resilio/sync so the existing Deployment volumes work unchanged.
RUN mkdir -p /mnt/sync/config /mnt/sync/folders && chmod 0755 /usr/bin/rslsync
EXPOSE 8888 55555
ENTRYPOINT ["/usr/bin/rslsync"]
CMD ["--nodaemon", "--config", "/mnt/sync/sync.conf"]
