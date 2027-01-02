# A lane: Docker's plain sandbox image (or portable-base via ./build-portable), five bare agent CLIs, Rex and one plugin.
# Built by ./build or ./build-portable, which pass in only what is listed there.
ARG BASE_IMAGE=docker.io/sbx/shell-image:latest
FROM ${BASE_IMAGE} AS lane

USER root
# Under Rosetta, with which Docker Desktop can build linux/amd64 on an Apple silicon Mac, Ubuntu's updated tar cannot make
# nested folders ("Function not implemented", at Codex's installer). There alone, the installs below get the tar that
# release shipped with, outside the package system, taken off again at the end. Its version is pinned because no later
# update works there; change it when the base moves to a newer Ubuntu (a Rosetta build then stops with "Version ... for
# 'tar' was not found").
RUN if grep -qs VirtualApple /proc/cpuinfo; then apt-get update && cd /tmp && apt-get download tar=1.35+dfsg-4 \
 && dpkg-deb --fsys-tarfile tar_*.deb | /usr/bin/tar -xO ./usr/bin/tar > /usr/local/bin/tar && chmod 755 /usr/local/bin/tar \
 && rm tar_*.deb && rm -rf /var/lib/apt/lists/*; fi
RUN curl -fsSL https://pkgs.superlogical.com/rex/install.sh -o /tmp/rex.sh && sh /tmp/rex.sh && rm /tmp/rex.sh
# For LANE_PROXY only: nothing starts it until lane-join does.
RUN curl -fsSL https://tailscale.com/install.sh -o /tmp/i && sh /tmp/i && rm /tmp/i
# Postgres is the team's record; lane-start makes its database, so the package must not make one.
RUN mkdir -p /etc/postgresql-common && echo "create_main_cluster = false" > /etc/postgresql-common/createcluster.conf
# What a repo's own checks and hooks call that Docker's image lacks, and ripgrep for the seats' search for
# callers (seat-basics). The plugin uses lsof to see the servers a seat left up. Pi downloads fd if it is missing.
RUN apt-get update && apt-get install -y --no-install-recommends fd-find file lsof ripgrep build-essential perl postgresql socat tmux \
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
# both to upgrade. Antigravity's installer takes no version, so both install its newest.
USER agent
ENV PATH=/home/agent/.local/bin:/home/agent/.grok/bin:$PATH
RUN if ! command -v uvx || ! command -v uv; then curl -fsSL https://astral.sh/uv/install.sh -o /tmp/uv.sh && sh /tmp/uv.sh && rm /tmp/uv.sh; fi
RUN file --version && uvx --version && uv tool run --help >/dev/null
# se, for live workflow tracing (lane-start), and the Claude Code plugin whose hooks call it. The plugin stays out of
# /opt/lane/plugins, which every Claude seat loads: lane-start puts it there on a lane connected to a workflow.
RUN uv tool install standardenvs==0.2.15
# What lane-start's se_add_hooks uses of se: a release without it stops the build here, not a lane's tracing.
RUN "$(uv tool dir)/standardenvs/bin/python" -I -c 'from ge_cli._workflow import _INSTALLERS, _replace_settings'
RUN git clone -q https://github.com/standard-envs/live-traces ~/.local/share/live-traces \
 && git -C ~/.local/share/live-traces checkout -q e0ce33b8f1418a52fb8e6cf9aed1226b012b1572
RUN curl -fsSL https://claude.ai/install.sh -o /tmp/i && bash /tmp/i 2.1.354 && rm /tmp/i
RUN curl -fsSL https://chatgpt.com/codex/install.sh -o /tmp/i && CODEX_NON_INTERACTIVE=1 sh /tmp/i --release 0.179.0 && rm /tmp/i
RUN curl -fsSL https://antigravity.google/cli/install.sh -o /tmp/i && bash /tmp/i && rm /tmp/i
# Grok's unified build, the one that takes a Cursor login. The lineup starts it by its Cursor name.
RUN curl -fsSL https://x.ai/cli/unified/install.sh -o /tmp/i && bash /tmp/i 2.0.25 && rm /tmp/i \
 && ln -sf ~/.grok/bin/agent-host ~/.local/bin/cursor-agent
RUN npm install -g --no-fund --no-audit @earendil-works/pi-coding-agent@1.10.0
# The seats' browser, with no screen (lane-browser). certutil is how lane-start has it trust Docker's proxy.
RUN npm install -g --no-fund --no-audit @playwright/cli && sudo apt-get update \
 && playwright-cli install-browser chromium --with-deps --only-shell \
 && sudo apt-get install -y --no-install-recommends libnss3-tools && sudo rm -rf /var/lib/apt/lists/*

# impeccable, only for a team whose roster asks for it (bin/lane-impeccable): its installer and its whole repository, docs
# included, at the same release. home/ adds the lane's own files for it in lane/.
RUN npm install -g --no-fund --no-audit impeccable@4.13.22 \
 && git clone -q --depth 1 --branch skill-v4.13.22 https://github.com/pbakaus/impeccable ~/.local/share/impeccable \
 && test "$(git -C ~/.local/share/impeccable rev-parse HEAD)" = 0e1a11e3f501388468b5d9949534f95a45dbb554

# mise and Bun, with Corepack for repos that still use pnpm. mise.lock is left alone: a repo may lock only Intel Linux,
# which an ARM image is not; the versions stay the ones in its mise.toml.
RUN curl -fsSL https://mise.run -o /tmp/i && sh /tmp/i && rm /tmp/i
# npm links Corepack's pnpm commands too. lane-ready enables them for pnpm pins and legacy tool setups.
RUN npm install -g --no-fund --no-audit bun@1.4.5 corepack n \
 && npm_bin="$(npm prefix --global)/bin" \
 && rm -f "$npm_bin/pnpm" "$npm_bin/pnpx"
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0 MISE_LOCKED=0 MISE_LOCKFILE=0

# No update checks, and no connectors that arrive with an account's login.
ENV IS_SANDBOX=1 DISABLE_AUTOUPDATER=1 ENABLE_CLAUDEAI_MCP_SERVERS=false \
    GROK_DISABLE_AUTOUPDATER=1 GROK_WORKFLOWS=0 GROK_SUBAGENTS=0 GROK_PROMPT_SUGGESTIONS=0 \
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
COPY --chown=agent:agent master-in.sql /opt/lane/master-in.sql
COPY etc/ /etc/
# Only service builds stage lane.env and rosters/; the other build contexts do not have them.
USER root
RUN --mount=type=bind,source=.,target=/mnt/lane-build \
    if [ -f /mnt/lane-build/lane.env ]; then cp /mnt/lane-build/lane.env /opt/lane/lane.env && chown agent:agent /opt/lane/lane.env; fi && \
    if [ -d /mnt/lane-build/rosters ]; then cp -R /mnt/lane-build/rosters /opt/lane/rosters && chown -R agent:agent /opt/lane/rosters; fi
USER agent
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
# its own hook file (orchestra.py), and these would run every hook twice. Drop its build-time unpacked runtime so
# Linux overlayfs containers do not hit EXDEV when Grok sets aside a lowerdir runtime directory.
RUN grok plugin install /opt/lane/plugin --trust && rm "$(dirname "$(dirname "$(grep -l '"name": "rex-agent-team"' \
    ~/.grok/installed-plugins/*/.claude-plugin/plugin.json)")")/hooks/hooks.json" && rm -rf ~/.grok/runtime
# Every seat's brief says it is in a sandbox, and the headless review is lane-review, if local/bin has one.
RUN cd /opt/lane/plugin/templates/team-run && sed -i '/^## The board$/e cat /opt/lane/sandbox.md' brief.md && grep -q lane-done brief.md \
 && if command -v lane-review; then sed -i 's|^# review_command = .*|review_command = "lane-review"|' team.toml \
 && grep -q '^review_command = "lane-review"' team.toml; fi
# The image keeps Ubuntu's own tar, whichever way it was built.
RUN if grep -qs VirtualApple /proc/cpuinfo; then sudo rm /usr/local/bin/tar; fi
# Clear build-time scratch/runtime dirs that CLIs rename at startup (overlayfs returns EXDEV on lowerdir renames).
RUN lane-versions > /home/agent/versions.txt && cat /home/agent/versions.txt && rm -rf ~/.codex/tmp ~/.grok/runtime

# ./build check only; never part of the image.
FROM lane AS check
RUN --mount=type=bind,source=check,target=/tmp/check bash /tmp/check

FROM lane AS sandbox
USER root
RUN mkdir -p /workspace && chown agent:agent /workspace
USER agent
