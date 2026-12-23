"""Offline first-run behavior shared with the desktop editions."""
from backend import verify
from gallery_library import Library
from theme_store import parse, read_file, read_theme


def install_default(data, themes):
    marker = data / ".default-theme-pending"
    active = data / "appearance.json"
    # An existing Rime deployment or classic theme belongs to an upgrading user.
    if active.exists() or (data / "theme.json").exists() or (data / "palettes").exists():
        marker.unlink(missing_ok=True)
        return
    if not marker.exists() and (data / "installation.yaml").exists():
        return
    catalog = parse(read_file(themes / "cream-studio.json", 64 * 1024))
    if catalog["id"] != "cream-studio" or not catalog["signature"]:
        raise ValueError("内置外观条目无效")
    package = themes / "cream-studio.zip"
    verify(package, catalog["package"]["size"], catalog["package"]["sha256"])
    theme = read_theme(package, expected=catalog["packageDigest"], signature=catalog["signature"])
    library = Library(data)
    if not any(e.digest == theme.digest for e in library.entries()):
        library.install(theme, "奶油画室", "内置", gallery_id=catalog["id"], version=catalog["version"])
    if not active.exists():
        theme.apply(data)
    marker.unlink(missing_ok=True)
