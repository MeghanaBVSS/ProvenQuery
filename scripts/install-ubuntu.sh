#!/usr/bin/env bash
# Installs what scripts/start.sh needs on Ubuntu 24.04, also inside WSL and GitHub Codespaces.
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
SUDO=""; [ "$(id -u)" = 0 ] || SUDO=sudo
$SUDO apt-get update -q
$SUDO apt-get install -yq --no-install-recommends postgresql-16 postgresql-16-pgvector redis-server curl git ca-certificates
# The packaged servers are not needed: scripts/start.sh runs its own on other ports.
if [ -d /run/systemd/system ]; then $SUDO systemctl disable --now postgresql redis-server || true; fi
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
if ! command -v node >/dev/null || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 22 ]; then
  curl -fsSL https://deb.nodesource.com/setup_22.x | $SUDO bash -
  $SUDO apt-get install -yq nodejs
fi
$SUDO apt-get clean
echo "Done. Now run scripts/start.sh"
