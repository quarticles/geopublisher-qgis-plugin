"""Graph's Layer Access editor: which of the roles you manage can see a layer.

Click a role to move it between With Access and Without Access, then Save Access. Saving sends
the whole set; Graph only changes the roles the caller manages (MANAGE_ROLES_SUBSET_LAYER_ACCESS).
"""

from qgis.PyQt.QtCore import QLocale, Qt, QTime
from qgis.PyQt.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..core.client import GraphError, note_problem
from .session import busy, session
from .style import color, error_label, muted_label, section_label

NO_RIGHT = "You can't change who has access to layers. Ask your administrator for help."


def _no_right(error):
    """The server answers 403 "insufficient rights" without MANAGE_ROLES_SUBSET_LAYER_ACCESS (other
    403s are about the layer or the roles). The right's name goes to the problem report."""
    if error.status == 403 and "insufficient rights" in error.detail.lower():
        note_problem(error.detail + " (changing layer access needs MANAGE_ROLES_SUBSET_LAYER_ACCESS)")
        return True
    return False


class LayerAccess(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.full_name = ""
        self._saved = None           # {"with": [...], "without": [...]} as Graph last said
        self._granted = set()        # draft: role ids with access

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search roles by name")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _text: self._render())
        self.with_list, self.with_empty = QListWidget(), muted_label()
        self.without_list, self.without_empty = QListWidget(), muted_label()
        for lst in (self.with_list, self.without_list):
            lst.setSpacing(2)
            lst.itemClicked.connect(self._toggle)
        self.save_button = QPushButton("Save Access")
        self.save_button.clicked.connect(self._save)
        self.message = error_label()
        note = muted_label("Access changes take effect the next time each user logs in — "
                           "active sessions are not invalidated.")

        # Side by side, as in Graph: Without Access on the left, With Access on the right.
        lists = QHBoxLayout()
        for title, lst, empty in (("Without Access · click to grant", self.without_list, self.without_empty),
                                  ("With Access · click to revoke", self.with_list, self.with_empty)):
            column = QVBoxLayout()
            column.addWidget(QLabel(title))
            column.addWidget(lst, 1)
            column.addWidget(empty)
            lists.addLayout(column, 1)
        actions = QHBoxLayout()
        actions.addWidget(self.save_button, 0, Qt.AlignmentFlag.AlignTop)
        actions.addWidget(self.message, 1)
        actions.addStretch(0)

        editor = QVBoxLayout()
        editor.setContentsMargins(0, 0, 0, 0)
        editor.addWidget(section_label("Roles · with / without access"))
        editor.addWidget(self.search)
        editor.addLayout(lists, 1)
        editor.addLayout(actions)
        editor.addWidget(note)
        editor_page = QWidget()
        editor_page.setLayout(editor)

        self.status = muted_label()
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.status)
        self.stack.addWidget(editor_page)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stack)

    def load(self, full_name):
        """Read the layer's access from Graph (keeps an unsaved draft for the same layer)."""
        if full_name == self.full_name and self._saved is not None:
            return
        self.full_name, self._saved, self._granted = full_name, None, set()
        self.message.hide()
        self.search.clear()
        try:
            with busy():
                self._set_saved(session().client.layer_access(full_name))
        except GraphError as e:
            self.status.setText(NO_RIGHT if _no_right(e) else f"Couldn't load the access: {e}")
            self.stack.setCurrentIndex(0)
            self.full_name = ""               # try again next time
            return
        self.stack.setCurrentIndex(1)
        self._render()

    def _set_saved(self, access):
        self._saved = access
        self._granted = {r["id"] for r in access["with"]}

    def _roles(self):
        return sorted(self._saved["with"] + self._saved["without"], key=lambda r: r["name"].lower())

    def _render(self):
        if self._saved is None:
            return
        roles = self._roles()
        term = self.search.text().strip().lower()
        shown = [r for r in roles if term in r["name"].lower()]
        for lst, empty, granted, everyone in (
                (self.with_list, self.with_empty, True, "No roles have access yet."),
                (self.without_list, self.without_empty, False, "All roles have access.")):
            lst.clear()
            for role in shown:
                if (role["id"] in self._granted) == granted:
                    item = QListWidgetItem(role["name"])
                    item.setData(Qt.ItemDataRole.UserRole, role["id"])
                    item.setToolTip(("Revoke access from " if granted else "Grant access to ") + role["name"])
                    lst.addItem(item)
            text = ("No manageable roles for this layer." if not roles
                    else "No roles match the search." if term and lst.count() == 0
                    else everyone if lst.count() == 0 else "")
            empty.setText(text)
            empty.setVisible(bool(text))
        self.save_button.setEnabled(self._granted != {r["id"] for r in self._saved["with"]})

    def _toggle(self, item):
        role_id = item.data(Qt.ItemDataRole.UserRole)
        self._granted ^= {role_id}
        self.message.hide()
        self._render()

    def _save(self):
        try:
            self.save_button.setText("Saving…")
            with busy():
                self._set_saved(session().client.set_layer_access(self.full_name, sorted(self._granted)))
        except GraphError as e:
            self._show(NO_RIGHT if _no_right(e) else f"Access not saved: {e}", "error")
            return
        finally:
            self.save_button.setText("Save Access")
        self._render()
        when = QLocale().toString(QTime.currentTime(), QLocale.FormatType.ShortFormat)
        self._show(f"Access saved at {when}.", "ok")

    def _show(self, text, level):
        self.message.setStyleSheet(f"color: {color(level)};")
        self.message.setText(text)
        self.message.show()
