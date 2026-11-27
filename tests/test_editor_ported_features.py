# Three features of setupEM's Stackup Editor in this repository's copy (stackup_editor/): Ctrl+C in the preview
# window copies the cross-section as an image, a deselected table row clears the preview selection, and the
# stackupEditor command has --version (read before a display is needed).
#
# Run from the repo root:   python -m pytest tests

import os
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "workflow"))

from PySide6.QtGui import QShortcut  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from stackup_editor import stackupEditor  # noqa: E402

STACKUP = os.path.join(REPO, "XML_stackup", "latest", "IHP", "SG13G2_FDTD_300um.xml")


def editor():
    app = QApplication.instance() or QApplication([])
    window = stackupEditor.StackupEditorWindow(stackupEditor._StandaloneMainWindow(), initial_filename=STACKUP)
    return app, window


def test_ctrl_c_copies_the_cross_section():
    app, window = editor()
    shortcuts = window.preview_window.findChildren(QShortcut)
    assert [s.key().toString() for s in shortcuts] == ["Ctrl+C"]
    QApplication.clipboard().clear()
    shortcuts[0].activated.emit()
    image = QApplication.clipboard().pixmap()
    assert image.width() > 100 and image.height() > 100


def test_deselected_row_clears_the_preview_selection(monkeypatch):
    app, window = editor()
    for table_editor, handler in ((window.layers_editor, window._on_layers_row_selected),
                                  (window.dielectrics_editor, window._on_dielectrics_row_selected)):
        table_editor.table.selectRow(0)
        app.processEvents()
        assert len(window.vector_widget.scene().selectedItems()) == 1
        monkeypatch.setattr(table_editor.table, "currentRow", lambda: -1)      # no row selected any more
        handler()
        assert window.vector_widget.scene().selectedItems() == []


def test_version_argument_needs_no_display():
    env = dict(os.environ, QT_QPA_PLATFORM="no_such_platform")      # a QApplication would fail to start
    result = subprocess.run([sys.executable, os.path.join(REPO, "stackup_editor", "stackupEditor.py"), "--version"],
                            capture_output=True, text=True, env=env)
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("stackupEditor (gds2openEMS ")
