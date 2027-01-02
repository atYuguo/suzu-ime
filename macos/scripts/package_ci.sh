#!/usr/bin/env bash
# Use the macos-release environment's existing Hardened application certificate.
# Never run a binary from the build artifact on this runner.
set +x
set -euo pipefail
: "${VERSION:?Missing release version}"
: "${RUNNER_TEMP:?Missing temporary directory}"
: "${MACOS_P12_BASE64:?Missing macos-release identity}"
: "${MACOS_P12_PASSWORD:?Missing PKCS#12 password}"
: "${MACOS_SIGN_SHA1:?Missing signing certificate fingerprint}"
[[ "${RUNNER_ENVIRONMENT:-}" == github-hosted ]] || { echo "::error::Use an ephemeral GitHub-hosted runner" >&2; exit 1; }
p12="$MACOS_P12_BASE64"
p12_password="$MACOS_P12_PASSWORD"
fingerprint="$MACOS_SIGN_SHA1"
unset MACOS_P12_BASE64 MACOS_P12_PASSWORD MACOS_SIGN_SHA1
identity="$(printf '%s' "$fingerprint" | tr -d '[:space:]:' | tr '[:lower:]' '[:upper:]')"
unset fingerprint
[[ "$identity" =~ ^[A-F0-9]{40}$ ]] || { echo "::error::Invalid MACOS_SIGN_SHA1 format" >&2; exit 1; }

root="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$root"
export SUZU_BUILD_APP="$root/tmp/build-macos/Suzu.app"
export SUZU_OUT_DIR="$root/tmp/release-macos"
python3 -I macos/scripts/verify_nv_bundle.py "$VERSION" "$SUZU_BUILD_APP"
umask 077
work="$(mktemp -d "$RUNNER_TEMP/suzu-sign.XXXXXXXX")"
keychain="$work/signing.keychain-db"
cleanup() {
  if [[ -f "$keychain" ]]; then
    security delete-keychain "$keychain" >/dev/null 2>&1 || true
  fi
  rm -rf "$work"
}
trap cleanup EXIT
printf '%s' "$p12" | base64 -D > "$work/identity.p12"
unset p12
password="$(openssl rand -hex 32)"
security create-keychain -p "$password" "$keychain"
security unlock-keychain -p "$password" "$keychain"
security import "$work/identity.p12" -k "$keychain" -P "$p12_password" \
  -f pkcs12 -x -T /usr/bin/codesign >/dev/null
unset p12_password
rm -f "$work/identity.p12"
security set-key-partition-list -S apple-tool:,apple: -s -k "$password" "$keychain" >/dev/null
unset password

# A self-signed identity may be absent from the trusted-only (-v) list.
if ! security find-certificate -a -Z "$keychain" | grep -Fi "SHA-1 hash: $identity" >/dev/null ||
   ! security find-identity -p codesigning "$keychain" | grep -Fi "$identity" >/dev/null; then
  echo "::error::No matching code signing certificate and private key in the imported identity" >&2
  exit 1
fi
security list-keychains -d user -s "$keychain"
export SUZU_SIGN_IDENTITY="$identity" SUZU_SIGN_KEYCHAIN="$keychain"
umask 022
bash macos/scripts/package_release.sh --ci
cd "$SUZU_OUT_DIR"
pkg="suzu-macos-v$VERSION.pkg"
test -s "$pkg"
shasum -a 256 "$pkg" > "$pkg.sha256"
shasum -a 256 -c "$pkg.sha256"
