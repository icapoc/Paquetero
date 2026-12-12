# Auditoría de API D-Bus y PoC — Paquetero (Fedora 45)

Fecha de inspección: **2026-12-11**  
Sistema verificado: **Fedora Linux 45 (Workstation Edition)**  
Versiones reales inspeccionadas:
- `dnf5` / `dnf5daemon-server`: `5.4.9.0-1.fc45`
- `python3-pyside6` / `qt6-qtbase`: `6.11.2`
- `python3-dbus-fast`: `5.0.22-1.20260913gitv5.0.22.fc45`

---

## 1. Evaluación de librería D-Bus para Qt 6

| Criterio | `dbus-fast` (`python3-dbus-fast` 5.0.22) | `python-dbus` (`dbus-python` 1.5.1) |
|---|---|---|
| Disponibilidad en repositorios de Fedora 45 | Sí (`python3-dbus-fast`, Cython + Python) | Sí (`python3-dbus`) |
| Integración con el loop de Qt 6 | `PySide6.QtAsyncio.QAsyncioEventLoop` (6.11.2) lanza `NotImplementedError` en `add_reader`/`create_unix_connection` y `python3-qasync` no existe en Fedora 45. Se integra limpiamente corriendo un `asyncio` `SelectorEventLoop` en un hilo dedicado (`AsyncQtBridge`) comunicado con `QtCore.Signal` (`QueuedConnection`). | Integración directa con `DBusGMainLoop(set_as_default=True)` gracias a `QEventDispatcherGlib` en Fedora. |
| Rendimiento y no bloqueo en `list_fd` | Toda la deserialización D-Bus y el parseo incremental de ~96.000 JSON ocurren fuera del hilo de interfaz gráfica. | Callbacks D-Bus y lectura del pipe requieren worker manual separado en `QThreadPool`. |
| Paso de descriptores Unix (`h`) | Soportado (`negotiate_unix_fd=True`, `Message(..., unix_fds=[w_fd])`). | Soportado (`dbus.types.UnixFd`). |
| Mantenimiento | Activo, moderno, tipado. | En modo mantenimiento. |

**Decisión adoptada**: `dbus-fast` en un hilo `asyncio` dedicado (`paquetero.backend.async_bridge.AsyncQtBridge`) conectado a `QtCore.QObject` mediante señales `QueuedConnection`. Toda la lógica D-Bus queda encapsulada en `paquetero.backend.dbus_client`.

---

## 2. Discrepancias reales detectadas en `dnf5daemon-server` 5.4.9.0

1. **`org.rpm.dnf.v0.Offline.xml` invertido**: el XML instalado en `/usr/share/dbus-1/interfaces/org.rpm.dnf.v0.Offline.xml` invierte los argumentos de `clean` y `clean_with_options`. La introspección viva del daemon confirma las firmas reales:
   - `Offline.clean() -> (b success, s error_msg)`
   - `Offline.clean_with_options(a{sv} options) -> (b success, s error_msg)`
2. **Señal `write_to_fd_finished` ausente en introspección viva**: figura en `org.rpm.dnf.v0.rpm.Rpm.xml` y en `man 8 dnf5daemon-dbus-api`, pero no en la introspección viva de la sesión en `5.4.9.0`. `Dnf5DbusClient.list_packages_fd` detecta la finalización por **EOF real del pipe** tras cerrar nuestro extremo de escritura.
3. **`rpm.Repo.list` sin `repo_attrs`**: si se omite `repo_attrs`, el daemon devuelve únicamente `{"id": ...}` (sin `name` ni `enabled`). `Dnf5DbusClient.list_repos` solicita explícitamente los 10 atributos principales por defecto.
4. **Grupos comps (`@grupo`) vía `rpm.Rpm.install`**: comprobado empíricamente en seco (`Goal.resolve`) con `@3d-printing`: el daemon resuelve nativamente `Group` + sus `848` paquetes sin error (`result_code=0`). Aun así, `Dnf5CliAdapter` mantiene soporte para `dnf5 group` y es obligatorio para `dnf5 environment` (entornos comps).
5. **Severidades de `Advisory.list`**: el daemon las devuelve capitalizadas (`"Low"`, `"Important"`, `"None"`), mientras que los filtros de entrada esperan minúsculas (`"critical"`, `"important"`, `"moderate"`, `"low"`, `"none"`).

---

## 3. Tabla completa: Función pedida → Método D-Bus → Alternativa CLI

| Función pedida | Interfaz / Método o Señal D-Bus (`org.rpm.dnf.v0`) | Alternativa CLI (`Dnf5CliAdapter`) | Polkit / Privilegios |
|---|---|---|---|
| Sesión y repositorios en memoria | `SessionManager.open_session`, `close_session`; `Base.read_all_repos`, `clean_with_options`, `reset` | — | Sin privilegios (excepto `config` override) |
| Listar >70.000 paquetes y multiarch (`x86_64`/`i686`/`noarch`) | `rpm.Rpm.list_fd(options, h)` (streaming JSON por pipe) y `rpm.Rpm.list(options)` | — | Sin privilegios |
| Búsqueda por nombre, descripción, archivo y "qué provee" | `rpm.Rpm.list` / `list_fd` (`patterns`, `with_nevra`, `with_provides`, `with_filenames`, `with_binaries`, `whatprovides`, `icase`) | — | Sin privilegios; búsqueda de resumen/descripción también sobre caché local |
| Detalle: descripción, dependencias, inversas, archivos, changelog, versiones | `rpm.Rpm.list` con `package_attrs` completos + `whatrequires` / `whatdepends` / `whatrecommends` / `whatconflicts` / `whatobsoletes` | — | Sin privilegios |
| Instalar, quitar, actualizar, reinstalar, degradar, distro-sync | `rpm.Rpm.install`, `remove`, `upgrade`, `reinstall`, `downgrade`, `distro_sync` | — | Encolan objetivos en sesión; ejecutan en `Goal.do_transaction` |
| Resolver transacción, conflictos y tamaños | `Goal.resolve(options)`, `get_transaction_problems()`, `get_transaction_problems_string()`, `reset()` | — | Sin privilegios |
| Ejecutar transacción, progreso y cancelación | `Goal.do_transaction(options)`, `Goal.cancel()` + señales `transaction_*` en `rpm.Rpm` y `download_*` en `Base` | — | `org.rpm.dnf.v0.rpm.execute_trusted_transaction` / `execute_transaction` |
| Confirmación de claves GPG | Señal `Base.repo_key_import_request` → `rpm.Repo.confirm_key_with_options` → señal `Base.repo_key_imported` | — | `org.rpm.dnf.v0.rpm.Repo.confirm_key` |
| Instalar `.rpm` local | `rpm.Rpm.list` / `rpm.Rpm.install` con ruta local absoluta y `interactive=True` | — | `org.rpm.dnf.v0.rpm.execute_transaction` |
| Grupos comps | `comps.Group.list(options)`; instalar/quitar vía `rpm.Rpm.install(["@id"])` / `remove(["@id"])` (verificado en PoC) | Respaldo: `pkexec dnf5 -y group install/remove/upgrade <id>` | `execute_trusted_transaction` (o `pkexec`) |
| Entornos comps | **No existe en D-Bus** | Lectura: `dnf5 environment list/info`. Escritura: `pkexec dnf5 -y environment install/remove/upgrade <id>` | Solo `pkexec` para mutación |
| Repositorios: ver, habilitar, deshabilitar | `rpm.Repo.list`, `enable_with_options`, `disable_with_options` | Agregar repo externo: `pkexec dnf5 config-manager addrepo --from-repofile=...` | `org.rpm.dnf.v0.rpm.Repo.conf_write` |
| COPR: listar, habilitar, deshabilitar, quitar | **No existe en D-Bus** (solo aparecen en `Repo.list` una vez configurados) | Lectura: `dnf5 copr list`. Escritura: `pkexec dnf5 -y copr enable/disable/remove <proyecto>` | `pkexec` puntual |
| Avisos de seguridad / errata / CVE | `Advisory.list(options)` (`types`, `severities`, `reference_cves`, `reference_bzs`, `contains_pkgs`) | — | Sin privilegios |
| Historial: consultar transacciones | `History.list(options)` y `History.recent_changes(options)` | Detalle extendido: `dnf5 history info --json <ids>` | Sin privilegios |
| Historial: deshacer (`undo`) y rehacer (`redo`) | **No existe en D-Bus** | Previsualizar: `dnf5 history undo/redo --assumeno <id>`. Aplicar: `pkexec dnf5 -y history undo/redo <id>` | `pkexec` puntual |
| Actualizaciones offline | `Goal.do_transaction({"offline": True, ...})`, `Offline.get_status`, `schedule_for_next_boot`, `set_finish_action_with_options`, `cancel_with_options`, `clean_with_options` | — | Polkit del daemon; reinicio explícito |
| Autoremove | **No existe método dedicado en D-Bus** | Detección sin root: `dnf5 -C repoquery --unneeded --qf=...`. Ejecución vía `rpm.Rpm.remove` + `Goal.resolve` | Lectura sin privilegios + transacción D-Bus estándar |
| Versionlock | **No existe en D-Bus** | Lectura: `dnf5 versionlock list`. Escritura: `pkexec dnf5 versionlock add/exclude/delete/clear` | `pkexec` puntual |
| Motivo de instalación (usuario / dependencia) | Lectura: atributo `"reason"` en `rpm.Rpm.list`/`list_fd`. Escritura: **no existe en D-Bus** | `pkexec dnf5 mark user\|dependency\|weak\|group <specs>` | `pkexec` puntual |

---

## 4. Resultados empíricos del PoC (`scripts/poc_dbus.py`)

Ejecutado en modo estrictamente de **solo lectura** contra `dnf5daemon-server` `5.4.9.0`:

- **Apertura de sesión**: `0.006 s`
- **Transmisión `rpm.Rpm.list_fd`**:
  - Paquetes totales transmitidos: **96.140** (`3.609` instalados, `92.531` disponibles)
  - Distribución por arquitectura: `noarch: 50.777`, `x86_64: 34.408`, `i686: 10.954`, `src: 1`
  - Tiempo total de streaming y parseo JSON incremental: **`5.414 s`** (`20` lotes emitidos al hilo Qt)
- **Responsividad del loop Qt (`QTimer` de 20 ms)**:
  - Ticks observados durante la ejecución: `340`
  - Brecha máxima entre ticks: `320.82 ms` (en Fase 1 se reducirá aún más al evitar conservar diccionarios crudos y convertir por lotes a `@dataclass(slots=True)` compactas)
  - Pico Python (`tracemalloc`): `179.82 MiB` (durante retención de los 96k dicts crudos del PoC; `2.37 MiB` tras liberar)
  - Pico RSS del proceso (`VmHWM`): `556.68 MiB`
- **Otros subsistemas verificados en vivo**:
  - `rpm.Repo.list`: `45` repositorios (`12` habilitados, `1` COPR detectado)
  - `comps.Group.list`: `49` grupos con todos los atributos solicitados aceptados
  - `Advisory.list`: `3` avisos disponibles (`2` security, `1` enhancement)
  - `History.list(limit=5)`: transacciones reales hasta la `#376`
  - `Offline.get_status()`: `is_pending=False`
  - Prueba en seco `Goal.resolve(["@3d-printing"])` + `Goal.reset()`: `result_code=0`, `849` elementos (`848` paquetes + `1` grupo), `0` problemas.
