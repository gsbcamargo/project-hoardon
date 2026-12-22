"""Win32 window geometry, screen capture and survey overlay input."""
import ctypes
from ctypes import wintypes
import os

from PIL import ImageGrab


user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
user32.FindWindowW.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
user32.SetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.LONG)
user32.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
user32.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
user32.IsIconic.argtypes = (wintypes.HWND,)
user32.IsWindowVisible.argtypes = (wintypes.HWND,)


def overlay_handle(window):
    handle = user32.FindWindowW(None, window.get_title())
    owner = wintypes.DWORD()
    if not handle or not user32.GetWindowThreadProcessId(handle, ctypes.byref(owner)) or owner.value != os.getpid():
        raise RuntimeError("Could not locate the tracker's survey overlay.")
    return handle


def pass_clicks(window, enabled):
    # A layered Win32 window needs WS_EX_TRANSPARENT to pass even painted
    # pixels through to another process. Keep the other GTK styles intact.
    handle = overlay_handle(window)
    ex_style = -20
    transparent = 0x20
    layered = 0x80000
    style = user32.GetWindowLongW(handle, ex_style)
    updated = style | layered | transparent if enabled else style & ~transparent
    ctypes.set_last_error(0)
    if not user32.SetWindowLongW(handle, ex_style, updated) and ctypes.get_last_error():
        raise ctypes.WinError(ctypes.get_last_error())


def client_box(handle):
    if not handle or user32.IsIconic(handle) or not user32.IsWindowVisible(handle):
        return None
    client = wintypes.RECT()
    point = wintypes.POINT()
    if not user32.GetClientRect(handle, ctypes.byref(client)) or not user32.ClientToScreen(handle, ctypes.byref(point)):
        return None
    if client.right <= 0 or client.bottom <= 0:
        return None
    return point.x, point.y, point.x + client.right, point.y + client.bottom


def game_frame(window_id):
    handle = int(window_id, 0) if window_id else user32.FindWindowW(None, "Project Gorgon")
    box = client_box(handle)
    return ImageGrab.grab(bbox=box, all_screens=True) if box else None


def capture_map(window, left, top, width, height):
    from gi.repository import GdkPixbuf, GLib

    box = client_box(overlay_handle(window))
    if not box:
        return None
    # GTK uses logical units, while the screenshot uses desktop pixels.
    sx = (box[2] - box[0]) / window.get_allocated_width()
    sy = (box[3] - box[1]) / window.get_allocated_height()
    x, y = box[0] + round(left * sx), box[1] + round(top * sy)
    bounds = (x, y, x + round(width * sx), y + round(height * sy))
    image = ImageGrab.grab(bbox=bounds, all_screens=True).convert("RGB")
    return GdkPixbuf.Pixbuf.new_from_bytes(
        GLib.Bytes.new(image.tobytes()), GdkPixbuf.Colorspace.RGB, False, 8,
        image.width, image.height, image.width * 3
    )
