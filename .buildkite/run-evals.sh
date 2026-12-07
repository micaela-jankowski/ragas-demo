#!/usr/bin/env bash
# Installs a pinned, checksum-verified uv, installs the Python dependencies,
# and runs the given script with its arguments (default: the no-key smoke check).
set -euo pipefail

# Turn off Ragas's anonymous usage telemetry.
export RAGAS_DO_NOT_TRACK=true

UV_VERSION="0.13.12"
case "$(uname -m)" in
  x86_64)  UV_TARGET="x86_64-unknown-linux-gnu";  UV_SHA256="0bc2e0afabc7791518b20545e54bc5dec8c401b4063ce4b5060133a73210f8ee" ;;
  aarch64) UV_TARGET="aarch64-unknown-linux-gnu"; UV_SHA256="33566e9a9736a658745e843cae59e9d749c46b370ec1a96394a1bbae4cfc64bc" ;;
  *) echo "Unsupported architecture: $(uname -m)" >&2; exit 1 ;;
esac

echo "--- :package: Installing uv ${UV_VERSION}"
tmp="$(mktemp -d)"
archive="uv-${UV_TARGET}.tar.gz"
curl -fsSL -o "${tmp}/${archive}" "https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/${archive}"
echo "${UV_SHA256}  ${tmp}/${archive}" | sha256sum -c -
tar -xzf "${tmp}/${archive}" -C "${tmp}"
export PATH="${tmp}/uv-${UV_TARGET}:${PATH}"
uv --version

echo "--- :python: Installing dependencies"
export UV_PYTHON=3.12
# Buildkite runs jobs in a terminal, so uv would redraw progress bars into the log.
export UV_NO_PROGRESS=1
if [[ -f uv.lock ]]; then
  uv sync --locked
else
  echo "No uv.lock yet: resolving and writing one (download it from this build's artifacts and commit it)"
  uv sync
fi

if [[ $# -eq 0 ]]; then set -- evals/smoke.py; fi
echo "+++ :test_tube: Running $*"
uv run python "$@"
