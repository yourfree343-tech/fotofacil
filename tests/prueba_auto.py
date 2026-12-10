"""Prueba de FotoFácil a través de la interfaz (sin pantalla).

Uso: .venv\\Scripts\\python tests\\prueba_auto.py <carpeta de salida>
Pinta, borra, clona, selecciona, rellena, hace degradados, formas y texto, mueve capas, recorta, aplica ajustes
y filtros, deshace y rehace, y guarda y vuelve a abrir en PSD, ORA, PNG, JPG y WebP. Debe terminar con «TODO OK».
"""
import os
import sys
import tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
OUT = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
os.makedirs(OUT, exist_ok=True)
os.environ["FOTOFACIL_INI"] = os.path.join(OUT, "ajustes_prueba.ini")
if os.path.exists(os.environ["FOTOFACIL_INI"]):
    os.remove(os.environ["FOTOFACIL_INI"])

import numpy as np  # noqa: E402
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv)
from fotofacil import fileio, theme  # noqa: E402
from fotofacil import imageops as ops  # noqa: E402
from fotofacil import main_window as mw  # noqa: E402
from fotofacil.document import ImageDoc  # noqa: E402

theme.apply(app, "light")
fails = []


def check(cond, msg):
    print(("  ok  " if cond else "  FALLO ") + msg)
    if not cond:
        fails.append(msg)


def send(c, kind, ip, buttons=Qt.LeftButton, mods=Qt.NoModifier):
    sp = c.to_screen(QPointF(*ip))
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}[kind]
    btn = Qt.LeftButton if kind != "move" else Qt.NoButton
    ev = QMouseEvent(t, sp, c.mapToGlobal(sp), btn, buttons if kind != "release" else Qt.NoButton, mods)
    QApplication.sendEvent(c, ev)


def drag(c, pts, mods=Qt.NoModifier):
    send(c, "press", pts[0], mods=mods)
    for p in pts[1:]:
        send(c, "move", p, mods=mods)
    send(c, "release", pts[-1], mods=mods)


def click(c, ip, mods=Qt.NoModifier):
    drag(c, [ip], mods)


def px(doc, x, y):
    return doc.cache.pixelColor(x, y)


w = mw.MainWindow()
w.resize(1300, 850)
w.show()
app.processEvents()

# ------------------------------------------------ nueva imagen
doc = ImageDoc(400, 300, "Prueba", QColor("white"))
c = w.add_doc(doc)
app.processEvents()
c.fit()
check(w.doc is doc and len(doc.layers) == 1, "imagen nueva abierta en una pestaña")

# ------------------------------------------------ pincel
w.set_color(QColor("#ff0000"))
w.select_tool("brush")
w.opts["brush"].update(size=20, hardness=100, opacity=100)
drag(c, [(50, 50), (100, 50), (150, 50)])
check(px(doc, 100, 50).red() > 240 and px(doc, 100, 50).green() < 20, "el pincel pinta de rojo")
check(px(doc, 100, 80).green() > 240, "el pincel no pinta fuera del trazo")
check(doc.history[-1].label == "Pincel" and doc.dirty, "el trazo queda en el historial")
# opacidad uniforme: pasar dos veces con 50 % no debe oscurecer más
w.opts["brush"].update(opacity=50)
w.set_color(QColor("#0000ff"))
drag(c, [(50, 120), (150, 120), (50, 120)])
b1 = px(doc, 100, 120)
check(b1.blue() == 255 and 120 <= b1.red() <= 136, f"opacidad del trazo uniforme al pasar dos veces (rojo {b1.red()})")
w.opts["brush"].update(opacity=100)

# ------------------------------------------------ deshacer / rehacer
doc.undo()
check(px(doc, 100, 120).blue() == 255 and px(doc, 100, 120).red() == 255, "deshacer quita el último trazo")
doc.redo()
check(px(doc, 100, 120).red() < 200, "rehacer lo vuelve a poner")

# ------------------------------------------------ borrador en una capa nueva
w.layer_action("nueva")
check(len(doc.layers) == 2 and doc.active == 1, "nueva capa")
w.set_color(QColor("#00aa00"))
w.select_tool("bucket")
click(c, (200, 200))
check(px(doc, 200, 200).green() > 150 and px(doc, 10, 10).green() > 150, "el bote rellena la capa vacía")
w.select_tool("eraser")
w.opts["eraser"].update(size=30, hardness=100, opacity=100)
drag(c, [(300, 200), (350, 200)])
check(px(doc, 320, 200) == QColor("white"), "el borrador deja ver la capa de abajo")

# ------------------------------------------------ opacidad y ocultar capa
doc.layer.opacity = 0.5
doc.commit("Opacidad")
check(120 < px(doc, 200, 250).red() < 135, "opacidad de la capa al 50 %")
doc.layer.visible = False
doc.commit("Ocultar")
check(px(doc, 200, 250) == QColor("white"), "capa oculta")
doc.layer.visible = True
doc.layer.opacity = 1
doc.commit("Mostrar")

# ------------------------------------------------ selección rectangular + borrar + rellenar
w.select_tool("marquee")
drag(c, [(20, 20), (120, 100)])
check(doc.selection is not None and doc.selection_bounds().width() in (100, 101), "selección rectangular")
w.clear_selection_pixels()
check(px(doc, 60, 60) == QColor("white") or px(doc, 60, 60).red() > 200, "Supr borra lo seleccionado de la capa")
check(px(doc, 200, 250).green() > 150, "lo de fuera de la selección se queda")
# añadir con Mayús
drag(c, [(200, 20), (240, 60)], Qt.ShiftModifier)
check(doc.selection[40, 220] == 255 and doc.selection[50, 60] == 255, "Mayús añade a la selección")
w.invert_selection()
check(doc.selection[50, 60] == 0 and doc.selection[250, 300] == 255, "invertir selección")
w.deselect()
check(doc.selection is None, "deseleccionar")

# ------------------------------------------------ pintar solo dentro de la selección
w.select_tool("ellipse_sel")
drag(c, [(150, 150), (250, 250)])
w.select_tool("brush")
w.set_color(QColor("#000000"))
w.opts["brush"].update(size=60)
drag(c, [(120, 200), (280, 200)])
check(px(doc, 200, 200).red() < 30, "el pincel pinta dentro de la selección")
check(px(doc, 130, 200).green() > 150, "y no fuera de ella")
w.deselect()

# ------------------------------------------------ varita mágica
w.select_tool("wand")
w.opts["wand"].update(tolerance=20, contiguous=True, sample_all=True)
click(c, (200, 200))
b = doc.selection_bounds()
check(doc.selection is not None and 95 <= b.width() <= 102, f"varita mágica selecciona el círculo negro ({b.width()} px)")
w.layer_action("via_copiar")
check(len(doc.layers) == 3 and doc.layer.rect().width() <= 102, "capa vía copiar")

# ------------------------------------------------ mover capa
before = doc.layer.rect()
w.select_tool("move")
drag(c, [(200, 200), (230, 210)])
check(doc.layer.rect().topLeft() == before.topLeft() + (QPointF(30, 10).toPoint()), "mover capa")
c.nudge(5, 0)
check(doc.layer.x == before.x() + 35, "mover con las flechas")

# ------------------------------------------------ mover lo seleccionado
w.select_tool("marquee")
drag(c, [(300, 20), (380, 80)])
w.select_tool("move")
doc.active = 1
drag(c, [(340, 50), (340, 120)])
check(doc.selection_bounds().top() in (89, 90, 91), "la selección se mueve con su contenido")
w.deselect()

# ------------------------------------------------ degradado y formas
w.layer_action("nueva")
w.set_color(QColor("#ff0000"))
w.set_color(QColor("#0000ff"), True)
w.select_tool("gradient")
w.opts["gradient"].update(type="linear", colors="fg_bg", opacity=100)
drag(c, [(0, 150), (200, 150), (399, 150)])
l, r = px(doc, 2, 10), px(doc, 397, 10)
check(l.red() > 230 and r.blue() > 230, "degradado lineal de rojo a azul")
doc.undo()
w.select_tool("shape")
w.opts["shape"].update(kind="rect", fill=True, stroke=False, opacity=100)
w.set_color(QColor("#ffcc00"))
drag(c, [(10, 200), (60, 250), (90, 280)])
check(px(doc, 50, 240).red() > 240 and px(doc, 50, 240).green() > 190, "forma rectangular rellena")
w.opts["shape"].update(kind="ellipse")
drag(c, [(300, 220), (390, 290)])
check(px(doc, 345, 255).green() > 190, "elipse")
shape_layer = doc.active

# ------------------------------------------------ cuentagotas
w.select_tool("eyedropper")
click(c, (50, 240))
check(w.fg.red() > 240 and w.fg.green() > 190 and w.fg.blue() < 30, "el cuentagotas toma el color")

# ------------------------------------------------ tampón de clonar
w.select_tool("clone")
w.opts["clone"].update(size=20, hardness=100, opacity=100)
doc.active = shape_layer
click(c, (35, 225), Qt.AltModifier)
check(c.clone_src is not None, "origen del tampón con Alt + clic")
drag(c, [(150, 40), (160, 40)])
check(px(doc, 152, 40).red() > 240 and px(doc, 152, 40).green() > 190, "el tampón copia el amarillo")

# ------------------------------------------------ texto
n = len(doc.layers)
w.text_tool.__func__  # existe
from fotofacil.dialogs import render_text  # noqa: E402
info = dict(text="Hola €ñ", family="Segoe UI", size=40, bold=True, color="#123456", align="left")
img = render_text(info)
check(img.width() > 60 and img.height() > 30, f"render del texto ({img.width()}×{img.height()})")
from fotofacil.document import Layer  # noqa: E402
doc.add_layer(Layer("Hola", img, 20, 20, text=info))
doc.commit("Texto")
check(len(doc.layers) == n + 1 and doc.layer.text["text"] == "Hola €ñ", "capa de texto")

# ------------------------------------------------ ajustes y filtros (sin diálogo)
base = ops.to_rgba(doc.layers[0].image)
for key, (title, func, params) in mw.MainWindow.ADJUST.items():
    vals = {p[0]: p[4] for p in params}
    out = func(base, **vals)
    if out.shape != base.shape or out.dtype != np.uint8:
        check(False, f"ajuste {key}")
check(True, f"{len(mw.MainWindow.ADJUST)} ajustes y filtros devuelven una imagen válida")
doc.active = 0
w.adjust("invert")
check(px(doc, 300, 290).red() < 10 or doc.history[-1].label == "Invertir colores", "invertir colores desde el menú")
doc.undo()

# ------------------------------------------------ imagen: tamaño, lienzo, girar, recortar
doc.resize_image(200, 150)
doc.commit("Tamaño")
check((doc.width, doc.height) == (200, 150), "tamaño de imagen")
doc.undo()
check((doc.width, doc.height) == (400, 300), "deshacer el cambio de tamaño")
doc.resize_canvas(500, 300, 0, 0.5, QColor("white"))
doc.commit("Lienzo")
check(doc.width == 500 and px(doc, 450, 150) == QColor("white"), "tamaño del lienzo con relleno")
w.rotate_image(90)
check((doc.width, doc.height) == (300, 500), "girar 90°")
w.rotate_image(270)
w.flip_image(True)
w.flip_image(True)
w.select_tool("crop")
c.crop_rect = None
drag(c, [(10, 10), (210, 160)])
c.cropApply()
check((doc.width, doc.height) == (200, 150), f"recortar ({doc.width}×{doc.height})")

# ------------------------------------------------ combinar y aplanar
nl = len(doc.layers)
doc.active = nl - 1
w.layer_action("combinar")
check(len(doc.layers) == nl - 1, "combinar hacia abajo")
flat_before = ops.to_premul(doc.flattened())

# ------------------------------------------------ guardar y abrir
for ext in (".psd", ".ora", ".png", ".jpg", ".webp"):
    p = os.path.join(OUT, "prueba" + ext)
    fileio.save(doc, p)
    d2 = fileio.open_image(p)
    a = ops.to_premul(d2.flattened())
    lossy = ext in (".jpg", ".webp")      # con pérdida: se mide el percentil 99, no el peor píxel de un borde
    dif = np.abs(a.astype(int) - flat_before.astype(int)) if a.shape == flat_before.shape else None
    diff = 999 if dif is None else int(np.percentile(dif, 99) if lossy else dif.max())
    tol = 40 if lossy else 0
    layers_ok = len(d2.layers) == len(doc.layers) if ext in (".psd", ".ora") else len(d2.layers) == 1
    check(diff <= tol and layers_ok, f"guardar y abrir {ext} ({os.path.getsize(p) // 1024} KB, {len(d2.layers)} capas, dif. {diff})")
w.open_path(os.path.join(OUT, "prueba.psd"))
check(w.doc.path.endswith("prueba.psd") and len(w.doc.layers) == len(doc.layers), "abrir PSD en una pestaña")
w.doc.layer.name = "Renombrada ñ"
w.doc.commit("Renombrar")
check(w.save() and not w.doc.dirty, "guardar PSD")
d3 = fileio.open_image(os.path.join(OUT, "prueba.psd"))
check(d3.layers[-1].name == "Renombrada ñ", "el nombre con tildes se conserva en el PSD")

# ------------------------------------------------ historial
check(len(doc.history) <= 40, f"historial limitado ({len(doc.history)} pasos)")
doc.goto(0)
check(len(doc.layers) == 1, "volver al principio del historial")

for cv in w.canvases():
    cv.doc.dirty = False
w.close()
print()
print("TODO OK" if not fails else f"FALLOS: {len(fails)}")
sys.exit(1 if fails else 0)
