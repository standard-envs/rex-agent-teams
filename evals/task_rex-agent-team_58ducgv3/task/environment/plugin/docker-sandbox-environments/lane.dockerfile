# A lane: Docker's plain sandbox image, five bare agent CLIs, Rex and one plugin.
# Built by ./build, which passes in only what is listed there.
FROM docker.io/sbx/shell-image:latest AS lane

USER root
# Ubuntu's packages as they stood on this date. Every other tool below is one named release.
RUN sed -i '/^Types:/a Snapshot: 20261224T170000Z' /etc/apt/sources.list.d/ubuntu.sources
# Under Rosetta, with which Docker Desktop can build linux/amd64 on an Apple silicon Mac, Ubuntu's updated tar cannot make
# nested folders ("Function not implemented", at Codex's installer). There alone, the installs below get the tar that
# release shipped with, outside the package system, taken off again at the end. Its version is pinned because no later
# update works there; change it when the base moves to a newer Ubuntu (a Rosetta build then stops with "Version ... for
# 'tar' was not found").
RUN if grep -qs VirtualApple /proc/cpuinfo; then apt-get update && cd /tmp && apt-get download tar=1.35+dfsg-4 \
 && dpkg-deb --fsys-tarfile tar_*.deb | /usr/bin/tar -xO ./usr/bin/tar > /usr/local/bin/tar && chmod 755 /usr/local/bin/tar \
 && rm tar_*.deb && rm -rf /var/lib/apt/lists/*; fi
RUN a=$(dpkg --print-architecture) && case $a in \
      arm64) sum=17e27134ab9568cac696ab0661597b4d7789d606fb035dc684b6e2d9e86f280a ;; \
      amd64) sum=184bdd3c16baac8f9aa5b9624b129962ad3e9e6b717b13a6388be1ee07a13810 ;; \
      *) echo "no Rex build for $a" >&2; exit 1 ;; esac \
 && curl -fsSL "https://pkgs.superlogical.com/rex/apt/pool/main/r/rex/rex_1.0.1_$a.deb" -o /tmp/rex.deb \
 && echo "$sum  /tmp/rex.deb" | sha256sum -c - && apt-get update && apt-get install -y --no-install-recommends /tmp/rex.deb \
 && rm -rf /tmp/rex.deb /var/lib/apt/lists/*
# For LANE_PROXY only: nothing starts it until lane-join does.
RUN curl -fsSL https://tailscale.com/install.sh -o /tmp/i && TAILSCALE_VERSION=1.106.6 sh /tmp/i && rm /tmp/i
# Postgres is the team's record; lane-start makes its database, so the package must not make one.
RUN mkdir -p /etc/postgresql-common && echo "create_main_cluster = false" > /etc/postgresql-common/createcluster.conf
# What a repo's own checks and hooks call that Docker's image lacks, and ripgrep for the seats' search for
# callers (seat-basics). Pi downloads fd if it is missing.
RUN apt-get update && apt-get install -y --no-install-recommends fd-find file ripgrep build-essential perl postgresql socat tmux \
 && rm -rf /var/lib/apt/lists/*
# rtk, for LANE_RTK only (bin/lane-rtk): its Apache-2.0 build, which is the command filters and not the BUSL engine.
# Nothing calls it until lane-start sets its hooks up.
RUN a=$(uname -m) && case $a in \
      aarch64) sum=0e36be83aaffe3e7d035547b5c7bd496c27c9b1d0956353ed47fcae39f9f3f08 ;; \
      x86_64) sum=73a40ba6c7a1c4d2dc92f59976dfb043203e52d714d20efc906297a254a7a838 ;; \
      *) echo "no rtk build for $a" >&2; exit 1 ;; esac \
 && curl -fsSL "https://github.com/rtk-ai/rtk/releases/download/v1.4.0/rtk-oss-$a-unknown-linux-musl.tar.gz" -o /tmp/rtk.tgz \
 && echo "$sum  /tmp/rtk.tgz" | sha256sum -c - && mkdir -p /opt/rtk && tar -xzf /tmp/rtk.tgz -C /opt/rtk && rm /tmp/rtk.tgz \
 && /opt/rtk/rtk --version
# A seat's scratch Postgres (database-work): Debian keeps the server binaries off PATH; two seats searched for them (2026-12-16).
RUN ln -s /usr/lib/postgresql/*/bin/initdb /usr/lib/postgresql/*/bin/pg_ctl /usr/lib/postgresql/*/bin/postgres /usr/local/bin/

# The CLIs, each from its own installer, as the user that runs them. Each names its version, the same
# one se.toml's install names (tests/test_lane.py), so a team eval runs the CLIs a lane does; raise
# both to upgrade. Antigravity's installer takes no version, so its release file is named.
USER agent
ENV PATH=/home/agent/.local/bin:/home/agent/.grok/bin:$PATH
RUN if ! command -v uvx || ! command -v uv; then curl -fsSL https://astral.sh/uv/0.14.0/install.sh -o /tmp/uv.sh && sh /tmp/uv.sh && rm /tmp/uv.sh; fi
RUN file --version && uvx --version && uv tool run --help >/dev/null
RUN curl -fsSL https://claude.ai/install.sh -o /tmp/i && bash /tmp/i 2.1.354 && rm /tmp/i
RUN curl -fsSL https://chatgpt.com/codex/install.sh -o /tmp/i && CODEX_NON_INTERACTIVE=1 sh /tmp/i --release 0.179.0 && rm /tmp/i
RUN case $(uname -m) in \
      aarch64) a=arm64 sum=eeade1b2b4f13bb950c1eceea202ba3ed3476ddc09a356ee442c711293361564 ;; \
      x86_64) a=x64 sum=67034c90fbd89a50bf474a1031c2aef8a4af9233ee9bab085a103636cd417ff0 ;; \
      *) echo "no Antigravity build for $(uname -m)" >&2; exit 1 ;; esac \
 && curl -fsSL "https://github.com/google-antigravity/antigravity-cli/releases/download/1.6.4/agy_cli_linux_$a.tar.gz" -o /tmp/agy.tgz \
 && echo "$sum  /tmp/agy.tgz" | sha256sum -c - && mkdir -p ~/.local/bin && tar -xOzf /tmp/agy.tgz antigravity > ~/.local/bin/agy \
 && chmod 755 ~/.local/bin/agy && rm /tmp/agy.tgz && ~/.local/bin/agy install
# Grok's unified build, the one that takes a Cursor login. The lineup starts it by its Cursor name.
RUN curl -fsSL https://x.ai/cli/unified/install.sh -o /tmp/i && bash /tmp/i 2.0.25 && rm /tmp/i \
 && ln -sf ~/.grok/bin/agent-host ~/.local/bin/cursor-agent
RUN npm install -g --no-fund --no-audit @earendil-works/pi-coding-agent@1.10.0
# The seats' browser, with no screen (lane-browser). certutil is how lane-start has it trust Docker's proxy.
RUN npm install -g --no-fund --no-audit @playwright/cli@0.1.27 && sudo apt-get update \
 && playwright-cli install-browser chromium --with-deps --only-shell \
 && sudo apt-get install -y --no-install-recommends libnss3-tools && sudo rm -rf /var/lib/apt/lists/*

# mise and Bun, with Corepack for repos that still use pnpm. mise.lock is left alone: a repo may lock only Intel Linux,
# which an ARM image is not; the versions stay the ones in its mise.toml.
RUN curl -fsSL https://mise.run -o /tmp/i && MISE_VERSION=v2026.12.15 sh /tmp/i && rm /tmp/i
# npm links Corepack's pnpm commands too. lane-ready enables them for pnpm pins and legacy tool setups.
RUN npm install -g --no-fund --no-audit bun@1.4.5 corepack@0.37.0 n@12.0.0 \
 && npm_bin="$(npm prefix --global)/bin" \
 && rm -f "$npm_bin/pnpm" "$npm_bin/pnpx"
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0 MISE_LOCKED=0 MISE_LOCKFILE=0

# No update checks, and no connectors that arrive with an account's login.
ENV IS_SANDBOX=1 DISABLE_AUTOUPDATER=1 ENABLE_CLAUDEAI_MCP_SERVERS=false \
    GROK_DISABLE_AUTOUPDATER=1 GROK_WORKFLOWS=0 GROK_SUBAGENTS=0 \
    PI_SKIP_VERSION_CHECK=1 AGY_CLI_FORCE_FILE_TOKEN_STORAGE=true

# Claude Code and Pi seats compact at about 400k tokens and Antigravity seats at 800k, not near the end of a 1M
# window; an Antigravity orchestrator keeps more of its run, and a seat is cleared before each ticket. Claude Code reads autoCompactWindow
# in home/.claude/settings.json and Pi compaction.modelOverrides in home/.pi/agent/settings.json; Antigravity
# has only this variable, which lane-start puts in every shell. Codex and Grok compact on their own, earlier.
# Why 400k: in the 2026-12-08 tests lane a Pi seat's context reached 424k tokens and its Claude seats 367k, both
# before either CLI compacted on its own.
ENV AGY_CLI_AUTO_COMPACT_OVERRIDE=800000

# Each CLI's settings (home/ and etc/), the lane's commands (bin/), the team plugin, and any plugins your repo's
# rules call from local/plugins/. Nothing else.
COPY --chown=agent:agent home/ /home/agent/
COPY --chown=agent:agent bin/ /home/agent/.local/bin/
COPY --chown=agent:agent plugin/ /opt/lane/plugin/
COPY --chown=agent:agent plugins/ /opt/lane/plugins/
COPY --chown=agent:agent lane.json /opt/lane/lane.json
COPY --chown=agent:agent sandbox.md /opt/lane/sandbox.md
COPY --chown=agent:agent carry-in.sql /opt/lane/carry-in.sql
COPY etc/ /etc/
# Codex, Antigravity, Grok and Pi read skills here, one folder each. Claude loads the plugins when it starts, the
# extra ones from TEAM_PLUGINS_ROOT (orchestra.py).
RUN mkdir -p "$HOME/.agents/skills" && for s in /opt/lane/plugin/skills/*/SKILL.md /opt/lane/plugin/skills/*/*/SKILL.md \
    /opt/lane/plugins/*/skills/*/SKILL.md /opt/lane/plugins/*/skills/*/*/SKILL.md; do \
    [ -e "$s" ] || continue; ln -s "${s%/SKILL.md}" "$HOME/.agents/skills/" || exit 1; done
ENV TEAM_PLUGINS_ROOT=/opt/lane/plugins
# Antigravity installs the plugin as its own, each command a skill: /rex-agent-team-cmd-start-team. Not the hooks
# it converts from Claude's: the launcher gives agy its own (hooks/antigravity), and inbox.py wait, run in the
# background by Claude, would hold agy at every stop.
RUN agy plugin install /opt/lane/plugin && rm ~/.gemini/config/plugins/rex-agent-team/hooks.json
# Grok installs it too, for its commands: /start-team and the rest. Not its Claude hooks: the launcher writes Grok
# its own hook file (orchestra.py), and these would run every hook twice.
RUN grok plugin install /opt/lane/plugin --trust && rm "$(dirname "$(dirname "$(grep -l '"name": "rex-agent-team"' \
    ~/.grok/installed-plugins/*/.claude-plugin/plugin.json)")")/hooks/hooks.json"
# Every seat's brief says it is in a sandbox, and the headless review is lane-review, if local/bin has one.
RUN cd /opt/lane/plugin/templates/team-run && sed -i '/^## The board$/e cat /opt/lane/sandbox.md' brief.md && grep -q lane-done brief.md \
 && if command -v lane-review; then sed -i 's|^# review_command = .*|review_command = "lane-review"|' team.toml \
 && grep -q '^review_command = "lane-review"' team.toml; fi
# The image keeps Ubuntu's own tar, whichever way it was built.
RUN if grep -qs VirtualApple /proc/cpuinfo; then sudo rm /usr/local/bin/tar; fi
# The tools and packages of the opening checkout and of every open pull request (Python, uv, node, pnpm, mise), downloaded
# while there is a network: the lane has none. Only the caches stay, outside the home, where every seat shares them.
# build.py fills opening/, with Harbor's wheels as uv caches them, so no build needs that private repository.
RUN sudo install -d -o agent -g agent /opt/prep /opt/shared && sudo ln -s /opt/prep/node/bin/node /usr/local/bin/node
ENV UV_PYTHON_INSTALL_DIR=/opt/prep/python UV_CACHE_DIR=/opt/prep/uv COREPACK_HOME=/opt/prep/corepack \
    MISE_DATA_DIR=/opt/prep/mise npm_config_store_dir=/opt/prep/pnpm
RUN --mount=type=bind,source=opening,target=/opening set -e; mkdir /tmp/prep; cd /tmp/prep; \
    sudo cp -r /opening in; sudo chown -R agent:agent in; mkdir /opt/prep/uv; tar xzf in/harbor-uv-cache.tgz -C /opt/prep/uv; \
    git init -q checkout; cd checkout; cat ../in/history.pack.0* | git index-pack --stdin >/dev/null; \
    cp ../in/shallow .git/shallow; seen=; \
    for commit in $(cat ../in/commits); do \
      locks=$(git ls-tree -r "$commit" | grep -E '(uv.lock|pnpm-lock.yaml|mise.toml|.nvmrc|.python-version)$' | sha256sum); \
      case "$seen" in *"$locks"*) continue ;; esac; seen="$seen $locks"; \
      git worktree add -q --detach "../$commit" "$commit"; cd "../$commit"; \
      N_PREFIX=/opt/prep/node n "$(cat .nvmrc)"; hash -r; lane-ready; \
      git ls-files '*pnpm-lock.yaml' | while read -r lock; do (cd "$(dirname "$lock")" && pnpm install --frozen-lockfile --ignore-scripts); done; \
    done; cd /; rm -rf /tmp/prep
# Copied, not linked: linking a file out of an image layer makes the container copy it up one at a time, minutes instead of seconds.
ENV UV_OFFLINE=1 MISE_OFFLINE=1 COREPACK_ENABLE_NETWORK=0 npm_config_offline=true \
    UV_LINK_MODE=copy npm_config_package_import_method=copy
# The big programs move out of the home too, each linked from its old place, so a copied home stays small.
RUN set -e; cd ~; rm -rf .npm/_cacache; for p in .local/bin/agy .local/bin/mise .local/share/claude/versions .codex/packages \
      .grok/downloads .grok/runtime .cache/ms-playwright; do \
      mkdir -p "/opt/shared/$(dirname $p)"; mv $p /opt/shared/$p; ln -s /opt/shared/$p $p; done
RUN lane-versions > /home/agent/versions.txt && cat /home/agent/versions.txt

# ./build check only; never part of the image.
FROM lane AS check
RUN --mount=type=bind,source=check,target=/tmp/check bash /tmp/check
