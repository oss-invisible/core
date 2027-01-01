# Sourced by the CI steps that fetch the engine with git (`. scripts/ci_engine_git.sh`): git gets the token of the engine's read key through the
# environment, for the engine's address only, so the token is in no argument, no file and no log. ENGINE_TOKEN is the output of .github/actions/engine-token.
if [ -z "${ENGINE_TOKEN:-}" ]; then
  echo "FAIL scripts/ci_engine_git.sh: this step has no token of the engine (ENGINE_TOKEN, the output of .github/actions/engine-token)"
  exit 1
fi
export GIT_CONFIG_COUNT=1
export GIT_CONFIG_KEY_0="http.https://github.com/oss-invisible/engine.extraheader"
GIT_CONFIG_VALUE_0="AUTHORIZATION: basic $(printf 'x-access-token:%s' "$ENGINE_TOKEN" | base64 | tr -d '\r\n')"
export GIT_CONFIG_VALUE_0
