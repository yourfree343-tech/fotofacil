"""Paneles laterales: capas, historial y la muestra de colores principal/secundario."""
from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QMenu, QSlider, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from . import icons
from .document import BLEND_MODES

THUMB = 38


def mask_thumb(layer, doc_w, doc_h, off=False):
    """Miniatura de la máscara (grises), con la forma del lienzo; tachada si está desactivada."""
    from . import imageops as ops
    s = THUMB
    scale = min(s / doc_w, s / doc_h)
    tw, th = max(1, round(doc_w * scale)), max(1, round(doc_h * scale))
    img = QImage(s, s, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    x0, y0 = (s - tw) // 2, (s - th) // 2
    p.fillRect(x0, y0, tw, th, QColor("white"))
    p.setClipRect(x0, y0, tw, th)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    g = ops.gray_image(layer.mask)
    p.drawImage(QRect(x0 + round(layer.x * scale), y0 + round(layer.y * scale),
                      max(1, round(g.width() * scale)), max(1, round(g.height() * scale))), g)
    p.setClipping(False)
    p.setPen(QPen(QColor(0, 0, 0, 90), 1))
    p.drawRect(x0, y0, tw - 1, th - 1)
    if off:
        p.setPen(QPen(QColor("#e5484d"), 2))
        p.drawLine(x0 + 3, y0 + 3, x0 + tw - 4, y0 + th - 4)
        p.drawLine(x0 + tw - 4, y0 + 3, x0 + 3, y0 + th - 4)
    p.end()
    return QPixmap.fromImage(img)


class Thumb(QLabel):
    """Miniatura clicable (capa o máscara); el borde marca dónde se pinta."""
    clicked = Signal()

    def __init__(self, pm, selected, pal):
        super().__init__()
        self.setPixmap(pm)
        self.setFixedSize(THUMB + 4, THUMB + 4)
        self.setAlignment(Qt.AlignCenter)
        if selected:
            self.setStyleSheet(f"border: 2px solid {pal['accent']}; border-radius: 3px;")
        else:
            self.setStyleSheet("border: 2px solid transparent;")

    def mousePressEvent(self, e):
        self.clicked.emit()
        super().mousePressEvent(e)


def layer_thumb(layer, doc_w, doc_h, dark=False):
    """Miniatura de la capa sobre un damero, con la forma del lienzo."""
    s = THUMB
    scale = min(s / doc_w, s / doc_h)
    tw, th = max(1, round(doc_w * scale)), max(1, round(doc_h * scale))
    img = QImage(s, s, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    x0, y0 = (s - tw) // 2, (s - th) // 2
    c1, c2 = (QColor("#45464c"), QColor("#36373c")) if dark else (QColor("#ffffff"), QColor("#dcdde1"))
    for yy in range(0, th, 5):
        for xx in range(0, tw, 5):
            p.fillRect(x0 + xx, y0 + yy, min(5, tw - xx), min(5, th - yy), c1 if (xx // 5 + yy // 5) % 2 == 0 else c2)
    p.setClipRect(x0, y0, tw, th)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    src = layer.image
    p.drawImage(QRect(x0 + round(layer.x * scale), y0 + round(layer.y * scale),
                      max(1, round(src.width() * scale)), max(1, round(src.height() * scale))), src)
    p.setClipping(False)
    p.setPen(QPen(QColor(0, 0, 0, 60), 1))
    p.drawRect(x0, y0, tw - 1, th - 1)
    p.end()
    return QPixmap.fromImage(img)


class LayerRow(QWidget):
    toggled = Signal(int)
    target = Signal(int, bool)          # capa, ¿máscara?

    def __init__(self, index, layer, pm, pal, active, mask_pm=None, on_mask=False):
        super().__init__()
        self.index = index
        h = QHBoxLayout(self)
        h.setContentsMargins(4, 2, 6, 2)
        h.setSpacing(6)
        eye = QToolButton()
        eye.setIcon(icons.icon("eye" if layer.visible else "eye_off", pal, 16))
        eye.setIconSize(QSize(16, 16))
        eye.setToolTip("Mostrar u ocultar la capa")
        eye.setAutoRaise(True)
        eye.clicked.connect(lambda: self.toggled.emit(self.index))
        th = Thumb(pm, active and mask_pm is not None and not on_mask, pal)
        th.setToolTip("Ajuste: doble clic para cambiarlo" if layer.adjust else "Pintar en la capa")
        th.clicked.connect(lambda: self.target.emit(self.index, False))
        mth = None
        if mask_pm is not None:
            mth = Thumb(mask_pm, active and on_mask, pal)
            mth.setToolTip("Máscara: clic para pintar en ella (negro oculta, blanco muestra)")
            mth.clicked.connect(lambda: self.target.emit(self.index, True))
        name = QLabel(layer.name)
        if active:
            name.setStyleSheet("font-weight: 600;")
        if not layer.visible:
            name.setStyleSheet(f"color: {pal['muted']};" + ("font-weight: 600;" if active else ""))
        sub = []
        if layer.adjust:
            from . import imageops as ops
            sub.append("ajuste: " + ops.ADJUST[layer.adjust["key"]][0].lower())
        if layer.style and any(v.get("on") for v in layer.style.values() if isinstance(v, dict)):
            sub.append("fx")
        if layer.mask is not None and not layer.mask_on:
            sub.append("máscara desactivada")
        if layer.text:
            sub.append("texto")
        if layer.opacity < 1:
            sub.append(f"{round(layer.opacity * 100)} %")
        if layer.blend != "normal":
            sub.append(next(n for k, n, *_ in BLEND_MODES if k == layer.blend).lower())
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(name)
        if sub:
            s = QLabel(" · ".join(sub))
            s.setObjectName("muted")
            s.setStyleSheet("font-size: 8.5pt;")
            col.addWidget(s)
        h.addWidget(eye)
        h.addWidget(th)
        if mth is not None:
            h.addWidget(mth)
        h.addLayout(col, 1)


class LayersPanel(QWidget):
    action = Signal(str)          # nueva, duplicar, borrar, combinar, subir, bajar, propiedades…
    targetChosen = Signal(int, bool)
    adjustRequested = Signal(str)

    def __init__(self, pal):
        super().__init__()
        self.pal = pal
        self.doc = None
        self._thumbs = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        top = QHBoxLayout()
        self.blend = QComboBox()
        for k, name, *_ in BLEND_MODES:
            self.blend.addItem(name, k)
        self.blend.setToolTip("Modo de fusión de la capa")
        self.opacity = QSpinBox()
        self.opacity.setRange(0, 100)
        self.opacity.setSuffix(" %")
        self.opacity.setToolTip("Opacidad de la capa")
        self.opacity.setKeyboardTracking(False)
        top.addWidget(self.blend, 1)
        top.addWidget(self.opacity)
        lay.addLayout(top)
        self.op_slider = QSlider(Qt.Horizontal)
        self.op_slider.setRange(0, 100)
        lay.addWidget(self.op_slider)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.list.currentRowChanged.connect(self._row_changed)
        self.list.itemDoubleClicked.connect(lambda _: self.action.emit("propiedades"))
        lay.addWidget(self.list, 1)
        bar = QHBoxLayout()
        bar.setSpacing(2)
        self.buttons = {}
        for key, ic, tip in (("nueva", "plus", "Nueva capa (Ctrl+Mayús+N)"),
                             ("duplicar", "copy", "Duplicar capa (Ctrl+J)"),
                             ("subir", "up", "Subir la capa"),
                             ("bajar", "down", "Bajar la capa"),
                             ("combinar", "merge_down", "Combinar hacia abajo (Ctrl+E)"),
                             ("mascara", "mask", "Añadir una máscara a la capa"),
                             ("ajuste", "adjust", "Nueva capa de ajuste"),
                             ("borrar", "trash", "Eliminar capa")):
            b = QToolButton()
            b.setToolTip(tip)
            b.setIconSize(QSize(18, 18))
            if key == "ajuste":
                from . import imageops as ops
                menu = QMenu(b)
                for k in ops.ADJUST_LAYER_KEYS:
                    a = menu.addAction(ops.ADJUST[k][0])
                    a.triggered.connect(lambda _=False, k=k: self.adjustRequested.emit(k))
                b.setMenu(menu)
                b.setPopupMode(QToolButton.InstantPopup)
            else:
                b.clicked.connect(lambda _=False, k=key: self.action.emit(k))
            self.buttons[key] = (b, ic)
            bar.addWidget(b)
        bar.addStretch()
        lay.addLayout(bar)
        self.blend.currentIndexChanged.connect(self._blend_changed)
        self.opacity.valueChanged.connect(self._opacity_changed)
        self.op_slider.valueChanged.connect(lambda v: self.opacity.setValue(v))
        self.op_slider.sliderReleased.connect(lambda: self._opacity_changed(self.op_slider.value(), commit=True))
        self._busy = False
        self.set_theme(pal)

    def set_theme(self, pal):
        self.pal = pal
        for b, ic in self.buttons.values():
            b.setIcon(icons.icon(ic, pal, 18))
        self._thumbs.clear()
        self.refresh()

    def set_doc(self, doc):
        if self.doc is not None:
            try:
                self.doc.layersChanged.disconnect(self.refresh)
            except (RuntimeError, TypeError):
                pass
        self.doc = doc
        self._thumbs.clear()
        if doc is not None:
            doc.layersChanged.connect(self.refresh)
        self.refresh()

    def _thumb(self, layer):
        if layer.adjust:
            return icons.pixmap("curves" if layer.adjust["key"] == "curves" else "adjust", self.pal["text"], THUMB - 8)
        key = (id(layer.image), layer.image.cacheKey(), layer.x, layer.y, self.doc.width, self.doc.height,
               self.pal["dark"])
        pm = self._thumbs.get(key)
        if pm is None:
            pm = layer_thumb(layer, self.doc.width, self.doc.height, self.pal["dark"])
            self._thumbs[key] = pm
        return pm

    def _mask_thumb(self, layer):
        if layer.mask is None:
            return None
        key = ("m", id(layer.mask), layer.x, layer.y, self.doc.width, self.doc.height, layer.mask_on)
        pm = self._thumbs.get(key)
        if pm is None:
            pm = mask_thumb(layer, self.doc.width, self.doc.height, not layer.mask_on)
            self._thumbs[key] = (pm, layer.mask)      # se guarda la máscara para que su id no se reutilice
            return pm
        return pm[0]

    def refresh(self):
        self._busy = True
        self.list.clear()
        doc = self.doc
        enabled = doc is not None
        for w in (self.blend, self.opacity, self.op_slider, self.list):
            w.setEnabled(enabled)
        for b, _ in self.buttons.values():
            b.setEnabled(enabled)
        if not doc:
            self._busy = False
            return
        if len(self._thumbs) > 200:
            self._thumbs.clear()
        n = len(doc.layers)
        for row in range(n):
            i = n - 1 - row                 # arriba la capa superior
            l = doc.layers[i]
            it = QListWidgetItem()
            it.setSizeHint(QSize(10, THUMB + 8))
            self.list.addItem(it)
            w = LayerRow(i, l, self._thumb(l), self.pal, i == doc.active, self._mask_thumb(l),
                         i == doc.active and doc.painting_mask())
            w.toggled.connect(self._toggle)
            w.target.connect(self.targetChosen)
            self.list.setItemWidget(it, w)
        self.list.setCurrentRow(n - 1 - doc.active)
        l = doc.layer
        self.blend.setCurrentIndex([b[0] for b in BLEND_MODES].index(l.blend))
        self.opacity.setValue(round(l.opacity * 100))
        self.op_slider.setValue(round(l.opacity * 100))
        self.buttons["combinar"][0].setEnabled(doc.active > 0)
        self.buttons["bajar"][0].setEnabled(doc.active > 0)
        self.buttons["subir"][0].setEnabled(doc.active < n - 1)
        self.buttons["borrar"][0].setEnabled(n > 1)
        self._busy = False

    def _row_changed(self, row):
        if self._busy or not self.doc or row < 0:
            return
        i = len(self.doc.layers) - 1 - row
        if i != self.doc.active:
            self.doc.active = i
            self.doc.edit_mask = False
            self.doc.layersChanged.emit()

    def _toggle(self, i):
        l = self.doc.layers[i]
        l.visible = not l.visible
        self.doc.commit("Mostrar capa" if l.visible else "Ocultar capa")

    def _blend_changed(self, idx):
        if self._busy or not self.doc:
            return
        self.doc.layer.blend = self.blend.currentData()
        self.doc.commit("Modo de fusión")

    def _opacity_changed(self, v, commit=None):
        if self._busy or not self.doc:
            return
        self.op_slider.blockSignals(True)
        self.op_slider.setValue(v)
        self.op_slider.blockSignals(False)
        l = self.doc.layer
        if self.op_slider.isSliderDown() and not commit:
            l.opacity = v / 100           # en directo mientras se arrastra; el paso del historial al soltar
            self.doc.composite(l.rect())
            return
        if commit or abs(l.opacity - v / 100) > 1e-6:
            l.opacity = v / 100
            self.doc.commit("Opacidad")

    def _menu(self, pos):
        if not self.doc:
            return
        m = QMenu(self)
        l = self.doc.layer
        items = [("propiedades", "Propiedades…"), ("estilo", "Estilo de capa…"), ("duplicar", "Duplicar"),
                 ("nueva", "Nueva capa"), (None, None)]
        if l is not None and l.adjust:
            items.insert(0, ("ajuste", "Cambiar el ajuste…"))
        if l is not None and l.mask is None:
            items += [("mascara", "Añadir máscara"), ("mascara_sel", "Añadir máscara a partir de la selección")]
        elif l is not None:
            items += [("editar_mascara", "Pintar en la capa" if self.doc.painting_mask() and not l.adjust
                       else "Pintar en la máscara"),
                      ("mascara_on", "Activar la máscara" if not l.mask_on else "Desactivar la máscara"),
                      ("mascara_invertir", "Invertir la máscara")]
            if not l.adjust:
                items += [("mascara_aplicar", "Aplicar la máscara"), ("mascara_borrar", "Eliminar la máscara")]
        items.append((None, None))
        for key, text in items + [("combinar", "Combinar hacia abajo"), ("visibles", "Combinar visibles"),
                          ("aplanar", "Aplanar imagen"), (None, None), ("borrar", "Eliminar")]:
            if key is None:
                m.addSeparator()
                continue
            a = m.addAction(text)
            a.triggered.connect(lambda _=False, k=key: self.action.emit(k))
        m.exec(self.list.mapToGlobal(pos))


class HistoryPanel(QListWidget):
    def __init__(self):
        super().__init__()
        self.doc = None
        self._busy = False
        self.currentRowChanged.connect(self._clicked)

    def set_doc(self, doc):
        if self.doc is not None:
            try:
                self.doc.historyChanged.disconnect(self.refresh)
            except (RuntimeError, TypeError):
                pass
        self.doc = doc
        if doc is not None:
            doc.historyChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        self._busy = True
        self.clear()
        if self.doc:
            for i, st in enumerate(self.doc.history):
                it = QListWidgetItem(st.label)
                if i > self.doc.pos:
                    it.setForeground(QColor(self.palette().color(self.palette().ColorRole.PlaceholderText)))
                self.addItem(it)
            self.setCurrentRow(self.doc.pos)
            self.scrollToItem(self.currentItem())
        self._busy = False

    def _clicked(self, row):
        if not self._busy and self.doc and row >= 0:
            self.doc.goto(row)


class ColorWell(QWidget):
    """Los dos colores (principal delante, secundario detrás), con intercambiar y restablecer."""
    clickedColor = Signal(bool)      # ¿secundario?
    swapRequested = Signal()
    resetRequested = Signal()

    def __init__(self):
        super().__init__()
        self.fg, self.bg = QColor("black"), QColor("white")
        self.setFixedSize(40, 46)
        self.setToolTip("Color principal y secundario. Clic para cambiarlos\nX: intercambiar · D: blanco y negro")

    def set_colors(self, fg, bg):
        self.fg, self.bg = QColor(fg), QColor(bg)
        self.update()

    def _rects(self):
        return QRect(2, 2, 24, 24), QRect(14, 14, 24, 24), QRect(28, 2, 10, 10), QRect(2, 32, 12, 12)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        fr, br, sw, rs = self._rects()
        for r, c in ((br, self.bg), (fr, self.fg)):
            p.setPen(QPen(QColor(128, 128, 128), 1))
            p.setBrush(c)
            p.drawRoundedRect(r, 4, 4)
        pen = QPen(self.palette().color(self.palette().ColorRole.WindowText), 1.2)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        # flechas de intercambio
        p.drawArc(sw.adjusted(0, 0, 0, 0), 0, 90 * 16)
        p.drawLine(sw.topLeft() + QPoint(5, 0), sw.topLeft() + QPoint(3, 2))
        # mini colores por defecto
        p.setPen(QPen(QColor(128, 128, 128), 1))
        p.setBrush(QColor("white"))
        p.drawRect(rs.adjusted(4, 4, 0, 0))
        p.setBrush(QColor("black"))
        p.drawRect(rs.adjusted(0, 0, -4, -4))
        p.end()

    def mousePressEvent(self, e):
        fr, br, sw, rs = self._rects()
        pos = e.position().toPoint()
        if sw.adjusted(-2, -2, 2, 2).contains(pos):
            self.swapRequested.emit()
        elif rs.adjusted(-2, -2, 2, 2).contains(pos):
            self.resetRequested.emit()
        elif fr.contains(pos):
            self.clickedColor.emit(False)
        elif br.contains(pos):
            self.clickedColor.emit(True)
