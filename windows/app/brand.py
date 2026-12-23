"""Shared MailPilot window, tray, and sidebar mark."""
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

MARK = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40">
        <rect x="1" y="1" width="38" height="38" rx="12" fill="#22c0ae"/>
        <path d="M6 17 33 8 24 33 17 23Z" fill="#fff"/>
        <path d="M17 23 14 29 14 21 30 10Z" fill="#08726e"/>
        <path d="M17 23 14 29 20 26Z" fill="#b3f3e7"/>
        </svg>"""

def plane_pixmap(size, theme=None):
    pixmap = QPixmap(size,size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    mark = MARK
    if theme is not None:
        mark = mark.replace(b'#22c0ae',theme.brand.encode('ascii')).replace(b'#08726e',theme.rail.encode('ascii'))
    QSvgRenderer(QByteArray(mark)).render(painter)
    painter.end()
    return pixmap


def app_icon():
    icon = QIcon()
    for size in (16,24,32,48,64,128,256):
        icon.addPixmap(plane_pixmap(size))
    return icon
