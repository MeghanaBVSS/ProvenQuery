#!/usr/bin/env bash
# Installs what scripts/start.sh needs on Ubuntu 24.04, also inside WSL and GitHub Codespaces.
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
SUDO=""; [ "$(id -u)" = 0 ] || SUDO=sudo
installed() { dpkg-query -W -f '${Status}' "$1" 2>/dev/null | grep -q "ok installed"; }
new=(); for p in postgresql-16:postgresql redis-server:redis-server; do installed "${p%%:*}" || new+=("${p##*:}"); done
$SUDO apt-get update -q
$SUDO apt-get install -yq --no-install-recommends postgresql-16 postgresql-16-pgvector redis-server curl git ca-certificates xz-utils
# scripts/start.sh runs its own servers on other ports. Stop the packaged ones only if this script just added them.
if [ -d /run/systemd/system ] && [ "${#new[@]}" -gt 0 ]; then $SUDO systemctl disable --now "${new[@]}" || true; fi
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
# A private copy of Node.js, so that an older version used by other projects stays as it is.
cd "$(dirname "$0")/.."
major() { command -v node >/dev/null && command -v npm >/dev/null && node -p 'process.versions.node.split(".")[0]' || echo 0; }
if [ "$(major)" -lt 22 ] && [ ! -x .node/bin/node ]; then
  case "$(uname -m)" in x86_64) arch=x64 ;; aarch64|arm64) arch=arm64 ;; *) echo "Install Node.js 22 yourself" >&2; exit 1 ;; esac
  base=https://nodejs.org/dist/latest-v22.x
  tmp="$(mktemp -d)"; curl -fsSL "$base/SHASUMS256.txt" -o "$tmp/sums"
  file="$(grep -o "node-v[0-9.]*-linux-$arch.tar.xz" "$tmp/sums" | head -1)"
  curl -fsSL "$base/$file" -o "$tmp/$file"
  (cd "$tmp" && grep " $file\$" sums | sha256sum -c --quiet)
  mkdir -p .node && tar -xJf "$tmp/$file" -C .node --strip-components=1; rm -rf "$tmp"
fi
$SUDO apt-get clean
echo "Done. Now run scripts/start.sh"
