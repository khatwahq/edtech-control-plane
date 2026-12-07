#!/bin/sh
# Image setup for the throwaway SSH server (Dockerfile). Like a client server after edtech-ops-setup.sh and the
# bootstrap's first step: an edtech-ops login whose only program is the dispatcher, a sudoers rule for deploy.sh alone,
# root reachable by key only (for the one-time bootstrap key), and the bootstrap script in its fixed place.
set -eu
install -d -m 0755 /usr/local/lib/edtech /root/edtech-bootstrap /run/sshd
install -m 0755 -o root -g root /opt/sshd-test/edtech-ops-dispatch /usr/local/lib/edtech/edtech-ops-dispatch
install -m 0755 -o root -g root /opt/sshd-test/deploy.sh /usr/local/lib/edtech/deploy.sh
install -m 0755 -o root -g root /opt/sshd-test/bootstrap.sh /root/edtech-bootstrap/bootstrap.sh
useradd --system --home-dir /var/lib/edtech-ops --create-home --shell /usr/local/lib/edtech/edtech-ops-dispatch edtech-ops
usermod -p '*' edtech-ops  # no password, but not "locked" for key logins
install -d -m 0755 -o root -g root /var/lib/edtech-ops/.ssh /root/.ssh
touch /var/lib/edtech-ops/.ssh/authorized_keys /root/.ssh/authorized_keys
chmod 0644 /var/lib/edtech-ops/.ssh/authorized_keys
chmod 0600 /root/.ssh/authorized_keys
printf 'edtech-ops ALL=(root) NOPASSWD: /usr/local/lib/edtech/deploy.sh\n' > /etc/sudoers.d/edtech-ops
chmod 0440 /etc/sudoers.d/edtech-ops
cat > /etc/ssh/sshd_config.d/00-test.conf <<'CONF'
LogLevel VERBOSE
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
AllowTcpForwarding no
AllowAgentForwarding no
X11Forwarding no
PermitTunnel no
Match User edtech-ops
    ForceCommand /usr/local/lib/edtech/edtech-ops-dispatch
CONF
ssh-keygen -A
rm -f /opt/sshd-test/setup.sh
