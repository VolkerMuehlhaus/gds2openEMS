"""The tests leave the stored settings of the user alone: the list of recent files of the Stackup Editor."""
import tempfile

from PySide6 import QtCore

# Before a module of the program takes QSettings from PySide6: the tests have their own stored settings, in a folder that
# is deleted at the end. Else the recent files of the tests push those of the user out of the lists, 10 files each.
SETTINGS_FOLDER = tempfile.TemporaryDirectory(prefix="test_settings_", ignore_cleanup_errors=True)


class OwnSettings(QtCore.QSettings):
    def __init__(self, organization, application):
        super().__init__(QtCore.QSettings.IniFormat, QtCore.QSettings.UserScope, organization, application)


QtCore.QSettings.setPath(QtCore.QSettings.IniFormat, QtCore.QSettings.UserScope, SETTINGS_FOLDER.name)
QtCore.QSettings = OwnSettings
