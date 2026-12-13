"""Tests for appimage2pkgbuild. Run them with `make check`.

The AppImages here are synthetic: a minimal ELF header carrying the AppImage
magic, followed by a squashfs image built with mksquashfs. appimage2pkgbuild
never executes an AppImage, so no real runtime is needed.
"""

import importlib.machinery
import importlib.util
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
_loader = importlib.machinery.SourceFileLoader('a2p', str(ROOT / 'appimage2pkgbuild'))
a2p = importlib.util.module_from_spec(importlib.util.spec_from_loader('a2p', _loader))
sys.modules['a2p'] = a2p  # dataclasses look the module up while it is being executed
_loader.exec_module(a2p)

PNG_HEADER = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'
SVG = b'<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"/>\n'


def png(size: int) -> bytes:
    """Enough of a PNG for the header check: signature, IHDR width and height."""
    return PNG_HEADER + struct.pack('>II', size, size) + b'\x08\x06\x00\x00\x00' + bytes(16)


def elf_stub(machine: int = 0x3E) -> bytes:
    """A 64-bit ELF header with type 2 AppImage magic and a single null section header."""
    header = bytearray(64)
    header[0:7] = b'\x7fELF\x02\x01\x01'
    header[8:11] = b'AI\x02'
    struct.pack_into('<HHI', header, 0x10, 2, machine, 1)                # type, machine, version
    struct.pack_into('<QQQ', header, 0x18, 0, 0, 64)                     # entry, phoff, shoff
    struct.pack_into('<IHHHHHH', header, 0x30, 0, 64, 56, 0, 64, 1, 0)  # ..., shnum=1, shstrndx=0
    return bytes(header) + bytes(64)


def make_appimage(directory: Path, name: str, files: dict) -> Path:
    """files maps paths inside the AppImage to bytes, or to ('link', target) for symlinks."""
    appdir = directory / f'{name}.AppDir'
    for path, content in files.items():
        target = appdir / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, tuple):
            os.symlink(content[1], target)
        else:
            target.write_bytes(content)
    image = directory / f'{name}.squashfs'
    subprocess.run(['mksquashfs', str(appdir), str(image), '-noappend', '-quiet', '-all-root',
                    '-no-progress'], check=True, stdout=subprocess.DEVNULL)
    appimage = directory / name
    appimage.write_bytes(elf_stub() + image.read_bytes())
    appimage.chmod(0o755)
    return appimage


def package_for(appimage: Path, *args: str):
    opts = a2p.parse_args([*args, str(appimage)])
    elf = a2p.read_elf(appimage)
    with tempfile.TemporaryDirectory() as tmp:
        return a2p.collect_metadata(appimage, elf, a2p.Payload(appimage, elf, Path(tmp)), opts)


def vercmp(a: str, b: str) -> int:
    return int(subprocess.run(['vercmp', a, b], capture_output=True, text=True, check=True).stdout)


class SyntheticAppImageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_electron_style_appimage(self):
        desktop = (b'[Desktop Entry]\nName=Chat App\nExec=AppRun --no-sandbox %U\nTryExec=AppRun\n'
                   b'Icon=chatapp\nType=Application\nDBusActivatable=true\nX-AppImage-Version=2.4.1\n'
                   b'Actions=new;\n\n[Desktop Action new]\nName=New window\nExec=AppRun --new-window\n')
        appimage = make_appimage(self.tmp, 'Chat_App-x86_64.AppImage', {
            'chatapp.desktop': desktop,
            'AppRun': b'#!/bin/sh\n',
            'chatapp.png': ('link', 'usr/share/icons/hicolor/256x256/apps/chatapp.png'),
            '.DirIcon': ('link', 'chatapp.png'),
            'usr/share/icons/hicolor/32x32/apps/chatapp.png': png(32),
            'usr/share/icons/hicolor/128x128/apps/chatapp.png': png(128),
            'usr/share/icons/hicolor/256x256/apps/chatapp.png': png(256),
        })
        pkg = package_for(appimage)
        self.assertEqual((pkg.appname, pkg.pkgname, pkg.pkgver), ('chatapp', 'chatapp-appimage', '2.4.1'))
        self.assertIn('X-AppImage-Version', pkg.version_source)
        self.assertEqual((pkg.icon_file, pkg.icon_dir), ('chatapp.png', 'usr/share/icons/hicolor/256x256/apps'))
        self.assertEqual(pkg.depends, ['fuse3', 'hicolor-icon-theme'])
        self.assertIn('Exec=/usr/bin/chatapp --no-sandbox %U\n', pkg.desktop)
        self.assertIn('Exec=/usr/bin/chatapp --new-window\n', pkg.desktop)
        self.assertIn('TryExec=/usr/bin/chatapp\n', pkg.desktop)
        self.assertNotIn('X-AppImage', pkg.desktop)
        self.assertNotIn('DBusActivatable', pkg.desktop)

    def test_reverse_dns_name_and_diricon_only(self):
        desktop = b'[Desktop Entry]\nName=Cool App\nExec=coolapp %F\nIcon=org.example.CoolApp\nType=Application\n'
        appimage = make_appimage(self.tmp, 'Cool_App.AppImage', {
            'org.example.CoolApp.desktop': desktop,
            '.DirIcon': png(300),  # non-standard size, named after nothing
        })
        pkg = package_for(appimage, '--pkgver', 'v1.0-rc2')
        self.assertEqual(pkg.appname, 'cool-app')
        self.assertEqual(pkg.desktop_id, 'org.example.CoolApp.desktop')
        self.assertEqual(pkg.pkgver, '1.0rc2')
        # Only .DirIcon exists, so the icon is named after the app and, at 300 px,
        # it is not a hicolor size.
        self.assertEqual((pkg.icon_file, pkg.icon_dir), ('cool-app.png', 'usr/share/pixmaps'))
        self.assertIn('Icon=cool-app\n', pkg.desktop)
        self.assertEqual(pkg.depends, ['fuse3'])

    def test_appstream_metadata_and_missing_exec(self):
        metainfo = b'''<?xml version="1.0" encoding="UTF-8"?>
<component type="desktop-application">
  <id>net.example.Draw</id>
  <name>Draw</name>
  <summary>Draw things</summary>
  <summary xml:lang="de">Dinge zeichnen</summary>
  <project_license>GPL-3.0-or-later</project_license>
  <url type="homepage">https://draw.example.net</url>
  <releases>
    <release version="3.1.0" date="2025-05-01"/>
    <release version="3.2.0" date="2025-09-01"/>
  </releases>
</component>
'''
        appimage = make_appimage(self.tmp, 'Draw.AppImage', {
            'draw.desktop': ('link', 'usr/share/applications/draw.desktop'),
            'usr/share/applications/draw.desktop': b'[Desktop Entry]\nName=Draw\nIcon=draw\nType=Application\n',
            'usr/share/metainfo/net.example.Draw.metainfo.xml': metainfo,
            'draw.svg': SVG,
        })
        pkg = package_for(appimage)
        self.assertEqual((pkg.pkgver, pkg.license, pkg.url), ('3.2.0', 'GPL-3.0-or-later', 'https://draw.example.net'))
        self.assertEqual(pkg.pkgdesc, 'Draw things (AppImage)')
        self.assertEqual((pkg.icon_file, pkg.icon_dir), ('draw.svg', 'usr/share/icons/hicolor/scalable/apps'))
        self.assertIn('Exec=/usr/bin/draw %F\n', pkg.desktop)

    def test_symlinks_cannot_reach_the_host(self):
        appimage = make_appimage(self.tmp, 'evil-1.0.AppImage', {
            'evil.desktop': b'[Desktop Entry]\nName=Evil\nExec=evil\nIcon=evil\nType=Application\n',
            '.DirIcon': ('link', '/etc/os-release'),
            'evil.png': ('link', '../../../../../../etc/os-release'),
            'evil.svg': ('link', 'evil.svg'),  # loop
        })
        elf = a2p.read_elf(appimage)
        with tempfile.TemporaryDirectory() as tmp:
            payload = a2p.Payload(appimage, elf, Path(tmp))
            for path in ('.DirIcon', 'evil.png', 'evil.svg'):
                self.assertIsNone(payload.resolve(path), path)
                self.assertIsNone(payload.read(path), path)
        self.assertEqual(package_for(appimage).icon_file, '')

    def test_generated_pkgbuild_is_valid(self):
        appimage = make_appimage(self.tmp, 'tool-0.9.1-x86_64.AppImage', {
            'tool.desktop': b'[Desktop Entry]\nName=Tool\nExec=AppRun\nIcon=tool\nType=Application\n',
            'tool.svg': SVG,
        })
        out = self.tmp / 'out'
        result = subprocess.run([sys.executable, str(ROOT / 'appimage2pkgbuild'), '--noconfirm',
                                 '-o', str(out), str(appimage)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        pkgdir = out / 'tool-appimage'
        self.assertEqual(sorted(p.name for p in pkgdir.iterdir()),
                         ['PKGBUILD', 'tool-0.9.1.AppImage', 'tool.desktop', 'tool.svg'])
        srcinfo = subprocess.run(['makepkg', '--printsrcinfo'], cwd=pkgdir, capture_output=True,
                                 text=True, check=True).stdout
        self.assertIn('pkgver = 0.9.1', srcinfo)
        self.assertIn('source = tool-0.9.1.AppImage', srcinfo)
        verify = subprocess.run(['makepkg', '--verifysource'], cwd=pkgdir, capture_output=True, text=True)
        self.assertEqual(verify.returncode, 0, verify.stdout + verify.stderr)


class HelperTests(unittest.TestCase):
    def test_version_from_filename(self):
        cases = {
            'infinipaint-0.6.3-linux-x86_64.appimage': '0.6.3',
            'Foo-v1.2.3-x86_64.AppImage': '1.2.3',
            'foo_1.2.3_amd64.AppImage': '1.2.3',
            'Foo-1.2.3-beta.4-x86_64.AppImage': '1.2.3-beta.4',
            'Foo-2.0-rc1.AppImage': '2.0-rc1',
            'Foo-20240101-x86_64.AppImage': '20240101',
            'Foo-x86_64.AppImage': None,
        }
        for filename, expected in cases.items():
            self.assertEqual(a2p.version_from_filename(filename), expected, filename)

    def test_pkgver_sanitizing_keeps_pacman_order(self):
        self.assertEqual(a2p.sanitize_pkgver('1.2.3-beta.4'), '1.2.3beta.4')
        self.assertEqual(a2p.sanitize_pkgver('v2.0'), '2.0')
        self.assertEqual(a2p.sanitize_pkgver('2024-10-01'), '2024.10.01')
        ordered = ['1.2.3-alpha', '1.2.3-beta.4', '1.2.3-rc1', '1.2.3', '1.2.3-1', '1.2.4']
        for older, newer in zip(ordered, ordered[1:]):
            a, b = a2p.sanitize_pkgver(older), a2p.sanitize_pkgver(newer)
            self.assertEqual(vercmp(a, b), -1, f'{a} should sort before {b}')

    def test_replace_exec_command(self):
        cases = {
            'AppRun %U': '/usr/bin/app %U',
            'env FOO=1 BAR=2 AppRun --x %F': 'env FOO=1 BAR=2 /usr/bin/app --x %F',
            '"/opt/My App/app" --flag %u': '/usr/bin/app --flag %u',
            'app': '/usr/bin/app',
        }
        for before, after in cases.items():
            self.assertEqual(a2p.replace_exec_command(before, '/usr/bin/app'), after)

    def test_url_templating(self):
        pkg = a2p.Package(appname='app', pkgname='app-appimage', version='1.0', version_source='',
                          pkgver='1.0', pkgrel='1', pkgdesc='', arch='x86_64',
                          source_url='https://github.com/o/app/releases/download/v1.0/App-1.0-x86_64.AppImage')
        self.assertEqual(a2p.appimage_source(pkg),
                         '"${_appimage}::https://github.com/o/app/releases/download/'
                         'v${pkgver}/App-${pkgver}-${CARCH}.AppImage"')
        pkg.version, pkg.source_url = '1.0', 'https://example.com/app-1.0.10/App-1.0.AppImage'
        self.assertIn('app-1.0.10/App-${pkgver}', a2p.appimage_source(pkg))

    def test_hostile_file_name_stays_in_the_comment(self):
        pkg = a2p.Package(appname='app', pkgname='app-appimage', version='1', version_source='',
                          pkgver='1', pkgrel='1', pkgdesc='say "$(id)"', arch='x86_64',
                          desktop_id='app.desktop')
        text = a2p.render_pkgbuild(pkg, ['0' * 64, '1' * 64], 'x\nrm -rf ~\n.AppImage')
        self.assertTrue(text.startswith('# Generated by appimage2pkgbuild'))
        self.assertNotIn('\nrm -rf', text)
        self.assertIn(r'pkgdesc="say \"\$(id)\""', text)
        subprocess.run(['bash', '-n'], input=text, text=True, check=True)


if __name__ == '__main__':
    unittest.main()
