"""Storage page: file paths and retention policy.

Paths cover saved chats, export outputs and session logs. Retention rules
are applied on the next save of each kind (config.prune_oldest_files); 0
disables a rule, which is the default so nothing is deleted unless asked.
"""

import os

from ..compat import QtWidgets
from ...i18n import translate
from .base import SettingsPage

QVBoxLayout = QtWidgets.QVBoxLayout
QFormLayout = QtWidgets.QFormLayout
QGroupBox = QtWidgets.QGroupBox
QSpinBox = QtWidgets.QSpinBox
QLabel = QtWidgets.QLabel
QLineEdit = QtWidgets.QLineEdit
QMessageBox = QtWidgets.QMessageBox


class StoragePage(SettingsPage):
    """Path and Retention policy groups."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._loaded_chat_history_raw = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        from ...config import CONVERSATIONS_DIR, EXPORTS_DIR, LOGS_DIR

        path_group = QGroupBox(translate("SettingsDialog", "Path"))
        path_layout = QFormLayout()

        path_note = QLabel(translate(
            "SettingsDialog",
            "Leave a path empty to use the default location shown as a "
            "placeholder."))
        path_note.setWordWrap(True)
        path_layout.addRow(path_note)

        self.chat_history_edit = QLineEdit()
        self.chat_history_edit.setPlaceholderText(CONVERSATIONS_DIR)
        self.chat_history_edit.setToolTip(translate(
            "SettingsDialog",
            "Directory where saved chats (Load / Save) are stored. Leave "
            "empty for the default.\n"
            "Changing this path moves existing conversations to the new "
            "directory; colliding filenames are renamed with _1, _2, ..."))
        path_layout.addRow(
            translate("SettingsDialog", "Chat history storage path:"),
            self.chat_history_edit)

        self.export_dir_edit = QLineEdit()
        self.export_dir_edit.setPlaceholderText(EXPORTS_DIR)
        self.export_dir_edit.setToolTip(translate(
            "SettingsDialog",
            "Directory for drawings and other exported files. Relative or "
            "bare filenames from export tools resolve here; explicit "
            "absolute paths are always honored. Leave empty for the "
            "default."))
        path_layout.addRow(
            translate("SettingsDialog", "Export path:"),
            self.export_dir_edit)

        self.session_log_edit = QLineEdit()
        self.session_log_edit.setPlaceholderText(LOGS_DIR)
        self.session_log_edit.setToolTip(translate(
            "SettingsDialog",
            "Directory for session logs (Save Log and the auto-saved "
            "latest_session.json). Leave empty for the default."))
        path_layout.addRow(
            translate("SettingsDialog", "Session log path:"),
            self.session_log_edit)

        path_group.setLayout(path_layout)
        layout.addWidget(path_group)

        retention_group = QGroupBox(translate(
            "SettingsDialog", "Retention policy"))
        retention_layout = QFormLayout()
        retention_note = QLabel(translate(
            "SettingsDialog",
            "Older files are deleted the next time one of that kind is "
            "saved. A file is kept only if it passes both the count and "
            "the age limit."))
        retention_note.setWordWrap(True)
        retention_layout.addRow(retention_note)

        def _keep_spin(max_value, suffix=""):
            spin = QSpinBox()
            spin.setRange(0, max_value)
            spin.setSpecialValueText(translate("SettingsDialog", "keep all"))
            if suffix:
                spin.setSuffix(suffix)
            return spin

        self.conversations_keep_spin = _keep_spin(100000)
        self.conversations_keep_spin.setToolTip(translate(
            "SettingsDialog",
            "Saved chat conversations (the ones Load lists): keep only\n"
            "the newest this many."))
        retention_layout.addRow(
            translate("SettingsDialog", "Conversations to keep:"),
            self.conversations_keep_spin)

        self.session_logs_keep_spin = _keep_spin(100000)
        self.session_logs_keep_spin.setToolTip(translate(
            "SettingsDialog",
            "Session logs written by Save Log: keep only the newest\n"
            "this many."))
        retention_layout.addRow(
            translate("SettingsDialog", "Session logs to keep:"),
            self.session_logs_keep_spin)

        self.backups_keep_spin = _keep_spin(100000)
        self.backups_keep_spin.setToolTip(translate(
            "SettingsDialog",
            "Recovery snapshots taken before code runs on a document\n"
            "(Restore from Backup): keep only the newest this many.\n"
            "Each document reuses one snapshot file."))
        retention_layout.addRow(
            translate("SettingsDialog", "Document backups to keep:"),
            self.backups_keep_spin)

        self.retention_days_spin = _keep_spin(
            36500, translate("SettingsDialog", " days"))
        self.retention_days_spin.setToolTip(translate(
            "SettingsDialog",
            "Delete conversations, session logs and backups older than\n"
            "this many days, whatever the counts above say."))
        retention_layout.addRow(
            translate("SettingsDialog", "Delete files older than:"),
            self.retention_days_spin)

        retention_group.setLayout(retention_layout)
        layout.addWidget(retention_group)

    def _show(self, cfg, label):
        self.chat_history_edit.setText(
            getattr(cfg, "chat_history_dir", "") or "")
        self.export_dir_edit.setText(getattr(cfg, "export_dir", "") or "")
        self.session_log_edit.setText(getattr(cfg, "session_log_dir", "") or "")
        self._loaded_chat_history_raw = (
            getattr(cfg, "chat_history_dir", "") or "")
        self.conversations_keep_spin.setValue(cfg.max_saved_conversations)
        self.session_logs_keep_spin.setValue(cfg.max_session_logs)
        self.backups_keep_spin.setValue(cfg.max_backups)
        self.retention_days_spin.setValue(cfg.max_retention_age_days)

    def _values(self):
        return {
            "chat_history_dir": self.chat_history_edit.text().strip(),
            "export_dir": self.export_dir_edit.text().strip(),
            "session_log_dir": self.session_log_edit.text().strip(),
            "max_saved_conversations": self.conversations_keep_spin.value(),
            "max_session_logs": self.session_logs_keep_spin.value(),
            "max_backups": self.backups_keep_spin.value(),
            "max_retention_age_days": self.retention_days_spin.value(),
        }

    def after_save(self, cfg):
        """Move saved conversations when the chat history path changed."""
        old_raw = self._loaded_chat_history_raw
        new_raw = getattr(cfg, "chat_history_dir", "") or ""
        self._loaded_chat_history_raw = new_raw
        from ...config import conversations_dir, conversations_dir_for
        from ...core.conversation import migrate_conversations
        old_dir = conversations_dir_for(old_raw)
        new_dir = conversations_dir(cfg)
        if os.path.abspath(old_dir) == os.path.abspath(new_dir):
            return
        try:
            result = migrate_conversations(old_dir, new_dir)
        except OSError as exc:
            QMessageBox.warning(
                self,
                translate("SettingsDialog", "Chat history move failed"),
                translate(
                    "SettingsDialog",
                    "Could not move saved chats from {old} to {new}: {err}"
                ).format(old=old_dir, new=new_dir, err=exc))
            return
        if not (result["moved"] or result["failed"]):
            return
        lines = [translate(
            "SettingsDialog",
            "Moved {n} saved chat(s) to {new}.").format(
                n=len(result["moved"]), new=new_dir)]
        if result["renamed"]:
            lines.append(translate(
                "SettingsDialog",
                "Renamed {n} file(s) to avoid overwriting existing chats."
            ).format(n=len(result["renamed"])))
        if result["failed"]:
            lines.append(translate(
                "SettingsDialog", "Failed to move {n} file(s):").format(
                    n=len(result["failed"])))
            for path, err in result["failed"][:5]:
                lines.append(f"  {os.path.basename(path)}: {err}")
            QMessageBox.warning(
                self,
                translate("SettingsDialog", "Chat history moved with errors"),
                "\n".join(lines) + "\n\n" + translate(
                    "SettingsDialog",
                    "Files that failed to move are still in the old "
                    "location."))
        else:
            QMessageBox.information(
                self,
                translate("SettingsDialog", "Chat history moved"),
                "\n".join(lines))
