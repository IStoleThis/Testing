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

# ldid from AltServer-Windows 1.7.4, byte for byte
cd upstream_repo
git fetch -q --depth 1 https://github.com/rileytestut/AltServer-Windows "$ALTSERVER_WINDOWS_COMMIT"
# The submodule is pinned by AltServer-Linux to an older upstream commit. Check out
# the explicitly configured AltServer-Windows revision before applying patches;
# otherwise the patches target a different source tree than versions.env declares.
git -c advice.detachedHead=false checkout -q --detach FETCH_HEAD
git show FETCH_HEAD:ldid/ldid.cpp > ldid/ldid.cpp
git show FETCH_HEAD:ldid/ldid.hpp > ldid/ldid.hpp

# Apply the Linux path separator adjustment directly instead of relying on a
# fragile line-number/context patch (the upstream file has mixed line endings).
python3 - <<'PY'
from pathlib import Path

source = Path("AltSign/Signer.cpp")
text = source.read_text()
old = r'ldid::DiskFolder appBundle(app.path() + "\\");'
new = 'ldid::DiskFolder appBundle(app.path() + "/");'
count = text.count(old)
if count != 1:
    raise SystemExit(
        f"Expected exactly one Windows app-bundle path in {source}, found {count}"
    )
source.write_text(text.replace(old, new))
PY
echo "$LDID_CPP_SHA256  ldid/ldid.cpp" | sha256sum -c --quiet
echo "$LDID_HPP_SHA256  ldid/ldid.hpp" | sha256sum -c --quiet

for patch in "$here"/patches/upstream/*.patch; do
    git apply --whitespace=nowarn "$patch"
done
cd ..

for patch in "$here"/patches/altserver-linux/*.patch; do
    git apply --whitespace=nowarn "$patch"
done

echo "AltServer-Linux with the iOS 26.4 signing fix is ready in $dest"
echo "Build it with: mkdir -p build && cd build && make -f ../Makefile"
