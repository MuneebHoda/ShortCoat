#!/usr/bin/env bash
# Install only checksum-pinned upstream archives into the supplied temporary directory.
set -euo pipefail
if [ "$#" -ne 1 ]; then
  echo 'Usage: scripts/install_ci_tools.sh TEMP_DIRECTORY' >&2
  exit 2
fi
case "$(uname -s)/$(uname -m)" in
  Linux/x86_64)
    gitleaks_archive=gitleaks_8.30.1_linux_x64.tar.gz
    gitleaks_sha=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
    actionlint_archive=actionlint_1.7.12_linux_amd64.tar.gz
    actionlint_sha=8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8
    ;;
  Darwin/arm64)
    gitleaks_archive=gitleaks_8.30.1_darwin_arm64.tar.gz
    gitleaks_sha=b40ab0ae55c505963e365f271a8d3846efbc170aa17f2607f13df610a9aeb6a5
    actionlint_archive=actionlint_1.7.12_darwin_arm64.tar.gz
    actionlint_sha=aba9ced2dee8d27fecca3dc7feb1a7f9a52caefa1eb46f3271ea66b6e0e6953f
    ;;
  *) echo 'Unsupported CI tool platform (Linux x86_64 or macOS arm64 required)' >&2; exit 2 ;;
esac
mkdir -p "$1"
install_archive() {
  local url=$1 archive=$2 digest=$3 executable=$4 destination=$5
  curl --proto '=https' --tlsv1.2 --fail --location --silent --show-error \
    --max-time 120 "$url" --output "$destination/$archive"
  (cd "$destination" && printf '%s  %s\n' "$digest" "$archive" | shasum -a 256 --check)
  tar -xzf "$destination/$archive" -C "$destination" "$executable"
}
install_archive "https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/$gitleaks_archive" \
  "$gitleaks_archive" "$gitleaks_sha" gitleaks "$1"
install_archive "https://github.com/rhysd/actionlint/releases/download/v1.7.12/$actionlint_archive" \
  "$actionlint_archive" "$actionlint_sha" actionlint "$1"
