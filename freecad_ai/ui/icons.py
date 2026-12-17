"""Icon assets for the workbench UI.

Lucide icons (https://lucide.dev, ISC licence — see
``resources/icons/lucide/LICENSE``) live as plain SVGs under the workbench's
``resources/icons/lucide/`` directory so no runtime dependency is needed.
The helpers here render them for QPushButton/QIcon use and can recolour a
monochrome SVG to follow the active FreeCAD theme.
"""

import os

from .compat import QtCore, QtGui

# <repo>/freecad_ai/ui/icons.py -> <repo>/resources/icons/lucide
_ICON_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "resources", "icons", "lucide")


def icon_path(name):
    """Filesystem path of a bundled icon, or "" when it is missing."""
    path = os.path.join(_ICON_DIR, f"{name}.svg")
    return path if os.path.exists(path) else ""


def tinted_pixmap(name, color, size=16):
    """Render ``name`` at ``size`` px, recoloured to ``color``.

    Empty QPixmap when the icon file is missing or cannot be rendered, so
    callers can fall back to text without crashing.
    """
    path = icon_path(name)
    if not path:
        return QtGui.QPixmap()
    source = QtGui.QIcon(path).pixmap(size, size)
    if source.isNull():
        return source
    out = QtGui.QPixmap(source.size())
    out.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(out)
    try:
        painter.drawPixmap(0, 0, source)
        painter.setCompositionMode(QtGui.QPainter.CompositionMode_SourceIn)
        painter.fillRect(out.rect(), QtGui.QColor(color))
    finally:
        painter.end()
    return out


def themed_icon(name, color=None, size=18):
    """QIcon for a button; recoloured when ``color`` is given."""
    if color is None:
        path = icon_path(name)
        return QtGui.QIcon(path) if path else QtGui.QIcon()
    pixmap = tinted_pixmap(name, color, size)
    return QtGui.QIcon(pixmap) if not pixmap.isNull() else QtGui.QIcon()
