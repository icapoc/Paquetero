%global app_id io.github.paquetero.Paquetero

Name:           paquetero
Version:        0.1.1
Release:        1%{?dist}
Summary:        Graphical RPM package manager for Fedora over dnf5daemon

License:        GPL-3.0-or-later
URL:            https://github.com/icapoc/paquetero
Source0:        %{url}/archive/v%{version}/%{name}-%{version}.tar.gz

BuildArch:      noarch

BuildRequires:  appstream
BuildRequires:  desktop-file-utils
BuildRequires:  pyproject-rpm-macros
BuildRequires:  python3-devel
BuildRequires:  python3-dbus-fast >= 5.0
BuildRequires:  python3-pyside6 >= 6.6

Requires:       dnf5
Requires:       dnf5daemon-server
Requires:       hicolor-icon-theme
Requires:       polkit
Requires:       python3-dbus-fast >= 5.0
Requires:       python3-pyside6 >= 6.6

%description
Paquetero is a graphical RPM package manager for Fedora built with Python 3,
PySide6 (Qt Widgets), and dnf5daemon-server over D-Bus with PolicyKit
authorization and native KDE Plasma Breeze integration.

It provides a Synaptic-style change queue with full transaction preview,
multi-architecture support (x86_64, i686, and architecture-independent),
comps groups/environments, repository and COPR management, CVE security
advisories, transaction history undo/redo, offline updates, unneeded-package
cleanup, package version locking, local RPM installs, an expandable dnf5
command console, automatic GNOME/KDE light and dark theme detection, and
English/Spanish Qt translations.

%prep
%autosetup

%generate_buildrequires
%pyproject_buildrequires

%build
%pyproject_wheel
if command -v lrelease-qt6 >/dev/null 2>&1; then
    for ts in i18n/*.ts; do
        lrelease-qt6 "${ts}" -qm "${ts%.ts}.qm"
    done
else
    %{python3} scripts/compile_qm.py
fi

%install
%pyproject_install
%pyproject_save_files paquetero

install -Dpm 0644 data/%{app_id}.desktop \
    %{buildroot}%{_datadir}/applications/%{app_id}.desktop
install -Dpm 0644 data/%{app_id}.metainfo.xml \
    %{buildroot}%{_datadir}/metainfo/%{app_id}.metainfo.xml
install -Dpm 0644 data/icons/hicolor/scalable/apps/%{app_id}.svg \
    %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/%{app_id}.svg
install -Dpm 0644 data/icons/hicolor/64x64/apps/%{app_id}.png \
    %{buildroot}%{_datadir}/icons/hicolor/64x64/apps/%{app_id}.png
install -Dpm 0644 data/icons/hicolor/128x128/apps/%{app_id}.png \
    %{buildroot}%{_datadir}/icons/hicolor/128x128/apps/%{app_id}.png

install -d %{buildroot}%{_datadir}/paquetero/i18n
install -pm 0644 i18n/*.ts %{buildroot}%{_datadir}/paquetero/i18n/
if ls i18n/*.qm >/dev/null 2>&1; then
    install -pm 0644 i18n/*.qm %{buildroot}%{_datadir}/paquetero/i18n/
fi

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/%{app_id}.desktop
appstreamcli validate --no-net --explain \
    %{buildroot}%{_datadir}/metainfo/%{app_id}.metainfo.xml
QT_QPA_PLATFORM=offscreen PYTHONPATH=%{buildroot}%{python3_sitelib} \
    %{python3} -m unittest discover -s tests -v

%files -f %{pyproject_files}
%license LICENSE
%doc README.md docs/api_audit.md
%{_bindir}/paquetero
%{_datadir}/applications/%{app_id}.desktop
%{_datadir}/metainfo/%{app_id}.metainfo.xml
%{_datadir}/icons/hicolor/scalable/apps/%{app_id}.svg
%{_datadir}/icons/hicolor/64x64/apps/%{app_id}.png
%{_datadir}/icons/hicolor/128x128/apps/%{app_id}.png
%{_datadir}/paquetero/

%changelog
* Mon Dec 14 2026 Paquetero Contributors <paquetero@users.noreply.github.com> - 0.1.1-1
- Add 64x64 and 128x128 PNG icons and AppStream screenshots for GNOME Software

* Fri Dec 11 2026 Paquetero Contributors <paquetero@users.noreply.github.com> - 0.1.0-1
- Initial release 0.1.0 for Fedora 45 with dnf5daemon-server D-Bus backend
- Virtualized package table (>75k entries), Synaptic queue, polkit transactions
- Comps groups, repos/COPR, advisories/CVE, history undo/redo, offline updates
- Autoremove, versionlock, install reason, QSettings layout persistence, i18n
