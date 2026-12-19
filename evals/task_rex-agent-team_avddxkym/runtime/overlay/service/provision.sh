#!/bin/bash
# Recreate this historical checkout with the task plugin, then connect the isolated services.
set -euo pipefail
n=$1
plugin="$PWD/task/environment/plugin"
test -x "$plugin/launch/mac"
docker cp "$plugin/." "$n:/opt/plugin/"
# A private archive extraction can leave root-owned directories at 0700.
# Grant traversal and reads in the frozen copy only, preserving executable bits.
docker exec -u root "$n" chmod -R a+rX /opt/plugin
( cd "$plugin"; find . -type f -exec shasum -a 256 {} + | LC_ALL=C sort -k2 ) >"$2/plugin.expected"
docker exec -u agent "$n" sh -ec 'cd /opt/plugin; find . -type f ! -name "*.pyc" -exec sha256sum {} + | LC_ALL=C sort -k2' >"$2/plugin.actual"
cmp "$2/plugin.expected" "$2/plugin.actual"
cd "$(dirname "$0")"
bash checkout.sh "$n" >"$2/opening-refs.log"
docker exec -i -u agent "$n" bash -s <offline-tools.sh
export snap="${GYM_INPUTS:?}"
docker exec -u agent "$n" bash -ec 'cd /workspace;uv sync --all-packages --frozen --offline;npm_config_offline=true scripts/polling_guard/parser/setup.sh;lane-ready --check' >"${2:?}/offline.log" 2>&1
test "$(docker exec -u agent "$n" git -C /workspace rev-parse HEAD)" = "$(jq -er .base_sha "$snap/initial-state.json")"
bash forge.sh "$n" "$2"
docker exec -i "$n-forge" python -c "$(cat ../history/restore.py)" <../history/snapshot.json
docker exec -i "$n-forge" python -c "$(cat ../history/excerpts.py)" <../history/excerpts.json
bash start-mcp.sh "$n"
ready=false
for i in {1..40}; do
  if docker exec -u agent "$n" bash -c 'exec 3<>/dev/tcp/127.0.0.1/3337' 2>/dev/null; then ready=true; break; fi
  sleep 0.25
done
if ! "$ready"; then
  echo "Tracker did not become ready on port 3337" >&2
  exit 1
fi
if jq -e .attachment "$snap/initial-state.json" >/dev/null; then
  issue=$(jq -er .attachment.issue "$snap/initial-state.json")
  uid=$(jq -er .attachment.id "$snap/initial-state.json")
  file=$(jq -er .attachment.bytes_file "$snap/initial-state.json")
  expected=$(jq -er --arg name "$file" '.files[$name]' "$snap/manifest.json")
  docker exec -u agent -i "$n" python3 - "$issue" "$uid" "$expected" <attachment.py
fi
docker exec -u agent -i "$n" python3 - "${GYM_CLAUDE_MODEL:-}" <lineup.py
docker exec -u agent -i "$n" sh -c 'cat > /tmp/mcp-probe.py' <mcp-probe.py
docker exec -u agent -d "$n" python3 /tmp/mcp-probe.py
sleep 1
docker exec -u agent "$n" sh -ec 'timeout 75 lane-mcp http://127.0.0.1:3338/mcp;timeout 50 lane-mcp --check'

# Runtime additions for this operator installation. No external package registry inside the lane.
docker exec -u agent "$n" bash -ec '
 cd /workspace
 git config user.name "Local replay"
 git config user.email lane@example.test
 mkdir -p "$HOME/.local/share/pnpm/store/v10" "$HOME/.claude/plugins/cache/claude-plugins-official/pr-review-toolkit/1.0.1"
'
docker exec -i -u agent "$n" tar xf - -C /home/agent/.claude/plugins/cache/claude-plugins-official/pr-review-toolkit/1.0.1 <../toolkit/toolkit.tar
docker exec -i -u agent "$n" tar xf - -C /home/agent/.local/share/pnpm/store/v10 <../web-cache.tar
docker exec -w /workspace/web -u agent "$n" pnpm install --offline --frozen-lockfile >>"$2/offline.log" 2>&1
for target in "$n" "$n-forge";do
 if [[ $target == "$n" ]];then repo=/workspace;actor=agent;else repo=/tmp/ghdata/repos/admin/general-environments.git;actor=65534;fi
 docker exec -i -u "$actor" "$target" git -C "$repo" index-pack --stdin <../prior.pack
 docker exec -u "$actor" -w "$repo" "$target" sh -ec '
   s=$(git rev-parse --git-path shallow)
   test "$(cat "$s")" = "$1"
   printf "%s\n" "$2" > "$s.lock"
   mv "$s.lock" "$s"
   git merge-base --is-ancestor "$2" HEAD
   git fsck --connectivity-only --no-dangling
 ' -- "$(cat "$snap/shallow")" "$(cat ../prior.git/shallow)"
done
docker exec -i -u agent "$n" tar -C /home/agent/.local/share/pnpm/store/v10 -xf - <../more.tar
# Resolve the fixture from the frozen source without executing any project code.
docker exec -i -u root "$n" python3 -I - <<'FIXTURE'
import ast
from pathlib import Path

source = Path("/workspace/services/api/tests/test_bundles.py")
tree = ast.parse(source.read_text())
for node in tree.body:
    if isinstance(node, ast.Assign) and any(
        isinstance(t, ast.Name) and t.id == "HARBOR_HELLO_WORLD" for t in node.targets
    ):
        fixture = Path(ast.literal_eval(node.value.args[0]))
        break
else:
    raise ValueError("Missing frozen Harbor fixture")
if (len(fixture.parts) != 9 or fixture.parts[:2] != ("/", "Users")
        or fixture.parts[2] in (".","..") or fixture.parts[3:] != (
            "Projects", "datasets", "harbor", "examples", "tasks", "hello-world"
        )):
    raise ValueError("Unexpected frozen Harbor fixture")
dest = fixture.parents[2]
dest.parent.mkdir(parents=True, exist_ok=True)
dest.symlink_to("/home/agent/.cache/uv/git-v1/checkouts/34707ea4379bb099/1bf9a50")
FIXTURE

export GYM_LANE=$n
bash ../boot.sh "$(jq -er .base_sha "$snap/initial-state.json")" >"$2/services.log" 2>&1
