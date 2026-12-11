"""Cuadros de diálogo: nueva imagen, tamaños, ajustes con vista previa, texto, capa, transformar y exportar."""
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFontComboBox, QFormLayout, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPlainTextEdit, QPushButton, QSlider, QSpinBox, QToolButton,
                               QVBoxLayout, QWidget)

from .document import BLEND_MODES

PREMUL = QImage.Format_ARGB32_Premultiplied

PRESETS = [
    ("Personalizado", None),
    ("Full HD (1920 × 1080)", (1920, 1080)),
    ("4K UHD (3840 × 2160)", (3840, 2160)),
    ("HD (1280 × 720)", (1280, 720)),
    ("Instagram cuadrado (1080 × 1080)", (1080, 1080)),
    ("Instagram vertical (1080 × 1350)", (1080, 1350)),
    ("Historia / Reel (1080 × 1920)", (1080, 1920)),
    ("Portada de YouTube (1280 × 720)", (1280, 720)),
    ("A4 a 300 ppp (2480 × 3508)", (2480, 3508)),
    ("A4 a 150 ppp (1240 × 1754)", (1240, 1754)),
    ("Icono (512 × 512)", (512, 512)),
]


def _buttons(dlg, ok_text="Aceptar"):
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.button(QDialogButtonBox.Ok).setText(ok_text)
    bb.button(QDialogButtonBox.Cancel).setText("Cancelar")
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    return bb


class ColorButton(QPushButton):
    changed = Signal(QColor)

    def __init__(self, color, alpha=False):
        super().__init__()
        self.setObjectName("colorbtn")
        self.setFixedSize(40, 28)
        self.alpha = alpha
        self.set_color(QColor(color))
        self.clicked.connect(self._pick)

    def set_color(self, c):
        self.color = QColor(c)
        self.setStyleSheet(f"QPushButton#colorbtn {{ background: {self.color.name()}; min-width: 40px; }}")

    def _pick(self):
        opts = QColorDialog.ShowAlphaChannel if self.alpha else QColorDialog.ColorDialogOption(0)
        c = QColorDialog.getColor(self.color, self, "Elegir color", opts)
        if c.isValid():
            self.set_color(c)
            self.changed.emit(c)


# ================================================================ nueva imagen
class NewImageDialog(QDialog):
    def __init__(self, parent, w=1920, h=1080, clip_size=None):
        super().__init__(parent)
        self.setWindowTitle("Nueva imagen")
        f = QFormLayout(self)
        f.setSpacing(10)
        self.preset = QComboBox()
        for name, _ in PRESETS:
            self.preset.addItem(name)
        if clip_size:
            self.preset.insertItem(1, f"Portapapeles ({clip_size[0]} × {clip_size[1]})")
            PRESETS_LOCAL = list(PRESETS)
            PRESETS_LOCAL.insert(1, ("clip", clip_size))
            self._presets = PRESETS_LOCAL
        else:
            self._presets = PRESETS
        self.w = QSpinBox()
        self.h = QSpinBox()
        for s in (self.w, self.h):
            s.setRange(1, 30000)
            s.setSuffix(" px")
        self.w.setValue(w)
        self.h.setValue(h)
        self.bg = QComboBox()
        self.bg.addItems(["Blanco", "Transparente", "Negro", "Color principal"])
        f.addRow("Plantilla", self.preset)
        f.addRow("Ancho", self.w)
        f.addRow("Alto", self.h)
        f.addRow("Fondo", self.bg)
        f.addRow(_buttons(self, "Crear"))
        self.preset.currentIndexChanged.connect(self._preset)
        if clip_size:
            self.preset.setCurrentIndex(1)

    def _preset(self, i):
        size = self._presets[i][1]
        if size:
            self.w.setValue(size[0])
            self.h.setValue(size[1])


# ================================================================ tamaño de imagen y de lienzo
class ImageSizeDialog(QDialog):
    def __init__(self, parent, w, h):
        super().__init__(parent)
        self.setWindowTitle("Tamaño de imagen")
        self.ow, self.oh = w, h
        f = QFormLayout(self)
        self.unit = QComboBox()
        self.unit.addItems(["Píxeles", "Porcentaje"])
        self.w = QDoubleSpinBox()
        self.h = QDoubleSpinBox()
        for s in (self.w, self.h):
            s.setDecimals(0)
            s.setRange(1, 30000)
        self.w.setValue(w)
        self.h.setValue(h)
        self.keep = QCheckBox("Mantener la proporción")
        self.keep.setChecked(True)
        self.method = QComboBox()
        self.method.addItem("Automático (mejor calidad)", "auto")
        self.method.addItem("Bilineal (suave)", "bilinear")
        self.method.addItem("Vecino más próximo (pixel art)", "nearest")
        self.info = QLabel()
        self.info.setObjectName("muted")
        f.addRow("Unidad", self.unit)
        f.addRow("Ancho", self.w)
        f.addRow("Alto", self.h)
        f.addRow("", self.keep)
        f.addRow("Remuestreo", self.method)
        f.addRow("", self.info)
        f.addRow(_buttons(self))
        self._lock = False
        self.w.valueChanged.connect(lambda v: self._changed("w"))
        self.h.valueChanged.connect(lambda v: self._changed("h"))
        self.unit.currentIndexChanged.connect(self._unit)
        self._update_info()

    def _unit(self, i):
        pw, ph = self.pixels()
        self._lock = True
        if i == 1:
            self.w.setDecimals(1)
            self.h.setDecimals(1)
            self.w.setValue(pw / self.ow * 100)
            self.h.setValue(ph / self.oh * 100)
        else:
            self.w.setDecimals(0)
            self.h.setDecimals(0)
            self.w.setValue(pw)
            self.h.setValue(ph)
        self._lock = False

    def _changed(self, which):
        if self._lock:
            return
        if self.keep.isChecked():
            self._lock = True
            if self.unit.currentIndex() == 1:
                (self.h if which == "w" else self.w).setValue((self.w if which == "w" else self.h).value())
            elif which == "w":
                self.h.setValue(round(self.w.value() * self.oh / self.ow))
            else:
                self.w.setValue(round(self.h.value() * self.ow / self.oh))
            self._lock = False
        self._update_info()

    def _update_info(self):
        w, h = self.pixels()
        self.info.setText(f"Ahora {self.ow} × {self.oh} px → {w} × {h} px")

    def pixels(self):
        if self.unit.currentIndex() == 1:
            return max(1, round(self.ow * self.w.value() / 100)), max(1, round(self.oh * self.h.value() / 100))
        return int(self.w.value()), int(self.h.value())


class CanvasSizeDialog(QDialog):
    def __init__(self, parent, w, h):
        super().__init__(parent)
        self.setWindowTitle("Tamaño del lienzo")
        f = QFormLayout(self)
        self.w = QSpinBox()
        self.h = QSpinBox()
        for s in (self.w, self.h):
            s.setRange(1, 30000)
            s.setSuffix(" px")
        self.w.setValue(w)
        self.h.setValue(h)
        grid = QGridLayout()
        grid.setSpacing(2)
        self.anchor = QButtonGroup(self)
        for i in range(9):
            b = QToolButton()
            b.setCheckable(True)
            b.setFixedSize(28, 28)
            b.setText("●" if i == 4 else "")
            self.anchor.addButton(b, i)
            grid.addWidget(b, i // 3, i % 3)
        self.anchor.button(4).setChecked(True)
        self.anchor.idClicked.connect(lambda i: [self.anchor.button(j).setText("●" if j == i else "") for j in range(9)])
        aw = QWidget()
        aw.setLayout(grid)
        self.fill = QComboBox()
        self.fill.addItems(["Transparente", "Blanco", "Negro", "Color secundario"])
        f.addRow("Ancho", self.w)
        f.addRow("Alto", self.h)
        f.addRow("Anclaje", aw)
        f.addRow("Rellenar con", self.fill)
        f.addRow(_buttons(self))

    def anchor_xy(self):
        i = self.anchor.checkedId()
        return (i % 3) / 2, (i // 3) / 2


# ================================================================ ajustes y filtros con vista previa
class AdjustDialog(QDialog):
    """Parámetros con deslizadores; cada cambio pide una vista previa (con un pequeño retardo)."""
    preview = Signal(dict)

    def __init__(self, parent, title, params, note=None, values=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        if values:
            params = [tuple(p[:4]) + (values.get(p[0], p[4]),) + tuple(p[5:]) for p in params]
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        f = QFormLayout()
        f.setSpacing(10)
        self.controls = {}
        for p in params:
            key, label, lo, hi, default = p[:5]
            kind = p[5] if len(p) > 5 else "int"
            if kind == "bool":
                c = QCheckBox(label)
                c.setChecked(bool(default))
                c.toggled.connect(self._changed)
                f.addRow("", c)
                self.controls[key] = (c, kind, 1)
                continue
            if kind == "choice":
                c = QComboBox()
                for val, text in lo:
                    c.addItem(text, val)
                c.setCurrentIndex([v for v, _ in lo].index(default))
                c.currentIndexChanged.connect(self._changed)
                f.addRow(label, c)
                self.controls[key] = (c, kind, 1)
                continue
            scale = 10 if kind == "float" else 1
            row = QHBoxLayout()
            s = QSlider(Qt.Horizontal)
            s.setRange(int(lo * scale), int(hi * scale))
            s.setValue(int(default * scale))
            sp = QDoubleSpinBox() if kind == "float" else QSpinBox()
            if kind == "float":
                sp.setDecimals(1)
                sp.setSingleStep(0.1)
            sp.setRange(lo, hi)
            sp.setValue(default)
            sp.setFixedWidth(80)
            s.valueChanged.connect(lambda v, sp=sp, sc=scale: (sp.blockSignals(True), sp.setValue(v / sc),
                                                                sp.blockSignals(False), self._changed()))
            sp.valueChanged.connect(lambda v, s=s, sc=scale: (s.blockSignals(True), s.setValue(int(round(v * sc))),
                                                               s.blockSignals(False), self._changed()))
            row.addWidget(s, 1)
            row.addWidget(sp)
            f.addRow(label, row)
            self.controls[key] = (sp, kind, scale)
        lay.addLayout(f)
        if note:
            n = QLabel(note)
            n.setObjectName("muted")
            n.setWordWrap(True)
            lay.addWidget(n)
        bottom = QHBoxLayout()
        self.show_preview = QCheckBox("Vista previa")
        self.show_preview.setChecked(True)
        self.show_preview.toggled.connect(self._changed)
        reset = QPushButton("Restablecer")
        reset.clicked.connect(lambda: self._reset(params))
        bottom.addWidget(self.show_preview)
        bottom.addStretch()
        bottom.addWidget(reset)
        lay.addLayout(bottom)
        lay.addWidget(_buttons(self, "Aplicar"))
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(140)
        self._timer.timeout.connect(lambda: self.preview.emit(self.values() if self.show_preview.isChecked() else {}))

    def _reset(self, params):
        for p in params:
            c, kind, _ = self.controls[p[0]]
            c.blockSignals(True)
            if kind == "bool":
                c.setChecked(bool(p[4]))
            elif kind == "choice":
                c.setCurrentIndex([v for v, _ in p[2]].index(p[4]))
            else:
                c.setValue(p[4])
            c.blockSignals(False)
            if kind not in ("bool", "choice"):
                c.valueChanged.emit(c.value())
        self._changed()

    def _changed(self, *_):
        self._timer.start()

    def start(self):
        self._timer.start(10)

    def values(self):
        out = {}
        for k, (c, kind, _) in self.controls.items():
            out[k] = c.isChecked() if kind == "bool" else c.currentData() if kind == "choice" else c.value()
        return out


# ================================================================ curvas
CURVE_PRESETS = [
    ("Personalizado", None),
    ("Lineal (sin cambios)", [[0, 0], [255, 255]]),
    ("Más contraste (S suave)", [[0, 0], [64, 52], [192, 205], [255, 255]]),
    ("Contraste fuerte", [[0, 0], [64, 38], [192, 220], [255, 255]]),
    ("Aclarar", [[0, 0], [128, 160], [255, 255]]),
    ("Oscurecer", [[0, 0], [128, 98], [255, 255]]),
    ("Aclarar sombras", [[0, 0], [48, 76], [128, 140], [255, 255]]),
    ("Negativo", [[0, 255], [255, 0]]),
]
CHANNELS = [("rgb", "RGB"), ("r", "Rojo"), ("g", "Verde"), ("b", "Azul")]
CHANNEL_COLOR = {"rgb": None, "r": "#e5484d", "g": "#30a46c", "b": "#3e63dd"}


class CurveEditor(QWidget):
    """Gráfico de la curva: clic para añadir un punto, arrastrar para moverlo, doble clic o sacarlo fuera para
    quitarlo."""
    changed = Signal()
    hover = Signal(str)
    M = 10

    def __init__(self, rgba=None):
        super().__init__()
        self.setMinimumSize(300, 300)
        self.setMouseTracking(True)
        self.curves = {k: [[0, 0], [255, 255]] for k, _ in CHANNELS}
        self.channel = "rgb"
        self.drag = None
        self.hist = {}
        if rgba is not None and rgba.size:
            import numpy as np
            vis = rgba[..., 3] > 0
            if vis.sum() > 0:
                px = rgba[vis]
                lum = (px[:, 0] * 0.299 + px[:, 1] * 0.587 + px[:, 2] * 0.114).astype(np.uint8)
                for k, arr in (("rgb", lum), ("r", px[:, 0]), ("g", px[:, 1]), ("b", px[:, 2])):
                    h = np.bincount(arr, minlength=256).astype(float)
                    top = np.percentile(h[h > 0], 98) if (h > 0).any() else 1
                    self.hist[k] = np.minimum(h / max(top, 1), 1.0)

    def points(self):
        return self.curves[self.channel]

    def _box(self):
        m = self.M
        side = min(self.width(), self.height()) - 2 * m
        return QRectF(m, m, side, side)

    def to_screen(self, x, y):
        b = self._box()
        return QPointF(b.left() + x / 255 * b.width(), b.bottom() - y / 255 * b.height())

    def to_value(self, pos):
        b = self._box()
        return (pos.x() - b.left()) / b.width() * 255, (b.bottom() - pos.y()) / b.height() * 255

    def paintEvent(self, e):
        from . import imageops as ops
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        b = self._box()
        pal = self.palette()
        p.fillRect(b, pal.color(pal.ColorRole.Base))
        h = self.hist.get(self.channel)
        if h is not None:
            col = QColor(CHANNEL_COLOR[self.channel] or pal.color(pal.ColorRole.Mid).name())
            col.setAlpha(70)
            path = QPainterPath(QPointF(b.left(), b.bottom()))
            for i, v in enumerate(h):
                path.lineTo(b.left() + i / 255 * b.width(), b.bottom() - v * b.height() * 0.9)
            path.lineTo(b.right(), b.bottom())
            path.closeSubpath()
            p.fillPath(path, col)
        grid = QColor(pal.color(pal.ColorRole.Mid))
        grid.setAlpha(110)
        p.setPen(QPen(grid, 1))
        for i in range(1, 4):
            x = b.left() + b.width() * i / 4
            y = b.top() + b.height() * i / 4
            p.drawLine(QPointF(x, b.top()), QPointF(x, b.bottom()))
            p.drawLine(QPointF(b.left(), y), QPointF(b.right(), y))
        p.drawLine(b.bottomLeft(), b.topRight())
        p.setPen(QPen(grid, 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(b)
        lut = ops._monotone(self.points())
        path = QPainterPath(self.to_screen(0, float(lut[0])))
        for i in range(1, 256):
            path.lineTo(self.to_screen(i, float(lut[i])))
        p.setPen(QPen(QColor(CHANNEL_COLOR[self.channel] or pal.color(pal.ColorRole.Text).name()), 2))
        p.drawPath(path)
        p.setPen(QPen(pal.color(pal.ColorRole.Text), 1.2))
        for i, (x, y) in enumerate(self.points()):
            c = self.to_screen(x, y)
            p.setBrush(pal.color(pal.ColorRole.Text) if self.drag == i else pal.color(pal.ColorRole.Base))
            p.drawRect(QRectF(c.x() - 4, c.y() - 4, 8, 8))
        p.end()

    def _hit(self, pos):
        for i, (x, y) in enumerate(self.points()):
            c = self.to_screen(x, y)
            if abs(c.x() - pos.x()) <= 7 and abs(c.y() - pos.y()) <= 7:
                return i
        return None

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        pos = e.position()
        i = self._hit(pos)
        if i is None:
            x, y = self.to_value(pos)
            if not (0 <= x <= 255):
                return
            pts = self.points()
            x = int(round(x))
            if any(abs(px - x) < 4 for px, _ in pts):
                return
            pts.append([x, int(round(min(255, max(0, y))))])
            pts.sort(key=lambda q: q[0])
            i = next(k for k, q in enumerate(pts) if q[0] == x)
            self.changed.emit()
        self.drag = i
        self.update()

    def mouseMoveEvent(self, e):
        x, y = self.to_value(e.position())
        if self.drag is None:
            if 0 <= x <= 255 and 0 <= y <= 255:
                from . import imageops as ops
                xi = int(round(x))
                self.hover.emit(f"Entrada: {xi}   Salida: {int(round(ops._monotone(self.points())[xi]))}")
            return
        pts = self.points()
        i = self.drag
        lo = pts[i - 1][0] + 1 if i > 0 else 0
        hi = pts[i + 1][0] - 1 if i < len(pts) - 1 else 255
        pts[i] = [int(round(min(hi, max(lo, x)))), int(round(min(255, max(0, y))))]
        self._out = (y < -25 or y > 280) and 0 < i < len(pts) - 1
        self.hover.emit(f"Entrada: {pts[i][0]}   Salida: {pts[i][1]}" + ("   (suelta para quitarlo)" if self._out else ""))
        self.update()
        self.changed.emit()

    def mouseReleaseEvent(self, e):
        if self.drag is not None and getattr(self, "_out", False):
            del self.points()[self.drag]
            self.changed.emit()
        self.drag = None
        self._out = False
        self.update()

    def mouseDoubleClickEvent(self, e):
        i = self._hit(e.position())
        pts = self.points()
        if i is not None and 0 < i < len(pts) - 1:
            del pts[i]
            self.drag = None
            self.update()
            self.changed.emit()


class CurvesDialog(QDialog):
    """Curvas, con la misma forma de uso que AdjustDialog (señal preview, start y values)."""
    preview = Signal(dict)

    def __init__(self, parent, title="Curvas", params=None, note=None, values=None, rgba=None):
        super().__init__(parent)
        import copy
        self.setWindowTitle(title)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Canal"))
        self.channel = QComboBox()
        for k, t in CHANNELS:
            self.channel.addItem(t, k)
        top.addWidget(self.channel)
        top.addSpacing(16)
        top.addWidget(QLabel("Ajuste rápido"))
        self.preset = QComboBox()
        for name, _ in CURVE_PRESETS:
            self.preset.addItem(name)
        top.addWidget(self.preset, 1)
        lay.addLayout(top)
        self.editor = CurveEditor(rgba)
        if values:
            for k, _ in CHANNELS:
                if values.get(k):
                    self.editor.curves[k] = copy.deepcopy(values[k])
        lay.addWidget(self.editor, 1)
        self.info = QLabel("Clic para añadir un punto · arrastra para moverlo · doble clic para quitarlo")
        self.info.setObjectName("muted")
        lay.addWidget(self.info)
        bottom = QHBoxLayout()
        self.show_preview = QCheckBox("Vista previa")
        self.show_preview.setChecked(True)
        self.show_preview.toggled.connect(self._changed)
        reset = QPushButton("Restablecer")
        reset.clicked.connect(self._reset)
        bottom.addWidget(self.show_preview)
        bottom.addStretch()
        bottom.addWidget(reset)
        lay.addLayout(bottom)
        lay.addWidget(_buttons(self, "Aplicar"))
        self.channel.currentIndexChanged.connect(self._channel)
        self.preset.activated.connect(self._preset)
        self.editor.changed.connect(self._edited)
        self.editor.hover.connect(self.info.setText)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(90)
        self._timer.timeout.connect(lambda: self.preview.emit(self.values() if self.show_preview.isChecked() else {}))

    def _channel(self, i):
        self.editor.channel = self.channel.itemData(i)
        self.editor.update()

    def _preset(self, i):
        pts = CURVE_PRESETS[i][1]
        if pts is None:
            return
        import copy
        self.editor.curves[self.editor.channel] = copy.deepcopy(pts)
        self.editor.update()
        self._changed()

    def _edited(self):
        self.preset.setCurrentIndex(0)
        self._changed()

    def _reset(self):
        self.editor.curves = {k: [[0, 0], [255, 255]] for k, _ in CHANNELS}
        self.editor.update()
        self._changed()

    def _changed(self, *_):
        self._timer.start()

    def start(self):
        self._timer.start(10)

    def values(self):
        import copy
        return copy.deepcopy(self.editor.curves)


# ================================================================ texto
def render_text(info):
    """Dibuja el texto de una capa de texto y devuelve la imagen recortada a su tamaño."""
    font = QFont(info.get("family", "Segoe UI"))
    font.setPixelSize(max(1, int(info.get("size", 48))))
    font.setBold(info.get("bold", False))
    font.setItalic(info.get("italic", False))
    font.setUnderline(info.get("underline", False))
    fm = QFontMetricsF(font)
    lines = (info.get("text") or " ").split("\n")
    lh = fm.lineSpacing() * info.get("spacing", 1.0)
    width = max(fm.horizontalAdvance(l) for l in lines) + fm.averageCharWidth()
    outline = info.get("outline", 0)
    shadow = info.get("shadow", False)
    pad = int(outline + (info.get("size", 48) * 0.12 if shadow else 0) + 4)
    w = int(width + 2 * pad)
    h = int(lh * len(lines) + fm.descent() + 2 * pad)
    img = QImage(max(1, w), max(1, h), PREMUL)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    align = info.get("align", "left")
    path = QPainterPath()
    for i, line in enumerate(lines):
        lw = fm.horizontalAdvance(line)
        x = pad + (width - lw) / 2 if align == "center" else pad + width - lw if align == "right" else pad
        y = pad + fm.ascent() + i * lh
        path.addText(QPointF(x, y), font, line)
    if info.get("underline"):
        for i, line in enumerate(lines):
            lw = fm.horizontalAdvance(line)
            x = pad + (width - lw) / 2 if align == "center" else pad + width - lw if align == "right" else pad
            y = pad + fm.ascent() + i * lh + fm.underlinePos()
            path.addRect(QRectF(x, y, lw, max(1.0, fm.lineWidth())))
    color = QColor(info.get("color", "#000000"))
    if shadow:
        off = info.get("size", 48) * 0.06
        sp = QPainterPath(path)
        sp.translate(off, off)
        p.fillPath(sp, QColor(0, 0, 0, 110))
    if outline:
        p.setPen(QPen(QColor(info.get("outline_color", "#ffffff")), outline * 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
    p.fillPath(path, color)
    p.end()
    return img


class TextDialog(QDialog):
    def __init__(self, parent, info=None, color=None):
        super().__init__(parent)
        self.setWindowTitle("Texto")
        self.setMinimumWidth(480)
        info = dict(info or {})
        lay = QVBoxLayout(self)
        self.text = QPlainTextEdit(info.get("text", ""))
        self.text.setPlaceholderText("Escribe aquí el texto…")
        self.text.setMinimumHeight(110)
        lay.addWidget(self.text)
        f = QFormLayout()
        row = QHBoxLayout()
        self.family = QFontComboBox()
        self.family.setCurrentFont(QFont(info.get("family", "Segoe UI")))
        self.size = QSpinBox()
        self.size.setRange(4, 2000)
        self.size.setSuffix(" px")
        self.size.setValue(int(info.get("size", 64)))
        row.addWidget(self.family, 1)
        row.addWidget(self.size)
        f.addRow("Fuente", row)
        st = QHBoxLayout()
        self.bold = QCheckBox("Negrita")
        self.bold.setChecked(info.get("bold", False))
        self.italic = QCheckBox("Cursiva")
        self.italic.setChecked(info.get("italic", False))
        self.underline = QCheckBox("Subrayado")
        self.underline.setChecked(info.get("underline", False))
        for c in (self.bold, self.italic, self.underline):
            st.addWidget(c)
        st.addStretch()
        f.addRow("Estilo", st)
        al = QHBoxLayout()
        self.align = QComboBox()
        self.align.addItem("Izquierda", "left")
        self.align.addItem("Centro", "center")
        self.align.addItem("Derecha", "right")
        self.align.setCurrentIndex(["left", "center", "right"].index(info.get("align", "left")))
        self.color = ColorButton(info.get("color", (color or QColor("black")).name()))
        al.addWidget(self.align)
        al.addSpacing(12)
        al.addWidget(QLabel("Color"))
        al.addWidget(self.color)
        al.addStretch()
        f.addRow("Alineación", al)
        ef = QHBoxLayout()
        self.outline = QSpinBox()
        self.outline.setRange(0, 200)
        self.outline.setSuffix(" px")
        self.outline.setValue(int(info.get("outline", 0)))
        self.outline_color = ColorButton(info.get("outline_color", "#ffffff"))
        self.shadow = QCheckBox("Sombra")
        self.shadow.setChecked(info.get("shadow", False))
        ef.addWidget(QLabel("Contorno"))
        ef.addWidget(self.outline)
        ef.addWidget(self.outline_color)
        ef.addSpacing(12)
        ef.addWidget(self.shadow)
        ef.addStretch()
        f.addRow("Efectos", ef)
        lay.addLayout(f)
        self.prev = QLabel()
        self.prev.setMinimumHeight(90)
        self.prev.setAlignment(Qt.AlignCenter)
        self.prev.setObjectName("context")
        lay.addWidget(self.prev)
        lay.addWidget(_buttons(self))
        for sig in (self.text.textChanged, self.family.currentFontChanged, self.size.valueChanged,
                    self.bold.toggled, self.italic.toggled, self.underline.toggled, self.align.currentIndexChanged,
                    self.color.changed, self.outline.valueChanged, self.outline_color.changed, self.shadow.toggled):
            sig.connect(self._preview)
        self._preview()

    def info(self):
        return dict(text=self.text.toPlainText(), family=self.family.currentFont().family(), size=self.size.value(),
                    bold=self.bold.isChecked(), italic=self.italic.isChecked(), underline=self.underline.isChecked(),
                    align=self.align.currentData(), color=self.color.color.name(), outline=self.outline.value(),
                    outline_color=self.outline_color.color.name(), shadow=self.shadow.isChecked())

    def _preview(self, *_):
        from PySide6.QtGui import QPixmap
        info = self.info()
        if not info["text"].strip():
            self.prev.setPixmap(QPixmap())
            self.prev.setText("Vista previa")
            return
        img = render_text(info)
        pm = QPixmap.fromImage(img)
        if pm.width() > 440 or pm.height() > 120:
            pm = pm.scaled(440, 120, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.prev.setPixmap(pm)


# ================================================================ capa
class LayerPropsDialog(QDialog):
    def __init__(self, parent, layer):
        super().__init__(parent)
        self.setWindowTitle("Propiedades de la capa")
        f = QFormLayout(self)
        self.name = QLineEdit(layer.name)
        self.opacity = QSpinBox()
        self.opacity.setRange(0, 100)
        self.opacity.setSuffix(" %")
        self.opacity.setValue(round(layer.opacity * 100))
        self.blend = QComboBox()
        for k, name, *_ in BLEND_MODES:
            self.blend.addItem(name, k)
        self.blend.setCurrentIndex([b[0] for b in BLEND_MODES].index(layer.blend))
        self.visible = QCheckBox("Visible")
        self.visible.setChecked(layer.visible)
        f.addRow("Nombre", self.name)
        f.addRow("Opacidad", self.opacity)
        f.addRow("Modo de fusión", self.blend)
        f.addRow("", self.visible)
        f.addRow(_buttons(self))


class TransformDialog(QDialog):
    preview = Signal(float, float, float)

    def __init__(self, parent, w, h):
        super().__init__(parent)
        self.setWindowTitle("Transformar capa")
        self.ow, self.oh = w, h
        f = QFormLayout(self)
        self.sx = QDoubleSpinBox()
        self.sy = QDoubleSpinBox()
        for s in (self.sx, self.sy):
            s.setRange(1, 2000)
            s.setDecimals(1)
            s.setSuffix(" %")
            s.setValue(100)
        self.keep = QCheckBox("Mantener la proporción")
        self.keep.setChecked(True)
        self.angle = QDoubleSpinBox()
        self.angle.setRange(-360, 360)
        self.angle.setDecimals(1)
        self.angle.setSuffix(" °")
        self.info = QLabel()
        self.info.setObjectName("muted")
        f.addRow("Ancho", self.sx)
        f.addRow("Alto", self.sy)
        f.addRow("", self.keep)
        f.addRow("Girar", self.angle)
        f.addRow("", self.info)
        f.addRow(_buttons(self, "Aplicar"))
        self._lock = False
        self.sx.valueChanged.connect(lambda v: self._sync(self.sy, v))
        self.sy.valueChanged.connect(lambda v: self._sync(self.sx, v))
        self.angle.valueChanged.connect(self._emit)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(160)
        self._timer.timeout.connect(lambda: self.preview.emit(self.sx.value() / 100, self.sy.value() / 100,
                                                             self.angle.value()))
        self._emit()

    def _sync(self, other, v):
        if self._lock:
            return
        if self.keep.isChecked():
            self._lock = True
            other.setValue(v)
            self._lock = False
        self._emit()

    def _emit(self, *_):
        self.info.setText(f"{round(self.ow * self.sx.value() / 100)} × {round(self.oh * self.sy.value() / 100)} px")
        self._timer.start()


class ExportDialog(QDialog):
    def __init__(self, parent, ext, w, h):
        super().__init__(parent)
        self.setWindowTitle("Exportar")
        f = QFormLayout(self)
        self.quality = QSpinBox()
        self.quality.setRange(1, 100)
        self.quality.setValue(90)
        self.quality.setSuffix(" %")
        self.scale = QSpinBox()
        self.scale.setRange(1, 400)
        self.scale.setValue(100)
        self.scale.setSuffix(" %")
        self.info = QLabel()
        self.info.setObjectName("muted")
        self.ow, self.oh = w, h
        if ext in (".jpg", ".jpeg", ".webp"):
            f.addRow("Calidad", self.quality)
        f.addRow("Tamaño", self.scale)
        f.addRow("", self.info)
        if ext in (".jpg", ".jpeg"):
            n = QLabel("JPG no admite transparencia: lo transparente saldrá en blanco.")
            n.setObjectName("muted")
            n.setWordWrap(True)
            f.addRow(n)
        f.addRow(_buttons(self, "Exportar"))
        self.scale.valueChanged.connect(self._info)
        self._info()

    def _info(self, *_):
        s = self.scale.value() / 100
        self.info.setText(f"{max(1, round(self.ow * s))} × {max(1, round(self.oh * s))} px")
