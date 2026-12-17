"""Connect page: commands for connecting an external agent (#139)."""

import logging
import secrets
from datetime import datetime

from ..compat import QtWidgets
from ...agent_recipes import (
    dialable_url, generic_snippets, render_command, reset_recipes,
    valid_recipes)
from ...i18n import translate
from ...utils.secret_source import (
    SecretSourceError, resolve_secret, secret_source_kind)
from .base import SettingsPage

logger = logging.getLogger(__name__)

QWidget = QtWidgets.QWidget
QVBoxLayout = QtWidgets.QVBoxLayout
QHBoxLayout = QtWidgets.QHBoxLayout
QFormLayout = QtWidgets.QFormLayout
QGroupBox = QtWidgets.QGroupBox
QComboBox = QtWidgets.QComboBox
QLineEdit = QtWidgets.QLineEdit
QPushButton = QtWidgets.QPushButton
QLabel = QtWidgets.QLabel
QPlainTextEdit = QtWidgets.QPlainTextEdit
QMessageBox = QtWidgets.QMessageBox


def _config_dir():
    """Read at call time: tests sandbox the config dir."""
    from ... import config
    return config.CONFIG_DIR


class ConnectPage(SettingsPage):
    """The **Connect an external agent** box."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._agent_recipes = None
        self._agent_valid = []
        self._host_text = ""
        self._port_text = ""
        self._token_text = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._build_agent_group())
        layout.addStretch()

    # ── Server address supplied by the MCP page ─────────────────

    def set_server_fields(self, host_text, port_text, token_text):
        """Update the URL/header/config shown from the MCP tab's fields."""
        self._host_text = host_text or ""
        self._port_text = port_text or ""
        self._token_text = token_text or ""
        if hasattr(self, "agent_url_edit"):
            self._refresh_agent_box()

    def _show(self, cfg, label):
        self._set_agent_recipes(cfg.mcp_agent_recipes)
        self.set_server_fields(
            cfg.mcp_server_host, str(cfg.mcp_server_port),
            cfg.mcp_server_auth_token or "")

    def _values(self):
        return {"mcp_agent_recipes": self._agent_recipes}

    # ── Agent box ───────────────────────────────────────────────

    def _copy_row(self, widget, key):
        """``widget`` with a Copy button that copies agent text ``key``."""
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.addWidget(widget)
        btn = QPushButton(translate("SettingsDialog", "Copy"))
        btn.clicked.connect(lambda: self._copy_agent_text(key))
        row_layout.addWidget(btn)
        return row

    def _build_agent_group(self):
        """Commands for connecting an outside agent to this server (#139)."""
        group = QGroupBox(translate("SettingsDialog", "Connect an external agent"))
        form = QFormLayout()

        self.agent_url_edit = QLineEdit()
        self.agent_url_edit.setReadOnly(True)
        form.addRow(translate("SettingsDialog", "URL:"), self._copy_row(
            self.agent_url_edit, "url"))

        self.agent_header_edit = QLineEdit()
        self.agent_header_edit.setReadOnly(True)
        self.agent_header_edit.setPlaceholderText(
            translate("SettingsDialog", "none — no bearer token set"))
        form.addRow(translate("SettingsDialog", "Header:"), self._copy_row(
            self.agent_header_edit, "header"))

        self.agent_json_edit = QPlainTextEdit()
        self.agent_json_edit.setReadOnly(True)
        self.agent_json_edit.setMaximumHeight(110)
        form.addRow(translate("SettingsDialog", "JSON config:"), self._copy_row(
            self.agent_json_edit, "json"))

        combo_row = QWidget()
        combo_layout = QHBoxLayout(combo_row)
        combo_layout.setContentsMargins(0, 0, 0, 0)
        self.agent_combo = QComboBox()
        self.agent_combo.currentIndexChanged.connect(
            lambda _=0: self._refresh_agent_box())
        combo_layout.addWidget(self.agent_combo, 1)
        reset_btn = QPushButton(translate("SettingsDialog", "Reset to defaults"))
        reset_btn.clicked.connect(self._reset_agent_recipes)
        combo_layout.addWidget(reset_btn)
        form.addRow(translate("SettingsDialog", "Agent:"), combo_row)

        self.agent_command_edit = QLineEdit()
        self.agent_command_edit.setReadOnly(True)
        form.addRow(translate("SettingsDialog", "Command:"), self._copy_row(
            self.agent_command_edit, "command"))

        self.agent_note_label = QLabel()
        self.agent_note_label.setWordWrap(True)
        self.agent_note_label.setOpenExternalLinks(True)
        form.addRow("", self.agent_note_label)

        hint = QLabel(translate(
            "SettingsDialog",
            "Values follow the fields above and take effect the next time "
            "the MCP server starts. Edit the command list in config.json "
            "(mcp_agent_recipes) while FreeCAD is closed: FreeCAD writes "
            "its own copy back on the next save."))
        hint.setWordWrap(True)
        form.addRow("", hint)

        group.setLayout(form)
        return group

    def _set_agent_recipes(self, recipes):
        """Keep the raw list; show only the usable entries."""
        self._agent_recipes = recipes
        self._agent_valid, warnings = valid_recipes(
            [] if recipes is None else recipes)
        for w in warnings:
            logger.warning("FreeCAD AI: %s", w)
        current = self.agent_combo.currentText()
        self.agent_combo.blockSignals(True)
        self.agent_combo.clear()
        for r in self._agent_valid:
            self.agent_combo.addItem(r["name"])
        idx = self.agent_combo.findText(current)
        self.agent_combo.setCurrentIndex(max(idx, 0) if self._agent_valid else -1)
        self.agent_combo.blockSignals(False)
        self._refresh_agent_box()

    def _token_shown(self):
        """The token as the box displays it.

        A file:/cmd: source becomes a placeholder: typing must never run a
        command (a keyring prompt per keystroke), and the box must never
        show the secret the source exists to hide (#141).
        """
        field = (self._token_text or "").strip()
        kind = secret_source_kind(field)
        return f"<token from {kind}:>" if kind else (field or None)

    def _agent_texts(self, token):
        """url/header/json/command for ``token``; command "" without a recipe."""
        host, port = self._parse_server_address(self._host_text, self._port_text)
        texts = dict(generic_snippets(dialable_url(host, port), token))
        i = self.agent_combo.currentIndex()
        texts["command"] = (
            render_command(self._agent_valid[i], texts["url"], token)
            if 0 <= i < len(self._agent_valid) else "")
        return texts

    def _copy_agent_text(self, key):
        """Copy one agent text, reading a file:/cmd: token only if it shows."""
        shown = self._token_shown()
        text = self._agent_texts(shown)[key]
        if secret_source_kind(self._token_text) and shown in text:
            try:
                token = resolve_secret(self._token_text)
            except SecretSourceError as e:
                QMessageBox.warning(
                    self, translate("SettingsDialog", "Token not copied"),
                    str(e))
                return
            text = self._agent_texts(token)[key]
        QtWidgets.QApplication.clipboard().setText(text)

    def _refresh_agent_box(self):
        texts = self._agent_texts(self._token_shown())
        self.agent_url_edit.setText(texts["url"])
        self.agent_header_edit.setText(texts["header"])
        self.agent_json_edit.setPlainText(texts["json"])
        i = self.agent_combo.currentIndex()
        if not 0 <= i < len(self._agent_valid):
            self.agent_command_edit.setText("")
            self.agent_note_label.setText("")
            return
        recipe = self._agent_valid[i]
        self.agent_command_edit.setText(texts["command"])
        self.agent_command_edit.setCursorPosition(0)    # show the agent's name
        docs = recipe["docs_url"]
        link = f'<a href="{docs}">{docs}</a>'
        if recipe["tested"]:
            self.agent_note_label.setText(link)
        else:
            self.agent_note_label.setText(translate(
                "SettingsDialog",
                "From that tool's docs, not tested by the maintainer.")
                + " " + link)

    def _reset_agent_recipes(self):
        answer = QMessageBox.question(
            self, translate("SettingsDialog", "Reset agent commands"),
            translate(
                "SettingsDialog",
                "Replace the agent command list with the defaults?\n\n"
                "The current list is first saved to a backup file in the "
                "config directory. The change is saved when you press OK "
                "in this dialog."))
        if answer != QMessageBox.Yes:
            return
        try:
            defaults, backup = reset_recipes(
                self._agent_recipes, _config_dir(), datetime.now())
        except OSError as e:
            QMessageBox.warning(
                self, translate("SettingsDialog", "Reset agent commands"),
                translate("SettingsDialog",
                          "Could not write the backup, nothing was changed:")
                + f"\n{e}")
            return
        self._set_agent_recipes(defaults)
        if backup:
            logger.info("FreeCAD AI: previous agent commands saved to %s", backup)
            QMessageBox.information(
                self, translate("SettingsDialog", "Reset agent commands"),
                translate("SettingsDialog", "Previous list saved to:")
                + f"\n{backup}")

    @staticmethod
    def _parse_server_address(host_text, port_text):
        """Normalise the MCP server host/port fields into (host, port)."""
        from ...mcp.gui_server import DEFAULT_HOST, DEFAULT_PORT
        host = (host_text or "").strip() or DEFAULT_HOST
        try:
            port = int((port_text or "").strip())
        except ValueError:
            return host, DEFAULT_PORT
        if not 1 <= port <= 65535:
            return host, DEFAULT_PORT
        return host, port
