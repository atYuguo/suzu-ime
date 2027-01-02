"""Validate the ARM64 bundle both before it leaves the build job and after signing.

The packaging job handles artifacts as data. It never starts a program from the app.
"""

import argparse
import os
from pathlib import Path
import plistlib
import re
import subprocess


def require(condition, detail):
    if not condition:
        raise SystemExit(f"::error::{detail}")


def version_numbers(version):
    require(re.fullmatch(r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}\.[1-9][0-9]{0,4}", version),
            "Expected a four-part NV-Hardened release version")
    major, minor, patch, revision = map(int, version.split("."))
    require(max(major, minor, patch, revision) <= 65535, "Version component out of range")
    cmake = (Path(__file__).parents[1] / "CMakeLists.txt").read_text(encoding="utf-8")
    require(f"project(SuzuInput VERSION {version} LANGUAGES " in cmake, "VERSION differs from macos/CMakeLists.txt")
    if os.environ.get("GITHUB_REF_TYPE") == "tag":
        require(os.environ.get("GITHUB_REF_NAME") == f"NV-Hardened-v{version}", "Unexpected release tag")
    return {
        "CFBundleShortVersionString": f"{major}.{minor}.{patch}",
        "CFBundleVersion": f"{major}.{minor}.{patch * 65536 + revision}",
        "SuzuReleaseVersion": version,
    }


def check_signature(path, identifier):
    identity = os.environ.get("SUZU_SIGN_IDENTITY", "")
    require(re.fullmatch("[A-Fa-f0-9]{40}", identity), "Missing expected certificate fingerprint")
    requirement = f'certificate leaf = H"{identity}"'
    if identifier:
        requirement = f'identifier "{identifier}" and {requirement}'
    # Do not print the requirement or the signing identity in the build log.
    result = subprocess.run(["/usr/bin/codesign", "--verify", "--strict", "-R=" + requirement, str(path)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    require(result.returncode == 0, f"Unexpected signing certificate or identifier for {path.name}")


def verify_bundle(app, version, signed):
    require(app.name == "Suzu.app" and app.is_dir() and not app.is_symlink(), "Missing Suzu.app")
    helpers = app / "Contents/Helpers"
    settings = helpers / "SuzuSettings.app"
    keeper = settings / "Contents/XPCServices/izumiii.suzu.password-keeper.xpc"
    bundles = {
        app: ("Suzu", "izumiii.suzu.inputmethod.Suzu"),
        settings: ("SuzuSettings", "izumiii.suzu.settings"),
        helpers / "SuzuSettingsLauncher.app": ("SuzuSettingsLauncher", "izumiii.suzu.settings.launcher"),
        helpers / "SuzuUpdater.app": ("SuzuUpdater", "izumiii.suzu.settings.updater"),
        keeper: ("PasswordKeeper", "izumiii.suzu.password-keeper"),
    }
    files = {
        helpers / "suzu-input-source": "izumiii.suzu.input-source",
        helpers / "suzu-voice": "izumiii.suzu.voice",
        app / "Contents/Frameworks/libsuzu_input_core.dylib": None,
    }
    executables = set()
    bundle_ids = {}
    for bundle, (binary, identifier) in bundles.items():
        with (bundle / "Contents/Info.plist").open("rb") as handle:
            info = plistlib.load(handle)
        expected = {"CFBundleExecutable": binary, "CFBundleIdentifier": identifier, "LSMinimumSystemVersion": "15.0"}
        if bundle != keeper:
            expected.update(version)
        else:
            # The immutable password keeper has an independent bundle version and designated requirement.
            expected.update(CFBundleVersion="1", CFBundleShortVersionString="1")
        for key, value in expected.items():
            require(info.get(key) == value, f"Incorrect {key} in {bundle.name}")
        if bundle == app:
            frontend = info.get("SuzuFrontendHash", "")
            require(re.fullmatch(r"[0-9a-f]{12}", frontend), "Invalid frontend build ID")
            require(re.fullmatch(r"c[0-9a-f]{16}", info.get("SuzuCoreToken", "")), "Invalid core build ID")
            files[app / f"Contents/Frameworks/SuzuFrontend_{frontend}.dylib"] = None
        executables.add(bundle / "Contents/MacOS" / binary)
        bundle_ids[bundle] = identifier

    # Only these Mach-O files belong in the current layout. Reject missing, extra or linked code.
    expected_code = executables | set(files)
    magics = {bytes.fromhex(h) for h in ("cffaedfe", "feedfacf", "cefaedfe", "feedface",
                                        "cafebabe", "bebafeca", "cafebabf", "bfbafeca")}
    actual_code = set()
    for path in app.rglob("*"):
        require(not path.is_symlink(), "Symbolic links are not permitted in the release bundle")
        if path.is_dir():
            if path.suffix in {".app", ".xpc", ".framework", ".appex"}:
                require(path in bundles, "Unexpected nested bundle")
            continue
        require(path.is_file(), "Unexpected special file in the release bundle")
        with path.open("rb") as handle:
            if handle.read(4) in magics:
                actual_code.add(path)
    require(actual_code == expected_code, "Incomplete or unexpected Mach-O code in the app")
    for path in sorted(expected_code):
        if path.suffix != ".dylib":
            require(os.access(path, os.X_OK), f"Missing executable bit on {path.name}")
        arch = subprocess.check_output(["/usr/bin/lipo", "-archs", str(path)], text=True).strip()
        require(arch == "arm64", f"Expected arm64 for {path.name}")
    source = Path(__file__).parents[1] / "PasswordKeeper"
    require((keeper / "Contents/Info.plist").read_bytes() == (source / "Info.plist").read_bytes(),
            "Unexpected password keeper configuration")
    if not signed:
        require((keeper / "Contents/MacOS/PasswordKeeper").read_bytes() == (source / "PasswordKeeper").read_bytes(),
                "Unexpected password keeper binary")

    shared = app / "Contents/SharedSupport"
    for name in ("rime_ice.schema.yaml", "rime_ice.dict.yaml", "dict_pack.lock"):
        require((shared / name).stat().st_size > 0, f"Missing {name}")
    require(any((shared / "cn_dicts").glob("*.yaml")), "Missing bundled dictionary")
    if signed:
        for path, identifier in {**files, **bundle_ids}.items():
            check_signature(path, identifier)
        subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app)], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("version")
    parser.add_argument("app", type=Path, nargs="?")
    parser.add_argument("--signed", action="store_true")
    args = parser.parse_args()
    versions = version_numbers(args.version)
    require(args.app is not None or not args.signed, "--signed requires a bundle")
    if args.app is not None:
        verify_bundle(args.app, versions, args.signed)
        print(f"Verified NV-Hardened {args.version} arm64 bundle" + (" and pinned signatures" if args.signed else ""))
