"""Render a TechDraw page to PNG for visual inspection."""

import base64
import os
import tempfile

from .common import import_techdraw_gui


def render_page_preview(page, width=1400, techdraw_gui=None):
    """Render *page* to a PNG and return it base64-encoded.

    Runs inside the GUI process (TechDrawGui + QtSvg).  Raises RuntimeError
    when the GUI/QtSvg stack is unavailable — the caller decides whether a
    preview is optional (export_drawing) or required (preview_drawing).
    """
    if techdraw_gui is None:
        techdraw_gui = import_techdraw_gui()
    try:
        from PySide6 import QtCore, QtGui, QtSvg
    except Exception as exc:  # pragma: no cover - depends on FreeCAD build
        raise RuntimeError(f"QtSvg is unavailable for preview: {exc}") from exc

    tmpdir = tempfile.mkdtemp(prefix="fcai_preview_")
    svg_path = os.path.join(tmpdir, "page.svg")
    try:
        try:
            page.ViewObject.update()
        except Exception:
            pass
        techdraw_gui.exportPageAsSvg(page, svg_path)
        if not os.path.isfile(svg_path) or os.path.getsize(svg_path) == 0:
            raise RuntimeError("TechDraw exported an empty SVG for preview")
        renderer = QtSvg.QSvgRenderer(svg_path)
        size = renderer.defaultSize()
        if size.width() <= 0 or size.height() <= 0:
            raise RuntimeError("SVG preview has no intrinsic size")
        width = max(64, int(width))
        height = max(1, int(round(width * size.height() / float(size.width()))))
        image = QtGui.QImage(width, height, QtGui.QImage.Format_ARGB32)
        image.fill(QtGui.QColor("white"))
        painter = QtGui.QPainter(image)
        try:
            renderer.render(painter)
        finally:
            painter.end()
        buffer = QtCore.QBuffer()
        buffer.open(QtCore.QIODevice.WriteOnly)
        if not image.save(buffer, "PNG"):
            raise RuntimeError("failed to encode preview PNG")
        return base64.b64encode(bytes(buffer.data())).decode("ascii")
    finally:
        try:
            os.remove(svg_path)
        except OSError:
            pass
        try:
            os.rmdir(tmpdir)
        except OSError:
            pass


def decode_preview_png(data_b64):
    return base64.b64decode(data_b64)
