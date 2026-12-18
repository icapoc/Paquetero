# paquetero

A modern graphical **RPM** and **Flatpak** package manager for **Fedora**, built with **Python 3**, **PySide6 (Qt Widgets)**, **dnf5daemon-server** over D-Bus (`org.rpm.dnf.v0`), and the **Flatpak** CLI. Designed with native **GNOME / Adwaita**, **KDE Plasma / Breeze**, and **COSMIC** light/dark desktop integration on Wayland and X11.

## Screenshots

| Light Theme — Unified RPM & Flatpak Catalog | Dark Theme — Permissions & Mixed Queue |
| :---: | :---: |
| ![Paquetero Light Theme](docs/screenshots/v022_main_light.png) | ![Paquetero Dark Theme](docs/screenshots/v022_main_dark.png) |

| Flatpak Remotes Manager |
| :---: |
| ![Paquetero Flatpak Remotes](docs/screenshots/v022_flatpak_remotes.png) |

## Features

- **Clean layered architecture**: `ui` / `models` / `services` / `backend`, powered by a virtualized table (`QAbstractTableModel` + SQLite cache) benchmarked with 75,000+ packages.
- **Unified RPM + Flatpak catalog & Synaptic-style queue**: browse, filter by source (`RPM` / `Flatpak`), queue installs, upgrades, removals, or reinstalls for both RPMs and Flatpaks in a single queue, review resolved dependencies and sizes, and execute combined transactions with live progress and cancellation.
- **Full Flatpak support (`--system` & `--user`)**: manage applications and toggle runtime visibility, choose installation scope per action or set a default scope in **Preferences**, inspect sandbox permissions (highlighting broad host/home/X11 access), install local `.flatpak` bundles and `.flatpakref` files (with drag-and-drop), and configure **Flatpak Remotes** (including one-click Flathub setup).
- **Safety first**: the GUI never runs as `root`; reinforced confirmation before removing critical system packages (`kernel`, `plasma`, `kwin`, `systemd`, `dnf5`) and explicit OpenPGP key fingerprint confirmation.
- **Full RPM system management**: comps groups and desktop environments, RPM repositories & COPR, CVE security advisories and errata, transaction history (`undo` / `redo` / dry-run preview), offline updates, unneeded package cleanup (`autoremove`), `versionlock`, install reason (`dnf5 mark`), local `.rpm` installation (with drag-and-drop), and an expandable console showing the equivalent `dnf5` / `flatpak` commands.
- **Desktop polish & i18n**: native Qt 6 style & palette respect on **GNOME**, **KDE Plasma**, and **COSMIC** with automatic light/dark detection, in-app **Preferences** theme & Flatpak scope switcher (`Ctrl+,`), command palette (`Ctrl+K`), persistent layout/columns via `QSettings`, and full English + Spanish translations via Qt Linguist `.ts`/`.qm` catalogs.

## What's New in v0.2.2

- **GNOME & Breeze toolbar theme fix**: moves the main toolbar out of `QMainWindow`'s Breeze `ToolsArea` and resolves explicit theme palette colors so the toolbar, buttons, and icons properly follow GNOME/system light and dark modes as well as in-app **Preferences** toggles.
- **Native GNOME desktop typography**: reads `org.gnome.desktop.interface font-name` (`Adwaita Sans`) and guards against Qt 6 falling back to monospace (`Adwaita Mono`), matching HTML package descriptions to the active UI font.
- **Streamlined toolbar & Tools menu**: shows **Upgrade all** only when upgradable packages exist; moves **Groups**, **Repositories**, **Columns** (submenu), and **Command palette** into the **Tools** menu; fixes the black background on the **Groups** icon under Adwaita.
- **Cleaner window layout**: drops stale `QMainWindow` `window/state` restoration to eliminate the empty vertical gap between the titlebar and toolbar.

## Running from source

```bash
cd paquetero

# Safe simulation mode (no system changes)
PYTHONPATH=src python3 -m paquetero --mock --mock-scale 75000

# Live D-Bus + Flatpak mode (strictly read-only)
PYTHONPATH=src python3 -m paquetero --live-readonly

# Full live mode (PolicyKit authorization for mutating RPM & Flatpak transactions)
PYTHONPATH=src python3 -m paquetero --live
```

Force Spanish UI when testing on an English locale:

```bash
LANG=es_ES.UTF-8 PYTHONPATH=src python3 -m paquetero --mock
```

## Running the test suite

```bash
cd paquetero
PYTHONPATH=src QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v
```

## Updating translations

```bash
python3 scripts/extract_i18n.py
python3 scripts/compile_qm.py
```

## Installing on Fedora via RPM / COPR

Build a source & binary RPM locally:

```bash
mkdir -p ~/rpmbuild/{SOURCES,SRPMS,RPMS}
tar --exclude-vcs --exclude=__pycache__ --exclude=dist -czf ~/rpmbuild/SOURCES/paquetero-0.2.2.tar.gz \
  --transform 's,^paquetero,paquetero-0.2.2,' -C .. paquetero
rpmbuild -ba paquetero.spec
rpmlint ~/rpmbuild/RPMS/noarch/paquetero-0.2.2-*.noarch.rpm
```

Install from Fedora COPR (once published from `https://github.com/icapoc/paquetero`):

```bash
sudo dnf copr enable icapoc/paquetero
sudo dnf install paquetero
```

Publish to Fedora COPR:

```bash
copr-cli create paquetero --chroot fedora-45-x86_64 --chroot fedora-rawhide-x86_64
copr-cli build paquetero ~/rpmbuild/SRPMS/paquetero-0.2.2-*.src.rpm
```

## License

Licensed under **GPL-3.0-or-later**. See [LICENSE](LICENSE).
