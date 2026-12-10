"""Icono de FotoFácil (SVG dibujado con Qt, sin archivos externos).

Fondo redondeado con degradado turquesa → azul → violeta, una foto blanca con montañas y sol y un destello,
a juego con el de PDFácil. En tamaños pequeños se simplifica para que se lea bien.
"""
from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

GRADIENT = ("#22C5E8", "#3B6FF2", "#7A3AEA")

_DEFS = f"""
<defs>
  <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="{GRADIENT[0]}"/><stop offset="0.55" stop-color="{GRADIENT[1]}"/><stop offset="1" stop-color="{GRADIENT[2]}"/>
  </linearGradient>
  <linearGradient id="shine" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#FFFFFF" stop-opacity="0.28"/><stop offset="0.5" stop-color="#FFFFFF" stop-opacity="0"/>
  </linearGradient>
  <linearGradient id="mount" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="#3B82F6"/><stop offset="1" stop-color="#6D28D9"/>
  </linearGradient>
  <linearGradient id="sun" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="#FFC24B"/><stop offset="1" stop-color="#FF7A45"/>
  </linearGradient>
</defs>"""

SVG_FULL = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">{_DEFS}
  <rect x="12" y="12" width="232" height="232" rx="58" fill="url(#bg)"/>
  <rect x="12" y="12" width="232" height="232" rx="58" fill="url(#shine)"/>
  <rect x="52" y="66" width="152" height="124" rx="18" fill="#241466" opacity="0.28" transform="translate(5 7)"/>
  <rect x="52" y="66" width="152" height="124" rx="18" fill="#FFFFFF"/>
  <clipPath id="ph"><rect x="64" y="78" width="128" height="100" rx="10"/></clipPath>
  <rect x="64" y="78" width="128" height="100" rx="10" fill="#E7EEFF"/>
  <g clip-path="url(#ph)">
    <circle cx="160" cy="106" r="14" fill="url(#sun)"/>
    <path d="M58 182l44-58 30 36 18-20 46 42z" fill="url(#mount)"/>
    <path d="M102 124l12 15-9-3-7 5z" fill="#FFFFFF" opacity="0.8"/>
  </g>
  <path d="M206 34c2.5 13 6 16.5 19 19-13 2.5-16.5 6-19 19-2.5-13-6-16.5-19-19 13-2.5 16.5-6 19-19z" fill="#FFFFFF"/>
  <circle cx="222" cy="88" r="5" fill="#FFFFFF" opacity="0.85"/>
</svg>"""

SVG_SMALL = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">{_DEFS}
  <rect x="8" y="8" width="240" height="240" rx="56" fill="url(#bg)"/>
  <rect x="36" y="56" width="184" height="144" rx="18" fill="#FFFFFF"/>
  <circle cx="168" cy="100" r="20" fill="#FFB547"/>
  <path d="M52 184l50-64 34 40 22-24 46 48z" fill="#4A4FE6"/>
</svg>"""


def render(size, small=None):
    """QImage del icono a `size` píxeles (usa el diseño simplificado por debajo de 48 px)."""
    svg = SVG_SMALL if (small if small is not None else size < 48) else SVG_FULL
    img = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(0, 0, size, size))
    p.end()
    return img


def make_pixmap(size=256):
    return QPixmap.fromImage(render(size))


def make_icon():
    icon = QIcon()
    for sz in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(QPixmap.fromImage(render(sz)))
    return icon
