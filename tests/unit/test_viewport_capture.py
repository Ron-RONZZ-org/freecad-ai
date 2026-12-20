"""capture_viewport_image: 3D viewport and TechDraw sheet (MDI view) capture."""

import sys
import types

from freecad_ai.utils import viewport


class _FakePixmap:
    def __init__(self, width=1014, height=803, null=False):
        self._width = width
        self._height = height
        self._null = null
        self.scaled_with = None

    def isNull(self):
        return self._null

    def width(self):
        return self._width

    def height(self):
        return self._height

    def scaled(self, width, height, aspect, smooth):
        self.scaled_with = (width, height, aspect, smooth)
        return self

    def save(self, buffer, fmt):
        buffer.written = b"PNGDATA"
        return True


class _FakeQBuffer:
    def __init__(self):
        self.written = b""

    def open(self, mode):
        self.mode = mode

    def data(self):
        return self.written


class _FakeQMdiArea:
    pass


def _fake_compat():
    return types.SimpleNamespace(
        QtCore=types.SimpleNamespace(
            QIODevice=types.SimpleNamespace(WriteOnly=1),
            Qt=types.SimpleNamespace(KeepAspectRatio=1,
                                     SmoothTransformation=1),
            QBuffer=_FakeQBuffer,
        ),
        QtWidgets=types.SimpleNamespace(QMdiArea=_FakeQMdiArea),
    )


def _install_mdi(monkeypatch, active_view, pixmap):
    class _Widget:
        def grab(self):
            return pixmap

    class _SubWindow:
        def widget(self):
            return _Widget()

    class _MdiArea:
        def activeSubWindow(self):
            return _SubWindow()

    class _MainWindow:
        def findChild(self, _cls):
            return _MdiArea()

    gui = types.SimpleNamespace(
        ActiveDocument=types.SimpleNamespace(ActiveView=active_view),
        getMainWindow=lambda: _MainWindow(),
    )
    monkeypatch.setitem(sys.modules, "FreeCADGui", gui)
    monkeypatch.setitem(sys.modules, "freecad_ai.ui.compat", _fake_compat())


def test_three_d_viewport_uses_save_image(monkeypatch):
    class _View:
        def saveImage(self, path, width, height, background):
            assert (width, height, background) == (100, 80, "White")
            with open(path, "wb") as f:
                f.write(b"SAVEDPNG")

    gui = types.SimpleNamespace(
        ActiveDocument=types.SimpleNamespace(ActiveView=_View()),
        getMainWindow=lambda: None,
    )
    monkeypatch.setitem(sys.modules, "FreeCADGui", gui)
    assert viewport.capture_viewport_image(100, 80, "White") == b"SAVEDPNG"


def test_techdraw_sheet_falls_back_to_mdi_widget_grab(monkeypatch):
    # TechDraw's active MDI view (MDIViewPage) has no saveImage method.
    pixmap = _FakePixmap(1014, 803)
    _install_mdi(monkeypatch, types.SimpleNamespace(), pixmap)

    image = viewport.capture_viewport_image(400, 300)

    assert image == b"PNGDATA"
    assert pixmap.scaled_with is not None
    assert pixmap.scaled_with[:2] == (400, 300)


def test_small_sheet_is_not_upscaled(monkeypatch):
    pixmap = _FakePixmap(320, 240)
    _install_mdi(monkeypatch, types.SimpleNamespace(), pixmap)

    assert viewport.capture_viewport_image(800, 600) == b"PNGDATA"
    assert pixmap.scaled_with is None


def test_failed_save_image_falls_back_to_mdi_grab(monkeypatch):
    class _BrokenView:
        def saveImage(self, *_args):
            raise RuntimeError("no such method")

    pixmap = _FakePixmap(1014, 803)
    _install_mdi(monkeypatch, _BrokenView(), pixmap)

    assert viewport.capture_viewport_image(400, 300) == b"PNGDATA"
    assert pixmap.scaled_with is not None


def test_no_gui_returns_none(monkeypatch):
    monkeypatch.setitem(sys.modules, "FreeCADGui", None)
    assert viewport.capture_viewport_image(400, 300) is None
