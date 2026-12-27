#!/usr/bin/env bash
# 在发布任务中导入固定身份。只有一次性的 GitHub 托管机需要设置搜索列表。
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

# 自签证书可能不在 find-identity -v 的结果里，按指纹确认有对应的代码签名私钥。
if ! security find-certificate -a -Z "$keychain" | grep -Fi "SHA-1 hash: $identity" >/dev/null; then
  echo '::error::MACOS_SIGN_SHA1 与导入的 .p12 证书指纹不一致' >&2
  exit 1
fi
if ! security find-identity -p codesigning "$keychain" | grep -Fi "$identity" >/dev/null; then
  echo '::error::.p12 中找不到与该证书匹配的代码签名私钥' >&2
  exit 1
fi
if [[ "${RUNNER_ENVIRONMENT:-}" == github-hosted ]]; then
  # 部分运行器上单传 codesign --keychain 仍找不到未列在搜索列表中的身份。
  security list-keychains -d user -s "$keychain"
  if ! security find-identity -p codesigning | grep -Fi "$identity" >/dev/null; then
    echo '::error::运行器未能从临时钥匙串定位签名身份' >&2
    exit 1
  fi
fi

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
