# appimage2pkg

Turn an AppImage into a native package (pacman, `.deb` or `.rpm`), so it is
installed system-wide with its menu entry and icon and managed by your package
manager. It can also prepare the package for publishing on the AUR, a
Launchpad PPA or Fedora Copr. It adds a right-click menu for AppImages in
Dolphin and GNOME Files (Nautilus).

## What a package installs

For `Foo-1.2.3-x86_64.AppImage` you get the package `foo-appimage` 1.2.3,
which installs:

| File | Content |
| --- | --- |
| `/opt/appimages/foo.AppImage` | the AppImage, unchanged |
| `/usr/bin/foo` | symlink to the AppImage |
| `/usr/share/applications/<id>.desktop` | the AppImage's own desktop entry, with `Exec=` pointing at `/usr/bin/foo` |
| `/usr/share/icons/hicolor/<size>/apps/<icon>.<ext>` | the AppImage's best icon (SVG if it has one, else the biggest PNG; `/usr/share/pixmaps` for odd sizes) |

The package provides and conflicts with `foo`, and depends on FUSE: `fuse3`
for AppImages with the current runtime, libfuse2 for older ones. Installing a
newer AppImage of the same app upgrades the package.

## Formats

The format of the system it runs on is the default, found from `/etc/os-release`.

| Format | For | Package files | Publishing |
| --- | --- | --- | --- |
| `pacman` | Arch, EndeavourOS, Manjaro | `foo-appimage/`: PKGBUILD | AUR git repository |
| `deb` | Debian, Ubuntu, Mint, Pop!_OS | `foo-appimage-deb/`: `debian/` directory | Launchpad PPA source package, in `foo-appimage-ppa/` |
| `rpm` | Fedora, RHEL, openSUSE | `foo-appimage-rpm/`: RPM spec | source RPM for Copr, in `foo-appimage-copr/` |

The package files of any format can be written on any distribution, and
`.deb` files built on any. Building `.rpm` files needs `rpmbuild`, and pacman
packages makepkg. Only the system's own format can be installed.

## Installation

```sh
make install                          # into ~/.local
sudo make install PREFIX=/usr/local   # or for all users
make uninstall                        # same PREFIX as for install
```

On Arch, it can also be installed as the pacman package `appimage2pkg-git`,
built from the commits in this repository:

```sh
cd packaging && makepkg -si
```

makepkg writes the new version into the `pkgver=` line of the PKGBUILD as it
builds; commit that change or discard it. Use either make or the package, so
that the command and the menus come from the same copy.

Requirements: `python3` and `squashfs-tools`, plus, depending on what you do:

- pacman packages: `base-devel` (makepkg); AUR repositories also need `git` and `curl`
- `.deb` packages: nothing more; PPA uploads need `dpkg-dev` to build the source package, and `dput` and a GPG key to upload it
- `.rpm` packages: `rpmbuild` (`rpm-build` on Fedora, `rpm-tools` on Arch, `rpm` on Debian and Ubuntu)
- installing: `sudo` and the system's package manager
- the GNOME Files menu: nautilus-python (`python3-nautilus` on Ubuntu, `nautilus-python` on Fedora and Arch)

`namcap` and `desktop-file-utils` are used when present.

## Usage

### From the file manager

Right-click an AppImage. The menu named after your system (for example
**AppImage → Arch package** or **AppImage → Ubuntu package**) has:

- **Install system-wide**: builds the package in `~/.cache/appimage2pkg/build/`
  and installs it with your package manager.
- **Create PKGBUILD folder** (Arch), or **Create .deb / .rpm package**:
  writes the package files next to the AppImage, and builds the `.deb` or
  `.rpm`. The AppImage is hard-linked into the folder, so it takes no extra space.
- **Create AUR git repository**, **Create Launchpad PPA upload** or
  **Create Copr upload**: prepares the package for publishing (see below).

The other formats are under **Others** in GNOME Files, and in a second menu,
**AppImage → other distros**, in Dolphin, which cannot nest menus. The Dolphin
menus are written by `make install` for the system they are installed on.

Each action opens a terminal window that stays open until you press Enter. It
uses `xdg-terminal-exec` if installed, otherwise the desktop's own terminal
(Konsole, Ptyxis, GNOME Terminal, ...) or another one it finds. To choose one,
set `APPIMAGE2PKG_TERMINAL` to the command that runs a program in it, such as
`alacritty -e`, in your session environment (for example in
`~/.config/environment.d/`).

### From the command line

```sh
appimage2pkg Foo-1.2.3-x86_64.AppImage              # package files next to the AppImage
appimage2pkg -i Foo-1.2.3-x86_64.AppImage           # build and install
appimage2pkg --format deb -b Foo-1.2.3-x86_64.AppImage   # build a .deb, on any system
appimage2pkg --aur -o ~/aur -u https://github.com/owner/foo/releases/download/v1.2.3/Foo-1.2.3-x86_64.AppImage \
    Foo-1.2.3-x86_64.AppImage
appimage2pkg --ppa --series noble Foo-1.2.3-x86_64.AppImage
appimage2pkg --copr Foo-1.2.3-x86_64.AppImage
```

`-p`/`--publish` prepares the system's own format for publishing; `--aur`,
`--ppa` and `--copr` choose the format too. Anything detected can be
overridden: `--name`, `--pkgname`, `--pkgver`, `--pkgrel`, `--desc`,
`--homepage`, `--license`, `--maintainer`. The maintainer defaults to
`DEBFULLNAME` and `DEBEMAIL`, or to your git name and email. Run
`appimage2pkg --help` for all options.

## Publishing

Nothing is uploaded: each mode leaves what is needed and prints the command
that publishes it.

- **AUR**: the PKGBUILD downloads the AppImage from `--url`, with the version
  replaced by `${pkgver}`, so a version bump usually only needs a new `pkgver`
  and checksums. You get `.SRCINFO`, a `.gitignore` that only lets the package
  files through, and a git repository on branch `master` with the remote
  `ssh://aur@aur.archlinux.org/<pkgname>.git` and a first commit. Publish with
  `git push -u origin master`. Running it again on a newer AppImage commits
  `Update to <version>` and keeps the `# Maintainer:` lines.
- **Launchpad PPA**: Launchpad only takes source packages, signed with a GPG
  key it knows, and builds them itself. You get the orig tarball with the
  AppImage, the source tree with its `debian/` directory, and, if `dpkg-dev`
  is installed, the source package itself, version `<version>-1~<series>`.
  In a terminal it is signed with your key; otherwise sign it with `debsign`.
  Upload it with `dput ppa:<your-launchpad-name>/<ppa> <file>_source.changes`.
  The series defaults to that of the Ubuntu you run; once a package is built,
  the PPA's "Copy packages" page can copy it to other series.
- **Copr**: you get the RPM spec and its sources and, if `rpmbuild` is there,
  the source RPM. Upload it with `copr-cli build <project> <file>.src.rpm`.

For all three, the tool checks that `--url` serves a file of the size of the
local AppImage (the checksums come from the local file), and takes the
homepage from the URL and the license from the GitHub API or the AppStream
metadata. Check the license before publishing.

## How it works

- **The AppImage is never run.** Its squashfs file system starts where the ELF
  runtime ends; the tool reads it there with `unsquashfs`. Symlinks are
  followed inside the image only, so a link such as `.DirIcon -> /etc/passwd`
  cannot pull files from your system. AppImages without a squashfs payload
  (DwarFS, very old type 1) are unpacked with their own `--appimage-extract`.
- **Version**, in this order: `--pkgver`; `X-AppImage-Version` in the desktop
  entry; the file name (`Foo-1.2.3-x86_64.AppImage`); the newest release in
  the AppStream metadata; otherwise you are asked. It is then made valid for
  each format so that pre-releases still sort before the release:
  `1.2.3-beta.4` becomes `1.2.3beta.4` for pacman and `1.2.3~beta.4` for
  dpkg and rpm.
- **Desktop entry**: the program in every `Exec=` (including desktop actions)
  becomes `/usr/bin/<name>`, keeping the arguments; an `Exec=` is added if the
  entry has none. `X-AppImage-*` keys and `DBusActivatable` are removed. The
  file keeps its original name, which Wayland compositors use to match windows
  to their icon.
- **Names**: `<name>` comes from the desktop file name, or from `Name=` when
  the file name is reverse-DNS like `org.example.Foo.desktop`.
- **Nothing strips the AppImage**: stripping would cut its file system off. The
  PKGBUILD sets `!strip`, the Debian rules skip `dh_strip`, and the RPM spec
  turns off stripping, debuginfo and build-id links (AppImages built with the
  same runtime would share those links).
- `.deb` files are written directly (an `ar` archive of two tarballs), so
  building one needs no Debian tools.

On built pacman packages, `namcap` reports `ELF files outside of a valid path
('opt/')`. It says that about every package with programs in `/opt`, which the
Arch packaging guidelines allow for self-contained software.

## Tests

```sh
make check                                    # unit tests
tests/distro-test.sh path/to/App.AppImage     # Ubuntu and Fedora, in Docker
```

The unit tests build small fake AppImages with `mksquashfs`; tests that need
dpkg, makepkg or rpmbuild are skipped where those are missing. The distro test
installs the AppImage as a package on Ubuntu 24.04 and Fedora 42, rebuilds the
PPA and Copr uploads the way Launchpad and Copr do, checks that the AppImage
came through unchanged, and loads the Nautilus extension with the real
Nautilus bindings.

## License

MIT, see [LICENSE](LICENSE).
