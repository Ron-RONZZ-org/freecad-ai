"""The explicit sandbox-skip confirmation dialog (fake PySide6, no display)."""

import importlib
import sys
import types

import pytest


class _Box:
    next_result = None
    last = None

    Yes = 1
    No = 2
    Warning = 3

    def __init__(self, parent=None):
        self.parent = parent
        self.icon = None
        self.title = ""
        self.text = ""
        self.informative = ""
        self.default = None
        self.buttons = None
        type(self).last = self

    def setIcon(self, icon):
        self.icon = icon

    def setWindowTitle(self, title):
        self.title = title

    def setText(self, text):
        self.text = text

    def setInformativeText(self, text):
        self.informative = text

    def setStandardButtons(self, buttons):
        self.buttons = buttons

    def setDefaultButton(self, button):
        self.default = button

    def exec(self):
        return type(self).next_result


@pytest.fixture
def fake_qt(monkeypatch):
    qt_widgets = types.ModuleType("PySide6.QtWidgets")
    qt_widgets.QMessageBox = _Box
    qt_core = types.ModuleType("PySide6.QtCore")
    qt_gui = types.ModuleType("PySide6.QtGui")
    pyside = types.ModuleType("PySide6")
    pyside.QtWidgets = qt_widgets
    pyside.QtCore = qt_core
    pyside.QtGui = qt_gui
    monkeypatch.setitem(sys.modules, "PySide6", pyside)
    monkeypatch.setitem(sys.modules, "PySide6.QtWidgets", qt_widgets)
    monkeypatch.setitem(sys.modules, "PySide6.QtCore", qt_core)
    monkeypatch.setitem(sys.modules, "PySide6.QtGui", qt_gui)
    monkeypatch.delitem(sys.modules, "freecad_ai.ui.compat", raising=False)
    monkeypatch.delitem(sys.modules, "freecad_ai.ui.sandbox_confirm",
                        raising=False)
    return _Box


def test_yes_means_explicit_approval(fake_qt):
    fake_qt.next_result = _Box.Yes
    from freecad_ai.ui.sandbox_confirm import confirm_skip_precheck
    assert confirm_skip_precheck(None, "WaterCup") is True
    box = _Box.last
    assert "WaterCup" in box.text
    assert box.default == _Box.No
    assert "session" in box.informative
    assert "Static validation" in box.informative


def test_no_leaves_the_precheck_in_place(fake_qt):
    fake_qt.next_result = _Box.No
    from freecad_ai.ui.sandbox_confirm import confirm_skip_precheck
    assert confirm_skip_precheck(None, "WaterCup") is False
