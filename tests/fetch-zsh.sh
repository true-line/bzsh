#!/bin/sh
# Prints the path of the zsh source tree we port from: zsh 5.9 with Apple's patches.
# Usage: fetch-zsh.sh DIR   (downloads into DIR on first use)
set -eu
dir=$1
tag=zsh-118
commit=666e91a595af505ef61d5f9b87df7a014a4937c6
if [ ! -d "$dir/zsh/Test" ]; then
    git -c advice.detachedHead=false clone -q --depth 1 --branch "$tag" \
        https://github.com/apple-oss-distributions/zsh "$dir"
fi
if [ "$(git -C "$dir" rev-parse HEAD)" != "$commit" ]; then
    echo "fetch-zsh: $dir is not at $tag ($commit)" >&2
    exit 1
fi
echo "$dir/zsh"
