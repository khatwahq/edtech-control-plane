# Throwaway SSH server for the panel's SSH channel test (backend/tests/remote_it/, docs/DEVELOPMENT.md "The throwaway
# SSH test"). Adapted from the platform repository's scripts/server/tests/Dockerfile.server: Ubuntu 24.04 with sshd and
# sudo, the platform's own edtech-ops-dispatch, and stand-ins for deploy.sh and bootstrap.sh that only print what they
# received. No Docker daemon, no real deploy. Built, run on 127.0.0.1 only and removed by the test; never pushed.
FROM ubuntu:24.04@sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b
RUN for i in 1 2 3; do \
      apt-get update -o Acquire::Retries=3 \
      && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends -o Acquire::Retries=3 \
         openssh-server sudo \
      && break; \
      [ "$i" -lt 3 ] || exit 1; sleep 10; \
    done \
 && rm -rf /var/lib/apt/lists/*
COPY edtech-ops-dispatch deploy.sh bootstrap.sh setup.sh /opt/sshd-test/
RUN sh /opt/sshd-test/setup.sh
EXPOSE 22
CMD ["/usr/sbin/sshd", "-D", "-e"]
