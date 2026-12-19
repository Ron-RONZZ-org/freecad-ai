"""The workbench's Settings dialog (gear button, FreeCADAI_OpenSettings).

A frame around the shared settings pages that Edit → Preferences → FreeCAD
AI also shows (#101): five tabs (Global, Profile, Storage, Connect, MCP), one save,
one notify, and the one thing only a dialog can do — vetoing OK on a
profile that cannot work. The pages own every field; OK writes only what
changed.
"""

from .compat import QtWidgets
from ..i18n import translate
from ..config import get_config, notify_config_changed, save_current_config
from ..config_io import (
    ConfigIOError, apply_settings, import_settings, reset_settings,
    write_settings_export)
from .profile_editor import ProfileEditor
from .settings_pages import BehaviorPage, StoragePage, ToolsPage
from .settings_pages.profile_page import ProfilePage
from .settings_pages.utility_page import UtilityPage
from .settings_pages.mcp_page import McpConnectionPage
from .settings_pages.connect_page import ConnectPage

QDialog = QtWidgets.QDialog
QVBoxLayout = QtWidgets.QVBoxLayout
QHBoxLayout = QtWidgets.QHBoxLayout
QPushButton = QtWidgets.QPushButton
QScrollArea = QtWidgets.QScrollArea
QTabWidget = QtWidgets.QTabWidget
QFrame = QtWidgets.QFrame
QMessageBox = QtWidgets.QMessageBox
QFileDialog = QtWidgets.QFileDialog


def _scroll(widget):
    """Put ``widget`` in a frameless vertical scroll area."""
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setWidget(widget)
    return area


class SettingsDialog(QDialog):
    """Tabbed configuration dialog for FreeCAD AI."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(translate("SettingsDialog", "FreeCAD AI Settings"))
        self.setMinimumHeight(400)
        self._build_ui()
        scroll_extent = self.style().pixelMetric(
            QtWidgets.QStyle.PM_ScrollBarExtent)
        # QTabWidget's sizeHint is the max of the scroll areas' own hints,
        # which ignore their content; size the dialog from the widest tab
        # body instead so no tab needs a horizontal scrollbar.
        width = max(
            self.sizeHint().width(),
            self._widest_tab_body() + scroll_extent + 28,
        ) + scroll_extent
        self.setMinimumWidth(width)
        w, h = self._saved_size() or (width, 700)
        avail = self.screen().availableGeometry()
        self.resize(max(width, min(w, avail.width())),
                    max(self.minimumHeight(), min(h, avail.height())))
        self._opened_size = (self.width(), self.height())
        self._load_from_config()

    @staticmethod
    def _saved_size():
        """The remembered (w, h), or None for a missing or hand-mangled value."""
        size = get_config().settings_dialog_size
        if (isinstance(size, list) and len(size) == 2
                and all(isinstance(v, int) and not isinstance(v, bool) and v > 0
                        for v in size)):
            return tuple(size)
        return None

    def _remember_size(self) -> bool:
        """Put a user-changed size into the config. True if it changed."""
        size = [self.width(), self.height()]
        cfg = get_config()
        if tuple(size) == self._opened_size or cfg.settings_dialog_size == size:
            return False
        cfg.settings_dialog_size = size
        return True

    def done(self, result):
        """Remember the size on every close: OK, Cancel, Esc or the X."""
        if self._remember_size():
            save_current_config()
        super().done(result)

    def _build_ui(self):
        outer_layout = QVBoxLayout(self)

        self.tabs = QTabWidget()

        # ── Global: everything that is neither profile-by-profile nor a
        # connection ─────────────────────────────────────────────────
        self.behavior_page = BehaviorPage()
        self.utility_page = UtilityPage()
        self.tools_page = ToolsPage()
        self.tools_page.closeHostRequested.connect(
            lambda save: self._on_close_requested(save))
        global_body = QtWidgets.QWidget()
        global_layout = QVBoxLayout(global_body)
        global_layout.setContentsMargins(0, 0, 0, 0)
        global_layout.addWidget(self.behavior_page)
        global_layout.addWidget(self.utility_page)
        global_layout.addWidget(self.tools_page)
        self.tabs.addTab(_scroll(global_body), translate("SettingsDialog", "Global"))

        # ── Profile: the ordered profile list (also the fallback order)
        # and the per-profile editor ─────────────────────────────────
        self.profile_page = ProfilePage()
        self.profile_page.busyChanged.connect(
            lambda busy: (self.save_btn.setEnabled(not busy),
                          self.cancel_btn.setEnabled(not busy)))
        self.tabs.addTab(
            _scroll(self.profile_page), translate("SettingsDialog", "Profile"))

        # ── Storage: paths and retention policy ─────────────────────
        self.storage_page = StoragePage()
        self.tabs.addTab(
            _scroll(self.storage_page),
            translate("SettingsDialog", "Storage"))

        # ── Connect: external agent bridge ──────────────────────────
        self.connect_page = ConnectPage()
        self.tabs.addTab(
            _scroll(self.connect_page), translate("SettingsDialog", "Connect"))

        # ── MCP: MCP servers and the built-in MCP server ─────────────
        self.mcp_page = McpConnectionPage()
        self.mcp_page.serverFieldsChanged.connect(
            self.connect_page.set_server_fields)
        self.tabs.addTab(
            _scroll(self.mcp_page), translate("SettingsDialog", "MCP"))

        outer_layout.addWidget(self.tabs, 1)

        # Cross-page profile label wiring: utilities follow renames/deletes.
        self.utility_page.set_profile_source(self.profile_page)
        self.profile_page.profileRenamed.connect(
            self.utility_page.on_profile_renamed)
        self.profile_page.profileDeleted.connect(
            self.utility_page.on_profile_deleted)
        self.profile_page.profileLabelsChanged.connect(
            self.utility_page.set_profile_labels)

        # Dialog buttons (outside the tabs)
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        self.export_btn = QPushButton(translate("SettingsDialog", "Export"))
        self.export_btn.setToolTip(translate(
            "SettingsDialog",
            "Export the current settings to a JSON file (credentials are "
            "not included)"))
        self.export_btn.clicked.connect(self._export_settings)
        btn_layout.addWidget(self.export_btn)

        self.import_btn = QPushButton(translate("SettingsDialog", "Import"))
        self.import_btn.setToolTip(translate(
            "SettingsDialog",
            "Replace the settings from a JSON export; local credentials "
            "are kept"))
        self.import_btn.clicked.connect(self._import_settings)
        btn_layout.addWidget(self.import_btn)

        self.restore_default_btn = QPushButton(
            translate("SettingsDialog", "Restore default"))
        self.restore_default_btn.setToolTip(translate(
            "SettingsDialog",
            "Reset all settings to default (connection profiles and MCP "
            "connections are kept)"))
        self.restore_default_btn.clicked.connect(self._restore_default_settings)
        btn_layout.addWidget(self.restore_default_btn)

        self.save_btn = QPushButton(translate("SettingsDialog", "Save"))
        self.save_btn.setStyleSheet(
            "QPushButton { padding: 6px 24px; font-weight: bold; }"
        )
        self.save_btn.clicked.connect(self._save)
        btn_layout.addWidget(self.save_btn)

        self.cancel_btn = QPushButton(translate("SettingsDialog", "Cancel"))
        self.cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(self.cancel_btn)

        outer_layout.addLayout(btn_layout)

        # Aliases kept for tests and callers that reached the old frame.
        self.provider_page = self.profile_page
        self.provider_section = self.profile_page

    def _widest_tab_body(self) -> int:
        """The sizeHint width of the widest scroll area's content widget."""
        widths = []
        for i in range(self.tabs.count()):
            area = self.tabs.widget(i)
            body = area.widget() if isinstance(area, QScrollArea) else None
            if body is not None:
                widths.append(body.sizeHint().width())
        return max(widths) if widths else 0

    def _pages(self):
        return (self.profile_page, self.behavior_page, self.storage_page,
                self.tools_page, self.utility_page, self.mcp_page,
                self.connect_page)

    def _load_from_config(self):
        cfg = get_config()
        for page in self._pages():
            try:
                page.load(cfg)
            except Exception as e:
                try:
                    import FreeCAD
                    FreeCAD.Console.PrintError(
                        f"FreeCAD AI: {type(page).__name__} settings failed "
                        f"to load: {e}\n")
                except ImportError:
                    pass
        # Utility choices and the Connect box need the loaded profile labels
        # and MCP server fields (signals do not fire during load).
        self.utility_page.set_profile_labels(
            list(self.profile_page.profiles()))
        self.connect_page.set_server_fields(
            cfg.mcp_server_host, str(cfg.mcp_server_port),
            cfg.mcp_server_auth_token or "",
            ", ".join(cfg.mcp_server_allowed_hosts or []))

    @staticmethod
    def _profiles_missing_base_url(profiles) -> list:
        """Sorted labels of profiles with no Base URL, which cannot work."""
        return sorted(
            label for label, prof in profiles.items()
            if not (getattr(prof, "base_url", "") or "").strip())

    def _confirm_incomplete_profiles(self, profiles) -> bool:
        """Ask before saving a profile that cannot work. True to proceed."""
        problems = []
        blank = self._profiles_missing_base_url(profiles)
        if blank:
            problems.append(translate(
                "SettingsDialog",
                "No Base URL is set for: %s.") % ", ".join(blank))
        unfilled = ProfileEditor._profiles_with_url_placeholder(profiles)
        if unfilled:
            problems.append(translate(
                "SettingsDialog",
                "The Base URL for %s still contains a placeholder such as "
                "{ACCOUNT_ID}. Replace it with the value from your provider "
                "account.") % ", ".join(unfilled))
        if not problems:
            return True
        return QMessageBox.question(
            self,
            translate("SettingsDialog", "Profile cannot be used as set up"),
            "\n\n".join(problems) + "\n\n" + translate(
                "SettingsDialog",
                "Requests made with such a profile fail with a connection "
                "error rather than a clear message. Save anyway?"),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No) == QMessageBox.Yes

    def _on_close_requested(self, save):
        """A page's editor prompt: Save → the OK path, Discard → Cancel."""
        if save:
            self._save()
        else:
            self.reject()

    # ── Export / Import / Restore default (apply immediately) ──────

    def _apply_new_config(self, new_cfg):
        """Replace the live config, persist it, and reload every page."""
        cfg = get_config()
        apply_settings(cfg, new_cfg)
        save_current_config()
        notify_config_changed()
        for page in self._pages():
            page.after_save(cfg)
        self._load_from_config()

    def _export_settings(self):
        path, _ = QFileDialog.getSaveFileName(
            self, translate("SettingsDialog", "Export settings"),
            "freecad-ai-settings.json",
            translate("SettingsDialog", "JSON files (*.json)"))
        if not path:
            return
        try:
            write_settings_export(path, get_config())
        except ConfigIOError as exc:
            QMessageBox.critical(
                self, translate("SettingsDialog", "Export failed"), str(exc))
            return
        QMessageBox.information(
            self, translate("SettingsDialog", "Settings exported"),
            translate("SettingsDialog", "Settings exported to:")
            + f"\n{path}\n\n" + translate(
                "SettingsDialog",
                "Credentials are not included in the export."))

    def _import_settings(self):
        path, _ = QFileDialog.getOpenFileName(
            self, translate("SettingsDialog", "Import settings"), "",
            translate("SettingsDialog", "JSON files (*.json)"))
        if not path:
            return
        try:
            imported = import_settings(path, get_config())
        except ConfigIOError as exc:
            QMessageBox.critical(
                self, translate("SettingsDialog", "Import failed"), str(exc))
            return
        self._apply_new_config(imported)
        QMessageBox.information(
            self, translate("SettingsDialog", "Settings imported"),
            translate("SettingsDialog", "Settings imported from:")
            + f"\n{path}")

    def _restore_default_settings(self):
        answer = QMessageBox.question(
            self, translate("SettingsDialog", "Restore default settings"),
            translate(
                "SettingsDialog",
                "You are about to restore all settings to default. This "
                "cannot be undone. You are strongly encouraged to export "
                "current setting first in case of later regret."),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        self._apply_new_config(reset_settings(get_config()))

    def _save(self):
        """OK: veto check, every page's changes, one save, one notify."""
        self.profile_page._commit_current()
        if not self._confirm_incomplete_profiles(
                self.profile_page.profiles()):
            return
        cfg = get_config()
        # Profile page last: its provider-switch reranker default applies
        # only while the live config is still at factory defaults, so an
        # explicit choice the Tools page just wrote wins.
        for page in (self.behavior_page, self.storage_page, self.tools_page,
                     self.mcp_page, self.connect_page, self.utility_page,
                     self.profile_page):
            page.apply_to(cfg)
        self._remember_size()
        save_current_config()
        notify_config_changed()
        for page in self._pages():
            page.after_save(cfg)
        self.accept()
