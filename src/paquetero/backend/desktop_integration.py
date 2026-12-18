"""Integración D-Bus de escritorio (notificaciones y reinicio GNOME/KDE/logind)."""

from __future__ import annotations

import contextlib
import os

from dbus_fast import BusType, Message, MessageType, Variant
from dbus_fast.aio import MessageBus


async def send_desktop_notification(
    title: str,
    body: str,
    *,
    app_name: str = "Paquetero",
    icon: str = "io.github.paquetero.Paquetero",
    urgency: int = 1,
    timeout_ms: int = 8000,
) -> bool:
    """Envía una notificación freedesktop (org.freedesktop.Notifications.Notify) en GNOME/KDE."""
    bus: MessageBus | None = None
    try:
        bus = await MessageBus(bus_type=BusType.SESSION).connect()
        hints = {
            "urgency": Variant("y", max(0, min(2, int(urgency)))),
            "desktop-entry": Variant("s", "io.github.paquetero.Paquetero"),
        }
        msg = Message(
            destination="org.freedesktop.Notifications",
            path="/org/freedesktop/Notifications",
            interface="org.freedesktop.Notifications",
            member="Notify",
            signature="susssasa{sv}i",
            body=[app_name, 0, icon, title, body, [], hints, int(timeout_ms)],
        )
        reply = await bus.call(msg)
        return reply.message_type != MessageType.ERROR
    except Exception:
        return False
    finally:
        if bus is not None:
            with contextlib.suppress(Exception):
                bus.disconnect()


async def _call_session_method(
    destination: str,
    path: str,
    interface: str,
    member: str,
) -> bool:
    bus: MessageBus | None = None
    try:
        bus = await MessageBus(bus_type=BusType.SESSION).connect()
        reply = await bus.call(
            Message(
                destination=destination,
                path=path,
                interface=interface,
                member=member,
            )
        )
        return reply.message_type != MessageType.ERROR
    except Exception:
        return False
    finally:
        if bus is not None:
            with contextlib.suppress(Exception):
                bus.disconnect()


async def request_desktop_reboot() -> tuple[bool, str]:
    """Solicita reinicio al entorno GNOME/KDE o mediante systemd-logind."""
    desktop = (
        f"{os.environ.get('XDG_CURRENT_DESKTOP', '')} {os.environ.get('DESKTOP_SESSION', '')}"
    ).lower()

    if "gnome" in desktop:
        if await _call_session_method(
            "org.gnome.SessionManager",
            "/org/gnome/SessionManager",
            "org.gnome.SessionManager",
            "Reboot",
        ):
            return True, "System reboot requested."

    if "kde" in desktop or "plasma" in desktop:
        if await _call_session_method(
            "org.kde.Shutdown",
            "/Shutdown",
            "org.kde.Shutdown",
            "logoutAndReboot",
        ):
            return True, "System reboot requested."

    bus: MessageBus | None = None
    try:
        bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        reply = await bus.call(
            Message(
                destination="org.freedesktop.login1",
                path="/org/freedesktop/login1",
                interface="org.freedesktop.login1.Manager",
                member="Reboot",
                signature="b",
                body=[True],
            )
        )
        if reply.message_type == MessageType.ERROR:
            detail = str(reply.body[0]) if reply.body else (reply.error_name or "D-Bus error")
            return False, f"Could not request reboot: {detail}"
        return True, "System reboot requested."
    except Exception as exc:
        return False, f"Could not request reboot: {exc}"
    finally:
        if bus is not None:
            with contextlib.suppress(Exception):
                bus.disconnect()
