"""Import et aperçu du logo global utilisé par les exports du planning."""
import base64
from pathlib import Path
from PySide6.QtCore import QByteArray, QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage, QImageReader, QPixmap
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QLayout, QScrollArea, QVBoxLayout, QWidget
from branding import decode_logo, MAX_LOGO_BYTES, MAX_LOGO_WIDTH, MAX_LOGO_HEIGHT
from core import Error
from widgets import button, label


def normalize_logo(path):
    path = Path(path)
    if path.stat().st_size > 10 * 1024 * 1024:
        raise Error('L’image source dépasse 10 Mo.')
    reader = QImageReader(str(path)); reader.setAutoTransform(True)
    size = reader.size()
    if bytes(reader.format()).lower() not in (b'png', b'jpeg', b'jpg') or not size.isValid() or size.width() * size.height() > 16000000:
        raise Error('Choisissez une image PNG ou JPEG de moins de 16 millions de pixels.')
    image = reader.read()
    if image.isNull():
        raise Error('Cette image est illisible.')
    image = image.scaled(MAX_LOGO_WIDTH, MAX_LOGO_HEIGHT, Qt.KeepAspectRatio, Qt.SmoothTransformation) if (
        image.width() > MAX_LOGO_WIDTH or image.height() > MAX_LOGO_HEIGHT) else image
    image = image.convertToFormat(QImage.Format_RGBA8888)
    buffer = QBuffer(); buffer.open(QIODevice.WriteOnly)
    if not image.save(buffer, 'PNG'):
        raise Error('La conversion du logo a échoué.')
    raw = bytes(buffer.data())
    if len(raw) > MAX_LOGO_BYTES:
        raise Error('Le logo dépasse 1 Mo après conversion. Choisissez une image plus légère.')
    content = base64.b64encode(raw).decode('ascii')
    decode_logo(content)
    return dict(name=path.name[:120], content=content)


class BrandingPanel(QWidget):
    def __init__(self, api, host):
        super().__init__(host)
        self.api, self.host = api, host
        self.current = api.request('/branding'); self.pending = None
        outer = QVBoxLayout(self); outer.setContentsMargins(0,0,0,0)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); outer.addWidget(scroll)
        content = QWidget(); scroll.setWidget(content)
        layout = QVBoxLayout(content); layout.setContentsMargins(20, 20, 20, 20)
        layout.setSizeConstraint(QLayout.SetMinimumSize)
        layout.addWidget(label('Logo des plannings PDF', 'cardTitle'))
        layout.addWidget(label('Ce logo est commun à toute l’entreprise. Il est conservé sur le serveur et repris dans les prochains exports.', 'subtitle', True))
        self.preview = QLabel(); self.preview.setFixedSize(360, 160); self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet('background:white;border:1px solid #dce5ed;border-radius:8px;padding:12px;')
        layout.addWidget(self.preview)
        self.name = label('', 'subtitle', True); layout.addWidget(self.name)
        actions = QHBoxLayout()
        actions.addWidget(button('Choisir une image…', host.action(self.choose)))
        self.save_button = button('Enregistrer le logo', host.action(self.save), True)
        self.save_button.setEnabled(False); actions.addWidget(self.save_button); actions.addStretch(); layout.addLayout(actions)
        self.status = label('', 'subtitle', True); layout.addWidget(self.status)
        layout.addWidget(label('PNG ou JPEG. Le logo est redimensionné en conservant ses proportions ; sa transparence est préservée.', 'subtitle', True))
        layout.addStretch(); self.show_logo(self.current)

    def show_logo(self, data):
        if data.get('content'):
            image = QImage.fromData(QByteArray(decode_logo(data['content'])), 'PNG')
            self.preview.setPixmap(QPixmap.fromImage(image).scaled(330, 130, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            self.name.setText(data['name'])
        else:
            self.preview.setText('TECH SYSTÈMES'); self.name.setText('Aucun logo importé. Le nom de l’entreprise est affiché dans le PDF.')

    def choose(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Choisir le logo', '', 'Images (*.png *.jpg *.jpeg)')
        if not path: return
        self.pending = normalize_logo(path); self.show_logo(self.pending)
        self.save_button.setEnabled(True); self.status.setText('Aperçu du logo sélectionné. Cliquez sur « Enregistrer le logo » pour le partager.')

    def save(self):
        if not self.pending: return
        self.current = self.api.request('/branding', {**self.pending, 'version': self.current['version']})
        self.pending = None; self.save_button.setEnabled(False)
        self.status.setText('Logo enregistré. Il sera repris dans les prochains exports PDF.')
