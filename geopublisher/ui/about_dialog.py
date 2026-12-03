from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QVBoxLayout

from . import brand
from .style import divider, muted_label


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"About {brand.PRODUCT}")
        self.setMinimumWidth(420)

        mark = QLabel()
        mark.setPixmap(brand.graph_mark(48))
        title = QLabel(f"<b style='font-size:15px'>{brand.PRODUCT}</b><br>by Quarticle · version {brand.version()}")
        header = QHBoxLayout()
        header.setSpacing(14)
        header.addWidget(mark)
        header.addWidget(title, 1)

        about = QLabel("Publish vector layers and rasters from QGIS to Quarticle's cloud-based location intelligence "
                       "platform. "
                       "Sign in with your account or an API token, pick a layer and publish.")
        about.setWordWrap(True)

        quarticle = QLabel()
        quarticle.setPixmap(brand.quarticle_mark(28))
        links = QLabel(f"Made by Quarticle · {brand.link(brand.WEBSITE, brand.WEBSITE_LABEL)}<br>"
                       f"Support: {brand.link('mailto:' + brand.CONTACT, brand.CONTACT)}")
        links.setTextFormat(Qt.TextFormat.RichText)
        links.setOpenExternalLinks(True)
        links.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        credit = QHBoxLayout()
        credit.setSpacing(10)
        credit.addWidget(quarticle, 0, Qt.AlignmentFlag.AlignTop)
        credit.addWidget(links, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.addLayout(header)
        layout.addWidget(about)
        layout.addWidget(divider())
        layout.addLayout(credit)
        layout.addWidget(muted_label("Works with QGIS 3.44 or later, including QGIS 4."))
        layout.addWidget(buttons)
