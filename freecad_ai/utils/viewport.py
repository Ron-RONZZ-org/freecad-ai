"""Viewport capture and image utilities.

Provides helpers for capturing the active FreeCAD view (the 3D viewport or
a TechDraw sheet) and converting/resizing images for use in the chat pipeline.
"""

import base64
import os
import tempfile

# Resolution presets: name -> (width, height)
RESOLUTION_PRESETS = {
    "low": (400, 300),
    "medium": (800, 600),
    "high": (1280, 960),
}


def _grab_active_mdi_view(width: int, height: int) -> bytes | None:
    """Grab the active MDI subwindow (e.g. a TechDraw sheet) as PNG bytes.

    ``View3DInventor`` exposes ``saveImage``; a TechDraw page's MDI view
    (``MDIViewPage``) does not, so the Qt widget has to be grabbed instead.
    Returns None without a GUI, Qt, or an active subwindow.
    """
    try:
        from ..ui.compat import QtCore, QtWidgets
    except Exception:
        return None
    try:
        import FreeCADGui as Gui
        main_window = Gui.getMainWindow()
    except Exception:
        return None
    if main_window is None:
        return None
    mdi_area = main_window.findChild(QtWidgets.QMdiArea)
    if mdi_area is None:
        return None
    sub_window = mdi_area.activeSubWindow()
    if sub_window is None:
        return None
    widget = sub_window.widget()
    if widget is None:
        widget = sub_window
    pixmap = widget.grab()
    if pixmap.isNull():
        return None
    if width and height and (
            pixmap.width() > width or pixmap.height() > height):
        pixmap = pixmap.scaled(width, height, QtCore.Qt.KeepAspectRatio,
                               QtCore.Qt.SmoothTransformation)
    buffer = QtCore.QBuffer()
    buffer.open(QtCore.QIODevice.WriteOnly)
    if not pixmap.save(buffer, "PNG"):
        return None
    return bytes(buffer.data())


def capture_viewport_image(width: int = 800, height: int = 600,
                           background: str = "Current") -> bytes | None:
    """Capture the active FreeCAD view as PNG bytes.

    Uses ``saveImage`` on the 3D viewport; when the active view is a TechDraw
    sheet (or another MDI view without it), falls back to grabbing the active
    MDI subwindow. Returns None if no active view is available.
    """
    try:
        import FreeCADGui as Gui
    except ImportError:
        return None

    if not Gui.ActiveDocument:
        return None

    view = Gui.ActiveDocument.ActiveView
    if view is not None and hasattr(view, "saveImage"):
        # Save to a temp file, read bytes, clean up
        fd, tmp_path = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        try:
            view.saveImage(tmp_path, width, height, background)
            with open(tmp_path, "rb") as f:
                return f.read()
        except Exception:
            pass  # fall through to the MDI grab below
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    return _grab_active_mdi_view(width, height)


def resize_image_bytes(data: bytes, max_width: int, max_height: int) -> bytes:
    """Resize image bytes (any format) to fit within max dimensions, preserving aspect ratio.

    Returns PNG bytes. If the image already fits, it is returned as PNG without upscaling.
    Uses QImage from Qt (available in FreeCAD environment).
    """
    from ..ui.compat import QtGui, QtCore

    img = QtGui.QImage()
    img.loadFromData(data)
    if img.isNull():
        return data  # Can't decode — return original

    w, h = img.width(), img.height()
    if w <= max_width and h <= max_height:
        # Already fits — just convert to PNG if not already
        pass
    else:
        img = img.scaled(max_width, max_height, QtCore.Qt.KeepAspectRatio,
                         QtCore.Qt.SmoothTransformation)

    # Convert QImage to PNG bytes
    buf = QtCore.QBuffer()
    buf.open(QtCore.QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def image_to_base64_png(image_bytes: bytes) -> str:
    """Encode raw image bytes as a base64 string."""
    return base64.b64encode(image_bytes).decode("ascii")


def to_content_block(image: dict) -> dict:
    """Normalize a tool-result image to a conversation image block.

    ``ToolResult.images`` uses ``mimeType`` (the MCP spelling); the API
    converters in ``core/conversation.py`` read ``media_type``. Accept both
    and raise a clear error for a malformed entry instead of silently
    dropping the image.
    """
    mime_type = image.get("media_type") or image.get("mimeType")
    data = image.get("data")
    if not mime_type or not data:
        raise ValueError(
            "image block needs a mime type and base64 data, got keys: "
            + ", ".join(sorted(image))
        )
    return {"type": "image", "media_type": mime_type, "data": data}


def make_image_content_block(image_bytes: bytes) -> dict:
    """Create an image content block dict from raw image bytes.

    Returns a dict suitable for inclusion in a message's content list:
    {"type": "image", "source": "base64", "media_type": "image/png", "data": "..."}
    """
    return {
        "type": "image",
        "source": "base64",
        "media_type": "image/png",
        "data": image_to_base64_png(image_bytes),
    }
