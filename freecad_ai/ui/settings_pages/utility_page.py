"""Utility models page: which profile each helper job runs on, and the
Test Reranker probe.

Global settings (not per-profile): each utility either inherits the active
profile or names one of the configured profiles.
"""

from ..compat import QtWidgets, QtCore
from ...i18n import translate, QT_TRANSLATE_NOOP
from ...config import get_config
from .base import SettingsPage

QWidget = QtWidgets.QWidget
QVBoxLayout = QtWidgets.QVBoxLayout
QHBoxLayout = QtWidgets.QHBoxLayout
QGroupBox = QtWidgets.QGroupBox
QComboBox = QtWidgets.QComboBox
QPushButton = QtWidgets.QPushButton
QLabel = QtWidgets.QLabel
Signal = QtCore.Signal
QThread = QtCore.QThread


class _TestRerankerThread(QThread):
    """Background thread for testing the LLM reranker with current dialog values.

    Takes provider/URL/key/model/model_params as arguments rather than
    reading config — so the user can test before saving.
    """
    finished = Signal(bool, str)  # success, message

    def __init__(self, provider_name, base_url, api_key, model,
                 model_params, parent=None):
        super().__init__(parent)
        self._provider = provider_name
        self._base_url = base_url
        self._api_key = api_key
        self._model = model
        self._model_params = dict(model_params or {})

    def run(self):
        try:
            from ...llm.client import LLMClient
            from ...tools.reranker import rerank_tools_llm
            client = LLMClient(
                provider_name=self._provider,
                base_url=self._base_url,
                api_key=self._api_key,
                model=self._model,
                max_tokens=1024,
                temperature=self._model_params.get("temperature", 0.0),
                thinking="off",
                model_params=self._model_params,
            )
            sample = [
                ("create_sketch", "Create a new sketch with geometry"),
                ("pad_sketch", "Extrude a sketch into a solid pad"),
                ("fillet_edges", "Round selected edges with a fillet"),
                ("list_objects", "List all objects in the active document"),
                ("export_stl", "Export an object as an STL mesh file"),
            ]
            messages = []

            def report(m):
                messages.append(m)

            result = rerank_tools_llm(
                sample, "extrude a new sketch into a solid",
                top_n=2, llm_client=client, report=report,
            )
            failure = next(
                (m for m in messages if "call failed" in m),
                None,
            )
            if failure:
                self.finished.emit(False, failure)
                return

            parsed_count = 0
            raw_preview = ""
            for m in messages:
                if "parsed" in m and "valid names" in m:
                    for tok in m.split():
                        if tok.isdigit():
                            parsed_count = int(tok)
                            break
                if "raw response" in m:
                    raw_preview = m

            if parsed_count == 0:
                detail = (
                    "LLM returned 0 valid tool names — all picks came from "
                    "keyword fallback. The LLM is responding but not "
                    "producing usable output for reranking. "
                    "Try a more capable or better-suited model."
                )
                if raw_preview:
                    detail += "\n" + raw_preview
                self.finished.emit(False, detail)
                return

            topup_count = len(result) - parsed_count
            detail = "Picked: {}".format(", ".join(result))
            detail += " ({} from LLM".format(parsed_count)
            if topup_count > 0:
                detail += ", {} from keyword top-up".format(topup_count)
            detail += ")"
            if raw_preview:
                detail += "\n" + raw_preview
            self.finished.emit(True, detail)
        except Exception as e:
            self.finished.emit(False, "{}: {}".format(type(e).__name__, e))


class UtilityPage(SettingsPage):
    """Utility models group and the Test Reranker row."""

    UTILITIES = [
        ("compaction",
         QT_TRANSLATE_NOOP("SettingsDialog", "Context compaction")),
        ("skill_eval",
         QT_TRANSLATE_NOOP("SettingsDialog", "Skill evaluation")),
        ("tool_optimize",
         QT_TRANSLATE_NOOP("SettingsDialog", "Tool optimisation")),
        ("rerank",
         QT_TRANSLATE_NOOP("SettingsDialog", "Tool reranking")),
    ]

    @classmethod
    def _collect_utility_profiles(cls, selections: dict) -> dict:
        """Turn dropdown selections into the config mapping.

        An empty selection means inherit the active profile and is stored
        by omission, so config.json carries only real overrides.
        """
        known = {u for u, _ in cls.UTILITIES}
        return {
            utility: label
            for utility, label in selections.items()
            if utility in known and label
        }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._profile_labels = []
        self._utility_profiles = {}
        self._profile_source = None
        self._rerank_test_thread = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.utility_group = QGroupBox(translate(
            "SettingsDialog", "Utility models"))
        util_form = QtWidgets.QFormLayout()
        self.utility_combos = {}
        for utility, ulabel in self.UTILITIES:
            combo = QComboBox()
            combo.setToolTip(translate(
                "SettingsDialog",
                "Which profile this job runs on. Leave inherited to use "
                "the active profile."))
            combo.currentIndexChanged.connect(
                lambda index, u=utility: self._on_utility_combo_changed(u, index))
            self.utility_combos[utility] = combo
            util_form.addRow(
                translate("SettingsDialog", ulabel) + ":", combo)
        self.utility_group.setLayout(util_form)
        layout.addWidget(self.utility_group)

        # Test Reranker — directly under the rerank dropdown it probes.
        rerank_row = QWidget()
        rerank_row_layout = QHBoxLayout(rerank_row)
        rerank_row_layout.setContentsMargins(0, 0, 0, 0)
        self._rerank_test_btn = QPushButton(
            translate("SettingsDialog", "Test Reranker"))
        self._rerank_test_btn.setToolTip(
            translate("SettingsDialog",
                      "Send a small test prompt to the reranker LLM using\n"
                      "its resolved profile. Reports success or the exact\n"
                      "error from the provider — useful for diagnosing 4xx\n"
                      "errors, timeouts, or unparseable responses."))
        self._rerank_test_btn.clicked.connect(self._test_reranker)
        rerank_row_layout.addWidget(self._rerank_test_btn)
        self._rerank_test_status = QLabel()
        self._rerank_test_status.setWordWrap(True)
        self._rerank_test_status.setStyleSheet("color: #666;")
        rerank_row_layout.addWidget(self._rerank_test_status, 1)
        self.utility_group.layout().addRow("", rerank_row)

    # ── SettingsPage contract ───────────────────────────────────

    def _show(self, cfg, label):
        self._profile_labels = list(cfg.profiles)
        self._utility_profiles = dict(cfg.utility_profiles)
        self._refresh_utility_combos()

    def _values(self):
        return {
            "utility_profiles": self._collect_utility_profiles(
                self._utility_profiles),
        }

    # ── Profile list synchronisation (driven by ProfilePage) ───

    def set_profile_source(self, page):
        """Point at the ProfilePage whose working copy owns the profiles."""
        self._profile_source = page

    def set_profile_labels(self, labels):
        self._profile_labels = list(labels)
        self._refresh_utility_combos()

    def on_profile_renamed(self, old, new):
        if old in self._profile_labels:
            idx = self._profile_labels.index(old)
            self._profile_labels[idx] = new
        for utility, label in list(self._utility_profiles.items()):
            if label == old:
                self._utility_profiles[utility] = new
        self._refresh_utility_combos()

    def on_profile_deleted(self, label):
        if label in self._profile_labels:
            self._profile_labels.remove(label)
        for utility, mapped in list(self._utility_profiles.items()):
            if mapped == label:
                self._utility_profiles[utility] = ""
        self._refresh_utility_combos()

    # ── Utility dropdowns ───────────────────────────────────────

    def _refresh_utility_combos(self):
        for utility, combo in self.utility_combos.items():
            current = self._utility_profiles.get(utility, "")
            combo.blockSignals(True)
            try:
                combo.clear()
                combo.addItem(translate(
                    "SettingsDialog", "(same as active profile)"), "")
                for label in self._profile_labels:
                    combo.addItem(label, label)
                idx = combo.findData(current)
                combo.setCurrentIndex(idx if idx >= 0 else 0)
            finally:
                combo.blockSignals(False)

    def _on_utility_combo_changed(self, utility: str, index: int) -> None:
        combo = self.utility_combos[utility]
        self._utility_profiles[utility] = combo.itemData(index) or ""

    def utility_selection(self, name: str) -> str:
        combo = self.utility_combos.get(name)
        return (combo.currentData() or "") if combo is not None else ""

    # ── Test Reranker probe ─────────────────────────────────────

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

    def _resolve_profile_for_rerank(self):
        src = self._profile_source
        if src is not None:
            src._commit_current()
            profiles = src.profiles()
            active_label = src.active_label()
        else:
            cfg = get_config()
            profiles = cfg.profiles
            active_label = cfg.active_profile
        label = self.utility_selection("rerank")
        if label not in profiles:
            label = active_label
        return label, profiles.get(label)

    def _test_reranker(self):
        """Send a small probe prompt to the reranker LLM using its resolved
        profile — the rerank utility dropdown's selection, falling back to
        the active profile when it is left on "inherit"."""
        label, profile = self._resolve_profile_for_rerank()
        self._rerank_test_profile_label = label
        if profile is None:
            self._rerank_test_status.setText(translate(
                "SettingsDialog", "No profile configured"))
            self._rerank_test_status.setStyleSheet("color: #c62828;")
            return

        from ...llm.client import resolve_params
        base_url = profile.base_url
        api_key = profile.api_key or get_config().provider_keys.get(
            profile.name, "")
        model = profile.model
        model_params = resolve_params(get_config(), profile)

        self._rerank_test_btn.setEnabled(False)
        self._rerank_test_status.setText(
            self._probe_running_text(label))
        self._rerank_test_status.setStyleSheet("color: #666;")

        self._rerank_test_thread = _TestRerankerThread(
            profile.name, base_url, api_key, model, model_params,
            parent=QtWidgets.QApplication.instance(),
        )
        self._rerank_test_thread.finished.connect(
            self._on_rerank_test_finished)
        self._rerank_test_thread.start()

    def _release_thread(self, attr):
        thread = getattr(self, attr)
        if thread is None:
            return
        thread.wait()
        thread.deleteLater()
        setattr(self, attr, None)

    def _on_rerank_test_finished(self, success: bool, message: str):
        self._release_thread("_rerank_test_thread")
        self._rerank_test_btn.setEnabled(True)
        label = getattr(self, "_rerank_test_profile_label", "")
        if success:
            self._rerank_test_status.setText(self._probe_result_text(
                label, translate("SettingsDialog", "OK") + " — " + message))
            self._rerank_test_status.setStyleSheet("color: #2e7d32;")
        else:
            self._rerank_test_status.setText(self._probe_result_text(
                label, translate("SettingsDialog", "Error") + ": " + message))
            self._rerank_test_status.setStyleSheet("color: #c62828;")
