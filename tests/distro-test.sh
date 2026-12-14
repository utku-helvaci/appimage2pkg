#!/bin/bash
# Check appimage2pkg on Ubuntu and Fedora, in Docker containers:
#   tests/distro-test.sh path/to/App.AppImage [ubuntu|fedora|all]
# On each, it installs appimage2pkg with make, installs the AppImage as a
# native package and checks it, then builds the PPA or Copr upload and
# rebuilds it the way Launchpad or Copr would. On Ubuntu it also loads the
# Nautilus extension with the real Nautilus bindings.
set -euo pipefail

appimage=$(realpath "${1:?usage: $0 APPIMAGE [ubuntu|fedora|all]}")
which=${2:-all}
repo=$(cd "$(dirname "$0")/.." && pwd)

common='
set -euo pipefail
A=/appimages/'"$(basename "$appimage")"'
unchanged() {  # unchanged FILE DESCRIPTION: fail unless FILE is the AppImage, byte for byte
    if [ "$(sha256sum < "$1")" = "$(sha256sum < "$A")" ]; then echo "$2: unchanged"; else echo "$2: CHANGED"; exit 1; fi
}
cp -r /src /build && cd /build && make install PREFIX=/usr >/dev/null
. /etc/os-release; echo "=== $PRETTY_NAME"
appimage2pkg --menu-json | python3 -c "import json,sys; m = json.load(sys.stdin)
print(m[\"title\"]); [print(\"   \", a[\"label\"]) for a in m[\"primary\"]]
print(m[\"others_label\"]); [print(\"   \", a[\"label\"]) for a in m[\"others\"]]"
echo "=== install it as a native package"
appimage2pkg --noconfirm -i "$A" 2>&1 | grep -E "^(==>|  ->)"
unchanged /opt/appimages/*.AppImage "installed AppImage"
app=$(basename /opt/appimages/*.AppImage .AppImage)
"/usr/bin/$app" --appimage-version  # through the /usr/bin symlink
'

ubuntu='
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq >/dev/null
apt-get install -y -qq python3 squashfs-tools sudo make dpkg-dev debhelper python3-nautilus >/dev/null 2>&1
'"$common"'
echo "=== PPA source package, rebuilt like Launchpad"
appimage2pkg --noconfirm --ppa --series noble --maintainer "Test <test@example.com>" -o /out "$A" 2>&1 | grep -E "^(==>|  ->)"
cd /tmp && dpkg-source -x /out/*-ppa/*.dsc lp >/dev/null 2>&1 && cd lp
dpkg-buildpackage -b -us -uc >/tmp/build.log 2>&1 || { tail -30 /tmp/build.log; exit 1; }
dpkg-deb --fsys-tarfile /tmp/*.deb | tar -x -C /tmp ./opt
unchanged /tmp/opt/appimages/*.AppImage "AppImage in the Launchpad-style build"
echo "=== Nautilus extension"
python3 - <<"PY"
import importlib.util
from gi.repository import Gio
spec = importlib.util.spec_from_file_location("ext", "/usr/share/nautilus-python/extensions/appimage2pkg.py")
ext = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ext)
class File:
    def __init__(self, path, mime): self.path, self.mime = path, mime
    def get_location(self): return Gio.File.new_for_path(self.path)
    def get_uri_scheme(self): return "file"
    def get_mime_type(self): return self.mime
def show(item, depth=0):
    print("  " * depth + item.get_property("label"))
    menu = item.get_property("menu")
    for child in menu.get_items() if menu else []:
        show(child, depth + 1)
provider = ext.AppImage2PkgMenu()
for item in provider.get_file_items([File("/x/App.AppImage", "application/vnd.appimage")]):
    show(item)
assert provider.get_file_items([File("/x/a.txt", "text/plain")]) == []
PY
'

fedora='
dnf install -y -q python3 squashfs-tools make rpm-build sudo findutils cpio python3-rpm >/dev/null 2>&1
'"$common"'
echo "=== Copr source RPM, rebuilt like Copr"
appimage2pkg --noconfirm --copr --maintainer "Test <test@example.com>" -o /out "$A" 2>&1 | grep -E "^(==>|  ->)"
rpmbuild --rebuild --quiet /out/*-copr/*.src.rpm
mkdir /x && cd /x && rpm2cpio ~/rpmbuild/RPMS/*/*.rpm | cpio -idm --quiet
unchanged /x/opt/appimages/*.AppImage "AppImage in the Copr-style build"
echo "build-id links: $(rpm -qpl ~/rpmbuild/RPMS/*/*.rpm | grep -c build-id || true)"
echo "=== RPM sorts the versions appimage2pkg makes"
python3 - <<"PY"
import rpm
versions = ["1.2.3~alpha", "1.2.3~beta.4", "1.2.3~rc1", "1.2.3", "1.2.3.1", "1.2.4"]
for a, b in zip(versions, versions[1:]):
    assert rpm.labelCompare(("0", a, "1"), ("0", b, "1")) == -1, (a, b)
print("ok")
PY
'

run() {
    docker run --rm -v "$repo:/src:ro" -v "$(dirname "$appimage"):/appimages:ro" "$1" bash -c "$2"
}
case $which in
    ubuntu) run ubuntu:24.04 "$ubuntu" ;;
    fedora) run fedora:42 "$fedora" ;;
    all) run ubuntu:24.04 "$ubuntu" && run fedora:42 "$fedora" ;;
    *) echo "unknown distro: $which" >&2; exit 2 ;;
esac
