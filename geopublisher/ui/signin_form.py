from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..core import settings
from ..core.client import GraphError, normalize_server_url
from . import brand, report
from .session import session
from .style import error_label, set_row_visible


ACCOUNT_HINT = "Need an account? Ask your administrator. Microsoft sign-in isn't supported."
API_ACCESS_HINT = "Need an API token? Ask your administrator."


class SignInForm(QWidget):
    """Server, then a password or an API token, and Remember me. Shown in the dock while
    signed out. A failed sign-in says what to do; Report this problem sends the technical reason."""

    signed_in = pyqtSignal(str)     # a warning to show, or ""

    def __init__(self, parent=None, button=True):
        super().__init__(parent)
        self.server = QComboBox()
        self.server.setEditable(True)
        self.server.setToolTip("The address you open the web app with in the browser")
        self.server.lineEdit().setPlaceholderText("https://geopublisher.example.com")

        self.method = QComboBox()
        self.method.addItem("API token", settings.API_TOKEN)                  # the main way to sign in
        self.method.addItem("Username and password", settings.PASSWORD)

        self.username = QLineEdit()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.returnPressed.connect(self.sign_in)
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.token.setPlaceholderText("Paste your API token")
        self.token.returnPressed.connect(self.sign_in)
        self.remember = QCheckBox("Remember me (saved in the QGIS password manager)")
        self.remember.setChecked(True)
        self.error = error_label()
        self.report = QPushButton("Report this problem…")
        self.report.setFlat(True)
        self.report.setCursor(Qt.CursorShape.PointingHandCursor)
        self.report.setStyleSheet("QPushButton { color: palette(link); text-align: left; padding: 0; border: none; }")
        self.report.clicked.connect(self._report)
        self.report.hide()

        form = QFormLayout()
        form.addRow("Server", self.server)
        form.addRow("Sign in with", self.method)
        form.addRow("Username", self.username)
        form.addRow("Password", self.password)
        form.addRow("API token", self.token)
        fields = {settings.PASSWORD: [self.username, self.password], settings.API_TOKEN: [self.token]}
        self._fields = fields
        self._form = form

        self.hint = QLabel(ACCOUNT_HINT)
        self.hint.setWordWrap(True)
        self.hint.setEnabled(False)

        mark = QLabel()
        mark.setPixmap(brand.graph_mark(22))
        heading = QLabel("Sign in")
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        top = QHBoxLayout()
        top.addWidget(mark)
        top.addWidget(heading, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addLayout(top)
        layout.addLayout(form)
        layout.addWidget(self.remember)
        layout.addWidget(self.error)
        layout.addWidget(self.report, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.hint)
        if button:
            self.button = QPushButton("Sign in")
            self.button.setDefault(True)
            self.button.clicked.connect(self.sign_in)
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(self.button)
            layout.addLayout(row)

        self.server.currentTextChanged.connect(self._fill_username)
        self.server.activated.connect(self._focus)        # picked from the list, not typed
        self.method.currentIndexChanged.connect(self._show_method)
        self.method.currentIndexChanged.connect(self._focus)
        self.reset()

    def using_token(self):
        return self.method.currentData() == settings.API_TOKEN

    def _show_method(self):
        for method, fields in self._fields.items():
            for field in fields:
                set_row_visible(self._form, field, method == self.method.currentData())
        self.hint.setText(API_ACCESS_HINT if self.using_token() else ACCOUNT_HINT)
        self._hide_error()

    def _focus(self):
        if not self.server.currentText().strip():
            self.server.setFocus()
        elif self.using_token():
            self.token.setFocus()
        else:
            (self.password if self.username.text() else self.username).setFocus()

    def reset(self):
        """Fill in the remembered servers and user, and clear the password and any error."""
        self.server.blockSignals(True)
        self.server.clear()
        self.server.addItems(settings.servers())
        self.server.setCurrentText(settings.last_server())
        self.server.blockSignals(False)
        self.password.clear()
        self.token.clear()
        self._hide_error()
        self._fill_username(self.server.currentText())
        self._focus()

    def _fill_username(self, server):
        server = normalize_server_url(server)
        self.username.setText(settings.username_for(server))
        self.method.blockSignals(True)
        self.method.setCurrentIndex(self.method.findData(settings.method_for(server)))
        self.method.blockSignals(False)
        self._show_method()

    def sign_in(self):
        server = normalize_server_url(self.server.currentText())
        username = self.username.text().strip()
        password = self.password.text()
        token = self.token.text().strip()
        if self.using_token() and not (server and token):
            return self._fail("Enter the server and paste your API token.")
        if not self.using_token() and not (server and username and password):
            return self._fail("Enter the server, your username and your password.")
        try:
            if self.using_token():
                warning = session().sign_in_with_token(server, token, self.remember.isChecked())
            else:
                warning = session().sign_in(server, username, password, self.remember.isChecked())
        except GraphError as e:
            return self._fail(str(e))
        self.password.clear()
        self.token.clear()
        self._hide_error()
        self.signed_in.emit(warning)
        return True

    def show_error(self, message):
        self.error.setText(message)
        self.error.show()
        self.report.show()

    def _hide_error(self):
        self.error.hide()
        self.report.hide()

    def _report(self):
        server = normalize_server_url(self.server.currentText())
        report.send(self, *report.build(session(), error=self.error.text(), step=f"Sign in to {server}"))

    def _fail(self, message):
        self.show_error(message)
        return False

