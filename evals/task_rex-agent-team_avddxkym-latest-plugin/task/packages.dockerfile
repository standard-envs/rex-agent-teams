# The repository's tools and packages (Python, uv, node, pnpm, mise), as the opening and every open pull request lock
# them. They are installed once for all seats, so a run starts with them. Only the caches stay, outside the home.
# build.py fills opening/. A private repository's packages come in it ready built, as that version of uv caches them.
ENV UV_PYTHON_INSTALL_DIR=/opt/prep/python UV_CACHE_DIR=/opt/prep/uv COREPACK_HOME=/opt/prep/corepack \
    MISE_DATA_DIR=/opt/prep/mise npm_config_store_dir=/opt/prep/pnpm
RUN --mount=type=bind,source=opening,target=/opening bash <<'INSTALL'
set -euo pipefail
sudo install -d -o agent -g agent /opt/prep /opt/prep/uv
mkdir /tmp/prep && cd /tmp/prep
sudo cp -r /opening in && sudo chown -R agent:agent in
if [ -d /tmp/prep/in/bin ]; then
    chmod +x /tmp/prep/in/bin/lane-ready 2>/dev/null || true
    export PATH="/tmp/prep/in/bin:$PATH"
fi
if [ -f in/uv-cache.tgz ]; then
    want_uv="$(cat in/uv-version)"
    have_uv="$(uv --version 2>/dev/null | awk '{print $2}' || true)"
    if [ "$have_uv" != "$want_uv" ]; then
        curl -fsSL "https://astral.sh/uv/${want_uv}/install.sh" -o install-uv && sh install-uv && hash -r
    fi
    tar xzf in/uv-cache.tgz -C /opt/prep/uv
fi
git init -q checkout && cd checkout
cat ../in/history.pack* | git index-pack --stdin >/dev/null
cp ../in/shallow .git/shallow

install_at() {
    git worktree add -q --detach "../$1" "$1" && cd "../$1" || return
    if [ -f .nvmrc ]; then
        N_PREFIX=/opt/prep/node n "$(cat .nvmrc)" && sudo ln -sfn /opt/prep/node/bin/node /usr/local/bin/node || return
        hash -r
    fi
    lane-ready || return
    for lock in $(git ls-files '*pnpm-lock.yaml'); do
        (cd "$(dirname "$lock")" && pnpm install --frozen-lockfile --ignore-scripts) || return
    done
}

# Commits with the same locks need one install.
# One that fails is named, and the build goes on: the seats have a network and can install the rest.
installed=
for commit in $(cat ../in/commits); do
    locks=$(git ls-tree -r "$commit" | { grep -E '(uv.lock|pnpm-lock.yaml|mise.toml|.nvmrc|.python-version)$' || true; } | sha256sum)
    case $installed in *"$locks"*) continue ;; esac
    if install_at "$commit"; then installed+=$locks
    else echo "WARNING: the image lacks packages of the commit $commit" >&2; fi
    cd /tmp/prep/checkout
done
# A pull request may name another node. The opening's, the last commit, is the one that stays.
if node=$(git show "$(tail -n 1 ../in/commits):.nvmrc" 2>/dev/null); then
    N_PREFIX=/opt/prep/node n "$node" && sudo ln -sfn /opt/prep/node/bin/node /usr/local/bin/node || true
fi
cd / && rm -rf /tmp/prep
INSTALL
# Copied, not linked: linking a file out of an image layer copies it up one at a time, minutes instead of seconds.
ENV UV_LINK_MODE=copy npm_config_package_import_method=copy AGY_CLI_DISABLE_AUTO_UPDATE=true \
    AGY_CLI_AUTO_COMPACT_OVERRIDE=800000 TEAM_PLUGINS_ROOT=/opt/lane/plugins
# The image keeps Ubuntu's own tar, whichever way it was built (Rosetta builds add a temporary /usr/local/bin/tar).
RUN if grep -qs VirtualApple /proc/cpuinfo; then sudo rm -f /usr/local/bin/tar; fi
# Rex gives its terminals none of these settings, so every shell of a seat reads them from this file.
RUN tmp=$(mktemp) \
 && { grep -Ev '^export (UV|MISE|COREPACK|npm_config|AGY_CLI|TEAM_PLUGINS_ROOT)(_|=)' /etc/sandbox-persistent.sh 2>/dev/null || true; \
      env | grep -E '^(UV|MISE|COREPACK|npm_config|AGY_CLI)_|^TEAM_PLUGINS_ROOT=' | sort | sed 's/^/export /'; } > "$tmp" \
 && sudo install -m 0644 -o agent -g agent "$tmp" /etc/sandbox-persistent.sh \
 && rm -f "$tmp"
