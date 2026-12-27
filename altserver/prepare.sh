#!/usr/bin/env bash
# Checks out AltServer-Linux and applies the iOS 26.4 signing fix.
# Usage: altserver/prepare.sh <empty or missing directory>
set -euo pipefail

dest="$1"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=versions.env
source "$here/versions.env"

if [ -e "$dest" ] && [ -n "$(ls -A "$dest")" ]; then
    echo "$dest is not empty" >&2
    exit 1
fi

git init -q "$dest"
cd "$dest"
git fetch -q --depth 1 https://github.com/NyaMisty/AltServer-Linux "$ALTSERVER_LINUX_COMMIT"
git -c advice.detachedHead=false checkout -q FETCH_HEAD
git submodule update --init --recursive --jobs 4

# Keep the AltServer-Windows source revision pinned by AltServer-Linux (1.5.0).
# Import only the ldid implementation from AltServer-Windows 1.7.4; the patch series
# below is authored against the pinned 1.5.0 source tree.
cd upstream_repo
git fetch -q --depth 1 https://github.com/rileytestut/AltServer-Windows "$ALTSERVER_WINDOWS_COMMIT"
git show FETCH_HEAD:ldid/ldid.cpp > ldid/ldid.cpp
git show FETCH_HEAD:ldid/ldid.hpp > ldid/ldid.hpp

echo "$LDID_CPP_SHA256  ldid/ldid.cpp" | sha256sum -c --quiet
echo "$LDID_HPP_SHA256  ldid/ldid.hpp" | sha256sum -c --quiet

for patch in "$here"/patches/upstream/*.patch; do
    echo "Applying upstream patch: $(basename "$patch")"
    git apply --ignore-whitespace --whitespace=nowarn "$patch"
done
cd ..

for patch in "$here"/patches/altserver-linux/*.patch; do
    git apply --whitespace=nowarn "$patch"
done

echo "AltServer-Linux with the iOS 26.4 signing fix is ready in $dest"
echo "Build it with: mkdir -p build && cd build && make -f ../Makefile"
