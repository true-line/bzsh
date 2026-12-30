#!/bin/sh
# Prints the folder with the Blood toolchain that workspace.blood pins, to put in PATH.
# Usage: fetch-blood.sh DIR   (downloads into DIR on first use)
# The checksums are here so that nobody can change what we build with. A new version needs new ones, and
# the one for macOS in Formula/bzsh.rb too.
set -eu
dir=$1
version=$(sed -n 's/.*toolchain: "\(.*\)".*/\1/p' "$(dirname "$0")/../workspace.blood")
case "$(uname -sm)" in
    "Darwin arm64") platform=macos-arm64 ;;
    "Linux x86_64") platform=linux-x86_64 ;;
    *) echo "fetch-blood: no checksum for $(uname -sm)" >&2; exit 1 ;;
esac
case "$version-$platform" in
    0.0.28-macos-arm64) want=67037f4b13d6e8eacfd9f320dac2a02f9f6fe393263bed06d02ba281db2d9ee1 ;;
    0.0.28-linux-x86_64) want=6722f48ec0407017595c0539682077132385607710f1657e3766884a6483365b ;;
    *) echo "fetch-blood: add the checksum of Blood $version for $platform to $0" >&2; exit 1 ;;
esac
home=$dir/$version
if [ ! -x "$home/blood" ]; then
    mkdir -p "$home"
    curl -fsSL --proto '=https' --retry 3 -o "$dir/blood.tar.gz" \
        "https://github.com/anomalyco/blood/releases/download/v$version/blood-$version-$platform.tar.gz"
    if command -v sha256sum >/dev/null; then sum="sha256sum"; else sum="shasum -a 256"; fi
    got=$($sum "$dir/blood.tar.gz" | cut -d ' ' -f 1)
    if [ "$got" != "$want" ]; then
        echo "fetch-blood: wrong checksum: $got" >&2
        exit 1
    fi
    tar -xzf "$dir/blood.tar.gz" -C "$home"
fi
(cd "$home" && pwd)
