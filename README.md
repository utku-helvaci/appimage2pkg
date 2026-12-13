# appimage2pkgbuild

Turn an AppImage into a pacman package: install it system-wide with its menu
entry and icon, or prepare a git repository that is ready to push to the AUR.
It also adds a right-click menu for AppImages in Dolphin.

## What the package installs

For `Foo-1.2.3-x86_64.AppImage` you get the package `foo-appimage` 1.2.3-1, which installs:

| File | Content |
| --- | --- |
| `/opt/appimages/foo.AppImage` | the AppImage, unchanged |
| `/usr/bin/foo` | symlink to the AppImage |
| `/usr/share/applications/<id>.desktop` | the AppImage's own desktop entry, with `Exec=` pointing at `/usr/bin/foo` |
| `/usr/share/icons/hicolor/<size>/apps/<icon>.<ext>` | the AppImage's best icon (SVG if it has one, else the biggest PNG; `/usr/share/pixmaps` for odd sizes) |

The package `provides` and `conflicts` with `foo`, and depends on `fuse3` (or
`fuse2` for AppImages built with the old runtime). Remove it with
`sudo pacman -R foo-appimage`. Installing a newer AppImage of the same app
upgrades the package.

## Installation

Requirements: `python`, `squashfs-tools`, `base-devel` (makepkg), `sudo`; for
AUR repositories also `git` and `curl`. `namcap` and `desktop-file-utils` are
used when present.

As a pacman package (`appimage2pkgbuild-git`), built from the commits in this
repository:

```sh
cd packaging && makepkg -si
```

makepkg writes the new version into the `pkgver=` line of the PKGBUILD as it
builds; commit that change or discard it. To publish the package on the AUR,
point `source` at the public git repository and fill in `url` and `license`.

Or with make:

```sh
make install                          # into ~/.local (command and Dolphin menu)
sudo make install PREFIX=/usr/local   # or for all users
make uninstall                        # same PREFIX as for install
```

Use one or the other, so that the command and the Dolphin menu come from the
same copy.

## Usage

### From Dolphin

Right-click an AppImage and open **AppImage → Arch package**:

- **Install system-wide (pacman package)**: builds the package in
  `~/.cache/appimage2pkgbuild/build/` and installs it with `sudo pacman -U`.
- **Create PKGBUILD folder**: writes `<pkgname>/` next to the AppImage, with the
  PKGBUILD, desktop entry, icon and the AppImage (hard-linked, so it takes no
  extra space). Build it later with `makepkg -si`.
- **Create AUR git repository…**: asks for the AppImage's download URL and
  writes `<pkgname>/` next to the AppImage as an AUR-ready git repository.

Each action opens a terminal window that stays open until you press Enter.
It uses `xdg-terminal-exec` if installed, otherwise the first of Konsole,
GNOME Terminal, Xfce Terminal, MATE Terminal, Alacritty, kitty, foot, WezTerm
or xterm. To choose another, set `APPIMAGE2PKGBUILD_TERMINAL` to the command
that runs a program in it, such as `alacritty -e` (the program and its
arguments are appended). Set it in your session environment, for example in
`~/.config/environment.d/`, so that Dolphin passes it on.

### From the command line

```sh
appimage2pkgbuild Foo-1.2.3-x86_64.AppImage        # PKGBUILD folder next to the AppImage
appimage2pkgbuild -i Foo-1.2.3-x86_64.AppImage     # build and install
appimage2pkgbuild -b -o ~/pkgs Foo-1.2.3-x86_64.AppImage   # build only, in ~/pkgs/foo-appimage
appimage2pkgbuild -a -o ~/aur \
    -u https://github.com/owner/foo/releases/download/v1.2.3/Foo-1.2.3-x86_64.AppImage \
    Foo-1.2.3-x86_64.AppImage                      # AUR repository in ~/aur/foo-appimage
```

Anything detected can be overridden: `--name`, `--pkgname`, `--pkgver`,
`--pkgrel`, `--desc`, `--homepage`, `--license`, `--maintainer`. Run
`appimage2pkgbuild --help` for all options.

## How it works

- **The AppImage is never run.** Its squashfs payload starts where the ELF
  runtime ends; the tool reads it there with `unsquashfs`. Symlinks are
  followed inside the image only, so a link such as `.DirIcon -> /etc/passwd`
  cannot pull files from your system. AppImages without a squashfs payload
  (DwarFS, very old type 1) are unpacked with their own `--appimage-extract`.
- **Version**, in this order: `--pkgver`; `X-AppImage-Version` in the desktop
  entry; the file name (`Foo-1.2.3-x86_64.AppImage`); the newest release in the
  AppStream metadata; otherwise you are asked. The version is made valid for
  pacman so that it still sorts right: `1.2.3-beta.4` becomes `1.2.3beta.4`,
  which pacman sorts before `1.2.3`. (`1.2.3_beta.4` would sort after it.)
- **Desktop entry**: the program in every `Exec=` (including desktop actions)
  becomes `/usr/bin/<name>`, keeping the arguments; an `Exec=` is added if the
  entry has none. `X-AppImage-*` keys and `DBusActivatable` are removed. The
  file keeps its original name, because Wayland compositors use it to match
  windows to their icon.
- **Names**: `<name>` comes from the desktop file name, or from `Name=` when
  the file name is reverse-DNS like `org.example.Foo.desktop`.
- The PKGBUILD has `options=('!strip' '!debug')`: stripping would cut the file
  system image off the end of the AppImage.

## AUR repositories

`-a`/`--aur` writes the same PKGBUILD, but its source is the download URL, with
the version replaced by `${pkgver}` and the architecture by `${CARCH}`, so a
version bump usually only needs a new `pkgver` and checksums. The tool:

- checks that the URL serves a file of the same size as the local AppImage
  (the checksums are computed from the local file),
- takes the homepage from the URL for GitHub, GitLab, Codeberg and Gitea, and
  the license from the GitHub API or the AppStream metadata,
- writes `.SRCINFO` and a `.gitignore` that only lets the package files through,
- runs `git init` on branch `master`, adds the remote
  `ssh://aur@aur.archlinux.org/<pkgname>.git` and commits,
- runs `namcap` on the PKGBUILD.

It does not push. Check the PKGBUILD, especially `license`, then publish with
`git push -u origin master` (you need an AUR account with your SSH key).

Running it again on a newer AppImage with the same output directory updates
the repository and commits `Update to <version>`. The `# Maintainer:` lines
of the existing PKGBUILD are kept.

On built packages, `namcap` reports `ELF files outside of a valid path
('opt/')`. It says that about every package with programs in `/opt`, which
the Arch packaging guidelines allow for self-contained software, so this
message is expected.

## Tests

```sh
make check
```

The tests build small fake AppImages with `mksquashfs` and need `vercmp` and
`makepkg` from pacman.
