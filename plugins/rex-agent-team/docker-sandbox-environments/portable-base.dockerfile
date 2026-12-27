# Multi-arch Ubuntu 26.04 shell base for portable Docker container lanes (./build-portable).
# Supplies the same runtime contract lane.dockerfile expects from docker.io/sbx/shell-image,
# plus openssh-server (sshd -i over docker exec) for Rex and ./lane without opening host ports.
FROM ubuntu:26.04 AS portable-base

ARG TARGETARCH
ARG DEBIAN_FRONTEND=noninteractive
ARG DOCKER_GPG_SHA256=1500c1f56fa9e26b9b8f42452a553675796ade0807cdce11975eb98170b3a570
ARG NODE_VERSION=24.22.1
ARG NODE_SHA256_AMD64=6c172a9ab6718f7b801fb5a7bd486af2ee5e32758086a04b84fcce2aa77095e6
ARG NODE_SHA256_ARM64=dbabf7a1cbf947e6059ffad2c27b80041db97dea1e553b62afdee7f13fca336e
ARG GH_VERSION=2.103.3
ARG GH_SHA256_AMD64=4c806978ffce1cec70853302a56d70ac6da4f19bae7adca4e1a8ab00633dd91d
ARG GH_SHA256_ARM64=ee32df2323c8847f5fac6cb6b4b69ca75828e9329a8f22f677021f7b3306ce63

RUN set -eux; \
    arch="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
      build-essential \
      ca-certificates \
      curl \
      git \
      gnupg \
      jq \
      make \
      openssh-client \
      openssh-server \
      openssl \
      procps \
      psmisc \
      python3 \
      python3-pip \
      ripgrep \
      rsync \
      socat \
      sudo \
      tini \
      unzip \
      xz-utils; \
    mkdir -p /etc/apt/keyrings /opt/fetch /run/sshd; \
    curl -fsSL --retry 8 -o /opt/fetch/docker.gpg https://download.docker.com/linux/ubuntu/gpg; \
    echo "${DOCKER_GPG_SHA256}  /opt/fetch/docker.gpg" | sha256sum -c -; \
    gpg --dearmor -o /etc/apt/keyrings/docker.gpg /opt/fetch/docker.gpg; \
    chmod a+r /etc/apt/keyrings/docker.gpg; \
    echo "deb [arch=${arch} signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu resolute stable" \
      > /etc/apt/sources.list.d/docker.list; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
      docker-ce-cli \
      docker-buildx-plugin \
      docker-compose-plugin; \
    rm -rf /opt/fetch /var/lib/apt/lists/*

# Extract Node and gh with Python's tarfile (Ubuntu 26.04 GNU tar hits ENOSYS under Rosetta amd64 emulation).
RUN set -eux; \
    arch="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    case "$arch" in \
      amd64) node_arch=x64; node_sum="${NODE_SHA256_AMD64}"; gh_sum="${GH_SHA256_AMD64}" ;; \
      arm64) node_arch=arm64; node_sum="${NODE_SHA256_ARM64}"; gh_sum="${GH_SHA256_ARM64}" ;; \
      *) echo "portable-base: unsupported arch: $arch" >&2; exit 1 ;; \
    esac; \
    mkdir -p /opt/fetch; \
    curl -fsSL --retry 8 -o /opt/fetch/node.tar.xz \
      "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-${node_arch}.tar.xz"; \
    echo "${node_sum}  /opt/fetch/node.tar.xz" | sha256sum -c -; \
    python3 -c 'import sys, tarfile; \
      prefix = f"node-v{sys.argv[1]}-linux-{sys.argv[2]}/"; \
      keep = ("bin/", "include/", "lib/", "share/"); \
      tf = tarfile.open("/opt/fetch/node.tar.xz", "r:xz"); \
      members = [setattr(m, "name", m.name[len(prefix):]) or m for m in tf.getmembers() if m.name.startswith(prefix) and m.name[len(prefix):].startswith(keep)]; \
      tf.extractall("/usr/local", members=members, filter="tar"); \
      tf.close()' "${NODE_VERSION}" "${node_arch}"; \
    curl -fsSL --retry 8 -o /opt/fetch/gh.tgz \
      "https://github.com/cli/cli/releases/download/v${GH_VERSION}/gh_${GH_VERSION}_linux_${arch}.tar.gz"; \
    echo "${gh_sum}  /opt/fetch/gh.tgz" | sha256sum -c -; \
    python3 -c 'import os, shutil, sys, tarfile; \
      ver, a = sys.argv[1], sys.argv[2]; \
      tf = tarfile.open("/opt/fetch/gh.tgz", "r:gz"); \
      src = tf.extractfile(f"gh_{ver}_linux_{a}/bin/gh"); \
      out = open("/usr/local/bin/gh", "wb"); \
      shutil.copyfileobj(src, out); \
      out.close(); src.close(); tf.close(); \
      os.chmod("/usr/local/bin/gh", 0o755)' "${GH_VERSION}" "${arch}"; \
    rm -rf /opt/fetch; \
    node --version && npm --version && gh --version

COPY --from=ghcr.io/astral-sh/uv:0.13.5 /uv /uvx /usr/local/bin/

# Non-root UID 1000 agent user (password disabled with '*' so pubkey sshd works with UsePAM no),
# sudoers, /etc/sandbox-persistent.sh hooks, and sshd_config.lane for inetd-mode sshd over docker exec.
RUN set -eux; \
    userdel -r ubuntu; \
    groupadd -g 1000 agent; \
    getent group docker >/dev/null || groupadd docker; \
    useradd -m -u 1000 -g agent -G sudo,docker -s /bin/bash agent; \
    usermod -p '*' agent; \
    printf '%s\n' 'agent ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/agent; \
    printf '%s\n' \
      'Defaults env_keep += "http_proxy https_proxy no_proxy SSL_CERT_FILE NODE_EXTRA_CA_CERTS REQUESTS_CA_BUNDLE JAVA_TOOL_OPTIONS NODE_USE_ENV_PROXY"' \
      > /etc/sudoers.d/proxyconfig; \
    chmod 0440 /etc/sudoers.d/agent /etc/sudoers.d/proxyconfig; \
    visudo -c; \
    install -o agent -g agent -m 0644 /dev/null /etc/sandbox-persistent.sh; \
    printf '%s\n' '[ -r /etc/sandbox-persistent.sh ] && . /etc/sandbox-persistent.sh' \
      > /etc/profile.d/sandbox-persistent.sh; \
    chmod 0644 /etc/profile.d/sandbox-persistent.sh; \
    cp /etc/bash.bashrc /etc/bash.bashrc.orig; \
    { printf '%s\n' '[ -r /etc/sandbox-persistent.sh ] && . /etc/sandbox-persistent.sh'; cat /etc/bash.bashrc.orig; } \
      > /etc/bash.bashrc; \
    rm -f /etc/bash.bashrc.orig; \
    printf '\n%s\n' '[ -r /etc/sandbox-persistent.sh ] && . /etc/sandbox-persistent.sh' \
      >> /home/agent/.bashrc; \
    printf '%s\n' '[ -r "$HOME/.bashrc" ] && . "$HOME/.bashrc"' \
      > /home/agent/.bash_profile; \
    chown agent:agent /home/agent/.bashrc /home/agent/.bash_profile; \
    chmod 0644 /home/agent/.bash_profile; \
    install -d -o agent -g agent -m 0755 \
      /home/agent/.local \
      /home/agent/.local/bin \
      /home/agent/workspace \
      /usr/local/share/npm-global; \
    printf '%s\n' \
      'HostKey /etc/ssh/lane_host_ed25519_key' \
      'PidFile none' \
      'PermitRootLogin no' \
      'AllowUsers agent' \
      'PasswordAuthentication no' \
      'KbdInteractiveAuthentication no' \
      'PubkeyAuthentication yes' \
      'AuthorizedKeysFile .ssh/authorized_keys' \
      'AllowTcpForwarding yes' \
      'AllowStreamLocalForwarding yes' \
      'GatewayPorts no' \
      'X11Forwarding no' \
      'PrintMotd no' \
      'UsePAM no' \
      'SetEnv PATH=/home/agent/.local/bin:/home/agent/.grok/bin:/usr/local/share/npm-global/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin BASH_ENV=/etc/sandbox-persistent.sh' \
      'Subsystem sftp /usr/lib/openssh/sftp-server' \
      > /etc/ssh/sshd_config.lane; \
    chmod 0644 /etc/ssh/sshd_config.lane

ENV BASH_ENV=/etc/sandbox-persistent.sh \
    NPM_CONFIG_PREFIX=/usr/local/share/npm-global \
    PATH=/home/agent/.local/bin:/usr/local/share/npm-global/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    NO_PROXY=localhost,127.0.0.1,::1,172.17.0.0/16

USER agent
WORKDIR /home/agent/workspace
ENTRYPOINT ["tini", "--"]
CMD ["sleep", "infinity"]
