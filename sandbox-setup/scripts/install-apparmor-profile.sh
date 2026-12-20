#!/bin/bash
# Usage: install-apparmor-profile.sh
# Lets /usr/bin/bwrap create user namespaces on systems with
# kernel.apparmor_restrict_unprivileged_userns=1 (KDE neon, Ubuntu 24.04 and newer).
# Without the profile a desktop launch fails with "bwrap: setting up uid map: Permission denied".
# It also lets /usr/bin/nsenter join the namespaces of a sandbox, which the sign-in callback
# forwarder of --net-filter needs (see SANDBOX-BWRAP.md).
# Changes: writes /etc/apparmor.d/bwrap and /etc/apparmor.d/nsenter (uses sudo) and loads them
# into the kernel.
# After this, any program that runs bwrap can create user namespaces on this machine, and any
# program that runs nsenter can join the namespaces of your own processes.
set -euo pipefail

sandbox_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

for profile_name in bwrap nsenter; do
  sudo cp "$sandbox_dir/apparmor-$profile_name" "/etc/apparmor.d/$profile_name"
  sudo apparmor_parser -r "/etc/apparmor.d/$profile_name"
  echo "installed and loaded /etc/apparmor.d/$profile_name"
done
