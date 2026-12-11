"""El lienzo: muestra la imagen con zoom y desplazamiento, y aplica las herramientas.

Al pintar, la capa no se toca hasta soltar el ratón: el trazo se dibuja en un búfer del tamaño del lienzo
(`self.stroke`) y se muestra combinado con la capa original en una imagen provisional (`doc.live`). Así la
opacidad de un trazo es uniforme aunque se pase dos veces por el mismo sitio, y la selección recorta el trazo.
"""
import math

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QPolygonF, QRadialGradient, QTransform, qGray)
from PySide6.QtWidgets import QWidget

from . import imageops as ops
from .document import new_image

PREMUL = QImage.Format_ARGB32_Premultiplied
ZOOM_STEPS = [0.02, 0.03, 0.05, 0.0667, 0.0833, 0.125, 0.1667, 0.25, 0.3333, 0.5, 0.6667, 1, 1.5, 2, 3, 4, 5,
              6, 8, 12, 16, 24, 32]
PAINT_TOOLS = {"brush", "eraser", "clone", "heal", "spot", "tone", "focus"}
CLONE_TOOLS = {"clone", "heal"}           # necesitan un origen (Alt + clic)
MASK_TOOLS = {"brush", "eraser"}          # los que también pintan en una máscara
COLOR_PICK_TOOLS = {"brush", "bucket", "gradient", "shape", "text"}

TOOL_NAMES = {
    "move": "Mover", "marquee": "Selección rectangular", "ellipse_sel": "Selección elíptica", "lasso": "Lazo",
    "wand": "Varita mágica", "crop": "Recortar", "eyedropper": "Cuentagotas", "brush": "Pincel",
    "eraser": "Borrador", "clone": "Tampón de clonar", "heal": "Pincel corrector", "spot": "Corrector puntual",
    "tone": "Sobreexponer y subexponer", "focus": "Desenfocar, enfocar y dedo",
    "bucket": "Bote de pintura", "gradient": "Degradado",
    "shape": "Formas", "text": "Texto", "hand": "Mano", "zoom": "Zoom", "pen": "Pluma",
}
RULER = 20                                # ancho de las reglas (píxeles de pantalla)
SNAP = 7                                  # distancia para ajustarse a una guía (píxeles de pantalla)
GUIDE_COLOR = QColor(0, 183, 255)

_tip_cache = {}


def brush_tip(size, hardness, color):
    """Punta redonda del pincel: disco con el borde suavizado según la dureza (0-100)."""
    key = (round(size, 1), hardness, color.rgba())
    if key in _tip_cache:
        return _tip_cache[key]
    d = max(1, int(math.ceil(size))) + 2
    img = QImage(d, d, PREMUL)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    r = size / 2
    c = QPointF(d / 2, d / 2)
    if size < 3:
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(c, max(0.5, r), max(0.5, r))
    else:
        soft = max(1 - hardness / 100, 1.2 / r)
        g = QRadialGradient(c, r)
        g.setColorAt(0, color)
        g.setColorAt(max(0.0, 1 - soft), color)
        clear = QColor(color)
        clear.setAlpha(0)
        g.setColorAt(1, clear)
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawEllipse(c, r, r)
    p.end()
    if len(_tip_cache) > 64:
        _tip_cache.clear()
    _tip_cache[key] = img
    return img


def _checker(pal):
    pm = QPixmap(16, 16)
    a, b = (QColor("#3a3b40"), QColor("#2c2d31")) if pal and pal.get("dark") else (QColor("#ffffff"), QColor("#e6e7ea"))
    pm.fill(a)
    p = QPainter(pm)
    p.fillRect(0, 0, 8, 8, b)
    p.fillRect(8, 8, 8, 8, b)
    p.end()
    return pm


class Canvas(QWidget):
    zoomChanged = Signal(float)
    cursorInfo = Signal(str)
    message = Signal(str)
    colorPicked = Signal(QColor, bool)       # color, ¿secundario?
    textRequested = Signal(QPoint, int)      # posición en la imagen, capa de texto a editar (-1 = nueva)
    cropChanged = Signal(bool)               # hay un recorte pendiente
    cropRequested = Signal(QRect)
    pathChanged = Signal()

    def __init__(self, doc, opts, colors, pal=None):
        super().__init__()
        self.doc = doc
        self.opts = opts                      # dict por herramienta (lo comparte la ventana)
        self.colors = colors                  # función → (principal, secundario)
        self.pal = pal or {}
        self.tool = "brush"
        self.zoom = 1.0
        self.offset = QPointF(0, 0)
        self.fitted = True
        self._checker = _checker(self.pal)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setMinimumSize(200, 150)
        self._drag = None                     # estado de la operación con el ratón
        self._space = False
        self._mouse = None                    # última posición del ratón (pantalla)
        self._last_paint = None               # último punto pintado (Mayús+clic: línea recta)
        self.clone_src = None                 # origen del tampón (imagen)
        self.clone_delta = None
        self.crop_rect = None                 # QRectF en coordenadas de la imagen
        self.view = {"rulers": False, "guides": True, "snap": True}   # la ventana lo sustituye por el suyo
        self.path = []                        # pluma: [{"p", "cin", "cout"}] (QPointF en la imagen)
        self.path_closed = False
        self._guide_preview = None
        self._ants = 0
        self._ant_timer = QTimer(self)
        self._ant_timer.timeout.connect(self._tick_ants)
        self._ant_timer.start(140)
        doc.changed.connect(self._doc_changed)
        doc.selectionChanged.connect(self.update)
        doc.sizeChanged.connect(self._size_changed)

    # ================================================================ vista
    def set_theme(self, pal):
        self.pal = pal
        self._checker = _checker(pal)
        self.update()

    def to_img(self, pos):
        return QPointF((pos.x() - self.offset.x()) / self.zoom, (pos.y() - self.offset.y()) / self.zoom)

    def to_screen(self, pt):
        return QPointF(pt.x() * self.zoom + self.offset.x(), pt.y() * self.zoom + self.offset.y())

    def img_rect_to_screen(self, r):
        return QRectF(self.to_screen(QPointF(r.x(), r.y())), QSize(r.width(), r.height()) * self.zoom)

    def set_zoom(self, z, anchor=None):
        z = max(ZOOM_STEPS[0], min(ZOOM_STEPS[-1], z))
        anchor = QPointF(self.width() / 2, self.height() / 2) if anchor is None else QPointF(anchor)
        ip = self.to_img(anchor)
        self.zoom = z
        self.offset = QPointF(anchor.x() - ip.x() * z, anchor.y() - ip.y() * z)
        self.fitted = False
        self._clamp()
        self.update()
        self.zoomChanged.emit(z)

    def zoom_step(self, direction, anchor=None):
        if direction > 0:
            z = next((s for s in ZOOM_STEPS if s > self.zoom * 1.001), ZOOM_STEPS[-1])
        else:
            z = next((s for s in reversed(ZOOM_STEPS) if s < self.zoom * 0.999), ZOOM_STEPS[0])
        self.set_zoom(z, anchor)

    def fit(self, allow_up=False):
        m = 24
        aw, ah = max(10, self.width() - 2 * m), max(10, self.height() - 2 * m)
        z = min(aw / self.doc.width, ah / self.doc.height)
        if not allow_up:
            z = min(z, 1.0)
        self.zoom = max(ZOOM_STEPS[0], z)
        self._center()
        self.fitted = True
        self.update()
        self.zoomChanged.emit(self.zoom)

    def actual_size(self):
        self.set_zoom(1.0)
        self._center()
        self.update()

    def _center(self):
        self.offset = QPointF((self.width() - self.doc.width * self.zoom) / 2,
                              (self.height() - self.doc.height * self.zoom) / 2)

    def _clamp(self):
        """Que siempre quede a la vista al menos un trozo de la imagen."""
        w, h = self.doc.width * self.zoom, self.doc.height * self.zoom
        m = 60
        x = min(max(self.offset.x(), m - w), self.width() - m)
        y = min(max(self.offset.y(), m - h), self.height() - m)
        if w <= self.width():
            x = min(max(x, 0), self.width() - w) if w < self.width() else x
        if h <= self.height():
            y = min(max(y, 0), self.height() - h) if h < self.height() else y
        self.offset = QPointF(x, y)

    def pan(self, dx, dy):
        self.offset += QPointF(dx, dy)
        self.fitted = False
        self._clamp()
        self.update()

    def resizeEvent(self, e):
        if self.fitted:
            self.fit()
        else:
            d = QPointF(e.size().width() - e.oldSize().width(), e.size().height() - e.oldSize().height()) / 2
            if e.oldSize().width() > 0:
                self.offset += d
            self._clamp()

    def showEvent(self, e):
        if self.fitted:
            QTimer.singleShot(0, self.fit)

    def _size_changed(self):
        self.crop_rect = None
        self.cropChanged.emit(False)
        self.fit()

    def _doc_changed(self, r):
        if r.isNull():
            self.update()
        else:
            self.update(self.img_rect_to_screen(r).toAlignedRect().adjusted(-2, -2, 2, 2))

    def _tick_ants(self):
        if self.doc.selection is not None or (self._drag and self._drag.get("kind") == "select"):
            self._ants = (self._ants + 1) % 16
            self.update()

    # ================================================================ pintar el widget
    def paintEvent(self, e):
        p = QPainter(self)
        clip = e.rect()
        p.fillRect(clip, QColor(self.pal.get("canvas", "#e7e9ec")))
        target = QRectF(self.offset, QSize(self.doc.width, self.doc.height) * self.zoom)
        # sombra suave del «papel»
        p.fillRect(target.adjusted(-1, -1, 1, 1), QColor(0, 0, 0, 40))
        vis = target.intersected(QRectF(clip))
        if not vis.isEmpty():
            br = QBrush(self._checker)
            br.setTransform(QTransform.fromTranslate(self.offset.x(), self.offset.y()))
            p.fillRect(vis, br)
            # parte de la imagen que se ve (en píxeles enteros)
            x0 = max(0, math.floor((vis.left() - self.offset.x()) / self.zoom))
            y0 = max(0, math.floor((vis.top() - self.offset.y()) / self.zoom))
            x1 = min(self.doc.width, math.ceil((vis.right() - self.offset.x()) / self.zoom))
            y1 = min(self.doc.height, math.ceil((vis.bottom() - self.offset.y()) / self.zoom))
            if x1 > x0 and y1 > y0:
                src = QRect(x0, y0, x1 - x0, y1 - y0)
                if self.zoom < 1:
                    p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawImage(self.img_rect_to_screen(src), self.doc.cache, src)
                p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        p.setRenderHint(QPainter.Antialiasing)
        self._paint_selection(p)
        self._paint_overlay(p)
        self._paint_path(p)
        self._paint_guides(p)
        if self.view.get("rulers"):
            self._paint_rulers(p)
        p.end()

    # ================================================================ reglas y guías
    def _paint_guides(self, p):
        lines = list(self.doc.guides) if self.view.get("guides") else []
        if self._guide_preview is not None:
            lines.append(self._guide_preview)
        if not lines:
            return
        p.setRenderHint(QPainter.Antialiasing, False)
        pen = QPen(GUIDE_COLOR, 1)
        pen.setCosmetic(True)
        p.setPen(pen)
        for o, pos in lines:
            if o == "v":
                x = round(self.to_screen(QPointF(pos, 0)).x())
                p.drawLine(x, 0, x, self.height())
            else:
                y = round(self.to_screen(QPointF(0, pos)).y())
                p.drawLine(0, y, self.width(), y)
        p.setRenderHint(QPainter.Antialiasing)

    def _paint_rulers(self, p):
        p.setRenderHint(QPainter.Antialiasing, False)
        bg = QColor(self.pal.get("surface", "#f4f5f7"))
        fg = QColor(self.pal.get("muted", "#6b7280"))
        p.fillRect(0, 0, self.width(), RULER, bg)
        p.fillRect(0, 0, RULER, self.height(), bg)
        p.setPen(QPen(fg, 1))
        p.drawLine(0, RULER, self.width(), RULER)
        p.drawLine(RULER, 0, RULER, self.height())
        step = next((s for s in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000, 10000)
                     if s * self.zoom >= 60), 10000)
        f = p.font()
        f.setPointSizeF(7.5)
        p.setFont(f)
        for axis in ("x", "y"):
            length = self.width() if axis == "x" else self.height()
            off = self.offset.x() if axis == "x" else self.offset.y()
            first = math.floor((RULER - off) / self.zoom / step) * step
            v = first
            while True:
                sp = v * self.zoom + off
                if sp > length:
                    break
                if sp >= RULER:
                    for k in range(1, 5):
                        sub = sp + step * self.zoom * k / 5
                        if sub < length:
                            if axis == "x":
                                p.drawLine(round(sub), RULER - 4, round(sub), RULER)
                            else:
                                p.drawLine(RULER - 4, round(sub), RULER, round(sub))
                    if axis == "x":
                        p.drawLine(round(sp), 2, round(sp), RULER)
                        p.drawText(round(sp) + 3, 11, str(v))
                    else:
                        p.drawLine(2, round(sp), RULER, round(sp))
                        p.save()
                        p.translate(11, round(sp) + 3)
                        p.rotate(-90)
                        p.drawText(-len(str(v)) * 6 - 2, 0, str(v))
                        p.restore()
                v += step
        p.fillRect(0, 0, RULER, RULER, bg)
        p.setRenderHint(QPainter.Antialiasing)

    def _in_ruler(self, pos):
        if not self.view.get("rulers"):
            return None
        if pos.y() < RULER and pos.x() >= RULER:
            return "h"
        if pos.x() < RULER and pos.y() >= RULER:
            return "v"
        return None

    def _guide_at(self, pos):
        if not self.view.get("guides"):
            return None
        for i, (o, v) in enumerate(self.doc.guides):
            sp = self.to_screen(QPointF(v, v))
            if (o == "v" and abs(sp.x() - pos.x()) <= 4) or (o == "h" and abs(sp.y() - pos.y()) <= 4):
                return i
        return None

    def snap_value(self, v, axis):
        """Ajusta una coordenada (de la imagen) a una guía o al borde del lienzo si está cerca."""
        if not self.view.get("snap"):
            return v
        o = "v" if axis == "x" else "h"
        targets = [0, self.doc.width if axis == "x" else self.doc.height]
        if self.view.get("guides"):
            targets += [g for k, g in self.doc.guides if k == o]
        best = min(targets, key=lambda t: abs(t - v))
        return best if abs(best - v) * self.zoom <= SNAP else v

    def snap_point(self, ip):
        return QPointF(self.snap_value(ip.x(), "x"), self.snap_value(ip.y(), "y"))

    # ================================================================ pluma
    def path_qt(self, pts=None, closed=None):
        pts = self.path if pts is None else pts
        closed = self.path_closed if closed is None else closed
        qp = QPainterPath()
        if not pts:
            return qp
        qp.moveTo(pts[0]["p"])
        seq = pts + [pts[0]] if closed and len(pts) > 1 else pts
        for a, b in zip(seq, seq[1:]):
            qp.cubicTo(a["cout"], b["cin"], b["p"])
        if closed:
            qp.closeSubpath()
        return qp

    def _paint_path(self, p):
        if not self.path:
            return
        t = QTransform(self.zoom, 0, 0, self.zoom, self.offset.x(), self.offset.y())
        pts = list(self.path)
        sp = t.map(self.path_qt())
        if not self.path_closed and self.tool == "pen" and self._mouse is not None and not self._drag:
            ghost = QPainterPath(t.map(pts[-1]["p"]))
            ghost.cubicTo(t.map(pts[-1]["cout"]), QPointF(self._mouse), QPointF(self._mouse))
            p.setPen(QPen(QColor(0, 120, 215, 120), 1, Qt.DashLine))
            p.drawPath(ghost)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 200), 3))
        p.drawPath(sp)
        p.setPen(QPen(QColor(0, 120, 215), 1.5))
        p.drawPath(sp)
        for i, n in enumerate(pts):
            a = t.map(n["p"])
            if self.tool == "pen" and (i == len(pts) - 1 or (self._drag and self._drag.get("idx") == i)):
                for h in (n["cin"], n["cout"]):
                    hs = t.map(h)
                    if (hs - a).manhattanLength() > 1:
                        p.setPen(QPen(QColor(0, 120, 215), 1))
                        p.drawLine(a, hs)
                        p.setBrush(QColor(0, 120, 215))
                        p.drawEllipse(hs, 3, 3)
            p.setPen(QPen(QColor(0, 120, 215), 1))
            p.setBrush(QColor(0, 120, 215) if i == 0 and not self.path_closed else QColor("white"))
            p.drawRect(QRectF(a.x() - 3.5, a.y() - 3.5, 7, 7))

    def _pen_press(self, pos, ip):
        if self.path:
            first = self.to_screen(self.path[0]["p"])
            if not self.path_closed and len(self.path) >= 2 and (first - pos).manhattanLength() <= 9:
                self.path_closed = True
                self.message.emit("Trazado cerrado. Ahora puedes convertirlo en selección, rellenarlo o contornearlo.")
                self.pathChanged.emit()
                self.update()
                return
            for i, n in enumerate(self.path):
                if (self.to_screen(n["p"]) - pos).manhattanLength() <= 8:
                    self._drag = dict(kind="pen_move", idx=i, start=ip, orig=dict(n))
                    return
            if self.path_closed:
                self.path, self.path_closed = [], False
        ip = self.snap_point(ip)
        self.path.append({"p": ip, "cin": QPointF(ip), "cout": QPointF(ip)})
        self._drag = dict(kind="pen_new", idx=len(self.path) - 1)
        self.pathChanged.emit()
        self.update()

    def _pen_drag(self, ip):
        d = self._drag
        n = self.path[d["idx"]]
        if d["kind"] == "pen_new":
            n["cout"] = QPointF(ip)
            n["cin"] = n["p"] * 2 - ip
        else:
            delta = ip - d["start"]
            o = d["orig"]
            n["p"], n["cin"], n["cout"] = o["p"] + delta, o["cin"] + delta, o["cout"] + delta
        self.update()

    def clear_path(self):
        self.path, self.path_closed = [], False
        self.pathChanged.emit()
        self.update()

    def _path_mask(self):
        img = QImage(self.doc.width, self.doc.height, QImage.Format_Grayscale8)
        img.fill(0)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillPath(self.path_qt(closed=True), QColor(255, 255, 255))
        p.end()
        return ops.to_gray(img)

    def path_to_selection(self):
        if len(self.path) < 2:
            self.message.emit("Dibuja un trazado con la pluma: clic para cada punto, arrastra para hacer curvas.")
            return False
        self.doc.set_selection(self._path_mask())
        self.doc.commit("Selección desde trazado")
        return True

    def path_paint(self, stroke=False, width=3):
        """Rellena o contornea el trazado con el color principal en la capa (o en su máscara)."""
        if len(self.path) < 2:
            self.message.emit("Primero dibuja un trazado con la pluma.")
            return False
        layer = self._layer_ready()
        if layer is None:
            return False
        if layer.adjust and not self.doc.painting_mask():
            return False
        self.doc.ensure_covers_canvas(layer)
        on_mask = self.doc.painting_mask()
        fg = self.colors()[0]
        if on_mask:
            g = qGray(fg.rgb())
            fg = QColor(g, g, g)
        img = ops.gray_image(layer.mask) if on_mask else layer.image.copy()
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(-layer.x, -layer.y)
        if stroke:
            p.setPen(QPen(fg, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(self.path_qt())
        else:
            p.fillPath(self.path_qt(closed=True), fg)
        p.end()
        if on_mask:
            layer.mask = ops.luminance(ops.to_premul(img))
        else:
            layer.image, layer.text = img, None
        self.doc.commit("Contornear trazado" if stroke else "Rellenar trazado")
        return True

    def _ant_pens(self):
        w = QPen(QColor(255, 255, 255), 1)
        w.setCosmetic(True)
        b = QPen(QColor(0, 0, 0), 1, Qt.CustomDashLine)
        b.setDashPattern([4, 4])
        b.setDashOffset(self._ants / 2)
        b.setCosmetic(True)
        return w, b

    def _paint_selection(self, p):
        if self.doc.selection is None:
            return
        path = self.doc.selection_outline()
        t = QTransform(self.zoom, 0, 0, self.zoom, self.offset.x(), self.offset.y())
        sp = t.map(path)
        w, b = self._ant_pens()
        p.setBrush(Qt.NoBrush)
        p.setRenderHint(QPainter.Antialiasing, False)
        p.setPen(w)
        p.drawPath(sp)
        p.setPen(b)
        p.drawPath(sp)
        p.setRenderHint(QPainter.Antialiasing)

    def _paint_overlay(self, p):
        d = self._drag or {}
        if d.get("kind") == "select" and d.get("path") is not None:
            t = QTransform(self.zoom, 0, 0, self.zoom, self.offset.x(), self.offset.y())
            w, b = self._ant_pens()
            p.setBrush(Qt.NoBrush)
            p.setPen(w)
            p.drawPath(t.map(d["path"]))
            p.setPen(b)
            p.drawPath(t.map(d["path"]))
        if d.get("kind") == "gradient":
            a, b2 = self.to_screen(d["start"]), self.to_screen(d["end"])
            p.setPen(QPen(QColor(0, 0, 0, 160), 3))
            p.drawLine(a, b2)
            p.setPen(QPen(QColor(255, 255, 255), 1.5))
            p.drawLine(a, b2)
            for pt in (a, b2):
                p.setBrush(QColor("white"))
                p.setPen(QPen(QColor(0, 0, 0, 160), 1))
                p.drawEllipse(pt, 4, 4)
        if self.tool == "crop" and self.crop_rect is not None:
            self._paint_crop(p)
        if self.tool in PAINT_TOOLS and self._mouse is not None and not self._space:
            size = self.opts[self.tool]["size"] * self.zoom
            c = QPointF(self._mouse)
            p.setBrush(Qt.NoBrush)
            if size >= 6:
                p.setPen(QPen(QColor(0, 0, 0, 150), 1.5))
                p.drawEllipse(c, size / 2, size / 2)
                p.setPen(QPen(QColor(255, 255, 255, 220), 0.8))
                p.drawEllipse(c, size / 2, size / 2)
            else:
                p.setPen(QPen(QColor(0, 0, 0, 180), 1))
                p.drawLine(c - QPointF(6, 0), c + QPointF(6, 0))
                p.drawLine(c - QPointF(0, 6), c + QPointF(0, 6))
        if self.tool in CLONE_TOOLS and self.clone_src is not None:
            src = self.clone_src
            if self.clone_delta is not None and self._mouse is not None:
                src = self.to_img(self._mouse) - self.clone_delta
            s = self.to_screen(src)
            p.setPen(QPen(QColor(0, 0, 0, 180), 2))
            p.drawLine(s - QPointF(7, 0), s + QPointF(7, 0))
            p.drawLine(s - QPointF(0, 7), s + QPointF(0, 7))
            p.setPen(QPen(QColor(255, 255, 255), 1))
            p.drawLine(s - QPointF(7, 0), s + QPointF(7, 0))
            p.drawLine(s - QPointF(0, 7), s + QPointF(0, 7))

    def _crop_handles(self):
        r = QRectF(self.to_screen(self.crop_rect.topLeft()), self.crop_rect.size() * self.zoom)
        pts = {"tl": r.topLeft(), "t": QPointF(r.center().x(), r.top()), "tr": r.topRight(),
               "r": QPointF(r.right(), r.center().y()), "br": r.bottomRight(),
               "b": QPointF(r.center().x(), r.bottom()), "bl": r.bottomLeft(), "l": QPointF(r.left(), r.center().y())}
        return r, pts

    def _paint_crop(self, p):
        r, pts = self._crop_handles()
        outside = QPainterPath()
        outside.addRect(QRectF(self.rect()))
        inner = QPainterPath()
        inner.addRect(r)
        p.fillPath(outside.subtracted(inner), QColor(0, 0, 0, 120))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 110), 1))
        for i in (1, 2):
            x = r.left() + r.width() * i / 3
            y = r.top() + r.height() * i / 3
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        p.setPen(QPen(QColor("white"), 1.5))
        p.drawRect(r)
        p.setBrush(QColor("white"))
        p.setPen(QPen(QColor(0, 0, 0, 140), 1))
        for pt in pts.values():
            p.drawRect(QRectF(pt.x() - 4, pt.y() - 4, 8, 8))
        w, h = round(self.crop_rect.width()), round(self.crop_rect.height())
        p.setPen(QColor("white"))
        p.drawText(QRectF(r.left(), r.bottom() + 4, 200, 20), Qt.AlignLeft, f"{w} × {h} px")

    # ================================================================ herramienta
    def set_tool(self, tool):
        if self._drag:
            self._cancel_drag()
        if tool != "crop" and self.crop_rect is not None:
            self.crop_rect = None
            self.cropChanged.emit(False)
        self.tool = tool
        self._update_cursor()
        self.update()

    def _update_cursor(self):
        if self._space or self.tool == "hand":
            self.setCursor(Qt.ClosedHandCursor if (self._drag and self._drag.get("kind") == "pan") else Qt.OpenHandCursor)
        elif self.tool in PAINT_TOOLS:
            self.setCursor(Qt.BlankCursor if self.opts[self.tool]["size"] * self.zoom >= 6 else Qt.CrossCursor)
        elif self.tool == "move":
            self.setCursor(Qt.SizeAllCursor)
        elif self.tool == "text":
            self.setCursor(Qt.IBeamCursor)
        elif self.tool == "zoom":
            self.setCursor(Qt.PointingHandCursor)
        else:
            self.setCursor(Qt.CrossCursor)

    def o(self, key, tool=None):
        return self.opts[tool or self.tool].get(key)

    # ================================================================ ratón
    def mousePressEvent(self, e):
        self.setFocus()
        pos = e.position()
        ip = self.to_img(pos)
        if e.button() == Qt.MiddleButton or (e.button() == Qt.LeftButton and (self._space or self.tool == "hand")):
            self._drag = dict(kind="pan", last=pos)
            self._update_cursor()
            return
        if e.button() != Qt.LeftButton:
            return
        r = self._in_ruler(pos)
        if r:
            self._drag = dict(kind="guide", orient=r, index=None)
            return
        if self.tool in ("move", "pen", "hand") or e.modifiers() & Qt.ControlModifier:
            gi = self._guide_at(pos)
            if gi is not None and self.tool != "pen":
                self._drag = dict(kind="guide", orient=self.doc.guides[gi][0], index=gi)
                return
        mods = e.modifiers()
        alt = bool(mods & Qt.AltModifier)
        shift = bool(mods & Qt.ShiftModifier)
        t = self.tool
        if alt and t in COLOR_PICK_TOOLS:
            self._pick(ip, False)
            return
        if t == "zoom":
            self.zoom_step(-1 if alt else 1, pos)
        elif t == "eyedropper":
            self._pick(ip, alt)
            self._drag = dict(kind="pick", secondary=alt)
        elif t in PAINT_TOOLS:
            if t in CLONE_TOOLS and alt:
                self.clone_src = ip
                self.clone_delta = None
                self.message.emit("Origen del tampón elegido. Ahora pinta donde quieras copiarlo.")
                self.update()
                return
            if t in CLONE_TOOLS and self.clone_src is None:
                self.message.emit("Primero elige el origen: Alt + clic en la zona que quieres copiar.")
                return
            self._begin_stroke(ip, line=shift and self._last_paint is not None)
        elif t in ("marquee", "ellipse_sel", "lasso"):
            op = "add" if shift and not alt else "sub" if alt and not shift else "and" if (alt and shift) else "new"
            if t != "lasso":
                ip = self.snap_point(ip)
            self._drag = dict(kind="select", op=op, start=ip, end=ip, points=[ip], path=None)
        elif t == "pen":
            self._pen_press(pos, ip)
        elif t == "wand":
            self._wand(ip, shift, alt)
        elif t == "move":
            self._begin_move(ip)
        elif t == "bucket":
            self._bucket(ip)
        elif t == "gradient":
            if self._begin_overlay():
                self._drag.update(kind="gradient", start=ip, end=ip)
        elif t == "shape":
            if self._begin_overlay():
                self._drag.update(kind="shape", start=ip, end=ip, prev=QRect())
        elif t == "text":
            self._text_click(ip)
        elif t == "crop":
            self._crop_press(pos, ip)

    def mouseMoveEvent(self, e):
        pos = e.position()
        ip = self.to_img(pos)
        self._mouse = pos
        x, y = math.floor(ip.x()), math.floor(ip.y())
        info = f"{x}, {y} px" if 0 <= x < self.doc.width and 0 <= y < self.doc.height else ""
        self.cursorInfo.emit(info)
        d = self._drag
        if d is None:
            if self.tool in PAINT_TOOLS or (self.tool == "pen" and self.path):
                self.update()
            g = self._guide_at(pos) if (self.tool in ("move", "hand") or e.modifiers() & Qt.ControlModifier) else None
            if g is not None:
                self.setCursor(Qt.SplitHCursor if self.doc.guides[g][0] == "v" else Qt.SplitVCursor)
            elif self._in_ruler(pos):
                self.setCursor(Qt.ArrowCursor)
            elif self.tool != "crop":
                self._update_cursor()
            if self.tool == "crop" and self.crop_rect is not None:
                self._crop_cursor(pos)
            return
        k = d["kind"]
        if k == "guide":
            v = ip.x() if d["orient"] == "v" else ip.y()
            v = round(self.snap_value(v, "x" if d["orient"] == "v" else "y")) if d["index"] is not None else round(v)
            self._guide_preview = (d["orient"], v)
            self.cursorInfo.emit(f"Guía: {v} px")
            self.update()
            return
        if k in ("pen_new", "pen_move"):
            self._pen_drag(ip)
            return
        if k == "pan":
            delta = pos - d["last"]
            d["last"] = pos
            self.pan(delta.x(), delta.y())
        elif k == "pick":
            self._pick(ip, d["secondary"])
        elif k == "stroke":
            self._stroke_to(ip)
        elif k == "select":
            d["end"] = ip if self.tool == "lasso" else self.snap_point(ip)
            if self.tool == "lasso":
                d["points"].append(ip)
            d["path"] = self._select_path(d, e.modifiers())
            self.update()
        elif k == "move":
            self._move_to(ip, e.modifiers())
        elif k == "gradient":
            if e.modifiers() & Qt.ShiftModifier:
                ip = self._snap45(d["start"], ip)
            d["end"] = ip
            self._render_gradient()
        elif k == "shape":
            d["end"] = self.snap_point(ip)
            self._render_shape(e.modifiers() & Qt.ShiftModifier)
        elif k == "crop":
            self._crop_drag(ip, e.modifiers())

    def mouseReleaseEvent(self, e):
        d = self._drag
        if d is None or (e.button() not in (Qt.LeftButton, Qt.MiddleButton)):
            return
        k = d["kind"]
        self._drag = None
        if k == "guide":
            self._end_guide(d, e.position())
            return
        if k in ("pen_new", "pen_move"):
            self.update()
            return
        if k == "pan":
            self._update_cursor()
        elif k == "stroke":
            self._commit_overlay(TOOL_NAMES[d["tool"]], d)
        elif k == "select":
            self._end_select(d, e.modifiers())
        elif k == "move":
            self._end_move(d)
        elif k == "gradient":
            if (d["end"] - d["start"]).manhattanLength() < 2:
                self.doc.clear_live()
            else:
                self._commit_overlay("Degradado", d)
        elif k == "shape":
            if (d["end"] - d["start"]).manhattanLength() < 2:
                self.doc.clear_live()
            else:
                self._commit_overlay("Forma", d)
        elif k == "crop":
            self._normalize_crop()
        self.update()

    def _end_guide(self, d, pos):
        g = self._guide_preview
        self._guide_preview = None
        inside = QRectF(self.rect()).contains(pos) and not self._in_ruler(pos)
        if g is not None:
            lim = self.doc.width if g[0] == "v" else self.doc.height
            inside = inside and -1 <= g[1] <= lim + 1
        if d["index"] is None:
            if g is not None and inside:
                self.doc.guides.append(g)
                self.doc.commit("Nueva guía")
        elif not inside:
            del self.doc.guides[d["index"]]
            self.doc.commit("Borrar guía")
        elif g is not None and g != self.doc.guides[d["index"]]:
            self.doc.guides[d["index"]] = g
            self.doc.commit("Mover guía")
        self.update()

    def mouseDoubleClickEvent(self, e):
        if self.tool == "crop" and self.crop_rect is not None and e.button() == Qt.LeftButton:
            self.cropApply()

    def leaveEvent(self, e):
        self._mouse = None
        self.cursorInfo.emit("")
        self.update()

    def wheelEvent(self, e):
        d = e.angleDelta()
        if e.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
            steps = d.y() / 120 if d.y() else d.x() / 120
            self.set_zoom(self.zoom * (1.18 ** steps), e.position())
            return
        px = e.pixelDelta()
        if not px.isNull():
            dx, dy = px.x(), px.y()
        else:
            dx, dy = d.x() / 2, d.y() / 2
        if e.modifiers() & Qt.ShiftModifier and dx == 0:
            dx, dy = dy, 0
        self.pan(dx, dy)

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_Space and not e.isAutoRepeat():
            self._space = True
            self._update_cursor()
            self.update()
            return
        if self.tool == "crop" and self.crop_rect is not None:
            if k in (Qt.Key_Return, Qt.Key_Enter):
                self.cropApply()
                return
            if k == Qt.Key_Escape:
                self.cropCancel()
                return
        if self.tool == "pen" and self.path:
            if k in (Qt.Key_Return, Qt.Key_Enter):
                if self.path_to_selection():
                    self.clear_path()
                return
            if k == Qt.Key_Escape:
                self.clear_path()
                return
            if k == Qt.Key_Backspace and not self.path_closed:
                self.path.pop()
                self.pathChanged.emit()
                self.update()
                return
        if self.tool == "move" and k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            step = 10 if e.modifiers() & Qt.ShiftModifier else 1
            dx = {Qt.Key_Left: -step, Qt.Key_Right: step}.get(k, 0)
            dy = {Qt.Key_Up: -step, Qt.Key_Down: step}.get(k, 0)
            self.nudge(dx, dy)
            return
        if k == Qt.Key_Escape and self._drag:
            self._cancel_drag()
            return
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._space = False
            self._update_cursor()
            self.update()
            return
        super().keyReleaseEvent(e)

    def focusOutEvent(self, e):
        if self._space:
            self._space = False
            self._update_cursor()
        super().focusOutEvent(e)

    def _cancel_drag(self):
        d = self._drag
        self._drag = None
        if d and d["kind"] in ("stroke", "gradient", "shape", "move"):
            if d["kind"] == "move" and not d.get("floating"):
                lay = d["layer"]
                lay.x, lay.y = d["lx"], d["ly"]
            self.doc.clear_live()
            self.doc.composite()
        self.update()

    # ================================================================ utilidades
    def _layer_ready(self):
        layer = self.doc.layer
        if layer is None:
            return None
        if not layer.visible:
            self.message.emit("La capa está oculta: muéstrala para poder pintar en ella.")
            return None
        if layer.adjust and not self.doc.painting_mask():
            self.message.emit("Una capa de ajuste no tiene píxeles: pinta en su máscara.")
            return None
        return layer

    def _pick(self, ip, secondary):
        c = self.doc.pick_color(math.floor(ip.x()), math.floor(ip.y()))
        if c is not None and c.alpha() > 0:
            c.setAlpha(255)
            self.colorPicked.emit(c, secondary)

    @staticmethod
    def _snap45(a, b):
        d = b - a
        ang = round(math.atan2(d.y(), d.x()) / (math.pi / 4)) * (math.pi / 4)
        ln = math.hypot(d.x(), d.y())
        return a + QPointF(math.cos(ang) * ln, math.sin(ang) * ln)

    def _layer_rgba_canvas(self, sample_all):
        """Píxeles (RGBA) del lienzo: de la capa activa o de la imagen combinada."""
        if sample_all:
            return ops.to_rgba(self.doc.cache)
        l = self.doc.layer
        img = new_image(self.doc.width, self.doc.height)
        p = QPainter(img)
        p.drawImage(QPoint(l.x, l.y), l.image)
        p.end()
        return ops.to_rgba(img)

    # ================================================================ trazo (pincel, borrador, tampón)
    def _begin_overlay(self):
        """Prepara la capa y el búfer de trazo; devuelve False si no se puede pintar."""
        layer = self._layer_ready()
        if layer is None:
            return False
        self.doc.ensure_covers_canvas(layer)
        on_mask = self.doc.painting_mask()
        base = ops.gray_image(layer.mask) if on_mask else layer.image
        self._drag = dict(kind="overlay", layer=layer, base=base, live=base.copy(),
                          stroke=new_image(self.doc.width, self.doc.height),
                          sel=self.doc.selection_for_layer(layer), bbox=QRect(), mask_mode=on_mask)
        if on_mask:
            self._drag["mask_arr"] = layer.mask.copy()
        return True

    def _update_live(self, r, mode=QPainter.CompositionMode_SourceOver, opacity=1.0):
        d = self._drag
        r = r.intersected(self.doc.canvas_rect())
        if r.isEmpty():
            return
        layer = d["layer"]
        if d.get("smudge"):
            self.doc.set_live(self.doc.active, d["live"], r)
            return
        if d.get("effect") is not None:
            self._update_effect(r)
            return
        lr = r.translated(-layer.x, -layer.y)
        p = QPainter(d["live"])
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawImage(lr.topLeft(), d["base"], lr)
        tmp = d["stroke"].copy(r)
        if d["sel"] is not None:
            q = QPainter(tmp)
            q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            q.drawImage(QPoint(0, 0), d["sel"], lr)
            q.end()
        p.setOpacity(opacity)
        p.setCompositionMode(mode)
        p.drawImage(lr.topLeft(), tmp)
        p.end()
        if d.get("mask_mode"):
            reg = ops.to_premul(d["live"].copy(lr))
            d["mask_arr"][lr.y():lr.y() + lr.height(), lr.x():lr.x() + lr.width()] = ops.luminance(reg)
            self.doc.set_live_mask(self.doc.active, d["mask_arr"], r)
        else:
            self.doc.set_live(self.doc.active, d["live"], r)

    def _stroke_alpha(self, lr, d=None):
        """Fuerza del trazo (0-1) en un trozo de la capa, recortada por la selección."""
        d = d or self._drag
        layer = d["layer"]
        a = ops.to_premul(d["stroke"].copy(lr.translated(layer.x, layer.y)))[..., 3].astype(np.float32) / 255
        if d["sel"] is not None:
            a *= ops.to_gray(d["sel"].copy(lr)).astype(np.float32) / 255
        return a

    def _update_effect(self, r):
        """Pinceles de efecto (sobreexponer, subexponer, esponja, desenfocar, enfocar): mezclan la capa original
        con su versión con el efecto, usando el trazo como máscara."""
        d = self._drag
        layer = d["layer"]
        base = d["base"]
        lr = r.translated(-layer.x, -layer.y).intersected(base.rect())
        if lr.isEmpty():
            return
        pad = d.get("pad", 0)
        pr = lr.adjusted(-pad, -pad, pad, pad).intersected(base.rect())
        eff = d["effect"](ops.to_rgba(base.copy(pr)))
        ox, oy = lr.x() - pr.x(), lr.y() - pr.y()
        eff = eff[oy:oy + lr.height(), ox:ox + lr.width()]
        before = ops.to_premul(base.copy(lr)).astype(np.float32)
        after = ops.to_premul(ops.from_rgba(eff)).astype(np.float32)
        k = self._stroke_alpha(lr) * d["strength"]
        out = before + (after - before) * k[..., None]
        p = QPainter(d["live"])
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawImage(lr.topLeft(), ops.from_premul(np.clip(np.round(out), 0, 255)))
        p.end()
        self.doc.set_live(self.doc.active, d["live"], lr.translated(layer.x, layer.y))

    def _finish_heal(self, d):
        """Al soltar el pincel corrector o el corrector puntual: calcula el resultado final en la zona pintada."""
        layer = d["layer"]
        base = d["base"]
        r = d["bbox"].adjusted(-2, -2, 2, 2).intersected(self.doc.canvas_rect())
        lr = r.translated(-layer.x, -layer.y).intersected(base.rect())
        if lr.isEmpty():
            return base
        before = ops.to_premul(base.copy(lr))
        a = self._stroke_alpha(lr, d)
        o = self.opts[d["tool"]]
        if d["tool"] == "heal":
            dx, dy = round(self.clone_delta.x()), round(self.clone_delta.y())
            tex = ops.to_premul(d["clone_base"].copy(lr.translated(-dx, -dy)))
            out = ops.heal(before, tex, (a > 0.05).astype(np.uint8) * 255, a * o["opacity"] / 100)
        else:
            fixed = ops.spot_heal(before, (a > 0.1).astype(np.uint8) * 255, max(3, o["size"] // 6))
            k = (a * o["opacity"] / 100)[..., None]
            out = np.clip(np.round(before + (fixed.astype(np.float32) - before) * k), 0, 255).astype(np.uint8)
        img = base.copy()
        p = QPainter(img)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawImage(lr.topLeft(), ops.from_premul(out))
        p.end()
        return img

    def _commit_overlay(self, label, d):
        if d.get("bbox") is not None and d["kind"] == "stroke":
            self._last_paint = d["last"]
        layer = d["layer"]
        if d.get("mask_mode"):
            layer.mask = d["mask_arr"]
            label += " en la máscara"
        else:
            layer.image = self._finish_heal(d) if d.get("tool") in ("heal", "spot") else d["live"]
            layer.text = None
        self.doc.commit(label)

    def _begin_stroke(self, ip, line=False):
        if not self._begin_overlay():
            return
        d = self._drag
        t = self.tool
        if d["mask_mode"] and t not in MASK_TOOLS:
            self._drag = None
            self.message.emit(f"{TOOL_NAMES[t]} no trabaja en la máscara: en ella pinta con el pincel (oculta con "
                              "negro y muestra con blanco) o con el borrador.")
            return
        d.update(kind="stroke", tool=t, last=ip, residue=0.0)
        o = self.opts[t]
        fg, bg = self.colors()
        sharp = QPainter.CompositionMode_SourceOver
        if d["mask_mode"]:
            g = qGray(fg.rgb()) if t == "brush" else qGray(bg.rgb())
            d["tip"] = brush_tip(o["size"], o["hardness"], QColor(g, g, g))
            d["mode"] = sharp
        else:
            color = fg if t == "brush" else QColor(255, 255, 255) if t in ("tone", "focus") else QColor(0, 0, 0)
            d["tip"] = brush_tip(o["size"], o["hardness"], color)
            d["mode"] = QPainter.CompositionMode_DestinationOut if t == "eraser" else sharp
        d["opacity"] = o.get("opacity", 100) / 100
        if t == "spot":
            d["opacity"] = 0.45            # mientras se pinta, la zona se ve oscurecida
        if t == "tone":
            eff, rng = o["effect"], o["range"]
            d["effect"] = lambda a, eff=eff, rng=rng: ops.tone_effect(a, eff, rng)
            d["strength"] = o["exposure"] / 100
        elif t == "focus":
            if o["effect"] == "smudge":
                d["smudge"] = True
                d["carry"] = None
                d["strength"] = o["strength"] / 100
            else:
                rad = max(1.5, o["size"] / 10)
                if o["effect"] == "blur":
                    d["effect"] = lambda a, rad=rad: ops.gaussian_blur(a, rad)
                    d["pad"] = int(rad * 3) + 2
                else:
                    d["effect"] = lambda a: ops.sharpen(a, 160, 1.2)
                    d["pad"] = 6
                d["strength"] = o["strength"] / 100
        if t in CLONE_TOOLS:
            if self.clone_delta is None:
                self.clone_delta = ip - self.clone_src
            d["clone_base"] = d["base"]
        if line:
            d["last"] = self._last_paint
            self._stroke_to(ip)
        else:
            self._stamp(ip)
            self._update_live(d["dirty"], d["mode"], d["opacity"])

    def _smudge(self, ip):
        """Dedo: arrastra el color de la pasada anterior y lo mezcla con lo que hay debajo."""
        d = self._drag
        tip = d["tip"]
        layer = d["layer"]
        x, y = round(ip.x() - tip.width() / 2), round(ip.y() - tip.height() / 2)
        lr = QRect(x - layer.x, y - layer.y, tip.width(), tip.height())
        d["dirty"] = QRect()
        if not d["live"].rect().contains(lr):
            d["carry"] = None
            return
        cur = ops.to_premul(d["live"].copy(lr)).astype(np.float32)
        if d["carry"] is None:
            d["carry"] = cur
            return
        a = ops.to_premul(tip)[..., 3].astype(np.float32) / 255 * d["strength"]
        if d["sel"] is not None:
            a *= ops.to_gray(d["sel"].copy(lr)).astype(np.float32) / 255
        new = cur + (d["carry"] - cur) * a[..., None]
        p = QPainter(d["live"])
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawImage(lr.topLeft(), ops.from_premul(np.clip(np.round(new), 0, 255)))
        p.end()
        d["carry"] = new
        d["dirty"] = QRect(x, y, tip.width(), tip.height())
        d["bbox"] = d["bbox"].united(d["dirty"])

    def _stamp(self, ip):
        d = self._drag
        if d.get("smudge"):
            self._smudge(ip)
            return
        tip = d["tip"]
        x, y = ip.x() - tip.width() / 2, ip.y() - tip.height() / 2
        r = QRect(math.floor(x), math.floor(y), tip.width() + 1, tip.height() + 1)
        p = QPainter(d["stroke"])
        if d["tool"] in CLONE_TOOLS:
            layer = d["layer"]
            src = QRectF(x, y, tip.width(), tip.height()).translated(-self.clone_delta)
            piece = QImage(tip.size(), PREMUL)
            piece.fill(Qt.transparent)
            q = QPainter(piece)
            q.drawImage(QPointF(-(src.x() - layer.x), -(src.y() - layer.y)), d["clone_base"])
            q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            q.drawImage(0, 0, tip)
            q.end()
            p.drawImage(QPointF(x, y), piece)
        else:
            p.setCompositionMode(QPainter.CompositionMode_Lighten)
            p.drawImage(QPointF(x, y), tip)
        p.end()
        d["dirty"] = r
        d["bbox"] = d["bbox"].united(r)

    def _stroke_to(self, ip):
        d = self._drag
        a = d["last"]
        dist = math.hypot(ip.x() - a.x(), ip.y() - a.y())
        spacing = max(1.0, self.opts[d["tool"]]["size"] * 0.12)
        if dist + d["residue"] < spacing:
            d["residue"] += dist
            d["last"] = ip
            return
        dirty = QRect()
        t = spacing - d["residue"]
        while t <= dist:
            pt = a + (ip - a) * (t / dist if dist else 0)
            self._stamp(pt)
            dirty = dirty.united(d["dirty"])
            t += spacing
        d["residue"] = dist - (t - spacing)
        d["last"] = ip
        if not dirty.isEmpty():
            self._update_live(dirty, d["mode"], d["opacity"])

    # ================================================================ selección
    def _select_path(self, d, mods):
        path = QPainterPath()
        if self.tool == "lasso":
            if len(d["points"]) > 1:
                path.addPolygon(QPolygonF(d["points"]))
                path.closeSubpath()
            return path
        a, b = d["start"], d["end"]
        r = QRectF(a, b).normalized()
        if self.tool == "ellipse_sel":
            path.addEllipse(r)
        else:
            r = QRectF(QPointF(round(r.left()), round(r.top())), QPointF(round(r.right()), round(r.bottom())))
            path.addRect(r)
        return path

    def _combine(self, op, m):
        old = self.doc.selection
        if op == "new" or old is None:
            return m if op in ("new", "add") else (None if op in ("sub", "and") and old is None else m)
        if op == "add":
            return np.maximum(old, m)
        if op == "sub":
            return np.minimum(old, 255 - m)
        return np.minimum(old, m)

    def _end_select(self, d, mods):
        path = d.get("path")
        tiny = path is None or path.boundingRect().width() * self.zoom < 3 or path.boundingRect().height() * self.zoom < 3
        if tiny:
            if d["op"] == "new" and self.doc.selection is not None:
                self.doc.set_selection(None)
                self.doc.commit("Deseleccionar")
            self.update()
            return
        img = QImage(self.doc.width, self.doc.height, QImage.Format_Grayscale8)
        img.fill(0)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing, self.tool != "marquee")
        p.fillPath(path, QColor(255, 255, 255))
        p.end()
        m = ops.to_gray(img)
        new = self._combine(d["op"], m)
        self.doc.set_selection(new)
        self.doc.commit(TOOL_NAMES[self.tool])

    def _wand(self, ip, shift, alt):
        x, y = math.floor(ip.x()), math.floor(ip.y())
        if not (0 <= x < self.doc.width and 0 <= y < self.doc.height):
            return
        o = self.opts["wand"]
        rgba = self._layer_rgba_canvas(o["sample_all"])
        m = ops.color_region(rgba, x, y, o["tolerance"], o["contiguous"])
        op = "add" if shift and not alt else "sub" if alt and not shift else "and" if (alt and shift) else "new"
        self.doc.set_selection(self._combine(op, m))
        self.doc.commit("Varita mágica")

    # ================================================================ mover
    def _begin_move(self, ip):
        if self.opts["move"].get("auto_select"):
            x, y = math.floor(ip.x()), math.floor(ip.y())
            for i in range(len(self.doc.layers) - 1, -1, -1):
                l = self.doc.layers[i]
                lx, ly = x - l.x, y - l.y
                if l.visible and 0 <= lx < l.image.width() and 0 <= ly < l.image.height() and \
                        l.image.pixelColor(lx, ly).alpha() > 10:
                    if i != self.doc.active:
                        self.doc.active = i
                        self.doc.layersChanged.emit()
                    break
        layer = self.doc.layer
        if layer is None:
            return
        if self.doc.selection is not None:
            if not layer.visible:
                self.message.emit("La capa está oculta.")
                return
            self.doc.ensure_covers_canvas(layer)
            sel = self.doc.selection_for_layer(layer)
            b = self.doc.selection_bounds().translated(-layer.x, -layer.y)
            piece = layer.image.copy(b)
            q = QPainter(piece)
            q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            q.drawImage(QPoint(0, 0), sel, b)
            q.end()
            hole = layer.image.copy()
            q = QPainter(hole)
            q.setCompositionMode(QPainter.CompositionMode_DestinationOut)
            q.drawImage(0, 0, sel)
            q.end()
            self._drag = dict(kind="move", floating=True, layer=layer, start=ip, piece=piece, hole=hole,
                              live=hole.copy(), b=b, prev=QRect(b), dx=0, dy=0)
            p = QPainter(self._drag["live"])
            p.drawImage(b.topLeft(), piece)
            p.end()
            self.doc.set_live(self.doc.active, self._drag["live"])
        else:
            self._drag = dict(kind="move", floating=False, layer=layer, start=ip, lx=layer.x, ly=layer.y, dx=0, dy=0)

    def _move_to(self, ip, mods):
        d = self._drag
        delta = ip - d["start"]
        dx, dy = round(delta.x()), round(delta.y())
        if mods & Qt.ShiftModifier:
            if abs(dx) > abs(dy):
                dy = 0
            else:
                dx = 0
        if (dx, dy) == (d["dx"], d["dy"]):
            return
        d["dx"], d["dy"] = dx, dy
        layer = d["layer"]
        if d["floating"]:
            nr = d["b"].translated(dx, dy)
            u = nr.united(d["prev"])
            p = QPainter(d["live"])
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.drawImage(u.topLeft(), d["hole"], u)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            p.drawImage(nr.topLeft(), d["piece"])
            p.end()
            d["prev"] = nr
            self.doc.set_live(self.doc.active, d["live"], u.translated(layer.x, layer.y))
        else:
            old = layer.rect()
            nx, ny = d["lx"] + dx, d["ly"] + dy
            if self.view.get("snap") and not (mods & Qt.AltModifier):
                w_, h_ = layer.image.width(), layer.image.height()
                for edge in (0, w_ / 2, w_):
                    sv = self.snap_value(nx + edge, "x")
                    if sv != nx + edge:
                        nx = round(sv - edge)
                        break
                for edge in (0, h_ / 2, h_):
                    sv = self.snap_value(ny + edge, "y")
                    if sv != ny + edge:
                        ny = round(sv - edge)
                        break
            layer.x, layer.y = nx, ny
            d["dx"], d["dy"] = nx - d["lx"], ny - d["ly"]
            self.doc.composite(old.united(layer.rect()))

    def _end_move(self, d):
        if (d["dx"], d["dy"]) == (0, 0):
            if d["floating"]:
                self.doc.clear_live()
            return
        if d["floating"]:
            d["layer"].image = d["live"]
            d["layer"].text = None
            self.doc.shift_selection(d["dx"], d["dy"])
            self.doc.commit("Mover selección")
        else:
            self.doc.commit("Mover capa")

    def nudge(self, dx, dy):
        layer = self.doc.layer
        if layer is None:
            return
        if self.doc.selection is not None:
            self._begin_move(QPointF(0, 0))
            if self._drag:
                self._move_to(QPointF(dx, dy), Qt.NoModifier)
                d = self._drag
                self._drag = None
                self._end_move(d)
            return
        old = layer.rect()
        layer.x += dx
        layer.y += dy
        self.doc.composite(old.united(layer.rect()))
        self.doc.commit("Mover capa")

    # ================================================================ bote de pintura
    def _bucket(self, ip):
        x, y = math.floor(ip.x()), math.floor(ip.y())
        if not (0 <= x < self.doc.width and 0 <= y < self.doc.height):
            return
        layer = self._layer_ready()
        if layer is None:
            return
        if self.doc.painting_mask():
            self.message.emit("El bote de pintura no trabaja en la máscara: usa el pincel o el degradado.")
            return
        o = self.opts["bucket"]
        rgba = self._layer_rgba_canvas(o["sample_all"])
        m = ops.color_region(rgba, x, y, o["tolerance"], o["contiguous"])
        if self.doc.selection is not None:
            m = np.minimum(m, self.doc.selection)
        if not m.any():
            return
        fg = self.colors()[0]
        fill = np.empty((self.doc.height, self.doc.width, 4), np.uint8)
        fill[..., 0], fill[..., 1], fill[..., 2] = fg.red(), fg.green(), fg.blue()
        fill[..., 3] = (m.astype(np.uint16) * fg.alpha() // 255).astype(np.uint8)
        fimg = ops.from_rgba(fill)
        self.doc.ensure_covers_canvas(layer)
        img = layer.image.copy()
        p = QPainter(img)
        p.setOpacity(o["opacity"] / 100)
        p.drawImage(QPoint(-layer.x, -layer.y), fimg)
        p.end()
        layer.image = img
        layer.text = None
        self.doc.commit("Bote de pintura")

    # ================================================================ degradado y formas
    def _render_gradient(self):
        d = self._drag
        o = self.opts["gradient"]
        fg, bg = self.colors()
        if o["colors"] == "fg_clear":
            bg = QColor(fg)
            bg.setAlpha(0)
        a, b = d["start"], d["end"]
        if o["type"] == "radial":
            g = QRadialGradient(a, max(1.0, math.hypot(b.x() - a.x(), b.y() - a.y())))
        else:
            g = QLinearGradient(a, b)
        g.setColorAt(0, fg)
        g.setColorAt(1, bg)
        if o.get("reverse"):
            g.setColorAt(0, bg)
            g.setColorAt(1, fg)
        st = d["stroke"]
        p = QPainter(st)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(st.rect(), QBrush(g))
        p.end()
        self._update_live(self.doc.canvas_rect(), QPainter.CompositionMode_SourceOver, o["opacity"] / 100)
        self.update()

    def _render_shape(self, constrain):
        d = self._drag
        o = self.opts["shape"]
        fg, bg = self.colors()
        a, b = d["start"], d["end"]
        kind = o["kind"]
        if constrain:
            if kind in ("line", "arrow"):
                b = self._snap45(a, b)
            else:
                s = max(abs(b.x() - a.x()), abs(b.y() - a.y()))
                b = QPointF(a.x() + math.copysign(s, b.x() - a.x()), a.y() + math.copysign(s, b.y() - a.y()))
        st = d["stroke"]
        p = QPainter(st)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(d["prev"], Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.Antialiasing)
        w = o["width"]
        r = QRectF(a, b).normalized()
        if kind in ("line", "arrow"):
            pen = QPen(fg, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            p.setPen(pen)
            p.drawLine(a, b)
            if kind == "arrow":
                ang = math.atan2(b.y() - a.y(), b.x() - a.x())
                hl = max(10.0, w * 4)
                p1 = b - QPointF(math.cos(ang - 0.45) * hl, math.sin(ang - 0.45) * hl)
                p2 = b - QPointF(math.cos(ang + 0.45) * hl, math.sin(ang + 0.45) * hl)
                p.setBrush(fg)
                p.drawPolygon(QPolygonF([b, p1, p2]))
            bound = QRectF(a, b).normalized().adjusted(-w * 5, -w * 5, w * 5, w * 5)
        else:
            path = QPainterPath()
            if kind == "ellipse":
                path.addEllipse(r)
            elif kind == "round":
                rad = min(o.get("radius", 16), r.width() / 2, r.height() / 2)
                path.addRoundedRect(r, rad, rad)
            else:
                path.addRect(r)
            if o["fill"]:
                p.fillPath(path, fg)
            if o["stroke"] or not o["fill"]:
                p.setPen(QPen(bg if o["fill"] else fg, w, Qt.SolidLine, Qt.RoundCap, Qt.MiterJoin))
                p.setBrush(Qt.NoBrush)
                p.drawPath(path)
            bound = r.adjusted(-w, -w, w, w)
        p.end()
        nr = bound.toAlignedRect().adjusted(-2, -2, 2, 2)
        u = nr.united(d["prev"])
        d["prev"] = nr
        self._update_live(u, QPainter.CompositionMode_SourceOver, o["opacity"] / 100)

    # ================================================================ texto
    def _text_click(self, ip):
        x, y = math.floor(ip.x()), math.floor(ip.y())
        # ¿clic sobre una capa de texto? se edita
        for i in range(len(self.doc.layers) - 1, -1, -1):
            l = self.doc.layers[i]
            if l.text and l.visible and l.rect().contains(x, y):
                self.textRequested.emit(QPoint(l.x, l.y), i)
                return
        self.textRequested.emit(QPoint(x, y), -1)

    # ================================================================ recortar
    def _ratio(self):
        r = self.opts["crop"].get("ratio")
        if r == "original":
            return self.doc.width / self.doc.height
        return r

    def _crop_hit(self, pos):
        if self.crop_rect is None:
            return None
        r, pts = self._crop_handles()
        for k, pt in pts.items():
            if abs(pos.x() - pt.x()) <= 7 and abs(pos.y() - pt.y()) <= 7:
                return k
        return "move" if r.contains(pos) else None

    def _crop_cursor(self, pos):
        h = self._crop_hit(pos)
        cur = {"tl": Qt.SizeFDiagCursor, "br": Qt.SizeFDiagCursor, "tr": Qt.SizeBDiagCursor, "bl": Qt.SizeBDiagCursor,
               "t": Qt.SizeVerCursor, "b": Qt.SizeVerCursor, "l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor,
               "move": Qt.SizeAllCursor}.get(h, Qt.CrossCursor)
        self.setCursor(cur)

    def _crop_press(self, pos, ip):
        h = self._crop_hit(pos)
        if h is None:
            self.crop_rect = QRectF(ip, ip)
            h = "br"
            self.cropChanged.emit(True)
        self._drag = dict(kind="crop", handle=h, start=ip, orig=QRectF(self.crop_rect))

    def _crop_drag(self, ip, mods):
        d = self._drag
        r = QRectF(d["orig"])
        h = d["handle"]
        if h == "move":
            r.translate(ip - d["start"])
            r.moveLeft(min(max(r.left(), 0), self.doc.width - r.width()))
            r.moveTop(min(max(r.top(), 0), self.doc.height - r.height()))
        else:
            ip = self.snap_point(ip)
            x = min(max(ip.x(), 0), self.doc.width)
            y = min(max(ip.y(), 0), self.doc.height)
            if "l" in h:
                r.setLeft(x)
            if "r" in h:
                r.setRight(x)
            if "t" in h:
                r.setTop(y)
            if "b" in h:
                r.setBottom(y)
            ratio = self._ratio()
            if ratio and h in ("tl", "tr", "bl", "br"):
                w = abs(r.width())
                hgt = w / ratio
                if "t" in h:
                    r.setTop(r.bottom() - math.copysign(hgt, r.height() or 1))
                else:
                    r.setBottom(r.top() + math.copysign(hgt, r.height() or 1))
        self.crop_rect = r
        self.update()

    def _normalize_crop(self):
        if self.crop_rect is None:
            return
        r = self.crop_rect.normalized().intersected(QRectF(0, 0, self.doc.width, self.doc.height))
        if r.width() < 1 or r.height() < 1:
            self.crop_rect = None
            self.cropChanged.emit(False)
        else:
            self.crop_rect = QRectF(round(r.left()), round(r.top()), round(r.width()), round(r.height()))

    def cropApply(self):
        if self.crop_rect is None:
            return
        r = self.crop_rect.toRect()
        self.crop_rect = None
        self.cropChanged.emit(False)
        self.cropRequested.emit(r)

    def cropCancel(self):
        self.crop_rect = None
        self.cropChanged.emit(False)
        self.update()

    def crop_start_full(self):
        """Al elegir la herramienta, propone recortar la imagen entera (para ajustar desde los bordes)."""
        if self.crop_rect is None:
            self.crop_rect = QRectF(0, 0, self.doc.width, self.doc.height)
            self.cropChanged.emit(True)
            self.update()
