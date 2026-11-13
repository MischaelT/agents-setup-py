#!/bin/bash
# Usage: install-apparmor-profile.sh
# Lets /usr/bin/bwrap create user namespaces on systems with
# kernel.apparmor_restrict_unprivileged_userns=1 (KDE neon, Ubuntu 24.04 and newer).
# Without the profile a desktop launch fails with "bwrap: setting up uid map: Permission denied".
# Changes: writes /etc/apparmor.d/bwrap (uses sudo) and loads it into the kernel.
# After this, any program that runs bwrap can create user namespaces on this machine.
set -euo pipefail

sandbox_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

sudo cp "$sandbox_dir/apparmor-bwrap" /etc/apparmor.d/bwrap
sudo apparmor_parser -r /etc/apparmor.d/bwrap
echo "installed and loaded /etc/apparmor.d/bwrap"
