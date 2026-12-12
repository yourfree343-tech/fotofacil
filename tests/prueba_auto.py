"""Prueba de FotoFácil a través de la interfaz (sin pantalla).

Uso: .venv\\Scripts\\python tests\\prueba_auto.py <carpeta de salida>
Pinta, borra, clona, selecciona, rellena, hace degradados, formas y texto, mueve capas, recorta, aplica ajustes
y filtros, deshace y rehace, y guarda y vuelve a abrir en PSD, ORA, PNG, JPG, WebP y AVIF. Debe terminar con «TODO OK».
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
    vals = ops.default_values(key)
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
for ext in (".psd", ".ora", ".png", ".jpg", ".webp", ".avif"):
    p = os.path.join(OUT, "prueba" + ext)
    fileio.save(doc, p)
    d2 = fileio.open_image(p)
    a = ops.to_premul(d2.flattened())
    lossy = ext in (".jpg", ".webp", ".avif")      # con pérdida: se mide el percentil 99, no el peor píxel de un borde
    dif = np.abs(a.astype(int) - flat_before.astype(int)) if a.shape == flat_before.shape else None
    diff = 999 if dif is None else int(np.percentile(dif, 99) if lossy else dif.max())
    tol = 40 if lossy else 0
    layers_ok = len(d2.layers) == len(doc.layers) if ext in (".psd", ".ora") else len(d2.layers) == 1
    check(diff <= tol and layers_ok, f"guardar y abrir {ext} ({os.path.getsize(p) // 1024} KB, {len(d2.layers)} capas, dif. {diff})")
fileio._heif()
from PIL import Image as _PILImage  # noqa: E402
check(".heic" in _PILImage.registered_extensions() and "*.heic" in fileio.OPEN_FILTER, "lector de fotos HEIC del iPhone")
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


# ================================================ 1.1: curvas, capas de ajuste, máscaras y retoque
from fotofacil.dialogs import AdjustDialog, CurvesDialog  # noqa: E402
from fotofacil.document import Layer as L2  # noqa: E402


def gray_doc(name, v=128, w_=300, h_=200):
    d = ImageDoc(w_, h_, name, QColor(v, v, v))
    cv = w.add_doc(d)
    app.processEvents()
    cv.fit()
    return d, cv


def patch_dialog(cls, vals, ok=True):
    """Los diálogos son modales: se sustituye exec por uno que fija los valores y acepta (o cancela)."""
    def fake_exec(self):
        self.values = lambda: vals
        return cls.Accepted if ok else cls.Rejected
    cls.exec = fake_exec


# ---- curvas
lut = ops._monotone([[0, 0], [128, 180], [255, 255]])
check(abs(lut[128] - 180) < 1 and lut[0] == 0 and lut[255] == 255 and np.all(np.diff(lut) >= 0),
      "curva monótona que pasa por los puntos")
d4, c4 = gray_doc("Curvas")
orig_exec_c, orig_exec_a = CurvesDialog.exec, AdjustDialog.exec
patch_dialog(CurvesDialog, {"rgb": [[0, 0], [128, 180], [255, 255]], "r": ops.LINEAR, "g": ops.LINEAR,
                            "b": ops.LINEAR})
w.adjust("curves")
v = px(d4, 50, 50).red()
check(178 <= v <= 182 and d4.history[-1].label == "Curvas", f"curvas desde el menú (128 → {v})")
dlg = CurvesDialog(w, rgba=ops.to_rgba(d4.cache))
dlg.editor.resize(300, 300)
send_e = dlg.editor
pt = send_e.to_screen(64, 64)
QApplication.sendEvent(send_e, QMouseEvent(QEvent.MouseButtonPress, pt, send_e.mapToGlobal(pt), Qt.LeftButton,
                                           Qt.LeftButton, Qt.NoModifier))
pt2 = send_e.to_screen(64, 120)
QApplication.sendEvent(send_e, QMouseEvent(QEvent.MouseMove, pt2, send_e.mapToGlobal(pt2), Qt.NoButton,
                                           Qt.LeftButton, Qt.NoModifier))
QApplication.sendEvent(send_e, QMouseEvent(QEvent.MouseButtonRelease, pt2, send_e.mapToGlobal(pt2), Qt.LeftButton,
                                           Qt.NoButton, Qt.NoModifier))
rgbpts = CurvesDialog.values(dlg)["rgb"]
check(len(rgbpts) == 3 and abs(rgbpts[1][0] - 64) <= 1 and abs(rgbpts[1][1] - 120) <= 2,
      f"el editor de curvas añade y mueve un punto ({rgbpts})")
dlg.deleteLater()

# ---- capas de ajuste
d4.undo()
n = len(d4.layers)
w.new_adjust_layer("invert")
check(len(d4.layers) == n + 1 and d4.layer.adjust["key"] == "invert" and px(d4, 50, 50).red() == 127,
      "capa de ajuste «Invertir» (128 → 127)")
check(ops.to_premul(d4.layers[0].image)[50, 50, 2] == 128, "la capa de abajo no cambia")
d4.undo()
check(len(d4.layers) == n and px(d4, 50, 50).red() == 128, "deshacer la capa de ajuste")
patch_dialog(AdjustDialog, {"brightness": 40, "contrast": 0})
w.new_adjust_layer("brightness")
v1 = px(d4, 50, 50).red()
check(v1 > 160, f"capa de ajuste de brillo ({v1})")
patch_dialog(AdjustDialog, {"brightness": -40, "contrast": 0})
w.layers.list.setFocus()
w._edit_adjust(d4.active)
v2 = px(d4, 50, 50).red()
check(v2 < 100 and d4.layer.adjust["vals"]["brightness"] == -40, f"cambiar el ajuste de la capa ({v2})")
patch_dialog(AdjustDialog, {"brightness": 90, "contrast": 0}, ok=False)
nl = len(d4.layers)
w.new_adjust_layer("brightness")
check(len(d4.layers) == nl and px(d4, 50, 50).red() == v2, "cancelar una capa de ajuste nueva no deja nada")
# pintar en la máscara de la capa de ajuste (negro: quita el efecto)
w.set_color(QColor("black"))
w.select_tool("brush")
w.opts["brush"].update(size=30, hardness=100, opacity=100)
check(d4.painting_mask(), "en una capa de ajuste se pinta en su máscara")
drag(c4, [(150, 100), (151, 100)])
check(px(d4, 150, 100).red() == 128 and px(d4, 50, 50).red() == v2,
      "pintar de negro en la máscara quita el ajuste solo ahí")
d4.layer.opacity = 0.5
d4.commit("Opacidad")
v3 = px(d4, 50, 50).red()
check(abs(v3 - (128 + v2) / 2) <= 2, f"opacidad de la capa de ajuste ({v3})")

# ---- máscaras de capa
d5, c5 = gray_doc("Máscaras", 255)
d5.add_layer(L2("Roja", ops.from_rgba(np.dstack([np.full((200, 300), 255, np.uint8), np.zeros((200, 300), np.uint8),
                                                   np.zeros((200, 300), np.uint8),
                                                   np.full((200, 300), 255, np.uint8)]))))
d5.commit("Roja")
w.layer_action("mascara")
check(d5.layer.mask is not None and d5.painting_mask() and px(d5, 10, 10) == QColor(255, 0, 0),
      "añadir máscara (todo visible)")
w.set_color(QColor("black"))
drag(c5, [(100, 100), (101, 100)])
check(px(d5, 100, 100) == QColor(255, 255, 255) and px(d5, 10, 10) == QColor(255, 0, 0),
      "pintar de negro en la máscara oculta la capa")
check(ops.to_rgba(d5.layer.image)[100, 100, 0] == 255, "los píxeles de la capa siguen intactos")
check(d5.history[-1].label == "Pincel en la máscara", "paso del historial «Pincel en la máscara»")
w.set_color(QColor("white"), True)
w.select_tool("eraser")
w.opts["eraser"].update(size=30, hardness=100, opacity=100)
drag(c5, [(100, 100), (101, 100)])
check(px(d5, 100, 100) == QColor(255, 0, 0), "el borrador en la máscara vuelve a mostrar")
w.layer_action("mascara_invertir")
check(px(d5, 10, 10) == QColor(255, 255, 255), "invertir la máscara")
w.layer_action("mascara_on")
check(px(d5, 10, 10) == QColor(255, 0, 0), "desactivar la máscara")
w.layer_action("mascara_on")
w.adjust("invert")
check(px(d5, 10, 10) == QColor(255, 0, 0) and d5.history[-1].label.endswith("(máscara)"),
      "un ajuste con la máscara activa cambia la máscara")
w.choose_target(d5.active, False)
check(not d5.painting_mask(), "elegir pintar en la capa")
w.choose_target(d5.active, True)
w.layer_action("mascara_aplicar")
check(d5.layer.mask is None and ops.to_rgba(d5.layer.image)[10, 10, 3] == 255 and px(d5, 10, 10) == QColor(255, 0, 0),
      "aplicar la máscara")
d5.undo()
w.select_tool("marquee")
drag(c5, [(20, 20), (80, 80)])
d5.layer.mask = None
d5.commit("sin máscara")
w.layer_action("mascara_sel")
check(px(d5, 50, 50) == QColor(255, 0, 0) and px(d5, 150, 150) == QColor(255, 255, 255),
      "máscara a partir de la selección")
# la máscara acompaña a la capa al girar, voltear, recortar y transformar
before = ops.to_premul(d5.flattened())
w.rotate_image(90)
w.rotate_image(270)
w.flip_image(True)
w.flip_image(True)
check(np.array_equal(before, ops.to_premul(d5.flattened())), "girar y voltear la imagen respetan la máscara")
d5.transform_layer(d5.layer, 0.5, 0.5, 0)
d5.commit("Transformar")
check(d5.layer.mask.shape == (d5.layer.image.height(), d5.layer.image.width()), "transformar escala la máscara")
d5.undo()
w.quick_transform(angle=90)
check(d5.layer.mask.shape == (d5.layer.image.height(), d5.layer.image.width()), "girar la capa gira la máscara")
d5.undo()

# ---- guardar y abrir con máscaras y capas de ajuste
d5.add_layer(L2("Ajuste", ops.from_rgba(np.zeros((200, 300, 4), np.uint8))))
d5.layers.pop(d5.active)
d5.active = len(d5.layers) - 1
d5.new_adjust_layer("hue", {"hue": 120, "saturation": 0, "lightness": 0})
d5.layer.mask[:, :50] = 0
d5.commit("Ajuste")
flat5 = ops.to_premul(d5.flattened())
for ext in (".psd", ".ora"):
    p = os.path.join(OUT, "mascaras" + ext)
    fileio.save(d5, p)
    e = fileio.open_image(p)
    dif = int(np.abs(ops.to_premul(e.flattened()).astype(int) - flat5.astype(int)).max())
    ok = (len(e.layers) == len(d5.layers) and e.layers[-1].adjust and e.layers[-1].adjust["key"] == "hue"
          and e.layers[-2].mask is not None)
    check(ok and dif <= 2, f"guardar y abrir {ext} con máscara y capa de ajuste (dif. {dif})")

# ---- pincel corrector y corrector puntual
d6, c6 = gray_doc("Retoque", 200)
img = ops.to_rgba(d6.layers[0].image)
yy, xx = np.mgrid[0:200, 0:300]
img[..., 0] = img[..., 1] = img[..., 2] = (120 + xx * 0.3).astype(np.uint8)
img[95:106, 145:156, :3] = 0                   # mancha negra
d6.layers[0].image = ops.from_rgba(img)
d6.commit("Base")
w.select_tool("spot")
w.opts["spot"].update(size=24, hardness=80, opacity=100)
drag(c6, [(150, 100), (151, 100)])
v = px(d6, 150, 100).red()
check(abs(v - (120 + 150 * 0.3)) < 25, f"el corrector puntual borra la mancha ({v})")
d6.undo()
w.select_tool("heal")
click(c6, (60, 100), Qt.AltModifier)
drag(c6, [(150, 100), (151, 100)])
v = px(d6, 150, 100).red()
check(abs(v - (120 + 150 * 0.3)) < 25 and d6.history[-1].label == "Pincel corrector",
      f"el pincel corrector borra la mancha con el tono de alrededor ({v})")

# ---- sobreexponer, subexponer, esponja
d7, c7 = gray_doc("Tono", 128)
w.select_tool("tone")
w.opts["tone"].update(size=40, hardness=100, exposure=80, effect="dodge", range="midtones")
drag(c7, [(60, 100), (61, 100)])
check(px(d7, 60, 100).red() > 150 and px(d7, 200, 100).red() == 128, f"sobreexponer aclara ({px(d7, 60, 100).red()})")
w.opts["tone"]["effect"] = "burn"
drag(c7, [(200, 100), (201, 100)])
check(px(d7, 200, 100).red() < 110, f"subexponer oscurece ({px(d7, 200, 100).red()})")
w.set_color(QColor(220, 40, 40))
w.select_tool("brush")
w.opts["brush"].update(size=60)
drag(c7, [(150, 40), (151, 40)])
w.select_tool("tone")
w.opts["tone"].update(effect="desaturate", exposure=100)
drag(c7, [(150, 40), (151, 40)])
cc = px(d7, 150, 40)
check(abs(cc.red() - cc.green()) < 20, f"la esponja desatura ({cc.red()}, {cc.green()}, {cc.blue()})")

# ---- desenfocar, enfocar y dedo
d8, c8 = gray_doc("Enfoque", 255)
img = ops.to_rgba(d8.layers[0].image)
img[:, :, :3] = np.where(((xx // 4 + yy // 4) % 2 == 0)[..., None], 0, 255).astype(np.uint8)
d8.layers[0].image = ops.from_rgba(img)
d8.commit("Damero")
w.select_tool("focus")
w.opts["focus"].update(size=50, hardness=100, strength=100, effect="blur")
drag(c8, [(100, 100), (101, 100)])
reg = ops.to_rgba(d8.layers[0].image)[90:110, 90:110, 0].astype(int)
check(reg.std() < 60, f"desenfocar suaviza el damero (desv. {reg.std():.0f})")
d9, c9 = gray_doc("Dedo", 255)
img = ops.to_rgba(d9.layers[0].image)
img[:, :150, 1:3] = 0                           # mitad izquierda roja
d9.layers[0].image = ops.from_rgba(img)
d9.commit("Mitad")
w.select_tool("focus")
w.opts["focus"].update(size=30, hardness=100, strength=90, effect="smudge")
drag(c9, [(120, 100)] + [(120 + i * 5, 100) for i in range(1, 17)])
cc = px(d9, 170, 100)
check(cc.green() < 230 and cc.red() > 200, f"el dedo arrastra el rojo ({cc.red()}, {cc.green()}, {cc.blue()})")

# ================================================ 1.2: estilos, rango de color, sujeto, guías, pluma, licuar
from fotofacil.dialogs import ColorRangeDialog, LayerStyleDialog, LiquifyDialog  # noqa: E402


def send_screen(cv, kind, sp, mods=Qt.NoModifier):
    t = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}[kind]
    btn = Qt.LeftButton if kind != "move" else Qt.NoButton
    ev = QMouseEvent(t, QPointF(*sp), cv.mapToGlobal(QPointF(*sp)), btn,
                     Qt.LeftButton if kind != "release" else Qt.NoButton, mods)
    QApplication.sendEvent(cv, ev)


# ---- estilos de capa
d10, c10 = gray_doc("Estilos", 255)
sq = np.zeros((60, 60, 4), np.uint8)
sq[..., 2] = 200
sq[..., 3] = 255
d10.add_layer(L2("Cuadro", ops.from_rgba(sq), 100, 60))
d10.commit("Cuadro")
st = {"shadow": {"on": True, "color": "#000000", "opacity": 80, "angle": 90, "distance": 12, "size": 2},
      "stroke": {"on": True, "color": "#ff0000", "size": 3, "opacity": 100}}
patch_dialog(LayerStyleDialog, st)
w.layer_style()
check(d10.layer.style == st and px(d10, 130, 128).red() < 120, f"sombra paralela ({px(d10, 130, 128).red()})")
check(px(d10, 98, 90) == QColor(255, 0, 0), "trazo rojo alrededor de la capa")
check(px(d10, 130, 90).blue() == 200, "la capa sigue encima de sus efectos")
flat10 = ops.to_premul(d10.flattened())
for ext in (".psd", ".ora"):
    pth = os.path.join(OUT, "estilos" + ext)
    fileio.save(d10, pth)
    e = fileio.open_image(pth)
    dif = int(np.abs(ops.to_premul(e.flattened()).astype(int) - flat10.astype(int)).max())
    check(e.layers[-1].style == st and dif <= 1 and (e.layers[-1].x, e.layers[-1].y) == (100, 60),
          f"guardar y abrir {ext} con estilo de capa (dif. {dif})")
nl = len(d10.layers)
w.layer_action("combinar")
check(len(d10.layers) == nl - 1 and px(d10, 98, 90) == QColor(255, 0, 0), "combinar conserva el estilo en los píxeles")
d10.undo()
w.clear_layer_style()
check(d10.layer.style is None and px(d10, 98, 90) == QColor(255, 255, 255), "quitar el estilo de capa")

# ---- rango de color
d11, c11 = gray_doc("Rango", 255)
img = ops.to_rgba(d11.layers[0].image)
img[:, :150, :3] = (200, 30, 30)
img[:, 150:, :3] = (30, 60, 200)
d11.layers[0].image = ops.from_rgba(img)
d11.commit("Colores")
patch_dialog(ColorRangeDialog, {"color": (200, 30, 30), "fuzziness": 40, "mode": "new"})
w.color_range()
check(d11.selection is not None and d11.selection[100, 50] == 255 and d11.selection[100, 250] == 0,
      "rango de color selecciona el rojo")
dlg = ColorRangeDialog(w, img, QColor("blue"))
dlg._pick(10, 10)
check(dlg.rgb() == (200, 30, 30), "rango de color: clic en la miniatura toma el color")
dlg.deleteLater()

# ---- sujeto y eliminar fondo (modelo U²-Net local)
d12, c12 = gray_doc("Sujeto", 235, 320, 320)
img = ops.to_rgba(d12.layers[0].image)
yy2, xx2 = np.mgrid[0:320, 0:320]
disc = (xx2 - 160) ** 2 + (yy2 - 170) ** 2 < 85 ** 2
img[disc, :3] = (180, 60, 40)
img[(xx2 - 160) ** 2 + (yy2 - 60) ** 2 < 40 ** 2, :3] = (220, 170, 140)
d12.layers[0].image = ops.from_rgba(img)
d12.commit("Figura")
w.select_subject()
sel = d12.selection
check(sel is not None and sel[170, 160] > 200 and sel[10, 10] < 50, "seleccionar sujeto (centro dentro, esquina fuera)")
w.remove_background()
check(d12.layer.mask is not None and px(d12, 160, 170).alpha() > 200 and px(d12, 5, 5).alpha() < 60,
      "eliminar fondo con una máscara")

# ---- guías y reglas
d13, c13 = gray_doc("Guías", 255)
w.view_actions["rulers"].setChecked(True)
target = c13.to_screen(QPointF(120, 100))
send_screen(c13, "press", (target.x(), 8))
send_screen(c13, "move", (target.x(), target.y()))
send_screen(c13, "release", (target.x(), target.y()))
check(d13.guides == [("h", 100)], f"nueva guía arrastrando desde la regla ({d13.guides})")
d13.guides.append(("v", 120))
d13.commit("Guía")
w.select_tool("marquee")
drag(c13, [(122, 97), (200, 160)])
b = d13.selection_bounds()
check((b.x(), b.y()) == (120, 100), f"la selección se ajusta a las guías ({b.x()}, {b.y()})")
w.select_tool("move")
gp = c13.to_screen(QPointF(120, 50))
send_screen(c13, "press", (gp.x(), gp.y()))
send_screen(c13, "move", (5, gp.y()))
send_screen(c13, "release", (5, gp.y()))
check(("v", 120) not in d13.guides, "arrastrar una guía a la regla la borra")
pth = os.path.join(OUT, "guias.psd")
fileio.save(d13, pth)
check(fileio.open_image(pth).guides == d13.guides, "las guías se guardan en el PSD")
w.rotate_image(90)
check(d13.guides == [("v", 100)], f"girar la imagen gira las guías ({d13.guides})")
w.view_actions["rulers"].setChecked(False)

# ---- pluma
d14, c14 = gray_doc("Pluma", 255)
w.select_tool("pen")
for pt_ in ((50, 50), (200, 50), (200, 150)):
    click(c14, pt_)
drag(c14, [(50, 150), (20, 170)])            # punto con curva
click(c14, (50, 50))                        # cerrar
check(c14.path_closed and len(c14.path) == 4, "la pluma dibuja y cierra un trazado")
w.set_color(QColor(0, 0, 255))
w.path_paint(False)
check(px(d14, 120, 100) == QColor(0, 0, 255) and px(d14, 250, 100) == QColor(255, 255, 255), "rellenar el trazado")
w.path_selection()
check(d14.selection is not None and d14.selection[100, 120] == 255 and not c14.path, "trazado → selección")

# ---- licuar
d15, c15 = gray_doc("Licuar", 255)
img = ops.to_rgba(d15.layers[0].image)
img[:, 140:160, :3] = 0                      # barra negra vertical
d15.layers[0].image = ops.from_rgba(img)
d15.commit("Barra")


def liq_exec(self):
    for i in range(10):
        self.stroke((150 * self.scale + i * 3, 100 * self.scale), (3.0, 0.0))
    return LiquifyDialog.Accepted


orig_liq = LiquifyDialog.exec
LiquifyDialog.exec = liq_exec
w.liquify()
LiquifyDialog.exec = orig_liq
check(d15.history[-1].label == "Licuar" and px(d15, 165, 100).red() < 100 and px(d15, 150, 10).red() < 30,
      f"licuar empuja la barra ({px(d15, 165, 100).red()})")
CurvesDialog.exec, AdjustDialog.exec = orig_exec_c, orig_exec_a

for cv in w.canvases():
    cv.doc.dirty = False
w.close()
print()
print("TODO OK" if not fails else f"FALLOS: {len(fails)}")
sys.exit(1 if fails else 0)
