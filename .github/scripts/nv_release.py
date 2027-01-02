"""Validate the NV release ref and publish one verified platform at a time."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

REPO = "atYuguo/suzu-ime"
BASE = "1f4a65036cf4caa416add5719673392e46b0182d"  # Suzu-ime-v4.2.0
CHANNEL = "NV-Hardened-v"
# Windows was published before the Swift 6.3 IRGen problem was isolated.
# Pin the first macOS build separately without moving the original tag.
PLATFORM_SOURCES = {
    ("macos", "4.2.0.2"): ("NV-Hardened-macos-v4.2.0.2", "835b07729b8247023478143fbd364b995ef51e63"),
}
INSTALLERS = {"windows": "suzu-windows-v{}-x64.exe", "macos": "suzu-macos-v{}.pkg"}


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def output(*cmd):
    return subprocess.check_output(cmd, text=True).strip()


def check_ref(platform, ref, version):
    require(re.fullmatch(r"(?:(?:0|[1-9][0-9]{0,4})\.){3}[1-9][0-9]{0,4}", version)
            and all(int(n) <= 65535 for n in version.split(".")), "Invalid desktop version")
    tag = CHANNEL + version
    allowed = {
        "windows": {f"refs/tags/{tag}"},
        "macos": {f"refs/heads/{tag}-macos", f"refs/heads/{tag}-macos-arm64"},
    }
    suffix = r"-windows-build[1-9][0-9]*" if platform == "windows" else r"-macos-build[1-9][0-9]*(?:-arm64|-xcode27)?"
    retry = re.fullmatch("refs/heads/" + re.escape(tag) + suffix, ref)
    require(ref in allowed[platform] or retry, "Trigger does not match installer version and platform")
    return tag


def check_build_changes(paths):
    # A toolchain repair may reuse the version only for unchanged client sources.
    allowed = {
        ".github/workflows/nv-windows.yml", ".github/scripts/build_nv.py",
        ".github/workflows/nv-macos.yml", "macos/scripts/build_nv_release.sh",
        ".github/scripts/nv_release.py", "tests/test_nv_release.py", "docs/NV-Hardened.md",
        "core/CMakeLists.txt", "core/voice/tinyasr/build.sh", "windows/Installer/build_nv_release.ps1",
        "windows/SuzuSettings.Tests/GalleryTests.cs", "windows/SuzuSettings.Tests/ReleaseNotesTests.cs",
    }
    require(set(paths) <= allowed, "Application source changed. Create a new release tag.")


def validate(platform, publishing):
    require(os.environ["GITHUB_REPOSITORY"] == REPO and os.environ["GITHUB_EVENT_NAME"] == "push",
            "Unexpected repository or trigger")
    version = Path("windows/Installer/version.txt").read_text().strip()
    ref = os.environ["GITHUB_REF"]
    tag = check_ref(platform, ref, version)
    require(f"project(SuzuInput VERSION {version} LANGUAGES C CXX OBJC Swift)"
            in Path("macos/CMakeLists.txt").read_text().splitlines(), "Mismatched Mac version")
    commit = output("git", "rev-parse", "HEAD")
    source = output("git", "rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}")
    if ref.startswith(f"refs/heads/{tag}-{platform}-build"):
        subprocess.run(["git", "merge-base", "--is-ancestor", source, commit], check=True)
        baseline = source
        if (platform, version) in PLATFORM_SOURCES:
            tag_name, baseline = PLATFORM_SOURCES[platform, version]
            require(output("git", "rev-parse", "--verify", f"refs/tags/{tag_name}^{{commit}}") == baseline,
                    "Unexpected platform source tag")
            subprocess.run(["git", "merge-base", "--is-ancestor", source, baseline], check=True)
            subprocess.run(["git", "merge-base", "--is-ancestor", baseline, commit], check=True)
        changes = output("git", "diff", "--no-renames", "--name-only", baseline, commit, "--")
        check_build_changes(changes.splitlines())
    else:
        require(commit == source, "Version tag does not match build")
    refs = [os.environ["GITHUB_SHA"], ref.replace("refs/heads/", "refs/remotes/origin/")]
    for name in refs:
        require(commit == output("git", "rev-parse", "--verify", name + "^{commit}"),
                f"Unexpected commit for {name}")
    subprocess.run(["git", "merge-base", "--is-ancestor", BASE, source], check=True)
    # The branch may advance while one platform is waiting for a runner.
    branch = "refs/remotes/origin/NV-Hardened"
    if publishing:
        require(version == os.environ["VERSION"], "Unexpected publication version")
        subprocess.run(["git", "merge-base", "--is-ancestor", commit, branch], check=True)
    else:
        require(commit == output("git", "rev-parse", branch), "Release must start at NV-Hardened tip")
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print(f"version={version}\ncommit={commit}", file=out)
    return tag, version, source, commit


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def artifacts(folder, platform, version):
    installer = folder / INSTALLERS[platform].format(version)
    sidecar = installer.with_suffix(installer.suffix + ".sha256")
    require(set(folder.iterdir()) == {installer, sidecar}
            and all(p.is_file() and not p.is_symlink() for p in (installer, sidecar)),
            "Expected exactly one installer and its checksum")
    with installer.open("rb") as stream:
        require(stream.read(2 if platform == "windows" else 4) ==
                (b"MZ" if platform == "windows" else b"xar!"), "Invalid installer format")
    checksum = digest(installer)
    require(sidecar.stat().st_size < 512 and sidecar.read_text().split() == [checksum, installer.name],
            "Installer checksum or filename mismatch")
    # For an already public release, upload the checksum first.
    return {sidecar: digest(sidecar), installer: checksum}


def missing_assets(release, files):
    published = {a["name"]: a for a in release["assets"]}
    missing = []
    for path, checksum in files.items():
        if path.name not in published:
            missing.append(path)
            continue
        asset = published[path.name]
        require(asset["state"] == "uploaded" and asset["size"] == path.stat().st_size
                and asset.get("digest") == "sha256:" + checksum, f"Refusing to replace {path.name}")
    return missing


def api(path, *args):
    return json.loads(output("gh", "api", f"repos/{REPO}/{path}", *args))


def publish(tag, version, commit, files, build=None, platform=None):
    require(api(f"commits/{tag}")["sha"] == commit, "Remote version tag changed")
    snapshot = PLATFORM_SOURCES.get((platform, version))
    if snapshot:
        tag_name, pinned = snapshot
        require(api(f"commits/{tag_name}")["sha"] == pinned, "Remote platform source tag changed")
    title = f"Suzu IME · NV-Hardened v{version}"
    notes = Path(".github/NV-RELEASE.md").read_text().strip()
    source = f"https://github.com/{REPO}/tree/{commit}"
    notes += f"\n\n[构建源码]({source})"
    releases = api("releases?per_page=100", "--paginate", "--slurp")
    matches = [r for page in releases for r in page if r["tag_name"] == tag]
    require(len(matches) <= 1, "Multiple releases for this version")
    release = matches[0] if matches else api(
        "releases", "--method", "POST", "-f", f"tag_name={tag}", "-f", f"target_commitish={commit}",
        "-f", f"name={title}", "-f", f"body={notes}", "-F", "draft=true", "-f", "make_latest=false")
    require(release["name"] == title and source in (release.get("body") or "")
            and not release["prerelease"], "Unexpected release identity")
    path = f'releases/{release["id"]}'
    for asset in missing_assets(release, files):
        subprocess.run(["gh", "release", "upload", tag, str(asset), "--repo", REPO], check=True)
    release = api(path)
    require(not missing_assets(release, files), "Incomplete upload")
    edits = []
    if build and build != commit:
        label = {"windows": "Windows", "macos": "macOS"}[platform]
        recipe = f"[{label} 构建配置](https://github.com/{REPO}/commit/{build})"
        if recipe not in release["body"]:
            body = release["body"].rstrip()
            if snapshot:
                body = body.replace(f"[构建源码]({source})", f"[Windows 源码]({source})")
                body += (f"\n\n[macOS 源码](https://github.com/{REPO}/tree/{pinned}) · {recipe}"
                         f" · `{tag_name}` 使用显式闭包，修复 Swift 编译器在生成设置界面时的崩溃。")
            else:
                body += f"\n\n{recipe} · 应用源码与版本标签一致。"
            edits.extend(["-f", "body=" + body])
    if release["draft"]:
        edits.extend(["-F", "draft=false"])
    if edits:
        release = api(path, "--method", "PATCH", "-f", "make_latest=false", *edits)
    require(release["tag_name"] == tag and not release["draft"] and not release["prerelease"]
            and not missing_assets(release, files), "Unable to verify published assets")
    print(release["html_url"])


if __name__ == "__main__":
    action, platform = sys.argv[1:]
    require(action in {"validate", "publish"} and platform in INSTALLERS, "Invalid operation")
    tag, version, source, commit = validate(platform, action == "publish")
    if action == "publish":
        publish(tag, version, source, artifacts(Path("tmp/installer"), platform, version), commit, platform)
