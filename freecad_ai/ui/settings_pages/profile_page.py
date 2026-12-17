"""Profile page: the ordered list of LLM connection profiles and the
per-profile editor, parameters table, and Test Connection probe.

The list order IS the fallback chain: the top entry is the default (chat)
profile, and a turn that cannot reach one profile tries the next down the
list (#104). Selecting a row only edits that profile.
"""

import copy
import dataclasses

from ..compat import QtWidgets, QtCore
from ...i18n import translate
from ...config import get_config, PROVIDER_PRESETS, ProviderConfig
from ...llm.client import take_max_tokens_row
from ..profile_editor import ProfileEditor
from ..icons import themed_icon
from ..message_view import _get_theme_colors
from .base import SettingsPage

QWidget = QtWidgets.QWidget
QVBoxLayout = QtWidgets.QVBoxLayout
QHBoxLayout = QtWidgets.QHBoxLayout
QGroupBox = QtWidgets.QGroupBox
QPushButton = QtWidgets.QPushButton
QLabel = QtWidgets.QLabel
QListWidget = QtWidgets.QListWidget
QMenu = QtWidgets.QMenu
QInputDialog = QtWidgets.QInputDialog
QMessageBox = QtWidgets.QMessageBox
Signal = QtCore.Signal
QThread = QtCore.QThread
QTableWidget = QtWidgets.QTableWidget
QTableWidgetItem = QtWidgets.QTableWidgetItem
QHeaderView = QtWidgets.QHeaderView


class _TestConnectionThread(QThread):
    """Background thread for testing LLM connection and detecting capabilities.

    Takes everything it needs as arguments rather than reading config — so
    the user can test before saving, and so a profile that isn't
    cfg.active_profile can't have its values smuggled into the active one
    through the singleton.

    max_tokens and thinking are the saved values: those widgets live on the
    Behavior page, and a probe reading another page's widgets would link
    pages (#101). A valid max_tokens row in the table on screen still wins
    over the saved cap, as it does in create_client (#103). temperature is
    the saved value: the model-params table carries the dialog's own, and
    LLMClient lets it win over this fallback.
    """
    finished = Signal(bool, str)        # success, message
    vision_result = Signal(bool)        # vision probe result
    capabilities_result = Signal(dict)  # full caps dict (Ollama: vision/tools/thinking)

    def __init__(self, provider_name, base_url, api_key, model,
                 model_params, max_tokens, temperature, thinking,
                 parent=None):
        super().__init__(parent)
        self._provider = provider_name
        self._base_url = base_url
        self._api_key = api_key
        self._model = model
        self._model_params = dict(model_params or {})
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._thinking = thinking

    def run(self):
        try:
            from ...llm.client import LLMClient
            client = LLMClient(
                provider_name=self._provider,
                base_url=self._base_url,
                api_key=self._api_key,
                model=self._model,
                max_tokens=self._max_tokens,
                temperature=self._temperature,
                thinking=self._thinking,
                model_params=self._model_params,
            )
            response = client.test_connection()
            self.finished.emit(True, translate("SettingsDialog", "Connected! Response: ") + response)

            caps = client.detect_capabilities()
            self.vision_result.emit(bool(caps.get("vision", False)))
            self.capabilities_result.emit(caps)
        except Exception as e:
            self.finished.emit(False, str(e))


class ProfilePage(SettingsPage):
    """Ordered profile list, the connection editor, params table and probe."""

    busyChanged = Signal(bool)
    profileRenamed = Signal(str, str)
    profileDeleted = Signal(str)
    profileLabelsChanged = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cfg = None
        self._profiles = {}
        self._active_profile = ""
        self._current_profile_label = None
        self._last_model_name = ""
        self._loaded_params = {}
        self._test_thread = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # ── Left: profile list + reorder/add/remove buttons ─────────
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)

        self.profile_list = QListWidget()
        self.profile_list.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.profile_list.customContextMenuRequested.connect(
            self._show_profile_menu)
        self.profile_list.currentRowChanged.connect(self._on_profile_selected)
        left_layout.addWidget(self.profile_list, 1)

        hint = QLabel(translate(
            "SettingsDialog",
            "Profiles are tried from top to bottom when one cannot be "
            "reached. The top profile is the default for chat."))
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #888; font-size: 9pt;")
        left_layout.addWidget(hint)

        profile_btn_row = QHBoxLayout()
        colors = _get_theme_colors()
        self.profile_add_btn = self._icon_button(
            "plus", translate("SettingsDialog", "Add profile"), colors)
        self.profile_delete_btn = self._icon_button(
            "minus", translate("SettingsDialog", "Delete profile"), colors)
        self.profile_up_btn = self._icon_button(
            "arrow-up", translate("SettingsDialog", "Move up"), colors)
        self.profile_down_btn = self._icon_button(
            "arrow-down", translate("SettingsDialog", "Move down"), colors)
        self.profile_add_btn.clicked.connect(self._on_profile_add)
        self.profile_delete_btn.clicked.connect(self._on_profile_delete)
        self.profile_up_btn.clicked.connect(
            lambda: self._move_profile(-1))
        self.profile_down_btn.clicked.connect(
            lambda: self._move_profile(1))
        for btn in (self.profile_add_btn, self.profile_delete_btn,
                    self.profile_up_btn, self.profile_down_btn):
            profile_btn_row.addWidget(btn)
        profile_btn_row.addStretch()
        left_layout.addLayout(profile_btn_row)

        left.setMinimumWidth(190)
        layout.addWidget(left)

        # ── Right: settings for the selected profile ────────────────
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)

        self.profile_heading = QLabel(translate(
            "SettingsDialog", "Settings on active LLM profile"))
        self.profile_heading.setStyleSheet("font-weight: bold;")
        right_layout.addWidget(self.profile_heading)

        self.editor = ProfileEditor()
        self.editor.profileShown.connect(self._on_profile_shown)
        self.editor.aboutToCommit.connect(self._on_about_to_commit)
        self.editor.presetApplied.connect(self._on_preset_applied)
        self.editor.modelChanged.connect(self._on_model_changed)
        right_layout.addWidget(self.editor)

        # Model Parameters group — freeform key-value table
        model_params_group = QGroupBox(translate("SettingsDialog", "Model Parameters"))
        model_params_layout = QVBoxLayout()

        model_params_layout.addWidget(QLabel(
            translate("SettingsDialog",
                      "Parameters sent with each request (saved per profile):")
        ))

        self.model_params_table = QTableWidget(0, 2)
        self.model_params_table.setHorizontalHeaderLabels([
            translate("SettingsDialog", "Parameter"),
            translate("SettingsDialog", "Value"),
        ])
        self.model_params_table.horizontalHeader().setStretchLastSection(True)
        self.model_params_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.Interactive)
        self.model_params_table.setColumnWidth(0, 160)
        self.model_params_table.setMaximumHeight(140)
        self.model_params_table.setToolTip(
            translate("SettingsDialog",
                      "Parameters are merged into the API request body.\n"
                      "Common: temperature, top_p, top_k, n, max_tokens,\n"
                      "presence_penalty, frequency_penalty, repetition_penalty.\n"
                      "max_tokens overrides Max Output Tokens for this profile.\n"
                      "Values are auto-detected as number or string.")
        )
        model_params_layout.addWidget(self.model_params_table)

        mp_btn_layout = QHBoxLayout()
        mp_add_btn = QPushButton(translate("SettingsDialog", "Add"))
        mp_add_btn.clicked.connect(self._add_model_param)
        mp_btn_layout.addWidget(mp_add_btn)

        mp_remove_btn = QPushButton(translate("SettingsDialog", "Remove"))
        mp_remove_btn.clicked.connect(self._remove_model_param)
        mp_btn_layout.addWidget(mp_remove_btn)

        mp_defaults_btn = QPushButton(translate("SettingsDialog", "Load Defaults"))
        mp_defaults_btn.setToolTip(
            translate("SettingsDialog",
                      "Load recommended parameters for the current provider"))
        mp_defaults_btn.clicked.connect(self._load_default_model_params)
        mp_btn_layout.addWidget(mp_defaults_btn)

        mp_btn_layout.addStretch()
        model_params_layout.addLayout(mp_btn_layout)

        model_params_group.setLayout(model_params_layout)
        right_layout.addWidget(model_params_group)

        # Test Connection
        test_layout = QHBoxLayout()
        self.test_btn = QPushButton(translate("SettingsDialog", "Test Connection"))
        self.test_btn.clicked.connect(self._test_connection)
        test_layout.addWidget(self.test_btn)

        self.test_status = QLabel()
        self.test_status.setWordWrap(True)
        test_layout.addWidget(self.test_status, 1)

        right_layout.addLayout(test_layout)
        layout.addWidget(right, 1)

        # A few attributes kept reachable through the page (tests, dialog).
        self.section = self.editor

    def __getattr__(self, name):
        editor = self.__dict__.get("editor")
        if editor is not None and hasattr(editor, name):
            return getattr(editor, name)
        raise AttributeError(name)

    @staticmethod
    def _icon_button(name, tooltip, colors):
        btn = QPushButton()
        btn.setIcon(themed_icon(name, colors["chat_text"], 16))
        btn.setToolTip(tooltip)
        btn.setAccessibleName(tooltip)
        return btn

    # ── SettingsPage contract ───────────────────────────────────

    def load(self, cfg, label=None):
        self._cfg = cfg
        self._baseline = None
        self._profiles = copy.deepcopy(cfg.profiles)
        active = cfg.active_profile
        if active in self._profiles:
            first = next(iter(self._profiles))
            if first != active:
                order = [active] + [
                    l for l in self._profiles if l != active]
                self._profiles = {l: self._profiles[l] for l in order}
        elif self._profiles:
            active = next(iter(self._profiles))
        self._active_profile = active
        self.editor._global_thinking = cfg.thinking
        shown = label if label in self._profiles else active
        self._current_profile_label = shown
        self._refresh_profile_list()
        if shown in self._profiles:
            self.editor.show_profile(self._profiles[shown], shown)
        self._baseline = self._state()

    def _state(self):
        return (
            [(label, dataclasses.asdict(prof))
             for label, prof in self._profiles.items()],
            self._active_profile,
        )

    def _commit_current(self):
        label = self._current_profile_label
        prof = self._profiles.get(label)
        if prof is not None:
            self.editor.commit(prof)

    def commit(self):
        """Write the shown profile's widgets into the working copy."""
        self._commit_current()

    def is_dirty(self):
        if self._baseline is None:
            return False
        self._commit_current()
        return self._state() != self._baseline

    def apply_to(self, cfg):
        if self._baseline is None or not self.is_dirty():
            return
        self._commit_current()
        cfg.profiles = copy.deepcopy(self._profiles)
        cfg.active_profile = self._active_profile
        if self.editor.model_edit.text().strip():
            cfg.temperature = self._read_model_params_table().get(
                "temperature", cfg.temperature)
        label, pending = self.editor.take_pending_rerank()
        if label not in self._profiles:   # the switched profile was deleted
            pending = None
        if (pending and cfg.rerank_method == "off"
                and cfg.rerank_top_n == 15):
            if pending.get("method") in ("off", "keyword", "llm"):
                cfg.rerank_method = pending["method"]
            if "top_n" in pending:
                cfg.rerank_top_n = int(pending["top_n"])

    def view_label(self):
        return self._current_profile_label

    # ── Profile list ────────────────────────────────────────────

    def profiles(self) -> dict:
        return self._profiles

    def current_label(self):
        return self._current_profile_label

    def current_profile(self):
        return self._profiles.get(self._current_profile_label)

    def active_label(self) -> str:
        return self._active_profile

    def _refresh_profile_list(self):
        """Repopulate the list, marking the top (default) profile."""
        self.profile_list.blockSignals(True)
        try:
            self.profile_list.clear()
            for index, label in enumerate(self._profiles):
                text = label
                if index == 0:
                    text = translate("SettingsDialog", "{} (default)").format(label)
                item = QtWidgets.QListWidgetItem(text)
                item.setData(QtCore.Qt.UserRole, label)
                self.profile_list.addItem(item)
            for index, label in enumerate(self._profiles):
                if label == self._current_profile_label:
                    self.profile_list.setCurrentRow(index)
                    break
        finally:
            self.profile_list.blockSignals(False)

    def select_profile(self, label):
        """Show ``label`` in the editor (used by tests and the dialog)."""
        if label not in self._profiles:
            return
        self._commit_current()
        self._current_profile_label = label
        self.editor.show_profile(self._profiles[label], label)
        self._refresh_profile_list()

    def _on_profile_selected(self, row):
        if row < 0 or row >= self.profile_list.count():
            return
        item = self.profile_list.item(row)
        label = item.data(QtCore.Qt.UserRole)
        if not label or label == self._current_profile_label:
            return
        self._commit_current()
        self._current_profile_label = label
        self.editor.show_profile(self._profiles[label], label)

    def _on_profile_add(self):
        base = translate("SettingsDialog", "New profile")
        label, n = base, 2
        while label in self._profiles:
            label, n = f"{base} {n}", n + 1
        self._commit_current()
        row = self.profile_list.currentRow()
        insert_at = row + 1 if 0 <= row < len(self._profiles) else len(self._profiles)
        items = list(self._profiles.items())
        items.insert(insert_at, (label, ProviderConfig()))
        self._profiles = dict(items)
        self._current_profile_label = label
        self.editor.show_profile(self._profiles[label], label)
        self._refresh_profile_list()
        self.profileLabelsChanged.emit(list(self._profiles))

    def _duplicate_profile(self, label):
        if label not in self._profiles:
            return
        self._commit_current()
        base = translate("SettingsDialog", "{} copy").format(label)
        new, n = base, 2
        while new in self._profiles:
            new, n = f"{base} {n}", n + 1
        items = list(self._profiles.items())
        source = next(i for i, (l, _) in enumerate(items) if l == label)
        items.insert(source + 1, (new, copy.deepcopy(self._profiles[label])))
        self._profiles = dict(items)
        self._refresh_profile_list()
        self.profileLabelsChanged.emit(list(self._profiles))

    def _rename_profile(self, old: str, new: str) -> None:
        new = (new or "").strip()
        if not new:
            raise ValueError("Profile name cannot be empty")
        if old == new:
            return
        if new in self._profiles:
            raise ValueError(f"A profile named {new!r} already exists")
        if old not in self._profiles:
            raise ValueError(f"No profile named {old!r}")
        self._profiles = {
            (new if label == old else label): prof
            for label, prof in self._profiles.items()
        }
        if self._active_profile == old:
            self._active_profile = new
        if self._current_profile_label == old:
            self._current_profile_label = new
        if getattr(self.editor, "_current_label", None) == old:
            self.editor._current_label = new
        if getattr(self.editor, "_pending_rerank_label", None) == old:
            self.editor._pending_rerank_label = new
        self.profileRenamed.emit(old, new)
        self._refresh_profile_list()

    def _delete_profile(self, label: str) -> None:
        if label not in self._profiles:
            raise ValueError(f"No profile named {label!r}")
        if len(self._profiles) == 1:
            raise ValueError("At least one profile is required")
        del self._profiles[label]
        if self._active_profile == label:
            self._active_profile = next(iter(self._profiles))
        if self._current_profile_label == label:
            self._current_profile_label = self._active_profile
        self.profileDeleted.emit(label)
        self._refresh_profile_list()
        self.profileLabelsChanged.emit(list(self._profiles))

    def _set_default(self, label):
        if label not in self._profiles:
            return
        self._commit_current()
        self._profiles = {
            label: self._profiles[label],
            **{l: p for l, p in self._profiles.items() if l != label},
        }
        self._active_profile = label
        self._refresh_profile_list()
        self.profileLabelsChanged.emit(list(self._profiles))

    def _move_profile(self, step):
        row = self.profile_list.currentRow()
        target = row + step
        labels = list(self._profiles)
        if not (0 <= row < len(labels) and 0 <= target < len(labels)):
            return
        label = labels[row]
        self._commit_current()
        labels[row], labels[target] = labels[target], labels[row]
        self._profiles = {l: self._profiles[l] for l in labels}
        self._active_profile = next(iter(self._profiles))
        self._current_profile_label = label
        self._refresh_profile_list()
        self.profileLabelsChanged.emit(list(self._profiles))

    def _show_profile_menu(self, pos):
        item = self.profile_list.itemAt(pos)
        if item is None:
            return
        label = item.data(QtCore.Qt.UserRole)
        self.profile_list.setCurrentItem(item)
        menu = QMenu(self)
        rename_action = menu.addAction(translate("SettingsDialog", "Rename"))
        duplicate_action = menu.addAction(translate("SettingsDialog", "Duplicate"))
        delete_action = menu.addAction(translate("SettingsDialog", "Delete"))
        delete_action.setEnabled(len(self._profiles) > 1)
        default_action = menu.addAction(
            translate("SettingsDialog", "Set as default"))
        default_action.setEnabled(label != self._active_profile)
        chosen = menu.exec(self.profile_list.mapToGlobal(pos))
        if chosen is rename_action:
            self._on_profile_rename()
        elif chosen is duplicate_action:
            self._duplicate_profile(label)
        elif chosen is delete_action:
            self._on_profile_delete()
        elif chosen is default_action:
            self._set_default(label)

    def _on_profile_rename(self):
        old = self._current_profile_label
        new, ok = QInputDialog.getText(
            self, translate("SettingsDialog", "Rename profile"),
            translate("SettingsDialog", "Name:"), QtWidgets.QLineEdit.Normal, old)
        if not ok:
            return
        try:
            self._rename_profile(old, new)
        except ValueError as e:
            QMessageBox.warning(
                self, translate("SettingsDialog", "Rename profile"), str(e))

    def _on_profile_delete(self):
        label = self._current_profile_label
        if QMessageBox.question(
                self, translate("SettingsDialog", "Delete profile"),
                translate("SettingsDialog",
                          "Delete profile '{}'?").format(label)) \
                != QMessageBox.Yes:
            return
        try:
            self._delete_profile(label)
        except ValueError as e:
            QMessageBox.warning(
                self, translate("SettingsDialog", "Delete profile"), str(e))
            return
        self.editor.show_profile(
            self._profiles[self._current_profile_label],
            self._current_profile_label)

    # ── Signals from the editor ─────────────────────────────────

    def _on_profile_shown(self, prof):
        """The editor showed a profile: load its params into the table."""
        self._load_model_params_table(prof.model, self._cfg, prof)

    def _on_about_to_commit(self, prof):
        """The editor committed a profile: the table is its params."""
        current = self._read_model_params_table()
        if current != self._loaded_params:
            prof.params = current

    def _on_preset_applied(self, preset):
        """A user provider switch: reload the params table from the profile."""
        prof = self.editor.current_profile()
        self._load_model_params_table(
            self.editor.model_edit.text(), self._cfg, prof)

    def _on_model_changed(self, new_model: str):
        if new_model == self._last_model_name or not new_model:
            return
        prof = self.editor.current_profile()
        if self._last_model_name and prof is not None:
            params = self._read_model_params_table()
            if params != self._loaded_params:
                prof.params = params
        self._load_model_params_table(new_model, self._cfg, prof)

    # ── Model Parameters table helpers ─────────────────────────

    def _load_model_params_table(self, model_name: str, cfg=None, profile=None):
        if cfg is None:
            cfg = get_config()
        if profile is None:
            profile = self.editor.current_profile()

        params = dict(profile.params) if profile is not None else {}

        if not params:
            provider_name = self.editor.current_provider_name()
            preset = PROVIDER_PRESETS.get(provider_name, {})
            params = dict(preset.get("default_params", {}))
        if not params:
            params = {"temperature": cfg.temperature}

        self._last_model_name = model_name
        self._loaded_params = params
        self._populate_model_params_table(params)

    def _populate_model_params_table(self, params: dict):
        self.model_params_table.setRowCount(0)
        for key, value in params.items():
            row = self.model_params_table.rowCount()
            self.model_params_table.insertRow(row)
            self.model_params_table.setItem(row, 0, QTableWidgetItem(str(key)))
            self.model_params_table.setItem(row, 1, QTableWidgetItem(str(value)))

    def _read_model_params_table(self) -> dict:
        params = {}
        for row in range(self.model_params_table.rowCount()):
            key_item = self.model_params_table.item(row, 0)
            val_item = self.model_params_table.item(row, 1)
            if not key_item or not val_item:
                continue
            key = key_item.text().strip()
            val_str = val_item.text().strip()
            if not key:
                continue
            try:
                if "." in val_str or "e" in val_str.lower():
                    params[key] = float(val_str)
                else:
                    params[key] = int(val_str)
            except ValueError:
                if val_str.lower() in ("true", "false"):
                    params[key] = val_str.lower() == "true"
                else:
                    params[key] = val_str
        return params

    def _add_model_param(self):
        row = self.model_params_table.rowCount()
        self.model_params_table.insertRow(row)
        self.model_params_table.setItem(row, 0, QTableWidgetItem(""))
        self.model_params_table.setItem(row, 1, QTableWidgetItem(""))
        self.model_params_table.editItem(self.model_params_table.item(row, 0))

    def _remove_model_param(self):
        row = self.model_params_table.currentRow()
        if row >= 0:
            self.model_params_table.removeRow(row)

    def _load_default_model_params(self):
        provider_name = self.editor.current_provider_name()
        preset = PROVIDER_PRESETS.get(provider_name, {})
        params = dict(preset.get("default_params", {}))
        if not params:
            params = {"temperature": 0.3}
        self._populate_model_params_table(params)

    # ── Test Connection probe ───────────────────────────────────

    def set_probe_result(self, label, *, vision=None, tools=None,
                         thinking=None):
        """Record a probe's findings on the profile it probed."""
        prof = self._profiles.get(label)
        if prof is None:
            return
        if vision is not None:
            prof.vision_detected = vision
        if tools is not None:
            prof.tools_detected = tools
        if thinking is not None:
            prof.thinking_detected = thinking
        if vision is not None and label == self._current_profile_label:
            self.editor.refresh_vision(prof)

    @staticmethod
    def _probe_running_text(label: str) -> str:
        if not label:
            return translate("SettingsDialog", "Testing...")
        return translate("SettingsDialog", 'Testing "{}"...').format(label)

    @staticmethod
    def _probe_result_text(label: str, message: str) -> str:
        if not label:
            return message
        return '"{}": {}'.format(label, message)

    def _release_thread(self, attr):
        thread = getattr(self, attr)
        if thread is None:
            return
        thread.wait()
        thread.deleteLater()
        setattr(self, attr, None)

    def _test_connection(self):
        """Test the LLM connection in a background thread."""
        self._commit_current()
        profile = self.editor.current_profile()
        provider_name = profile.name
        base_url = profile.base_url
        api_key = profile.api_key or \
            get_config().provider_keys.get(provider_name, "")
        model = profile.model
        model_params = dict(profile.params)
        row_cap = take_max_tokens_row(model_params, self._current_profile_label)

        self.test_btn.setEnabled(False)
        self.busyChanged.emit(True)
        self._test_profile_label = self._current_profile_label
        self.test_status.setText(
            self._probe_running_text(self._test_profile_label))
        self.test_status.setStyleSheet("color: #666;")

        self._test_thread = _TestConnectionThread(
            provider_name, base_url, api_key, model, model_params,
            max_tokens=row_cap if row_cap is not None else get_config().max_tokens,
            temperature=get_config().temperature,
            thinking=(profile.thinking if profile.thinking is not None
                      else get_config().thinking),
            parent=QtWidgets.QApplication.instance(),
        )
        self._test_thread.finished.connect(self._on_test_finished)
        self._test_thread.vision_result.connect(self._on_vision_probed)
        self._test_thread.capabilities_result.connect(self._on_capabilities_detected)
        self._test_thread.start()

    def _on_test_finished(self, success, message):
        label = getattr(self, "_test_profile_label", "")
        if success:
            self.test_status.setText(self._probe_result_text(label, message))
            self.test_status.setStyleSheet("color: #2e7d32;")
        else:
            self._release_thread("_test_thread")
            self.test_btn.setEnabled(True)
            self.busyChanged.emit(False)
            self.test_status.setText(self._probe_result_text(
                label, translate("SettingsDialog", "Failed: ") + message))
            self.test_status.setStyleSheet("color: #c62828;")

    def _on_vision_probed(self, supports_vision: bool):
        self.test_btn.setEnabled(True)
        self.busyChanged.emit(False)
        self.set_probe_result(
            getattr(self, "_test_profile_label", None),
            vision=supports_vision)
        current = self.test_status.text()
        if supports_vision:
            vision_msg = translate("SettingsDialog", "Vision: supported")
        else:
            vision_msg = translate("SettingsDialog", "Vision: not supported")
        self.test_status.setText(current + "\n" + vision_msg)
        try:
            import FreeCAD
            FreeCAD.Console.PrintMessage(f"FreeCAD AI: {vision_msg}\n")
        except ImportError:
            pass

    def _on_capabilities_detected(self, caps: dict):
        self._release_thread("_test_thread")
        self.set_probe_result(
            getattr(self, "_test_profile_label", None),
            **{k: bool(caps[k]) for k in ("tools", "thinking") if k in caps})
        parts = []
        if "tools" in caps:
            parts.append(f"tools: {'yes' if caps['tools'] else 'no'}")
        if "thinking" in caps:
            parts.append(f"thinking: {'yes' if caps['thinking'] else 'no'}")
        if parts:
            line = translate("SettingsDialog", "Capabilities: ") + ", ".join(parts)
            self.test_status.setText(self.test_status.text() + "\n" + line)
            try:
                import FreeCAD
                FreeCAD.Console.PrintMessage(f"FreeCAD AI: {line}\n")
            except ImportError:
                pass
