"""The per-profile connection form, shared by Settings and Preferences.

Shows the fields that describe one LLM connection: provider, API key, base
URL, model, vision, compact-above, thinking. It edits a ``ProviderConfig``
object from the caller's working copy — nothing is written to the config
until the page's ``apply_to`` runs, so canceling leaves the live config
untouched (#75, #99).

Strings keep the ``"SettingsDialog"`` translation context they had before
the split, so existing translations keep applying.
"""

import re

from .compat import QtWidgets, QtCore
from ..i18n import translate
from ..config import PROVIDER_PRESETS
from ..llm.providers import get_api_style, get_provider_names

QWidget = QtWidgets.QWidget
QVBoxLayout = QtWidgets.QVBoxLayout
QHBoxLayout = QtWidgets.QHBoxLayout
QFormLayout = QtWidgets.QFormLayout
QGroupBox = QtWidgets.QGroupBox
QComboBox = QtWidgets.QComboBox
QLineEdit = QtWidgets.QLineEdit
QCheckBox = QtWidgets.QCheckBox
QPushButton = QtWidgets.QPushButton
QLabel = QtWidgets.QLabel
QSpinBox = QtWidgets.QSpinBox
Signal = QtCore.Signal

_URL_PLACEHOLDER_RE = re.compile(r"\{[A-Za-z0-9_]+\}")

# The Behavior page's "Compact above" spin starts here too. Applied only to
# values typed on this page, so a smaller hand edit in config.json survives.
_COMPACT_ABOVE_FLOOR = 4000

# Suggestions only (#108): anything typed is saved and sent as-is, so a
# level a vendor adds next year needs no release.
_THINKING_SUGGESTIONS = {
    "anthropic": ("low", "medium", "high", "xhigh", "max"),
    "openai": ("none", "minimal", "low", "medium", "high", "xhigh", "max"),
}


class ProfileEditor(QWidget):
    """Form fields describing one connection profile."""

    # object, not ProviderConfig/dict: PySide2 and PySide6 both carry any
    # Python object through Signal(object) by reference, which is what lets
    # an aboutToCommit slot write into the profile before emit() returns.
    profileShown = Signal(object)
    aboutToCommit = Signal(object)
    presetApplied = Signal(object)
    modelChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._current = None          # ProviderConfig being edited
        self._current_label = None
        self._pending_rerank = None
        self._pending_rerank_label = None
        self._global_thinking = "off"
        self._vision_override_value = None
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        provider_group = QGroupBox(translate("SettingsDialog", "LLM Provider"))
        provider_layout = QFormLayout()

        self.provider_combo = QComboBox()
        self.provider_combo.addItems([n.capitalize() for n in get_provider_names()])
        self.provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        provider_layout.addRow(translate("SettingsDialog", "Provider:"), self.provider_combo)

        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.Password)
        self.api_key_edit.setPlaceholderText(translate("SettingsDialog", "API key, file:/path/to/token, or cmd:command"))
        self.api_key_edit.setToolTip(translate(
            "SettingsDialog",
            "For secure storage, prefix the value with:\n"
            "  file:/path/to/keyfile  — read key from a file (re-read each call)\n"
            "  cmd:some command        — run command, use stdout as the key\n"
            "Example: cmd:secret-tool lookup service freecad-ai username anthropic"
        ))
        provider_layout.addRow(translate("SettingsDialog", "API Key:"), self.api_key_edit)

        self.base_url_edit = QLineEdit()
        self.base_url_edit.setPlaceholderText("https://api.example.com/v1")
        provider_layout.addRow(translate("SettingsDialog", "Base URL:"), self.base_url_edit)

        self.model_edit = QLineEdit()
        self.model_edit.setPlaceholderText(translate("SettingsDialog", "Model name"))
        self.model_edit.editingFinished.connect(self._on_model_edited)
        provider_layout.addRow(translate("SettingsDialog", "Model:"), self.model_edit)

        vision_layout = QHBoxLayout()
        self.vision_check = QCheckBox(
            translate("SettingsDialog", "Model supports vision")
        )
        self.vision_check.setToolTip(
            translate("SettingsDialog",
                      "When enabled, images are sent directly to the LLM.\n"
                      "When disabled, images are described via MCP before sending.\n"
                      "Use Test Connection to auto-detect.")
        )
        self.vision_check.stateChanged.connect(self._on_vision_override_changed)
        vision_layout.addWidget(self.vision_check)

        self._vision_status_label = QLabel()
        self._vision_status_label.setStyleSheet("color: #888;")
        vision_layout.addWidget(self._vision_status_label)

        self._vision_reset_btn = QPushButton(translate("SettingsDialog", "Reset"))
        self._vision_reset_btn.setMaximumWidth(50)
        self._vision_reset_btn.setToolTip(
            translate("SettingsDialog", "Clear manual override, use auto-detected value")
        )
        self._vision_reset_btn.clicked.connect(self._reset_vision_override)
        self._vision_reset_btn.hide()
        vision_layout.addWidget(self._vision_reset_btn)

        vision_layout.addStretch()
        provider_layout.addRow(translate("SettingsDialog", "Vision:"),
                               vision_layout)

        self.compact_above_spin = QSpinBox()
        self.compact_above_spin.setRange(0, 1000000)
        self.compact_above_spin.setSingleStep(10000)
        self.compact_above_spin.setSpecialValueText(
            translate("SettingsDialog", "Use global"))
        self.compact_above_spin.setToolTip(
            translate("SettingsDialog",
                      "Compact older messages once the conversation is "
                      "estimated above this many tokens.\n"
                      "\"Use global\" takes the value from Behavior → Limits."))
        provider_layout.addRow(translate("SettingsDialog", "Compact above:"),
                               self.compact_above_spin)

        self.thinking_combo = QtWidgets.QComboBox()
        self.thinking_combo.setEditable(True)
        self.thinking_combo.setInsertPolicy(QtWidgets.QComboBox.NoInsert)
        self.thinking_combo.completer().setCaseSensitivity(
            QtCore.Qt.CaseSensitive)
        self.thinking_combo.setToolTip(
            translate("SettingsDialog",
                      "Sent to the vendor as-is. Anthropic: a level uses "
                      "adaptive thinking, a number is a token budget.\n"
                      "Use Test Connection to check a value."))
        provider_layout.addRow(translate("SettingsDialog", "Thinking:"),
                               self.thinking_combo)
        self._fill_thinking_combo("anthropic")

        provider_group.setLayout(provider_layout)
        layout.addWidget(provider_group)

    # ── Public interface ───────────────────────────────────────────

    def show_profile(self, prof, label=None):
        """Fill the widgets from ``prof`` and remember it as the edit target."""
        self._current = prof
        self._current_label = label
        names = get_provider_names()
        self._drop_unknown_item()
        if prof.name in names:
            idx = names.index(prof.name)
        else:
            # A provider the registry lacks (a hand edit, or a config from a
            # newer version) is shown as itself, never as a real provider it
            # is not, which would make picking that provider a no-op.
            self.provider_combo.blockSignals(True)
            try:
                self.provider_combo.addItem(
                    translate("SettingsDialog", "%s (unknown provider)")
                    % prof.name, prof.name)
            finally:
                self.provider_combo.blockSignals(False)
            idx = len(names)
        self.provider_combo.blockSignals(True)
        try:
            self.provider_combo.setCurrentIndex(idx)
        finally:
            self.provider_combo.blockSignals(False)
        self.api_key_edit.setText(prof.api_key)
        self.base_url_edit.setText(prof.base_url)
        self.model_edit.setText(prof.model)
        self._update_vision_ui(prof)
        self._compact_shown_value = prof.context_window
        self.compact_above_spin.setValue(prof.context_window or 0)
        self._compact_shown = self.compact_above_spin.value()
        self._fill_thinking_combo(get_api_style(prof.name))
        self._show_thinking(prof.thinking)
        self.profileShown.emit(prof)

    def commit(self, prof=None):
        """Write the visible fields into ``prof`` (default: the shown one)."""
        if prof is None:
            prof = self._current
        if prof is None:
            return
        names = get_provider_names()
        idx = self.provider_combo.currentIndex()
        new_name = names[idx] if 0 <= idx < len(names) else prof.name
        new_model = self.model_edit.text()
        if new_name != prof.name or new_model != prof.model:
            prof.vision_detected = None
            prof.tools_detected = None
            prof.thinking_detected = None
        prof.name = new_name
        prof.base_url = self.base_url_edit.text()
        prof.api_key = self.api_key_edit.text()
        prof.model = new_model
        if hasattr(self, "_vision_override_value"):
            prof.vision_override = self._vision_override_value
        if hasattr(self, "_compact_shown"):
            typed = self.compact_above_spin.value()
            if typed == self._compact_shown:
                prof.context_window = self._compact_shown_value
            elif typed == 0:
                prof.context_window = None
            else:
                prof.context_window = max(typed, _COMPACT_ABOVE_FLOOR)
        if hasattr(self, "thinking_combo"):
            prof.thinking = self._thinking_value()
        self.aboutToCommit.emit(prof)

    def current_profile(self):
        return self._current

    def current_label(self):
        return self._current_label

    def current_provider_name(self):
        names = get_provider_names()
        idx = self.provider_combo.currentIndex()
        return names[idx] if 0 <= idx < len(names) else ""

    def refresh_vision(self, prof):
        self._update_vision_ui(prof)

    def take_pending_rerank(self):
        """Consume the reranker defaults recorded by a provider switch."""
        pending, self._pending_rerank = self._pending_rerank, None
        label, self._pending_rerank_label = self._pending_rerank_label, None
        return label, pending

    # ── Profile field helpers ─────────────────────────────────────

    @staticmethod
    def _profiles_with_url_placeholder(profiles) -> list:
        """Sorted labels of profiles whose Base URL still holds a preset marker."""
        return sorted(
            label for label, prof in profiles.items()
            if _URL_PLACEHOLDER_RE.search(
                getattr(prof, "base_url", "") or ""))

    def _fill_thinking_combo(self, api_style: str) -> None:
        combo = self.thinking_combo
        text = combo.currentText()
        combo.blockSignals(True)
        try:
            combo.clear()
            combo.addItem(translate("SettingsDialog", "Use global"))
            combo.setItemData(
                0, translate("SettingsDialog", "Currently: %s")
                % self._global_thinking, QtCore.Qt.ToolTipRole)
            combo.addItem(translate("SettingsDialog", "Model default"))
            combo.addItem("off")
            for level in _THINKING_SUGGESTIONS.get(
                    api_style, _THINKING_SUGGESTIONS["openai"]):
                combo.addItem(level)
            if text:
                combo.setEditText(text)
        finally:
            combo.blockSignals(False)

    def _show_thinking(self, value) -> None:
        if value is None:
            self.thinking_combo.setCurrentIndex(0)
        elif value == "default":
            self.thinking_combo.setCurrentIndex(1)
        else:
            self.thinking_combo.setEditText(value)

    def _thinking_value(self):
        """The combo's value as stored: None, "default" or the typed text."""
        text = self.thinking_combo.currentText().strip()
        if not text or text == self.thinking_combo.itemText(0):
            return None
        if text == self.thinking_combo.itemText(1):
            return "default"
        return text

    def _update_vision_ui(self, profile):
        """Update vision checkbox and label from one profile's state."""
        self._vision_override_value = profile.vision_override
        self.vision_check.stateChanged.disconnect(self._on_vision_override_changed)
        if profile.vision_override is not None:
            self.vision_check.setChecked(profile.vision_override)
            self._vision_status_label.setText(
                translate("SettingsDialog", "(manual override)")
            )
            self._vision_reset_btn.show()
        elif profile.vision_detected is not None:
            self.vision_check.setChecked(profile.vision_detected)
            self._vision_status_label.setText(
                translate("SettingsDialog", "(auto-detected)")
            )
            self._vision_reset_btn.hide()
        else:
            self.vision_check.setChecked(False)
            self._vision_status_label.setText(
                translate("SettingsDialog", "(not tested)")
            )
            self._vision_reset_btn.hide()
        self.vision_check.stateChanged.connect(self._on_vision_override_changed)

    def _on_vision_override_changed(self, state):
        self._vision_override_value = (state != 0)
        self._vision_status_label.setText(
            translate("SettingsDialog", "(manual override)")
        )
        self._vision_reset_btn.show()

    def _reset_vision_override(self):
        if self._current is None:
            return
        self._current.vision_override = None
        self._update_vision_ui(self._current)

    def _unknown_item_index(self):
        n = len(get_provider_names())
        return n if self.provider_combo.count() > n else None

    def _drop_unknown_item(self):
        idx = self._unknown_item_index()
        if idx is not None:
            self.provider_combo.blockSignals(True)
            try:
                self.provider_combo.removeItem(idx)
            finally:
                self.provider_combo.blockSignals(False)

    def _on_provider_changed(self, index):
        """Apply the new provider's preset URL and model on a user switch."""
        names = get_provider_names()
        if not 0 <= index < len(names):
            return
        self._drop_unknown_item()
        preset = PROVIDER_PRESETS.get(names[index], {})
        # #10: remember the preset's reranker recommendation; apply_to
        # decides at save time whether the reranker is still untouched.
        self._pending_rerank = dict(preset.get("default_rerank") or {}) or None
        self._pending_rerank_label = self._current_label
        new_base_url = preset.get("base_url", "")
        if new_base_url:
            self.base_url_edit.setText(new_base_url)
        new_model = preset.get("default_model", "")
        if new_model:
            self.model_edit.setText(new_model)
        self.presetApplied.emit(preset)
        self._fill_thinking_combo(get_api_style(names[index]))
        self.commit()

    def _on_model_edited(self):
        self.modelChanged.emit(self.model_edit.text().strip())
