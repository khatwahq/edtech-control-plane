# The edge proxy: Caddy, the only container that publishes ports (80, 443). It terminates TLS with automatic
# certificates, sets HSTS and routes /api/ to gunicorn and everything else to the SPA (deploy/edge/Caddyfile).
#
# Runs as an unprivileged user (uid 10001). Binding 80/443 inside the container needs no capability: Docker sets
# net.ipv4.ip_unprivileged_port_start=0 in each container's network namespace (compose.prod.yml also sets it).
# The official binary carries a file capability (cap_net_bind_service); with no-new-privileges and all capabilities
# dropped, executing it would fail, so the copy below drops that attribute (cp does not keep extended attributes).

# caddy:2.11.9-alpine (pinned by digest; docs/DEVELOPMENT.md, "Image digests")
FROM caddy:2.11.9-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0

RUN cp /usr/bin/caddy /usr/bin/caddy.nocap \
    && mv /usr/bin/caddy.nocap /usr/bin/caddy \
    && addgroup -S -g 10001 edge \
    && adduser -S -D -H -u 10001 -G edge edge \
    && chown -R edge:edge /data /config \
    && chmod 0700 /data/caddy /config/caddy

COPY Caddyfile /etc/caddy/Caddyfile
# Proxy mode (deploy/compose.proxy.yml) runs this one instead: plain HTTP on 8090 behind the host's nginx.
COPY Caddyfile.proxy /etc/caddy/Caddyfile.proxy

USER 10001
ENV XDG_DATA_HOME=/data XDG_CONFIG_HOME=/config
EXPOSE 80 443 8090
CMD ["caddy", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"]
