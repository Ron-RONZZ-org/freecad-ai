"""Explicit user confirmation to skip the sandbox pre-check for one document.

Called from the GUI only after ``execute_code``/``validate_code`` reports
that the headless FreeCAD child could not restore the document copy. Never
called automatically by a model-facing tool.
"""

from ..i18n import translate


def confirm_skip_precheck(parent, label: str) -> bool:
    """Ask the user whether to skip the pre-check for *label* this session."""
    try:
        from .compat import QtWidgets
    except Exception:
        return False
    name = str(label or "").strip() or translate(
        "SandboxConfirm", "this document")
    box = QtWidgets.QMessageBox(parent)
    box.setIcon(QtWidgets.QMessageBox.Warning)
    box.setWindowTitle(translate(
        "SandboxConfirm", "Skip sandbox pre-check for this document?"))
    box.setText(translate(
        "SandboxConfirm",
        "Headless FreeCAD could not restore the document copy for '{name}'. "
        "The generated code was NOT run.").replace("{name}", name))
    box.setInformativeText(translate(
        "SandboxConfirm",
        "Skipping the pre-check runs AI-generated code without the headless "
        "sandbox dry-run for this document for the rest of this session.\n\n"
        "Static validation, the execution timeout, undo transactions and the "
        "automatic backup still apply.\n\n"
        "Skip the sandbox pre-check for this document?"))
    box.setStandardButtons(
        QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No)
    box.setDefaultButton(QtWidgets.QMessageBox.No)
    return box.exec() == QtWidgets.QMessageBox.Yes
