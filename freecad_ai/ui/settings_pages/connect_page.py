"""Connect page: commands for connecting an external agent (#139)."""

import logging
import secrets
from datetime import datetime

from ..compat import QtWidgets
from ...agent_recipes import (
    TOKEN_ENV_REF, TOKEN_ENV_VAR, dialable_url, generic_snippets,
    launch_line, render_command, reset_recipes, uses_env_token,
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


def _is_windows() -> bool:
    import sys
    return sys.platform == "win32"


class ConnectPage(SettingsPage):
    """The **Connect an external agent** box."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._agent_recipes = None
        self._agent_valid = []
        self._host_text = ""
        self._port_text = ""
        self._token_text = ""
        self._allowed_text = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._build_agent_group())
        layout.addStretch()

    # ── Server address supplied by the MCP page ─────────────────

    def set_server_fields(self, host_text, port_text, token_text,
                          allowed_hosts_text=""):
        """Update the URL/header/config shown from the MCP tab's fields."""
        self._host_text = host_text or ""
        self._port_text = port_text or ""
        self._token_text = token_text or ""
        self._allowed_text = allowed_hosts_text or ""
        if hasattr(self, "agent_url_edit"):
            self._refresh_agent_box()

    def _show(self, cfg, label):
        self._set_agent_recipes(cfg.mcp_agent_recipes)
        self.set_server_fields(
            cfg.mcp_server_host, str(cfg.mcp_server_port),
            cfg.mcp_server_auth_token or "",
            ", ".join(cfg.mcp_server_allowed_hosts or []))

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

        # Shown only for an env_token agent with a cmd:/file: token (#146).
        # Label and row are hidden together: QFormLayout.setRowVisible is
        # Qt 6.4+ only, and FreeCAD 1.0 ships PySide2.
        self.agent_launch_edit = QLineEdit()
        self.agent_launch_edit.setReadOnly(True)
        self.agent_launch_label = QLabel(translate("SettingsDialog", "Launch:"))
        self.agent_launch_row = self._copy_row(self.agent_launch_edit, "launch")
        form.addRow(self.agent_launch_label, self.agent_launch_row)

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
        # None = key not seeded (config failed to load): nothing to warn about.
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
        field = self._token_text.strip()
        kind = secret_source_kind(field)
        return f"<token from {kind}:>" if kind else (field or None)

    def _env_form(self, recipe):
        """Whether ``recipe``'s command names TOKEN_ENV_VAR instead of the
        token: its agent expands ${VAR}, and the token is a cmd:/file:
        source (#146). A literal token renders as before."""
        return (uses_env_token(recipe) and secret_source_kind(
            self._token_text) is not None)

    def _agent_texts(self, token):
        """url/header/json/command/launch for ``token``; command and
        launch are "" without a recipe, launch also outside the env form."""
        host, port = self._parse_server_address(
            self._host_text, self._port_text)
        allowed = self._parse_allowed_hosts(
            self._allowed_text)
        texts = dict(generic_snippets(
            dialable_url(host, port, allowed), token))
        texts["command"] = texts["launch"] = ""
        i = self.agent_combo.currentIndex()
        if 0 <= i < len(self._agent_valid):
            recipe = self._agent_valid[i]
            if self._env_form(recipe):
                # Neither text holds the token, so Copy never reads it.
                texts["command"] = render_command(
                    recipe, texts["url"], TOKEN_ENV_REF)
                if not _is_windows():
                    texts["launch"] = launch_line(
                        recipe, self._token_text) or ""
            else:
                texts["command"] = render_command(recipe, texts["url"], token)
        return texts

    def _copy_agent_text(self, key):
        """Copy one agent text, reading a file:/cmd: token only if it shows."""
        shown = self._token_shown()
        text = self._agent_texts(shown)[key]
        if secret_source_kind(self._token_text) \
                and shown in text:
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
        self.agent_launch_edit.setText(texts["launch"])
        self.agent_launch_edit.setCursorPosition(0)
        self.agent_launch_label.setVisible(bool(texts["launch"]))
        self.agent_launch_row.setVisible(bool(texts["launch"]))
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
            note = link
        else:
            note = translate(
                "SettingsDialog",
                "From that tool's docs, not tested by the maintainer.") \
                + " " + link
        token_note = self._token_note(recipe)
        if token_note:
            note = token_note + "<br>" + note
        self.agent_note_label.setText(note)

    def _token_note(self, recipe):
        """Where this agent's config gets the token from, for a cmd:/file:
        token (#146); "" for a literal one, which works as it always did."""
        if secret_source_kind(self._token_text) is None:
            return ""
        if not uses_env_token(recipe):
            return translate(
                "SettingsDialog",
                "This agent's config will contain the token in plain text.")
        if _is_windows():
            return translate(
                "SettingsDialog",
                "This agent reads the token from the {var} environment "
                "variable; set it before starting the agent. Not tested on "
                "Windows.").format(var=TOKEN_ENV_VAR)
        return translate(
            "SettingsDialog",
            "This agent reads the token from the {var} environment variable. "
            "Start it with the launch line in a POSIX shell such as bash or "
            "zsh, e.g. as an alias, a function or a wrapper script (tested on "
            "Linux only). Commands the agent runs can read the variable "
            "too.").format(var=TOKEN_ENV_VAR)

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
    def _parse_allowed_hosts(hosts_text):
        """Normalise the allowed-Host-headers field into a list."""
        return [h.strip() for h in (hosts_text or "").split(",")
                if h.strip() and h.strip() != "*"]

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
