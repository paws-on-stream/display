#!/usr/bin/env bash
set -Eeuo pipefail

REPOSITORY=${PAWS_DISPLAY_REPOSITORY:-paws-on-stream/display}
INSTALL_ROOT=${PAWS_DISPLAY_ROOT:-/opt/paws-on-stream}
CONFIG_ROOT=${PAWS_DISPLAY_CONFIG_ROOT:-/etc/paws-on-stream}
STATE_ROOT=${PAWS_DISPLAY_STATE_ROOT:-/var/lib/paws-on-stream}
SERVICE_NAME=${PAWS_DISPLAY_SERVICE:-east-display.service}
LEGACY_ROOT=/opt/paws_on_stream/display
ARTIFACT=
VERSION=
EXPECTED_SHA256=
NO_START=false
KEEP_RELEASES=3
INSTALL_TEMPORARY=

cleanup_install_temporary() {
  if [[ -n ${INSTALL_TEMPORARY} ]]; then
    rm -rf -- "${INSTALL_TEMPORARY}"
  fi
}

trap cleanup_install_temporary EXIT

usage() {
  cat <<EOF
Usage:
  $0 install --version VERSION [--artifact FILE] [--sha256 HASH] [--no-start]
  $0 rollback VERSION
  $0 status

Environment overrides: PAWS_DISPLAY_REPOSITORY, PAWS_DISPLAY_ROOT,
PAWS_DISPLAY_CONFIG_ROOT, PAWS_DISPLAY_STATE_ROOT, GITHUB_TOKEN.
EOF
}

die() { echo "error: $*" >&2; exit 1; }
require_root() { [[ ${EUID} -eq 0 ]] || die "run this installer as root"; }
run_as_pi() { runuser -u pi -- "$@"; }

download_release() {
  local destination=$1
  local filename="paws-display-${VERSION}-linux-aarch64.tar.gz"
  local base="https://github.com/${REPOSITORY}/releases/download/v${VERSION}"
  local headers=()
  if [[ -n ${GITHUB_TOKEN:-} ]]; then
    headers=(-H "Authorization: Bearer ${GITHUB_TOKEN}")
  fi
  curl --fail --location --proto '=https' --tlsv1.2 "${headers[@]}" \
    "${base}/${filename}" -o "${destination}"
  if [[ -z ${EXPECTED_SHA256} ]]; then
    curl --fail --location --proto '=https' --tlsv1.2 "${headers[@]}" \
      "${base}/${filename}.sha256" -o "${destination}.sha256"
    EXPECTED_SHA256=$(awk '{print $1}' "${destination}.sha256")
  fi
}

verify_artifact() {
  local actual
  actual=$(sha256sum "${ARTIFACT}" | awk '{print $1}')
  [[ ${EXPECTED_SHA256} =~ ^[0-9a-fA-F]{64}$ ]] || die "missing or invalid SHA-256"
  [[ ${actual,,} == "${EXPECTED_SHA256,,}" ]] || die "artifact checksum mismatch"
}

prepare_host() {
  [[ $(dpkg --print-architecture) == arm64 ]] || die "only Debian arm64 is supported"
  id pi >/dev/null 2>&1 || die "user pi does not exist"
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates curl fonts-dejavu-core libdrm2 libegl1 libgbm1 libgl1 \
    libudev1 python3 python3-venv x11-xserver-utils xserver-xorg-core \
    xserver-xorg-input-libinput xserver-xorg-video-all
  install -d -o root -g root -m 0755 "${INSTALL_ROOT}/releases" "${CONFIG_ROOT}"
  install -d -o pi -g pi -m 0750 "${STATE_ROOT}" \
    "${STATE_ROOT}/media-cache" "${STATE_ROOT}/theme-cache"
  install -o root -g root -m 0755 "${BASH_SOURCE[0]}" \
    /usr/local/sbin/paws-display-install
}

migrate_legacy_state() {
  if [[ ! -e ${CONFIG_ROOT}/display.env && -f ${LEGACY_ROOT}/.env ]]; then
    install -o root -g pi -m 0640 "${LEGACY_ROOT}/.env" "${CONFIG_ROOT}/display.env"
  fi
  if [[ ! -e ${STATE_ROOT}/messages.db && -f ${LEGACY_ROOT}/messages_cache.db ]]; then
    install -o pi -g pi -m 0640 "${LEGACY_ROOT}/messages_cache.db" "${STATE_ROOT}/messages.db"
  fi
  if [[ -d ${LEGACY_ROOT}/media-cache ]]; then
    cp -an "${LEGACY_ROOT}/media-cache/." "${STATE_ROOT}/media-cache/"
    chown -R pi:pi "${STATE_ROOT}/media-cache"
  fi
}

ensure_config() {
  local release_dir=$1
  if [[ ! -e ${CONFIG_ROOT}/display.env ]]; then
    install -o root -g pi -m 0640 "${release_dir}/display.env.example" "${CONFIG_ROOT}/display.env"
    echo "Created ${CONFIG_ROOT}/display.env; configure API tokens before starting."
    NO_START=true
  fi
  set_config CACHE_DB_PATH "${STATE_ROOT}/messages.db"
  set_config MEDIA_CACHE_DIR "${STATE_ROOT}/media-cache"
  set_config THEME_DIR "${INSTALL_ROOT}/current/display_client/assets/themes"
  set_config THEME_CACHE_DIR "${STATE_ROOT}/theme-cache"
  grep -qE '^RENDER_FPS=' "${CONFIG_ROOT}/display.env" || \
    echo 'RENDER_FPS=50' >>"${CONFIG_ROOT}/display.env"
}

set_config() {
  local key=$1 value=$2 temporary
  temporary=$(mktemp)
  awk -v key="${key}" -v value="${value}" '
    BEGIN { written = 0 }
    $0 ~ "^" key "=" {
      if (!written) print key "=" value
      written = 1
      next
    }
    { print }
    END { if (!written) print key "=" value }
  ' "${CONFIG_ROOT}/display.env" >"${temporary}"
  install -o root -g pi -m 0640 "${temporary}" "${CONFIG_ROOT}/display.env"
  rm -f "${temporary}"
}

install_release() {
  require_root
  [[ -n ${VERSION} ]] || die "--version is required"
  [[ ${VERSION} =~ ^[0-9A-Za-z][0-9A-Za-z._-]{0,63}$ ]] || die "invalid version"
  prepare_host
  INSTALL_TEMPORARY=$(mktemp -d)
  local temporary=${INSTALL_TEMPORARY}
  if [[ -z ${ARTIFACT} ]]; then
    ARTIFACT="${temporary}/release.tar.gz"
    download_release "${ARTIFACT}"
  else
    ARTIFACT=$(readlink -f "${ARTIFACT}")
    if [[ -z ${EXPECTED_SHA256} && -f ${ARTIFACT}.sha256 ]]; then
      EXPECTED_SHA256=$(awk '{print $1}' "${ARTIFACT}.sha256")
    fi
  fi
  [[ -f ${ARTIFACT} ]] || die "artifact not found: ${ARTIFACT}"
  verify_artifact
  tar -xzf "${ARTIFACT}" -C "${temporary}"
  local source_dir="${temporary}/paws-display-${VERSION}"
  [[ -f ${source_dir}/RELEASE.json && -f ${source_dir}/requirements.txt ]] || die "invalid release layout"
  grep -q '"version":"'"${VERSION}"'"' "${source_dir}/RELEASE.json" || die "release version mismatch"

  local final_dir="${INSTALL_ROOT}/releases/${VERSION}"
  local release_dir="${INSTALL_ROOT}/releases/.${VERSION}.installing"
  [[ ! -e ${final_dir} ]] || die "release already installed: ${VERSION}"
  rm -rf "${release_dir}"
  mv "${source_dir}" "${release_dir}"
  python3 -m venv "${release_dir}/.venv"
  "${release_dir}/.venv/bin/pip" install --no-index \
    --find-links "${release_dir}/wheelhouse" -r "${release_dir}/requirements.txt"
  run_as_pi env "PYTHONPATH=${release_dir}" "${release_dir}/.venv/bin/python" -c \
    'import display_client.main; from PIL import Image; print("release import ok")' \
    2>/dev/null || {
      rm -rf "${release_dir}"
      die "release import check failed"
    }
  mv "${release_dir}" "${final_dir}"
  release_dir=${final_dir}

  migrate_legacy_state
  ensure_config "${release_dir}"
  install -o root -g root -m 0644 "${release_dir}/east-display.service" "/etc/systemd/system/${SERVICE_NAME}"
  install -o root -g root -m 0644 "${release_dir}/east-display-x.service" \
    /etc/systemd/system/east-display-x.service
  install -d -o root -g root -m 0755 /usr/local/lib/paws-on-stream
  install -o root -g root -m 0755 "${release_dir}/configure-x-display.sh" \
    /usr/local/lib/paws-on-stream/configure-x-display
  systemctl daemon-reload

  local previous=
  previous=$(readlink -f "${INSTALL_ROOT}/current" 2>/dev/null || true)
  ln -s "releases/${VERSION}" "${INSTALL_ROOT}/.current-${VERSION}"
  mv -Tf "${INSTALL_ROOT}/.current-${VERSION}" "${INSTALL_ROOT}/current"

  if [[ ${NO_START} == false ]]; then
    systemctl enable "${SERVICE_NAME}"
    systemctl enable east-display-x.service
    if ! systemctl restart "${SERVICE_NAME}" || ! wait_ready; then
      systemctl stop "${SERVICE_NAME}" || true
      if [[ -n ${previous} && -d ${previous} ]]; then
        ln -s "${previous}" "${INSTALL_ROOT}/.current-rollback"
        mv -Tf "${INSTALL_ROOT}/.current-rollback" "${INSTALL_ROOT}/current"
        systemctl restart "${SERVICE_NAME}" || true
      fi
      die "release failed readiness check; previous release restored"
    fi
  fi
  prune_releases
  echo "Installed paws-display ${VERSION}"
}

wait_ready() {
  local port regie_enabled
  regie_enabled=$(sed -nE 's/^REGIE_API_ENABLED=(.*)$/\1/p' "${CONFIG_ROOT}/display.env" | tail -1)
  if [[ ${regie_enabled,,} == false ]]; then
    sleep 3
    systemctl is-active --quiet "${SERVICE_NAME}"
    return
  fi
  port=$(sed -nE 's/^REGIE_API_PORT=([0-9]+)$/\1/p' "${CONFIG_ROOT}/display.env" | tail -1)
  port=${port:-8765}
  for _ in {1..20}; do
    curl --silent --fail "http://127.0.0.1:${port}/readiness" >/dev/null && return 0
    sleep 1
  done
  return 1
}

rollback_release() {
  require_root
  local target=$1
  [[ ${target} =~ ^[0-9A-Za-z][0-9A-Za-z._-]{0,63}$ ]] || die "invalid version"
  [[ -d ${INSTALL_ROOT}/releases/${target} ]] || die "release is not installed: ${target}"
  ln -s "releases/${target}" "${INSTALL_ROOT}/.current-${target}"
  mv -Tf "${INSTALL_ROOT}/.current-${target}" "${INSTALL_ROOT}/current"
  systemctl restart "${SERVICE_NAME}"
  wait_ready || die "rollback target did not become ready"
  echo "Rolled back to ${target}"
}

prune_releases() {
  local current
  current=$(readlink -f "${INSTALL_ROOT}/current" 2>/dev/null || true)
  mapfile -t releases < <(find "${INSTALL_ROOT}/releases" -mindepth 1 -maxdepth 1 -type d -printf '%T@ %p\n' | sort -rn | cut -d' ' -f2-)
  for ((index=KEEP_RELEASES; index<${#releases[@]}; index++)); do
    [[ ${releases[index]} == "${current}" ]] || rm -rf "${releases[index]}"
  done
}

show_status() {
  echo "Current release: $(readlink -f "${INSTALL_ROOT}/current" 2>/dev/null || echo none)"
  systemctl status "${SERVICE_NAME}" --no-pager || true
}

COMMAND=${1:-}
shift || true
case ${COMMAND} in
  install)
    while (($#)); do
      case $1 in
        --version) VERSION=${2:-}; shift 2 ;;
        --artifact) ARTIFACT=${2:-}; shift 2 ;;
        --sha256) EXPECTED_SHA256=${2:-}; shift 2 ;;
        --no-start) NO_START=true; shift ;;
        --keep-releases) KEEP_RELEASES=${2:-3}; shift 2 ;;
        *) die "unknown option: $1" ;;
      esac
    done
    install_release
    ;;
  rollback) [[ $# -eq 1 ]] || die "rollback requires VERSION"; rollback_release "$1" ;;
  status) show_status ;;
  *) usage; exit 2 ;;
esac
