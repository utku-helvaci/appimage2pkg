"""Right-click menu for AppImages in GNOME Files (Nautilus), with nautilus-python.

The menu comes from `appimage2pkg --menu-json`: the actions for this system's
package format first, the other formats under "Others".
"""

import json
import subprocess

import gi

try:
    gi.require_version('Nautilus', '4.0')
except ValueError:
    gi.require_version('Nautilus', '3.0')
from gi.repository import GObject, Nautilus  # noqa: E402

COMMAND = '@BINDIR@/appimage2pkg'
MIME_TYPES = {'application/vnd.appimage', 'application/x-iso9660-appimage'}


class AppImage2PkgMenu(GObject.GObject, Nautilus.MenuProvider):
    def __init__(self):
        super().__init__()
        self._model = None

    def model(self):
        if self._model is None:
            try:
                result = subprocess.run([COMMAND, '--menu-json'], capture_output=True, text=True,
                                        timeout=10, check=True)
                self._model = json.loads(result.stdout)
            except (OSError, subprocess.SubprocessError, ValueError):
                self._model = {}
        return self._model

    def get_file_items(self, *args):
        files = args[-1]  # Nautilus 4 passes (files), Nautilus 3 (window, files)
        model = self.model()
        if not files or not model:
            return []
        paths = []
        for file in files:
            location = file.get_location()
            path = location.get_path() if location else None
            if file.get_uri_scheme() != 'file' or file.get_mime_type() not in MIME_TYPES or not path:
                return []
            paths.append(path)

        top = Nautilus.MenuItem(name='AppImage2Pkg::menu', label=model['title'])
        menu = Nautilus.Menu()
        top.set_submenu(menu)
        for action in model['primary']:
            menu.append_item(self._item(action, paths))
        if model['others']:
            others = Nautilus.MenuItem(name='AppImage2Pkg::others', label=model['others_label'])
            submenu = Nautilus.Menu()
            others.set_submenu(submenu)
            for action in model['others']:
                submenu.append_item(self._item(action, paths))
            menu.append_item(others)
        return [top]

    def _item(self, action, paths):
        item = Nautilus.MenuItem(name=f'AppImage2Pkg::{action["id"]}', label=action['label'])
        item.connect('activate', self._run, action['args'], paths)
        return item

    @staticmethod
    def _run(_item, args, paths):
        subprocess.Popen([COMMAND, '--terminal', *args, *paths], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
