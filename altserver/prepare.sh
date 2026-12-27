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

# AltServer 1.7.4 moved the two-factor headers into MakeTwoFactorCodeRequest,
# so update that function directly rather than applying the older 1.5.0 hunk.
auth = Path("AltSign/AppleAPI+Authentication.cpp")
auth_text = auth.read_text()
start = auth_text.find("web::http::http_request AppleAPI::MakeTwoFactorCodeRequest(")
end = auth_text.find("return request;", start)
if start < 0 or end < 0:
    raise SystemExit("Could not locate MakeTwoFactorCodeRequest in AppleAPI+Authentication.cpp")
end += len("return request;")
block = auth_text[start:end]
changes = {
    '{L"Accept", L"application/x-buddyml"},': '{L"Accept", L"text/x-xml-plist"},',
    '{L"User-Agent", L"Xcode"},': '{L"User-Agent", L"akd/1.0 CFNetwork/808.1.4 Darwin/16.7.0"},',
    '{L"X-Xcode-Version", L"11.2 (11B41)"},': '{L"X-Xcode-Version", L"27.0 (27A5218g)"},',
}
for old_header, new_header in changes.items():
    if block.count(old_header) != 1:
        raise SystemExit(f"Expected one {old_header!r} in MakeTwoFactorCodeRequest")
    block = block.replace(old_header, new_header)
anchor = '{L"X-Xcode-Version", L"27.0 (27A5218g)"},'
block = block.replace(anchor, anchor + chr(10) + chr(9) + chr(9) + '{L"Connection", L"close"},')
auth.write_text(auth_text[:start] + block + auth_text[end:])
PY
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
