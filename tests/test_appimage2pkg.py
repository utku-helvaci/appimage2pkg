"""Tests for appimage2pkg. Run them with `make check`.

The AppImages here are synthetic: a minimal ELF header carrying the AppImage
magic, followed by a squashfs image built with mksquashfs. appimage2pkg
never executes an AppImage, so no real runtime is needed. Tests that need
dpkg, makepkg or rpmbuild are skipped where those are missing;
tests/distro-test.sh runs the whole thing in Ubuntu and Fedora containers.
"""

import importlib.machinery
import importlib.util
import io
import os
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
_loader = importlib.machinery.SourceFileLoader('a2p', str(ROOT / 'appimage2pkg'))
a2p = importlib.util.module_from_spec(importlib.util.spec_from_loader('a2p', _loader))
sys.modules['a2p'] = a2p  # dataclasses look the module up while it is being executed
_loader.exec_module(a2p)

PNG_HEADER = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'
SVG = b'<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"/>\n'
TOOL_DESKTOP = b'[Desktop Entry]\nName=Tool\nExec=AppRun\nIcon=tool\nType=Application\n'
UBUNTU = {'ID': 'ubuntu', 'ID_LIKE': 'debian', 'VERSION_CODENAME': 'noble'}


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


def app_for(appimage: Path, *args: str):
    opts = a2p.parse_args([*args, str(appimage)])
    elf = a2p.read_elf(appimage)
    with tempfile.TemporaryDirectory() as tmp:
        return a2p.collect_app(appimage, elf, a2p.Payload(appimage, elf, Path(tmp)), opts), opts


def package_for(fmt: str, appimage: Path, *args: str):
    app, opts = app_for(appimage, *args)
    return app, a2p.FORMATS[fmt].package(app, opts)


def run_tool(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / 'appimage2pkg'), '--noconfirm', *args],
                          capture_output=True, text=True)


def vercmp(a: str, b: str) -> int:
    return int(subprocess.run(['vercmp', a, b], capture_output=True, text=True, check=True).stdout)


def dpkg_older(a: str, b: str) -> bool:
    return subprocess.run(['dpkg', '--compare-versions', a, 'lt', b]).returncode == 0


class SyntheticAppImageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def tool_appimage(self, name='tool-0.9.1-x86_64.AppImage', icon=('tool.svg', SVG)):
        return make_appimage(self.tmp, name, {'tool.desktop': TOOL_DESKTOP, icon[0]: icon[1]})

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
        app, pkg = package_for('pacman', appimage)
        self.assertEqual((app.name, pkg.name, pkg.version), ('chatapp', 'chatapp-appimage', '2.4.1'))
        self.assertIn('X-AppImage-Version', app.version_source)
        self.assertEqual((app.icon_file, app.icon_dir), ('chatapp.png', 'usr/share/icons/hicolor/256x256/apps'))
        self.assertEqual(pkg.depends, ['fuse3', 'hicolor-icon-theme'])
        self.assertIn('Exec=/usr/bin/chatapp --no-sandbox %U\n', app.desktop)
        self.assertIn('Exec=/usr/bin/chatapp --new-window\n', app.desktop)
        self.assertIn('TryExec=/usr/bin/chatapp\n', app.desktop)
        self.assertNotIn('X-AppImage', app.desktop)
        self.assertNotIn('DBusActivatable', app.desktop)

    def test_reverse_dns_name_and_diricon_only(self):
        desktop = b'[Desktop Entry]\nName=Cool App\nExec=coolapp %F\nIcon=org.example.CoolApp\nType=Application\n'
        appimage = make_appimage(self.tmp, 'Cool_App.AppImage', {
            'org.example.CoolApp.desktop': desktop,
            '.DirIcon': png(300),  # non-standard size, named after nothing
        })
        app, pkg = package_for('pacman', appimage, '--pkgver', 'v1.0-rc2')
        self.assertEqual(app.name, 'cool-app')
        self.assertEqual(app.desktop_id, 'org.example.CoolApp.desktop')
        self.assertEqual(pkg.version, '1.0rc2')
        # Only .DirIcon exists, so the icon is named after the app and, at 300 px,
        # it is not a hicolor size.
        self.assertEqual((app.icon_file, app.icon_dir), ('cool-app.png', 'usr/share/pixmaps'))
        self.assertIn('Icon=cool-app\n', app.desktop)
        self.assertEqual(pkg.depends, ['fuse3'])
        self.assertEqual(a2p.FORMATS['deb'].package(app, a2p.parse_args([str(appimage)])).version, '1.0~rc2')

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
        app, pkg = package_for('pacman', appimage)
        self.assertEqual((pkg.version, pkg.license, pkg.homepage), ('3.2.0', 'GPL-3.0-or-later', 'https://draw.example.net'))
        self.assertEqual(pkg.summary, 'Draw things (AppImage)')
        self.assertEqual((app.icon_file, app.icon_dir), ('draw.svg', 'usr/share/icons/hicolor/scalable/apps'))
        self.assertIn('Exec=/usr/bin/draw %F\n', app.desktop)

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
        self.assertEqual(app_for(appimage)[0].icon_file, '')

    @unittest.skipUnless(shutil.which('makepkg'), 'needs makepkg')
    def test_pkgbuild_is_valid(self):
        result = run_tool('--format', 'pacman', '-o', str(self.tmp / 'out'), str(self.tool_appimage()))
        self.assertEqual(result.returncode, 0, result.stderr)
        pkgdir = self.tmp / 'out' / 'tool-appimage'
        self.assertEqual(sorted(p.name for p in pkgdir.iterdir()),
                         ['PKGBUILD', 'tool-0.9.1.AppImage', 'tool.desktop', 'tool.svg'])
        srcinfo = subprocess.run(['makepkg', '--printsrcinfo'], cwd=pkgdir, capture_output=True,
                                 text=True, check=True).stdout
        self.assertIn('pkgver = 0.9.1', srcinfo)
        self.assertIn('source = tool-0.9.1.AppImage', srcinfo)
        verify = subprocess.run(['makepkg', '--verifysource'], cwd=pkgdir, capture_output=True, text=True)
        self.assertEqual(verify.returncode, 0, verify.stdout + verify.stderr)

    def test_deb_package(self):
        appimage = self.tool_appimage(icon=('tool.png', png(128)))
        result = run_tool('--format', 'deb', '-b', '--maintainer', 'Test <test@example.com>',
                          '-o', str(self.tmp / 'out'), str(appimage))
        self.assertEqual(result.returncode, 0, result.stderr)
        deb = self.tmp / 'out' / 'tool-appimage-deb' / 'tool-appimage_0.9.1-1_amd64.deb'
        members = read_ar(deb)
        self.assertEqual([name for name, _ in members], ['debian-binary', 'control.tar.gz', 'data.tar.gz'])
        self.assertEqual(members[0][1], b'2.0\n')
        with tarfile.open(fileobj=io.BytesIO(members[1][1])) as tar:
            control = tar.extractfile('./control').read().decode()
        self.assertIn('Package: tool-appimage\nVersion: 0.9.1-1\nArchitecture: amd64\n', control)
        self.assertIn('Depends: fuse3, hicolor-icon-theme\n', control)
        self.assertIn('Provides: tool (= 0.9.1)\nConflicts: tool\n', control)
        with tarfile.open(fileobj=io.BytesIO(members[2][1])) as tar:
            entries = {m.name: m for m in tar.getmembers()}
            self.assertEqual(tar.extractfile('./opt/appimages/tool.AppImage').read(), appimage.read_bytes())
        self.assertEqual(entries['./usr/bin/tool'].linkname, '/opt/appimages/tool.AppImage')
        self.assertIn('./usr/share/icons/hicolor/128x128/apps/tool.png', entries)
        self.assertTrue(all(m.uname == 'root' and m.uid == 0 for m in entries.values()))
        if shutil.which('dpkg-deb'):
            info = subprocess.run(['dpkg-deb', '--info', str(deb)], capture_output=True, text=True)
            self.assertEqual(info.returncode, 0, info.stderr)

    def test_debian_source_package(self):
        result = run_tool('--ppa', '--series', 'noble', '--maintainer', 'Test <test@example.com>',
                          '--license', 'MIT', '--homepage', 'https://tool.example.org',
                          '-o', str(self.tmp / 'out'), str(self.tool_appimage()))
        self.assertEqual(result.returncode, 0, result.stderr)
        out = self.tmp / 'out' / 'tool-appimage-ppa'
        tree = out / 'tool-appimage-0.9.1'
        changelog = (tree / 'debian' / 'changelog').read_text()
        self.assertTrue(changelog.startswith('tool-appimage (0.9.1-1~noble) noble; urgency=medium\n'))
        self.assertIn(' -- Test <test@example.com>  ', changelog)
        rules = (tree / 'debian' / 'rules').read_text()
        self.assertIn('override_dh_strip ', rules)
        self.assertIn('\tinstall -Dm755 tool.AppImage debian/tool-appimage/opt/appimages/tool.AppImage\n', rules)
        self.assertTrue(os.access(tree / 'debian' / 'rules', os.X_OK))
        with tarfile.open(out / 'tool-appimage_0.9.1.orig.tar.gz') as tar:
            self.assertEqual(sorted(tar.getnames()), ['tool-appimage-0.9.1', 'tool-appimage-0.9.1/tool.AppImage'])
        if shutil.which('dpkg-buildpackage'):
            self.assertTrue((out / 'tool-appimage_0.9.1-1~noble.dsc').is_file(), result.stdout)

    def test_rpm_spec(self):
        appimage = self.tool_appimage()
        result = run_tool('--format', 'rpm', '--license', 'MIT', '-o', str(self.tmp / 'out'), str(appimage))
        self.assertEqual(result.returncode, 0, result.stderr)
        rpmdir = self.tmp / 'out' / 'tool-appimage-rpm'
        self.assertEqual(sorted(p.name for p in rpmdir.iterdir()),
                         ['tool-0.9.1.AppImage', 'tool-appimage.spec', 'tool.desktop', 'tool.svg'])
        spec = (rpmdir / 'tool-appimage.spec').read_text()
        for line in ('%global debug_package %{nil}', '%global _build_id_links none', 'Version:        0.9.1',
                     'Requires:       fuse3', 'Source0:        %{appname}-%{version}.AppImage',
                     '/usr/share/icons/hicolor/scalable/apps/tool.svg'):
            self.assertIn(line + '\n', spec)
        if shutil.which('rpmbuild'):
            built = run_tool('--format', 'rpm', '-b', '-f', '-o', str(self.tmp / 'out'), str(appimage))
            self.assertEqual(built.returncode, 0, built.stderr)


def read_ar(path: Path) -> list[tuple[str, bytes]]:
    data = path.read_bytes()
    assert data[:8] == b'!<arch>\n'
    members, pos = [], 8
    while pos < len(data):
        header = data[pos:pos + 60]
        name, size = header[:16].decode().strip(), int(header[48:58])
        members.append((name, data[pos + 60:pos + 60 + size]))
        pos += 60 + size + size % 2
    return members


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

    ORDERED = ['1.2.3-alpha', '1.2.3-beta.4', '1.2.3-rc1', '1.2.3', '1.2.3-1', '1.2.4']

    def test_versions_keep_their_order_in_pacman(self):
        self.assertEqual(a2p.version_for('pacman', '1.2.3-beta.4'), '1.2.3beta.4')
        self.assertEqual(a2p.version_for('pacman', 'v2.0'), '2.0')
        self.assertEqual(a2p.version_for('pacman', '2024-10-01'), '2024.10.01')
        for older, newer in zip(self.ORDERED, self.ORDERED[1:]):
            a, b = a2p.version_for('pacman', older), a2p.version_for('pacman', newer)
            self.assertEqual(vercmp(a, b), -1, f'{a} should sort before {b}')

    @unittest.skipUnless(shutil.which('dpkg'), 'needs dpkg')
    def test_versions_keep_their_order_in_dpkg(self):
        self.assertEqual(a2p.version_for('deb', '1.2.3-beta.4'), '1.2.3~beta.4')
        for older, newer in zip(self.ORDERED, self.ORDERED[1:]):
            a, b = a2p.version_for('deb', older), a2p.version_for('deb', newer)
            self.assertTrue(dpkg_older(a, b), f'{a} should sort before {b}')

    def test_rpm_versions(self):
        # RPM sorts "~" like dpkg; tests/distro-test.sh checks the order with rpm itself.
        self.assertEqual([a2p.version_for('rpm', v) for v in self.ORDERED],
                         ['1.2.3~alpha', '1.2.3~beta.4', '1.2.3~rc1', '1.2.3', '1.2.3.1', '1.2.4'])

    def test_replace_exec_command(self):
        cases = {
            'AppRun %U': '/usr/bin/app %U',
            'env FOO=1 BAR=2 AppRun --x %F': 'env FOO=1 BAR=2 /usr/bin/app --x %F',
            '"/opt/My App/app" --flag %u': '/usr/bin/app --flag %u',
            'app': '/usr/bin/app',
        }
        for before, after in cases.items():
            self.assertEqual(a2p.replace_exec_command(before, '/usr/bin/app'), after)

    @staticmethod
    def app_and_package(**package):
        app = a2p.App(appimage=Path('/x/App-1.0.AppImage'), name='app', display_name='App', version='1.0',
                      version_source='', summary='An app', homepage='', license='MIT', arch='x86_64',
                      static_runtime=True, update_info='', desktop_id='app.desktop', desktop='')
        fields = dict(name='app-appimage', version='1.0', release='1', arch='x86_64', depends=['fuse3'],
                      summary='An app (AppImage)', homepage='', license='MIT')
        fields.update(package)
        return app, a2p.Package(**fields)

    def test_url_templating(self):
        url = 'https://github.com/o/app/releases/download/v1.0/App-1.0-x86_64.AppImage'
        app, pkg = self.app_and_package(source_url=url)
        self.assertEqual(a2p.appimage_source(app, pkg),
                         '"${_appimage}::https://github.com/o/app/releases/download/'
                         'v${pkgver}/App-${pkgver}-${CARCH}.AppImage"')
        self.assertIn('Source0:        https://github.com/o/app/releases/download/v%{version}/'
                      'App-%{version}-x86_64.AppImage#/%{appname}-%{version}.AppImage\n',
                      a2p.render_spec(app, pkg))
        pkg.source_url = 'https://example.com/app-1.0.10/App-1.0.AppImage'
        self.assertIn('app-1.0.10/App-${pkgver}', a2p.appimage_source(app, pkg))

    def test_hostile_file_name_stays_in_the_comment(self):
        app, pkg = self.app_and_package(summary='say "$(id)"')
        app.appimage = Path('/x/x\nrm -rf ~\n.AppImage')
        text = a2p.render_pkgbuild(app, pkg, ['0' * 64, '1' * 64])
        self.assertTrue(text.startswith('# Generated by appimage2pkg'))
        self.assertNotIn('\nrm -rf', text)
        self.assertIn(r'pkgdesc="say \"\$(id)\""', text)
        subprocess.run(['bash', '-n'], input=text, text=True, check=True)


class DistroAndMenuTests(unittest.TestCase):
    def test_native_format(self):
        cases = [
            ({'ID': 'arch'}, 'pacman'),
            ({'ID': 'endeavouros', 'ID_LIKE': 'arch'}, 'pacman'),
            ({'ID': 'manjaro', 'ID_LIKE': 'arch'}, 'pacman'),
            (UBUNTU, 'deb'),
            ({'ID': 'linuxmint', 'ID_LIKE': 'ubuntu debian'}, 'deb'),
            ({'ID': 'debian'}, 'deb'),
            ({'ID': 'fedora'}, 'rpm'),
            ({'ID': 'rocky', 'ID_LIKE': 'rhel centos fedora'}, 'rpm'),
            ({'ID': 'opensuse-tumbleweed', 'ID_LIKE': 'opensuse suse'}, 'rpm'),
            ({'ID': 'nixos'}, None),
        ]
        for info, expected in cases:
            self.assertEqual(a2p.native_format(info), expected, info)

    def test_menu_puts_the_native_format_first(self):
        model = a2p.menu_model('deb', UBUNTU)
        self.assertEqual(model['title'], 'AppImage → Ubuntu package')
        self.assertEqual([a['id'] for a in model['primary']], ['deb-install', 'deb-create', 'deb-publish'])
        self.assertEqual([a['id'] for a in model['others']],
                         ['pacman-create', 'pacman-publish', 'rpm-create', 'rpm-publish'])
        self.assertEqual(model['primary'][1]['args'], ['--format', 'deb', '--build'])
        arch = a2p.menu_model('pacman', {'ID': 'arch'})
        self.assertEqual([a['label'] for a in arch['primary']],
                         ['Install system-wide (pacman package)', 'Create PKGBUILD folder',
                          'Create AUR git repository…'])
        unknown = a2p.menu_model(None, {})
        self.assertEqual((unknown['title'], len(unknown['primary']), unknown['others']), ('AppImage → package', 6, []))

    def test_dolphin_menus(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = a2p.write_dolphin_menus(Path(tmp), '/usr/bin', a2p.menu_model('rpm', {'ID': 'fedora'}))
            self.assertEqual([p.name for p in paths], ['appimage2pkg.desktop', 'appimage2pkg-others.desktop'])
            primary = paths[0].read_text()
            self.assertIn('X-KDE-Submenu=AppImage → Fedora package\n', primary)
            self.assertIn('Exec="/usr/bin/appimage2pkg" --terminal --format rpm --install %F\n', primary)
            self.assertTrue(all(os.access(p, os.X_OK) for p in paths))
            # Without other formats, the second menu goes away.
            paths = a2p.write_dolphin_menus(Path(tmp), '/usr/bin', a2p.menu_model(None, {}))
            self.assertEqual([p.name for p in paths], ['appimage2pkg.desktop'])
            self.assertFalse((Path(tmp) / 'kio/servicemenus/appimage2pkg-others.desktop').exists())

    def test_missing_terminal_is_reported(self):
        calls = []
        with mock.patch.dict(os.environ, {'APPIMAGE2PKG_TERMINAL': '/nonexistent/terminal -e'}), \
                mock.patch.object(a2p.subprocess, 'run', lambda command, **kwargs: calls.append(command)), \
                mock.patch.object(a2p, 'error'):
            self.assertEqual(a2p.relaunch_in_terminal(['/x/App.AppImage']), 1)
        if shutil.which('notify-send'):
            self.assertIn('cannot start /nonexistent/terminal', calls[0][5])

    def test_nautilus_extension(self):
        extension = load_nautilus_extension()
        provider = extension.AppImage2PkgMenu()
        provider._model = a2p.menu_model('deb', UBUNTU)
        items = provider.get_file_items([FakeFile('/x/App.AppImage', 'application/vnd.appimage')])
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].label, 'AppImage → Ubuntu package')
        labels = [item.label for item in items[0].submenu.items]
        self.assertEqual(labels[-1], 'Others')
        self.assertEqual(len(items[0].submenu.items[-1].submenu.items), 4)
        callback, args = items[0].submenu.items[0].handlers[0]
        calls = []
        with mock.patch.object(extension.subprocess, 'Popen', lambda command, **kwargs: calls.append(command)):
            callback(None, *args)
        self.assertEqual(calls, [[extension.COMMAND, '--terminal', '--format', 'deb', '--install', '/x/App.AppImage']])
        self.assertEqual(provider.get_file_items([FakeFile('/x/a.txt', 'text/plain')]), [])
        # Without a model fixed in advance, the extension asks the command.
        self.assertTrue(extension.AppImage2PkgMenu().model()['primary'])


class FakeFile:
    def __init__(self, path, mime):
        self.path, self.mime = path, mime

    def get_location(self):
        return types.SimpleNamespace(get_path=lambda: self.path)

    def get_uri_scheme(self):
        return 'file'

    def get_mime_type(self):
        return self.mime


def load_nautilus_extension():
    """Load the extension with stand-ins for the GObject classes it uses."""
    class MenuItem:
        def __init__(self, name, label):
            self.name, self.label, self.submenu, self.handlers = name, label, None, []

        def set_submenu(self, menu):
            self.submenu = menu

        def connect(self, signal, callback, *args):
            self.handlers.append((callback, args))

    class Menu:
        def __init__(self):
            self.items = []

        def append_item(self, item):
            self.items.append(item)

    repository = types.ModuleType('gi.repository')
    repository.GObject = types.SimpleNamespace(GObject=type('GObject', (), {}))
    repository.Nautilus = types.SimpleNamespace(MenuItem=MenuItem, Menu=Menu,
                                                MenuProvider=type('MenuProvider', (), {}))
    gi = types.ModuleType('gi')
    gi.require_version = lambda *args: None
    gi.repository = repository
    source = (ROOT / 'integration' / 'nautilus' / 'appimage2pkg.py').read_text()
    module = types.ModuleType('appimage2pkg_nautilus')
    saved = {name: sys.modules.get(name) for name in ('gi', 'gi.repository')}
    sys.modules.update({'gi': gi, 'gi.repository': repository})
    try:
        exec(compile(source.replace('@BINDIR@', str(ROOT)), 'appimage2pkg_nautilus', 'exec'), module.__dict__)
    finally:
        for name, value in saved.items():
            if value is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = value
    return module


if __name__ == '__main__':
    unittest.main()
