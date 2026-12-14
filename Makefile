# Installs for the current user by default:
#   make install
# System-wide instead:
#   sudo make install PREFIX=/usr/local
# The menus put this system's package format first. Packagers building for
# another distribution can choose it with MENU_FORMAT=pacman, deb or rpm.
PREFIX ?= $(HOME)/.local
BINDIR ?= $(PREFIX)/bin
DATADIR ?= $(PREFIX)/share
MENU_FORMAT ?=

.PHONY: install uninstall check

check:
	PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v

install:
	install -Dm755 appimage2pkg "$(DESTDIR)$(BINDIR)/appimage2pkg"
	python3 appimage2pkg --write-menus "$(DESTDIR)$(DATADIR)" --bindir "$(BINDIR)" \
		$(if $(MENU_FORMAT),--format $(MENU_FORMAT))
	install -dm755 "$(DESTDIR)$(DATADIR)/nautilus-python/extensions"
	sed 's|@BINDIR@|$(BINDIR)|g' integration/nautilus/appimage2pkg.py \
		> "$(DESTDIR)$(DATADIR)/nautilus-python/extensions/appimage2pkg.py"

uninstall:
	rm -f "$(DESTDIR)$(BINDIR)/appimage2pkg" \
		"$(DESTDIR)$(DATADIR)/kio/servicemenus/appimage2pkg.desktop" \
		"$(DESTDIR)$(DATADIR)/kio/servicemenus/appimage2pkg-others.desktop" \
		"$(DESTDIR)$(DATADIR)/nautilus-python/extensions/appimage2pkg.py"
