"""Provider page for Edit → Preferences → FreeCAD AI (#101).

Composes the shared ProfilePage (profile list + editor + params table + Test
Connection) and UtilityPage (utility routing + Test Reranker) into one
preference page. The Settings dialog hosts the same two pages in its
Profile tab and Global tab respectively.
"""

from ..compat import QtWidgets, QtCore
from .base import SettingsPage
from .profile_page import ProfilePage, _TestConnectionThread  # noqa: F401
from .utility_page import UtilityPage, _TestRerankerThread  # noqa: F401

QVBoxLayout = QtWidgets.QVBoxLayout


class ProviderPage(SettingsPage):
    """Preferences page: profile editor plus utility models."""

    busyChanged = QtCore.Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._baseline = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.profile_page = ProfilePage()
        self.utility_page = UtilityPage()
        self.profile_page.busyChanged.connect(self.busyChanged.emit)
        self.profile_page.profileRenamed.connect(
            self.utility_page.on_profile_renamed)
        self.profile_page.profileDeleted.connect(
            self.utility_page.on_profile_deleted)
        self.profile_page.profileLabelsChanged.connect(
            self.utility_page.set_profile_labels)
        self.utility_page.set_profile_source(self.profile_page)
        layout.addWidget(self.profile_page)
        layout.addWidget(self.utility_page)

        # Older name used by tests and the dialog's geometry checks.
        self.section = self.profile_page

    def __getattr__(self, name):
        for attr in ("profile_page", "utility_page"):
            child = self.__dict__.get(attr)
            if child is not None and hasattr(child, name):
                return getattr(child, name)
        raise AttributeError(name)

    def load(self, cfg, label=None):
        self._baseline = None
        self.profile_page.load(cfg, label=label)
        self.utility_page.load(cfg)
        self.utility_page.set_profile_labels(list(self.profile_page.profiles()))
        self._baseline = True

    def is_dirty(self):
        return (self._baseline is not None
                and (self.profile_page.is_dirty()
                     or self.utility_page.is_dirty()))

    def apply_to(self, cfg):
        if not self.is_dirty():
            return
        self.utility_page.apply_to(cfg)
        self.profile_page.apply_to(cfg)

    def view_label(self):
        return self.profile_page.view_label()
