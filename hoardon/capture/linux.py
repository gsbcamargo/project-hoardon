"""GTK display choice and direct game-window capture on XWayland."""
import os
import subprocess
import sys


def wayland_session():
    return sys.platform.startswith("linux") and (
        os.environ.get("XDG_SESSION_TYPE") == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY"))
    )


def prefer_x11():
    """Run before importing GTK. Let GDK try native Wayland if XWayland is unavailable."""
    if wayland_session() and os.environ.get("DISPLAY"):
        os.environ.setdefault("GDK_BACKEND", "x11,wayland")


def game_window_id():
    """Find exactly one visible game without activating it."""
    try:
        result = subprocess.run(
            ["xdotool", "search", "--onlyvisible", "--name", "^Project Gorgon$"],
            stdout=subprocess.PIPE, timeout=2, check=False,
        )
    except FileNotFoundError as error:
        raise RuntimeError("Install xdotool for XWayland map capture, or use an X11 session.") from error
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError("Could not run xdotool to find Project Gorgon.") from error
    ids = result.stdout.split()
    if result.returncode or len(ids) != 1 or not ids[0].isdigit():
        raise RuntimeError("Show one Project Gorgon window on XWayland, then try the overlay again.")
    return int(ids[0])


def game_window(display):
    from gi.repository import GdkX11

    window = GdkX11.X11Window.foreign_new_for_display(display, game_window_id())
    if window is None:
        raise RuntimeError("Project Gorgon closed. Reopen the game and try the overlay again.")
    return window


def game_region(window, x, y, width, height):
    """Translate desktop coordinates without reading outside the game window."""
    if window.is_destroyed() or not window.is_viewable():
        return None
    valid, left, top = window.get_origin()
    x, y = x - left, y - top
    if not valid or min(x, y) < 0 or x + width > window.get_width() or y + height > window.get_height():
        return None
    return x, y, width, height
