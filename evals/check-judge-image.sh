#!/bin/sh
# Check the built verifier at runtime, with no credentials or network access.
set -eu
docker run --rm --network none --entrypoint sh "${1:?pass a built verifier image}" -ec '
    test "$DISABLE_AUTOUPDATER" = 1
    test "$AGY_CLI_DISABLE_AUTO_UPDATE" = true
    claude --version
    agy --version
    codex --version
'
