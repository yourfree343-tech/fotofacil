"""La imagen en memoria: capas, selección, historial (deshacer/rehacer) y composición.

- Cada capa es una QImage premultiplicada con su posición (x, y): puede ser mayor que el lienzo o salirse de él.
- El historial guarda una instantánea después de cada cambio. Las QImage de Qt se comparten hasta que
  alguien pinta en ellas, así que una instantánea solo ocupa memoria por las capas que cambian.
  Regla: nunca modificar en el sitio una imagen o una máscara que ya esté en el historial
  (QPainter separa la copia él solo; con numpy hay que crear siempre una imagen nueva).
- La selección es una máscara numpy uint8 del tamaño del lienzo (0 = fuera, 255 = dentro), o None.
- Máscara de capa (`Layer.mask`): numpy uint8 del tamaño de la imagen de la capa (255 = se ve), o None. Como la
  selección, nunca se modifica en el sitio. `mask_on` la activa o desactiva.
- Capa de ajuste (`Layer.adjust = {"key": ..., "vals": {...}}`): su imagen está vacía (del tamaño del lienzo) y
  al componer cambia los colores de lo que tiene debajo, con su opacidad y su máscara.
"""
import copy
from contextlib import contextmanager

import numpy as np
from PySide6.QtCore import QObject, QPoint, QRect, Qt, Signal
from PySide6.QtGui import QImage, QPainter, QTransform

from . import imageops as ops

PREMUL = QImage.Format_ARGB32_Premultiplied
MAX_HISTORY = 40

# clave interna, nombre, modo de Qt, clave de PSD, nombre en OpenRaster
BLEND_MODES = [
    ("normal", "Normal", QPainter.CompositionMode_SourceOver, "norm", "svg:src-over"),
    ("multiply", "Multiplicar", QPainter.CompositionMode_Multiply, "mul ", "svg:multiply"),
    ("screen", "Trama", QPainter.CompositionMode_Screen, "scrn", "svg:screen"),
    ("overlay", "Superponer", QPainter.CompositionMode_Overlay, "over", "svg:overlay"),
    ("darken", "Oscurecer", QPainter.CompositionMode_Darken, "dark", "svg:darken"),
    ("lighten", "Aclarar", QPainter.CompositionMode_Lighten, "lite", "svg:lighten"),
    ("color_dodge", "Sobreexponer color", QPainter.CompositionMode_ColorDodge, "div ", "svg:color-dodge"),
    ("color_burn", "Subexponer color", QPainter.CompositionMode_ColorBurn, "idiv", "svg:color-burn"),
    ("hard_light", "Luz fuerte", QPainter.CompositionMode_HardLight, "hLit", "svg:hard-light"),
    ("soft_light", "Luz suave", QPainter.CompositionMode_SoftLight, "sLit", "svg:soft-light"),
    ("difference", "Diferencia", QPainter.CompositionMode_Difference, "diff", "svg:difference"),
    ("exclusion", "Exclusión", QPainter.CompositionMode_Exclusion, "smud", "svg:exclusion"),
]
QT_MODE = {k: m for k, _, m, _, _ in BLEND_MODES}
PSD_KEY = {k: p for k, _, _, p, _ in BLEND_MODES}
PSD_TO_MODE = {p: k for k, _, _, p, _ in BLEND_MODES}
ORA_KEY = {k: o for k, _, _, _, o in BLEND_MODES}
ORA_TO_MODE = {o: k for k, _, _, _, o in BLEND_MODES}


def new_image(w, h, color=None):
    img = QImage(max(1, w), max(1, h), PREMUL)
    img.fill(color if color is not None else Qt.transparent)
    return img


class Layer:
    def __init__(self, name, image, x=0, y=0, visible=True, opacity=1.0, blend="normal", text=None,
                 mask=None, mask_on=True, adjust=None, style=None):
        self.name, self.image, self.x, self.y = name, image, x, y
        self.visible, self.opacity, self.blend, self.text = visible, opacity, blend, text
        self.mask, self.mask_on, self.adjust = mask, mask_on, adjust
        self.style = style            # estilos de capa (sombra, resplandor, trazo, color) o None

    def copy(self):
        """Copia ligera: la imagen y la máscara se comparten hasta que se pinte en una de las dos."""
        return Layer(self.name, QImage(self.image), self.x, self.y, self.visible, self.opacity, self.blend,
                     dict(self.text) if self.text else None, self.mask, self.mask_on,
                     copy.deepcopy(self.adjust) if self.adjust else None,
                     copy.deepcopy(self.style) if self.style else None)

    def rect(self):
        return QRect(self.x, self.y, self.image.width(), self.image.height())


class State:
    __slots__ = ("label", "w", "h", "layers", "active", "selection", "guides")

    def __init__(self, label, doc):
        self.label = label
        self.w, self.h = doc.width, doc.height
        self.layers = [l.copy() for l in doc.layers]
        self.active = doc.active
        self.selection = doc.selection  # las máscaras nunca se modifican en el sitio
        self.guides = list(doc.guides)


class ImageDoc(QObject):
    changed = Signal(QRect)          # zona del lienzo que hay que volver a pintar (vacía = todo)
    layersChanged = Signal()         # lista de capas o sus propiedades
    historyChanged = Signal()
    selectionChanged = Signal()
    sizeChanged = Signal()

    def __init__(self, w, h, name="Sin título", background=None):
        super().__init__()
        self.width, self.height = int(w), int(h)
        self.layers = [Layer("Fondo", new_image(self.width, self.height, background))]
        self.active = 0
        self.selection = None
        self.path = None
        self.name = name
        self.dirty = False
        self.saved_pos = 0
        self.live = {}               # índice de capa → imagen provisional (vista previa al pintar o ajustar)
        self.live_mask = {}          # índice de capa → máscara provisional (al pintar en la máscara)
        self.edit_mask = False       # ¿se pinta en la máscara de la capa activa?
        self.guides = []             # guías: ("h" | "v", posición en píxeles)
        self._masked = {}            # caché de capas con la máscara aplicada
        self.cache = new_image(self.width, self.height)
        self._sel_cache = None
        self.history = [State("Nuevo", self)]
        self.pos = 0
        self.composite()

    # ------------------------------------------------------------ propiedades
    def canvas_rect(self):
        return QRect(0, 0, self.width, self.height)

    @property
    def layer(self):
        return self.layers[self.active] if self.layers else None

    def painting_mask(self):
        """¿Las herramientas trabajan en la máscara de la capa activa? (siempre en las capas de ajuste)"""
        l = self.layer
        return l is not None and l.mask is not None and (self.edit_mask or bool(l.adjust))

    def set_initial_label(self, label):
        self.history[0].label = label
        self.historyChanged.emit()

    # ------------------------------------------------------------ historial
    @contextmanager
    def edit(self, label):
        """Agrupa un cambio en un paso del historial: `with doc.edit("Pincel"): ...`."""
        yield
        self.commit(label)

    def commit(self, label):
        self.live.clear()
        self.live_mask.clear()
        if self.layer is None or self.layer.mask is None:
            self.edit_mask = False
        del self.history[self.pos + 1:]
        self.history.append(State(label, self))
        if len(self.history) > MAX_HISTORY:
            drop = len(self.history) - MAX_HISTORY
            del self.history[:drop]
            self.saved_pos -= drop
        self.pos = len(self.history) - 1
        self.dirty = self.pos != self.saved_pos
        self._sel_cache = None
        self.composite()
        self.layersChanged.emit()
        self.historyChanged.emit()

    def goto(self, i):
        if not (0 <= i < len(self.history)) or i == self.pos:
            return
        st = self.history[i]
        size_changed = (st.w, st.h) != (self.width, self.height)
        self.width, self.height = st.w, st.h
        self.layers = [l.copy() for l in st.layers]
        self.active = min(st.active, len(self.layers) - 1)
        sel_changed = st.selection is not self.selection
        self.selection = st.selection
        self.guides = list(st.guides)
        self.pos = i
        self.dirty = self.pos != self.saved_pos
        self.live.clear()
        self.live_mask.clear()
        if self.layer is None or self.layer.mask is None:
            self.edit_mask = False
        self._sel_cache = None
        if size_changed:
            self.cache = new_image(self.width, self.height)
            self.sizeChanged.emit()
        self.composite()
        self.layersChanged.emit()
        self.historyChanged.emit()
        if sel_changed:
            self.selectionChanged.emit()

    def can_undo(self):
        return self.pos > 0

    def can_redo(self):
        return self.pos < len(self.history) - 1

    def undo(self):
        self.goto(self.pos - 1)

    def redo(self):
        self.goto(self.pos + 1)

    def mark_saved(self):
        self.saved_pos = self.pos
        self.dirty = False
        self.historyChanged.emit()

    def reset_history(self, label):
        self.history = [State(label, self)]
        self.pos = self.saved_pos = 0
        self.dirty = False
        self.historyChanged.emit()

    # ------------------------------------------------------------ composición
    def render(self, painter, rect=None, layers=None, live=True):
        """Pinta las capas visibles (de abajo arriba) con su opacidad, modo de fusión, máscara y ajustes.

        `rect` (coordenadas del lienzo) limita lo que hace falta calcular; el pintor debe estar sobre una QImage.
        """
        use_live = live and layers is None
        for i, l in enumerate(self.layers if layers is None else layers):
            if not l.visible or l.opacity <= 0:
                continue
            mask = (self.live_mask.get(i, l.mask) if use_live else l.mask) if l.mask_on else None
            if l.adjust:
                self._render_adjust(painter, l, mask, rect)
                continue
            img = self.live.get(i, l.image) if use_live else l.image
            pos = QPoint(l.x, l.y)
            if ops.style_active(l.style):
                styled = self._styled_image(img, mask, l.style, live=use_live and (i in self.live or i in self.live_mask))
                img, pos = styled[0], QPoint(l.x - styled[1], l.y - styled[1])
            elif mask is not None:
                if use_live and i in self.live_mask:
                    img, pos = self._masked_part(img, mask, l, rect)
                else:
                    img = self._masked_image(img, mask)
                if img is None:
                    continue
            painter.setCompositionMode(QT_MODE.get(l.blend, QPainter.CompositionMode_SourceOver))
            painter.setOpacity(l.opacity)
            painter.drawImage(pos, img)
        painter.setOpacity(1)
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)

    def _styled_image(self, img, mask, style, live=False):
        import json
        key = ("s", img.cacheKey(), json.dumps(style, sort_keys=True))
        hit = None if live else self._masked.get(key)
        if hit is not None and hit[0] is mask:
            return hit[1]
        src = ops.apply_mask(img, mask) if mask is not None else img
        arr, pad = ops.apply_style(ops.to_premul(src), style)
        res = (ops.from_premul(arr), pad)
        if not live:
            if len(self._masked) > 32:
                self._masked.clear()
            self._masked[key] = (mask, res)
        return res

    def _masked_image(self, img, mask):
        key = img.cacheKey()
        hit = self._masked.get(key)
        if hit is not None and hit[0] is mask:
            return hit[1]
        out = ops.apply_mask(img, mask)
        if len(self._masked) > 32:
            self._masked.clear()
        self._masked[key] = (mask, out)
        return out

    @staticmethod
    def _masked_part(img, mask, l, rect):
        """Solo el trozo de la capa que cae en `rect`, con la máscara (mientras se pinta en ella)."""
        r = QRect(l.x, l.y, img.width(), img.height())
        if rect is not None:
            r = r.intersected(rect)
        if r.isEmpty():
            return None, None
        lr = r.translated(-l.x, -l.y)
        part = img.copy(lr)
        m = ops.mask_region(mask, lr.x(), lr.y(), lr.width(), lr.height())
        return ops.apply_mask(part, m), r.topLeft()

    def _render_adjust(self, painter, l, mask, rect):
        """Capa de ajuste: cambia los colores de lo ya pintado debajo, con su opacidad y su máscara."""
        dev = painter.device()
        if not isinstance(dev, QImage):
            return
        t = painter.transform()
        ox, oy = round(t.dx()), round(t.dy())
        full = QRect(0, 0, dev.width(), dev.height())
        reg = full if rect is None else rect.translated(ox, oy).intersected(full)
        if reg.isEmpty():
            return
        part = dev.copy(reg)
        below = ops.to_premul(part).astype(np.float32)
        try:
            adj = ops.run_adjust(l.adjust["key"], ops.to_rgba(part), l.adjust.get("vals") or {})
        except Exception:
            return
        after = ops.to_premul(ops.from_rgba(adj)).astype(np.float32)
        k = np.full(below.shape[:2], l.opacity, np.float32)
        if mask is not None:
            m = ops.mask_region(mask, reg.x() - (l.x + ox), reg.y() - (l.y + oy), reg.width(), reg.height())
            k *= m.astype(np.float32) / 255
        out = below + (after - below) * k[..., None]
        painter.save()
        painter.resetTransform()
        painter.setClipping(False)
        painter.setOpacity(1)
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.drawImage(reg.topLeft(), ops.from_premul(np.clip(np.round(out), 0, 255)))
        painter.restore()

    def composite(self, rect=None):
        """Actualiza la imagen combinada (self.cache) en `rect` (o entera) y avisa para repintar."""
        full = self.canvas_rect()
        r = full if rect is None or rect.isNull() else rect.intersected(full)
        if r.isEmpty():
            return
        if self.cache.size() != full.size():
            self.cache = new_image(self.width, self.height)
        p = QPainter(self.cache)
        p.setClipRect(r)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(r, Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        self.render(p, r)
        p.end()
        self.changed.emit(QRect() if r == full else r)

    def flattened(self, background=None):
        """Imagen combinada del tamaño del lienzo (sin las vistas previas)."""
        img = new_image(self.width, self.height, background)
        p = QPainter(img)
        self.render(p, live=False)
        p.end()
        return img

    def set_live(self, index, image, rect=None):
        self.live[index] = image
        self.composite(rect)

    def set_live_mask(self, index, mask, rect=None):
        self.live_mask[index] = mask
        self.composite(rect)

    def clear_live(self):
        if self.live or self.live_mask:
            self.live.clear()
            self.live_mask.clear()
            self.composite()

    # ------------------------------------------------------------ selección
    def set_selection(self, mask):
        """Cambia la selección (sin paso de historial: lo da quien llama con commit)."""
        if mask is not None and not mask.any():
            mask = None
        self.selection = mask
        self._sel_cache = None
        self.selectionChanged.emit()

    def selection_outline(self):
        if self._sel_cache is None or self._sel_cache[0] is not self.selection:
            self._sel_cache = (self.selection, ops.mask_outline(self.selection))
        return self._sel_cache[1]

    def selection_bounds(self):
        b = ops.mask_bounds(self.selection)
        return QRect(*b) if b else QRect()

    def selection_for_layer(self, layer):
        """Máscara de la selección en coordenadas de la capa (QImage Alpha8), o None si no hay selección."""
        if self.selection is None:
            return None
        m = QImage(layer.image.width(), layer.image.height(), QImage.Format_Alpha8)
        m.fill(0)
        p = QPainter(m)
        p.drawImage(QPoint(-layer.x, -layer.y), ops.mask_to_qimage(self.selection))
        p.end()
        return m

    # ------------------------------------------------------------ utilidades de capas
    def ensure_covers_canvas(self, layer):
        """Amplía la capa para que cubra todo el lienzo (antes de pintar en ella)."""
        r = layer.rect()
        full = self.canvas_rect()
        if r.contains(full):
            return
        u = r.united(full)
        img = new_image(u.width(), u.height())
        p = QPainter(img)
        p.drawImage(QPoint(r.x() - u.x(), r.y() - u.y()), layer.image)
        p.end()
        if layer.mask is not None:
            layer.mask = ops.mask_region(layer.mask, u.x() - r.x(), u.y() - r.y(), u.width(), u.height())
        layer.image, layer.x, layer.y = img, u.x(), u.y()

    def apply_masked(self, layer, new_img, sel=None):
        """Mezcla: dentro de la selección, `new_img`; fuera, la capa original. Devuelve la imagen resultante."""
        sel = self.selection_for_layer(layer) if sel is None else sel
        if sel is None:
            return new_img
        out = QImage(layer.image)
        out = out.copy()
        p = QPainter(out)
        p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
        p.drawImage(0, 0, sel)
        tmp = new_img.copy()
        q = QPainter(tmp)
        q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        q.drawImage(0, 0, sel)
        q.end()
        p.setCompositionMode(QPainter.CompositionMode_Plus)
        p.drawImage(0, 0, tmp)
        p.end()
        return out

    def add_layer(self, layer, index=None):
        i = self.active + 1 if index is None else index
        self.layers.insert(i, layer)
        self.active = i
        return layer

    def unique_name(self, base="Capa"):
        names = {l.name for l in self.layers}
        n = 1
        while f"{base} {n}" in names:
            n += 1
        return f"{base} {n}"

    def layer_from_selection(self, layer=None, cut=False):
        """Píxeles seleccionados de la capa como (imagen, x, y), recortados a su contenido."""
        layer = layer or self.layer
        sel = self.selection_for_layer(layer)
        img = QImage(layer.image).copy()
        if sel is not None:
            p = QPainter(img)
            p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            p.drawImage(0, 0, sel)
            p.end()
            if cut:
                hole = QImage(layer.image).copy()
                p = QPainter(hole)
                p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
                p.drawImage(0, 0, sel)
                p.end()
                layer.image = hole
        else:
            # sin selección: lo que se ve en el lienzo
            c = layer.rect().intersected(self.canvas_rect())
            if c.isEmpty():
                return None
            img = img.copy(c.translated(-layer.x, -layer.y))
            return img, c.x(), c.y()
        b = ops.alpha_bounds(img)
        if not b:
            return None
        x, y, w, h = b
        return img.copy(x, y, w, h), layer.x + x, layer.y + y

    # ------------------------------------------------------------ operaciones de imagen completas
    def resize_image(self, w, h, method="auto"):
        sx, sy = w / self.width, h / self.height
        for l in self.layers:
            nw = max(1, round(l.image.width() * sx))
            nh = max(1, round(l.image.height() * sy))
            l.image = ops.resize_premul(l.image, nw, nh, method)
            if l.mask is not None:
                import cv2
                l.mask = cv2.resize(l.mask, (nw, nh), interpolation=cv2.INTER_LINEAR)
            l.x, l.y = round(l.x * sx), round(l.y * sy)
            l.text = None
        if self.selection is not None:
            import cv2
            self.selection = cv2.resize(self.selection, (w, h), interpolation=cv2.INTER_LINEAR)
        self._guides_map(lambda o, p: (o, round(p * (sx if o == "v" else sy))))
        self._set_size(w, h)

    def resize_canvas(self, w, h, ax=0.5, ay=0.5, fill=None):
        dx, dy = round((w - self.width) * ax), round((h - self.height) * ay)
        for l in self.layers:
            l.x += dx
            l.y += dy
        if fill is not None and self.layers:
            bottom = self.layers[0]
            self.ensure_covers_canvas(bottom)  # cubre el lienzo antiguo
            img = new_image(w, h, fill)
            p = QPainter(img)
            p.drawImage(QPoint(bottom.x, bottom.y), bottom.image)
            p.end()
            if bottom.mask is not None:
                bottom.mask = ops.mask_region(bottom.mask, -bottom.x, -bottom.y, w, h)
            bottom.image, bottom.x, bottom.y = img, 0, 0
        if self.selection is not None:
            m = np.zeros((h, w), np.uint8)
            self._paste_mask(m, self.selection, dx, dy)
            self.selection = m if m.any() else None
        self._guides_map(lambda o, p: (o, p + (dx if o == "v" else dy)))
        self._set_size(w, h)

    @staticmethod
    def _paste_mask(dst, src, dx, dy):
        h, w = dst.shape
        sh, sw = src.shape
        x0, y0 = max(0, dx), max(0, dy)
        x1, y1 = min(w, dx + sw), min(h, dy + sh)
        if x1 > x0 and y1 > y0:
            dst[y0:y1, x0:x1] = src[y0 - dy:y1 - dy, x0 - dx:x1 - dx]

    def shift_selection(self, dx, dy):
        if self.selection is None:
            return
        m = np.zeros_like(self.selection)
        self._paste_mask(m, self.selection, dx, dy)
        self.set_selection(m)

    def crop(self, rect):
        """Recorta el lienzo a `rect` y elimina lo que quede fuera de las capas."""
        r = rect.intersected(self.canvas_rect())
        if r.isEmpty():
            return
        for l in self.layers:
            lr = l.rect().intersected(r)
            if lr.isEmpty():
                l.image, l.x, l.y = new_image(1, 1), 0, 0
                if l.mask is not None:
                    l.mask = np.full((1, 1), 255, np.uint8)
            else:
                if l.mask is not None:
                    l.mask = ops.mask_region(l.mask, lr.x() - l.x, lr.y() - l.y, lr.width(), lr.height())
                l.image = l.image.copy(lr.translated(-l.x, -l.y))
                l.x, l.y = lr.x() - r.x(), lr.y() - r.y()
        if self.selection is not None:
            m = self.selection[r.y():r.bottom() + 1, r.x():r.right() + 1].copy()
            self.selection = m if m.any() else None
        self._guides_map(lambda o, p: (o, p - (r.x() if o == "v" else r.y())))
        self._guides_map(lambda o, p: (o, p) if 0 <= p <= (r.width() if o == "v" else r.height()) else None)
        self._set_size(r.width(), r.height())

    def rotate_image(self, deg):
        """Gira toda la imagen 90, 180 o 270 grados en el sentido de las agujas del reloj."""
        W, H = self.width, self.height
        t = QTransform().rotate(deg)
        for l in self.layers:
            x, y, w, h = l.x, l.y, l.image.width(), l.image.height()
            l.image = l.image.transformed(t)
            if l.mask is not None:
                l.mask = np.ascontiguousarray(np.rot90(l.mask, {90: -1, 180: 2, 270: 1}[deg]))
            if deg == 90:
                l.x, l.y = H - y - h, x
            elif deg == 180:
                l.x, l.y = W - x - w, H - y - h
            else:
                l.x, l.y = y, W - x - w
            l.text = None
        if self.selection is not None:
            k = {90: -1, 180: 2, 270: 1}[deg]
            self.selection = np.ascontiguousarray(np.rot90(self.selection, k))
        if deg == 90:
            self._guides_map(lambda o, p: ("v", H - p) if o == "h" else ("h", p))
        elif deg == 270:
            self._guides_map(lambda o, p: ("v", p) if o == "h" else ("h", W - p))
        else:
            self._guides_map(lambda o, p: (o, (W if o == "v" else H) - p))
        if deg in (90, 270):
            self._set_size(H, W)
        else:
            self._sel_cache = None

    def flip_image(self, horizontal=True):
        for l in self.layers:
            l.image = l.image.flipped(Qt.Horizontal if horizontal else Qt.Vertical)
            if l.mask is not None:
                l.mask = np.ascontiguousarray(l.mask[:, ::-1] if horizontal else l.mask[::-1])
            if horizontal:
                l.x = self.width - l.x - l.image.width()
            else:
                l.y = self.height - l.y - l.image.height()
            l.text = None
        if self.selection is not None:
            self.selection = np.ascontiguousarray(self.selection[:, ::-1] if horizontal else self.selection[::-1])
        self._guides_map(lambda o, p: (o, (self.width if o == "v" else self.height) - p)
                         if (o == "v") == horizontal else (o, p))

    def _guides_map(self, f):
        self.guides = [g for g in (f(o, p) for o, p in self.guides) if g is not None]

    def _set_size(self, w, h):
        self.width, self.height = int(w), int(h)
        self.cache = new_image(self.width, self.height)
        self._sel_cache = None
        self.sizeChanged.emit()

    # ------------------------------------------------------------ operaciones de capas
    def merge_down(self):
        i = self.active
        if i <= 0:
            return False
        lo, up = self.layers[i - 1], self.layers[i]
        if lo.adjust:
            return False
        u = lo.rect().united(up.rect()) if not up.adjust else lo.rect()
        for l_ in (lo, up):
            if ops.style_active(l_.style) and not l_.adjust:
                pd = ops.style_pad(l_.style)
                u = u.united(l_.rect().adjusted(-pd, -pd, pd, pd))
        img = new_image(u.width(), u.height())
        p = QPainter(img)
        p.translate(-u.x(), -u.y())
        a = lo.copy()
        a.blend, a.visible = "normal", True
        b = up.copy()
        self.render(p, layers=[a, b] if up.visible else [a])
        p.end()
        lo.image, lo.x, lo.y, lo.text, lo.mask, lo.style = img, u.x(), u.y(), None, None, None
        del self.layers[i]
        self.active = i - 1
        return True

    def merge_visible(self):
        vis = [l for l in self.layers if l.visible]
        if len(vis) < 2:
            return False
        img = self.flattened()
        first = self.layers.index(vis[0])
        merged = Layer(vis[0].name, img)
        self.layers = [l for l in self.layers if not l.visible]
        self.layers.insert(min(first, len(self.layers)), merged)
        self.active = self.layers.index(merged)
        return True

    def has_extras(self):
        """¿Hay máscaras o capas de ajuste? (los formatos planos no las guardan)"""
        return any(l.mask is not None or l.adjust or ops.style_active(l.style) for l in self.layers)

    def flatten(self):
        self.layers = [Layer("Fondo", self.flattened())]
        self.active = 0

    def transform_layer(self, layer, scale_x=1.0, scale_y=1.0, angle=0.0):
        """Escala y gira una capa alrededor de su centro."""
        mimg = None
        if layer.mask is not None:
            mimg = layer.mask
            layer.mask = None
            m = Layer("", ops.mask_as_image(mimg), layer.x, layer.y)
            self.transform_layer(m, scale_x, scale_y, angle)
            mimg = ops.image_alpha(m.image)
        cx, cy = layer.x + layer.image.width() / 2, layer.y + layer.image.height() / 2
        img = layer.image
        if scale_x != 1 or scale_y != 1:
            img = ops.resize_premul(img, max(1, round(img.width() * abs(scale_x))),
                                    max(1, round(img.height() * abs(scale_y))))
            if scale_x < 0:
                img = img.flipped(Qt.Horizontal)
            if scale_y < 0:
                img = img.flipped(Qt.Vertical)
        if angle:
            img = img.transformed(QTransform().rotate(angle), Qt.SmoothTransformation)
            if img.format() != PREMUL:
                img = img.convertToFormat(PREMUL)
        layer.image = img
        layer.x, layer.y = round(cx - img.width() / 2), round(cy - img.height() / 2)
        layer.text = None
        if mimg is not None:
            layer.mask = ops.fit_mask(mimg, img.width(), img.height(), 0)

    def rotate_layer_90(self, layer, angle):
        """Gira una capa 90, -90 o 180 grados alrededor de su centro (sin pérdida)."""
        cx, cy = layer.x + layer.image.width() / 2, layer.y + layer.image.height() / 2
        layer.image = layer.image.transformed(QTransform().rotate(angle))
        if layer.mask is not None:
            layer.mask = np.ascontiguousarray(np.rot90(layer.mask, {90: -1, -90: 1, 180: 2}[angle]))
        layer.x, layer.y = round(cx - layer.image.width() / 2), round(cy - layer.image.height() / 2)
        layer.text = None

    # ------------------------------------------------------------ máscaras y capas de ajuste
    def add_mask(self, layer, mode="reveal"):
        """Añade una máscara: reveal (todo visible), hide (todo oculto) o selection (lo seleccionado)."""
        h, w = layer.image.height(), layer.image.width()
        if mode == "selection" and self.selection is not None:
            layer.mask = ops.mask_region(self.selection, layer.x, layer.y, w, h, 0)
        else:
            layer.mask = np.full((h, w), 0 if mode == "hide" else 255, np.uint8)
        layer.mask_on = True

    def apply_layer_mask(self, layer):
        if layer.mask is None:
            return
        if not layer.adjust and layer.mask_on:
            layer.image = ops.apply_mask(layer.image, layer.mask)
            layer.text = None
        layer.mask = None

    def new_adjust_layer(self, key, vals, name=None):
        l = Layer(name or ops.ADJUST[key][0], new_image(self.width, self.height), 0, 0,
                  adjust={"key": key, "vals": copy.deepcopy(vals)})
        self.add_mask(l, "selection" if self.selection is not None else "reveal")
        return self.add_layer(l)

    def pick_color(self, x, y):
        """Color de la imagen combinada en (x, y)."""
        if 0 <= x < self.width and 0 <= y < self.height:
            return self.cache.pixelColor(x, y)
        return None
