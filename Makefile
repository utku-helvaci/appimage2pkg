# Installs for the current user by default:
#   make install
# System-wide instead:
#   sudo make install PREFIX=/usr/local
PREFIX ?= $(HOME)/.local
BINDIR ?= $(PREFIX)/bin
DATADIR ?= $(PREFIX)/share
SERVICEMENUDIR ?= $(DATADIR)/kio/servicemenus

.PHONY: install uninstall check

check:
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v

install:
	install -Dm755 appimage2pkgbuild "$(DESTDIR)$(BINDIR)/appimage2pkgbuild"
	install -dm755 "$(DESTDIR)$(SERVICEMENUDIR)"
	sed 's|@BINDIR@|$(BINDIR)|g' servicemenus/appimage2pkgbuild.desktop \
		> "$(DESTDIR)$(SERVICEMENUDIR)/appimage2pkgbuild.desktop"
	# Dolphin ignores service menus in the home directory unless they are executable.
	chmod 755 "$(DESTDIR)$(SERVICEMENUDIR)/appimage2pkgbuild.desktop"

uninstall:
	rm -f "$(DESTDIR)$(BINDIR)/appimage2pkgbuild" \
		"$(DESTDIR)$(SERVICEMENUDIR)/appimage2pkgbuild.desktop"
