"""Bundled Lucide icon assets and the recolouring helper."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

try:
    from PySide6 import QtGui, QtWidgets
except ImportError:
    try:
        from PySide2 import QtGui, QtWidgets  # noqa: F401
    except ImportError:
        pytest.skip("PySide6/PySide2 not available", allow_module_level=True)

from freecad_ai.ui import icons  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


def test_bundled_icons_exist():
    for name in ("copy", "plus", "minus", "arrow-up", "arrow-down", "square"):
        assert icons.icon_path(name), f"missing bundled icon {name}"
        assert os.path.exists(icons.icon_path(name))


def test_licence_file_ships_with_the_icons():
    assert os.path.exists(os.path.join(os.path.dirname(
        icons.icon_path("copy")), "LICENSE"))


def test_unknown_icon_is_empty_not_a_crash(qapp):
    assert icons.icon_path("no-such-icon") == ""
    assert icons.themed_icon("no-such-icon").isNull()
    assert icons.tinted_pixmap("no-such-icon", "#ffffff").isNull()


def test_tinted_pixmap_renders(qapp):
    pm = icons.tinted_pixmap("copy", "#ff0000", 16)
    assert not pm.isNull()
    assert pm.width() == 16 and pm.height() == 16
    image = pm.toImage()
    reds = sum(
        1 for y in range(image.height()) for x in range(image.width())
        if image.pixelColor(x, y).alpha() > 0
        and image.pixelColor(x, y).red() > 200
        and image.pixelColor(x, y).green() < 60)
    assert reds > 0, "tinted icon has no pixels in the requested colour"


def test_themed_icon_is_not_null(qapp):
    icon = icons.themed_icon("arrow-up", "#ffffff", 16)
    assert not icon.isNull()
