#!/usr/bin/env bash
# Build without signing credentials. The signing job receives only tmp/Suzu.tar.
set -euo pipefail
: "${VERSION:?Set VERSION to the four-part NV-Hardened version}"
root="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$root"
export PATH="$HOME/.cargo/bin:$PATH"
export CARGO_BUILD_JOBS=3
host="$(uname -m)"
case "$host" in
  arm64|x86_64) ;;
  *) echo "::error::Unsupported build architecture" >&2; exit 1 ;;
esac

echo "NV build step: check release version and toolchain"
python3 -I macos/scripts/verify_nv_bundle.py "$VERSION"
# Reject the Swift IRGen failure seen in Xcode 26.6 before compiling the
# application. A source-compatible toolchain must emit optimized IR for the
# method-reference form of a SwiftUI Binding<Bool> setter.
mkdir -p tmp
cat >tmp/BindingProbe.swift <<'SWIFT'
import SwiftUI

struct BindingProbe: View {
    @MainActor final class StateBox { var value = false }
    let box = StateBox()
    private func update(_ value: Bool) { box.value = value }
    var body: some View {
        Toggle("Probe", isOn: Binding(get: { box.value }, set: update))
    }
}
SWIFT
check_xcode() {
  local major
  major="$(xcodebuild -version 2>/dev/null | awk -F '[ .]' '/^Xcode / {print $2}')" || return 1
  [[ "$major" =~ ^[0-9]+$ && "$major" -ge 26 ]] || return 1
  xcrun --find actool >/dev/null || return 1
  xcrun --sdk macosx swiftc -swift-version 6 -parse-as-library -O -emit-ir \
    -target arm64-apple-macosx15.0 -o tmp/BindingProbe.ll tmp/BindingProbe.swift \
    2>tmp/BindingProbe.log && return 0
  head -n 6 tmp/BindingProbe.log >&2
  return 1
}
# Prefer the previous Swift compiler series on the 26 images. Both the native
# and cross build failed in IRGen with the preselected compiler on those images.
selected=false
for developer in /Applications/Xcode_26.3.app/Contents/Developer "${DEVELOPER_DIR:-}" \
                 /Applications/Xcode.app/Contents/Developer /Applications/Xcode_*.app/Contents/Developer; do
  [[ -d "$developer" ]] || continue
  export DEVELOPER_DIR="$developer"
  if check_xcode; then selected=true; break; fi
done
[[ "$selected" == true ]] || { echo "::error::No installed Xcode passed the SwiftUI IR check" >&2; exit 1; }

xcodebuild -version
xcrun swiftc -version
printf 'Build host %s, %s logical CPUs, %s bytes RAM\n' "$host" "$(sysctl -n hw.logicalcpu)" "$(sysctl -n hw.memsize)"
SDKROOT="$(xcrun --sdk macosx --show-sdk-path)"
export SDKROOT
if ! command -v ninja >/dev/null; then
  HOMEBREW_NO_AUTO_UPDATE=1 brew install ninja
fi
ninja --version
cmake --version
rustup --version
echo "NV build step: prepare Rust target and pinned input schema"
rustup target add aarch64-apple-darwin

# Native inference is in this checkout. The existing build rules pin TinyASR and
# check the downloaded dictionary against dicts.json. Fetch only the pinned schema.
deps="${IME_DEPS:-$root/ime-deps}"
mkdir -p "$deps" tmp
schema="$(cd "$deps" && pwd)/rime-suzu"
ref="$(tr -d '[:space:]' < android/trime/rime-suzu.ref)"
[[ "$ref" =~ ^[0-9a-f]{40}$ ]] || { echo "::error::Invalid rime-suzu reference" >&2; exit 1; }
git init -q "$schema"
git -C "$schema" fetch --depth=1 --no-tags https://github.com/1zumiii/rime-suzu.git "$ref"
test "$(git -C "$schema" rev-parse 'FETCH_HEAD^{commit}')" = "$ref"
export SUZU_RIME_SUZU_REF="$ref"
unset SUZU_ALLOW_UNPINNED_RIME_CONFIG

# Compile every target for the release architecture. On an Intel host we run
# tests from a separate native build and never execute or package the wrong slice.
build_macos() {
  local dir="$1" arch="$2" voice="$3" shared="$4"
  # CMake's Swift rules for this project normally add -wmo and compile the entire
  # SwiftUI settings app during the Ninja link step. Avoid parallel whole-module
  # IR generation on Xcode 26/27. Keep Release optimization, one primary file
  # per frontend invocation, and only one Swift link at a time across targets.
  local swift_flags="-O -no-whole-module-optimization -disable-batch-mode"
  echo "NV build step: configure $arch Release in $dir"
  echo "Swift Release flags $swift_flags"
  cmake -G Ninja -S macos -B "$dir" -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_OSX_ARCHITECTURES="$arch" -DCMAKE_OSX_DEPLOYMENT_TARGET=15.0 \
    -DCMAKE_OSX_SYSROOT="$SDKROOT" -DCMAKE_Swift_COMPILER="$(xcrun --find swiftc)" \
    -DCMAKE_Swift_COMPILER_TARGET="$arch-apple-macosx15.0" -DCMAKE_Swift_NUM_THREADS=1 \
    -DCMAKE_Swift_FLAGS_RELEASE:STRING="$swift_flags" \
    -DCMAKE_JOB_POOLS:STRING=release_link=1 -DCMAKE_JOB_POOL_LINK=release_link \
    -DSUZU_INPUT_CORE_TESTS=ON -DSUZU_MAC_FRONTEND_TESTS=ON -DSUZU_MAC_VOICE="$voice" \
    -DSUZU_RIME_CONFIG_DIR="$schema" -DSUZU_DICT_PACK_DIR=frost -DSUZU_MAC_SHARED_DATA_DIR="$shared"
  echo "NV build step: compile $arch Release in $dir"
  time cmake --build "$dir" --parallel 3
}

build=tmp/build-macos
build_macos "$build" arm64 ON ""
echo "NV build step: verify arm64 release bundle"
python3 -I macos/scripts/verify_nv_bundle.py "$VERSION" "$build/Suzu.app"
tests="$build"
if [[ "$host" == x86_64 ]]; then
  tests=tmp/build-macos-tests-x86_64
  # No tests use the speech service. Its arm64 binary is required in the release app above.
  build_macos "$tests" x86_64 OFF "$root/$build/Suzu.app/Contents/SharedSupport"
fi
echo "NV build step: run native $host tests"
test "$(lipo -archs "$tests/Suzu.app/Contents/MacOS/Suzu")" = "$host"
ctest --test-dir "$tests" -N > "$tests/test-list.txt"
for name in suzu_abi_smoke suzu_hollow_backend_test suzu_frontend_checks suzu_offline_http suzu_settings_check suzu_layout_check; do
  grep -F ": $name" "$tests/test-list.txt" >/dev/null || { echo "::error::Missing test $name" >&2; exit 1; }
done
ctest --test-dir "$tests" --output-on-failure --no-tests=error
echo "NV build step: verify and archive arm64 application"
# Keep file modes across upload-artifact. No certificates or test output go in the tar.
python3 -I macos/scripts/verify_nv_bundle.py "$VERSION" "$build/Suzu.app"
COPYFILE_DISABLE=1 tar -cf tmp/Suzu.tar -C "$build" Suzu.app
test -s tmp/Suzu.tar
