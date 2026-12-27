#!/usr/bin/env bash
# 只在独立的发布任务中导入固定身份。不要替换本机的钥匙串搜索列表或修改信任设置。
set -euo pipefail

: "${MACOS_P12_BASE64:?缺少 MACOS_P12_BASE64}"
: "${MACOS_P12_PASSWORD:?缺少 MACOS_P12_PASSWORD}"
: "${MACOS_SIGN_SHA1:?缺少 MACOS_SIGN_SHA1}"
identity="$(printf '%s' "$MACOS_SIGN_SHA1" | tr -d '[:space:]:')"
if [[ ! "$identity" =~ ^[A-Fa-f0-9]{40}$ ]]; then
  echo 'MACOS_SIGN_SHA1 必须是 40 位十六进制证书指纹' >&2
  exit 1
fi

script_dir="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d "${RUNNER_TEMP:?}/suzu-sign.XXXXXXXX")"
keychain="$work/signing.keychain-db"
cleanup() {
  if [[ -f "$keychain" ]]; then
    security delete-keychain "$keychain"
  fi
  rm -rf "$work"
}
trap cleanup EXIT

printf '%s' "$MACOS_P12_BASE64" | base64 -D > "$work/identity.p12"
unset MACOS_P12_BASE64
password="$(openssl rand -hex 32)"
security create-keychain -p "$password" "$keychain"
security unlock-keychain -p "$password" "$keychain"
security import "$work/identity.p12" -k "$keychain" -P "$MACOS_P12_PASSWORD" \
  -f pkcs12 -x -T /usr/bin/codesign
unset MACOS_P12_PASSWORD
rm -f "$work/identity.p12"
security set-key-partition-list -S apple-tool:,apple: -s -k "$password" "$keychain" >/dev/null
unset password

export SUZU_SIGN_IDENTITY="$identity" SUZU_SIGN_KEYCHAIN="$keychain"
export SUZU_OUT_DIR="${SUZU_OUT_DIR:-$script_dir/../../tmp/release-macos}"
bash "$script_dir/package_release.sh" --local

# 自签证书没有 Apple Team ID，必须核对真实签名证书和输入法的代码标识。
app="$SUZU_OUT_DIR/payload/Suzu.app"
requirement="certificate leaf = H\"$identity\""
codesign --verify --strict -R="identifier \"izumiii.suzu.inputmethod.Suzu\" and $requirement" "$app"
for item in "$app"/Contents/Frameworks/*.dylib "$app"/Contents/Helpers/*; do
  codesign --verify --strict -R="$requirement" "$item"
done
codesign -dr- "$app"
