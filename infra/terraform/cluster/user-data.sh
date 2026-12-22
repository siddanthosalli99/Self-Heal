#!/bin/bash
# Runs once as root on first boot. Log: /var/log/cloud-init-output.log
set -euxo pipefail

# Cost guard: if we forget `make cloud-down`, the instance deletes itself after 8 hours.
shutdown -h +480

# Ubuntu's default (128) is too low for this many pods: "too many open files", also seen on kind.
echo 'fs.inotify.max_user_instances=512' > /etc/sysctl.d/99-k3s.conf
sysctl --system

# Installer pinned by checksum; it then verifies the k3s binary's own checksum.
export INSTALL_K3S_VERSION='v1.37.4+k3s1'
curl -fsSL --retry 5 "https://raw.githubusercontent.com/k3s-io/k3s/${INSTALL_K3S_VERSION/+/%2B}/install.sh" -o /root/k3s-install.sh
echo 'ed01f89fd977bf20ac1516bbebf8370bf3ddbaa55dac8aba610956a4c78cc00b  /root/k3s-install.sh' | sha256sum -c
# Extras the platform doesn't use; the local kind cluster doesn't have them either.
sh /root/k3s-install.sh server --disable traefik --disable servicelb --disable metrics-server
