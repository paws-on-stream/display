#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
VERSION=${1:-}
OUTPUT_DIR=${OUTPUT_DIR:-"${ROOT_DIR}/dist"}
TARGET_PLATFORM=${TARGET_PLATFORM:-linux-aarch64}
SKIP_WHEELS=${SKIP_WHEELS:-false}

if [[ ! ${VERSION} =~ ^[0-9A-Za-z][0-9A-Za-z._-]{0,63}$ ]]; then
  echo "usage: $0 VERSION" >&2
  exit 2
fi

STAGING=$(mktemp -d)
trap 'rm -rf "${STAGING}"' EXIT
PACKAGE_DIR="${STAGING}/paws-display-${VERSION}"
mkdir -p "${PACKAGE_DIR}/wheelhouse" "${OUTPUT_DIR}"

cp -R "${ROOT_DIR}/display_client" "${PACKAGE_DIR}/display_client"
cp "${ROOT_DIR}/pyproject.toml" "${ROOT_DIR}/poetry.lock" "${ROOT_DIR}/README.md" "${PACKAGE_DIR}/"
cp "${ROOT_DIR}/install/east-display.service" \
  "${ROOT_DIR}/install/east-display-x.service" \
  "${ROOT_DIR}/install/configure-x-display.sh" \
  "${ROOT_DIR}/install/display.env.example" "${PACKAGE_DIR}/"
cp "${ROOT_DIR}/install/install.sh" "${PACKAGE_DIR}/install.sh"
rm -rf "${PACKAGE_DIR}/display_client/tests"
find "${PACKAGE_DIR}" -type d -name __pycache__ -prune -exec rm -rf {} +
find "${PACKAGE_DIR}" -type f \( -name '*.pyc' -o -name '.DS_Store' \) -delete

COMMIT=${GITHUB_SHA:-$(git -C "${ROOT_DIR}" rev-parse HEAD 2>/dev/null || echo unknown)}
BUILT_AT=${SOURCE_DATE_EPOCH:-$(date +%s)}
cat >"${PACKAGE_DIR}/RELEASE.json" <<EOF
{"version":"${VERSION}","git_commit":"${COMMIT}","architecture":"aarch64","python":"3.13","built_at_epoch":${BUILT_AT}}
EOF

if [[ ${SKIP_WHEELS} != true ]]; then
  poetry -C "${ROOT_DIR}" export --only main --without-hashes -f requirements.txt -o "${PACKAGE_DIR}/requirements.txt"
  python3 -m pip download \
    --requirement "${PACKAGE_DIR}/requirements.txt" \
    --dest "${PACKAGE_DIR}/wheelhouse" \
    --only-binary=:all:
else
  : >"${PACKAGE_DIR}/requirements.txt"
fi

ARCHIVE="${OUTPUT_DIR}/paws-display-${VERSION}-${TARGET_PLATFORM}.tar.gz"
if tar --version 2>/dev/null | grep -q GNU; then
  tar --sort=name --mtime="@${BUILT_AT}" --owner=0 --group=0 --numeric-owner \
    -C "${STAGING}" -czf "${ARCHIVE}" "paws-display-${VERSION}"
else
  COPYFILE_DISABLE=1 tar -C "${STAGING}" -czf "${ARCHIVE}" "paws-display-${VERSION}"
fi
sha256sum "${ARCHIVE}" >"${ARCHIVE}.sha256"
echo "${ARCHIVE}"
