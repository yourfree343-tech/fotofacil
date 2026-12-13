"""Ventana principal de FotoFácil: menús, barras, herramientas, pestañas, paneles y operaciones."""
import json
import os

import numpy as np

from PySide6.QtCore import QPoint, QRect, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QImage, QKeySequence, QPainter
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QDockWidget, QFileDialog,
                               QFrame,
                               QHBoxLayout, QInputDialog, QLabel, QMainWindow, QMessageBox, QProgressDialog,
                               QPushButton, QSizePolicy, QSpinBox, QStackedWidget, QTabWidget, QToolBar,
                               QToolButton, QVBoxLayout, QWidget)

from . import APP_NAME, SETTINGS, __publisher__, __version__, fileio, icons, theme
from . import imageops as ops
from .canvas import PAINT_TOOLS, TOOL_NAMES, Canvas
from .dialogs import (AdjustDialog, CanvasSizeDialog, ColorRangeDialog, CurvesDialog, ExportDialog,
                      ImageSizeDialog, LayerPropsDialog, LayerStyleDialog, LiquifyDialog, NewImageDialog,
                      TextDialog, TransformDialog, render_text)
from .document import ImageDoc, Layer, new_image
from .icon import make_icon, make_pixmap
from .panels import ColorWell, HistoryPanel, LayersPanel

APP = APP_NAME
MAX_RECENT = 8

TOOLS = [  # clave, icono, atajo
    ("move", "move", "V"), ("marquee", "marquee", "M"), ("ellipse_sel", "marquee_ellipse", "Shift+M"),
    ("lasso", "lasso", "L"), ("wand", "wand", "W"), ("crop", "crop", "C"), ("eyedropper", "eyedropper", "I"),
    None,
    ("brush", "brush", "B"), ("eraser", "eraser", "E"), ("clone", "clone", "S"), ("heal", "heal", "J"),
    ("spot", "spot", "Shift+J"), ("tone", "dodge", "O"), ("focus", "focus_drop", "R"), ("bucket", "bucket", "G"),
    ("gradient", "gradient", "Shift+G"), ("shape", "shape", "U"), ("text", "text", "T"), ("pen", "pen", "P"),
    None,
    ("hand", "hand", "H"), ("zoom", "zoom", "Z"),
]

DEFAULT_OPTS = {
    "move": {"auto_select": False},
    "marquee": {}, "ellipse_sel": {}, "lasso": {},
    "wand": {"tolerance": 32, "contiguous": True, "sample_all": False},
    "crop": {"ratio": None},
    "eyedropper": {},
    "brush": {"size": 20, "hardness": 80, "opacity": 100},
    "eraser": {"size": 40, "hardness": 80, "opacity": 100},
    "clone": {"size": 40, "hardness": 50, "opacity": 100},
    "heal": {"size": 30, "hardness": 50, "opacity": 100},
    "spot": {"size": 24, "hardness": 60, "opacity": 100},
    "tone": {"size": 60, "hardness": 20, "exposure": 40, "effect": "dodge", "range": "midtones"},
    "focus": {"size": 40, "hardness": 30, "strength": 60, "effect": "blur"},
    "bucket": {"tolerance": 32, "contiguous": True, "sample_all": False, "opacity": 100},
    "gradient": {"type": "linear", "colors": "fg_bg", "opacity": 100, "reverse": False},
    "shape": {"kind": "rect", "fill": True, "stroke": False, "width": 6, "radius": 24, "opacity": 100},
    "text": {}, "hand": {}, "zoom": {}, "pen": {"width": 3},
}

HINTS = {
    "move": "Arrastra para mover la capa (o lo seleccionado). Flechas: 1 px; Mayús + flechas: 10 px.",
    "marquee": "Mayús: añadir a la selección · Alt: restar · Clic fuera: deseleccionar",
    "ellipse_sel": "Mayús: añadir a la selección · Alt: restar",
    "lasso": "Dibuja el contorno a mano alzada · Mayús: añadir · Alt: restar",
    "wand": "Clic en un color para seleccionarlo · Mayús: añadir · Alt: restar",
    "eyedropper": "Clic: color principal · Alt + clic: color secundario",
    "clone": "Alt + clic para elegir el origen; después pinta para copiarlo",
    "heal": "Alt + clic en una zona limpia; al pintar, copia su textura y la iguala al tono de lo que la rodea",
    "spot": "Pinta sobre granos, manchas o cables: al soltar se rellenan con lo que hay alrededor",
    "tone": "Pinta para aclarar (sobreexponer), oscurecer (subexponer) o cambiar la saturación (esponja)",
    "focus": "Pinta para desenfocar o enfocar una zona, o arrastra los colores con el dedo",
    "text": "Haz clic donde quieras el texto, o sobre un texto para editarlo",
    "hand": "Arrastra para moverte por la imagen (o mantén pulsada la barra espaciadora con cualquier herramienta)",
    "zoom": "Clic: acercar · Alt + clic: alejar · Ctrl + rueda: zoom en cualquier herramienta",
    "gradient": "Arrastra para trazar el degradado · Mayús: ángulos de 45°",
    "shape": "Arrastra para dibujar · Mayús: cuadrado, círculo o líneas a 45° · relleno = color principal",
    "bucket": "Clic para rellenar con el color principal",
    "pen": "Clic: punto · arrastrar: curva · clic en el primer punto: cerrar · Enter: selección · Esc: borrar",
}


def _spacer():
    w = QWidget()
    w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    return w


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        ini = os.environ.get("FOTOFACIL_INI")     # las pruebas usan un archivo aparte
        self.settings = QSettings(ini, QSettings.IniFormat) if ini else QSettings(*SETTINGS)
        self._iconed = []
        self.theme_mode = self.settings.value("theme", "system")
        self.pal = theme.palette_for(self.theme_mode)
        self.setWindowIcon(make_icon())
        self.resize(1440, 900)
        self.setAcceptDrops(True)
        self.opts = self._load_opts()
        self.fg = QColor(self.settings.value("color/fg", "#000000"))
        self.bg = QColor(self.settings.value("color/bg", "#ffffff"))
        self.view = {k: self.settings.value(f"view/{k}", d) in (True, "true")
                     for k, d in (("rulers", False), ("guides", True), ("snap", True))}
        self.tool = self.settings.value("tool", "brush")
        if self.tool not in DEFAULT_OPTS:
            self.tool = "brush"

        self.stack = QStackedWidget()
        self.welcome_host = QWidget()
        self.welcome_host.setObjectName("welcome")
        QVBoxLayout(self.welcome_host).setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.stack.addWidget(self.welcome_host)
        self.stack.addWidget(self.tabs)
        self.setCentralWidget(self.stack)

        self.layers = LayersPanel(self.pal)
        self.layers.action.connect(self.layer_action)
        self.layers.targetChosen.connect(self.choose_target)
        self.layers.adjustRequested.connect(self.new_adjust_layer)
        self.layer_dock = QDockWidget("Capas", self)
        self.layer_dock.setObjectName("capas")
        self.layer_dock.setWidget(self.layers)
        self.layer_dock.setFeatures(QDockWidget.DockWidgetClosable | QDockWidget.DockWidgetMovable)
        self.layer_dock.setMinimumWidth(260)
        self.addDockWidget(Qt.RightDockWidgetArea, self.layer_dock)
        self.history = HistoryPanel()
        self.hist_dock = QDockWidget("Historial", self)
        self.hist_dock.setObjectName("historial")
        self.hist_dock.setWidget(self.history)
        self.hist_dock.setFeatures(QDockWidget.DockWidgetClosable | QDockWidget.DockWidgetMovable)
        self.addDockWidget(Qt.RightDockWidgetArea, self.hist_dock)
        self.splitDockWidget(self.layer_dock, self.hist_dock, Qt.Vertical)
        self.resizeDocks([self.layer_dock, self.hist_dock], [560, 220], Qt.Vertical)
        self.resizeDocks([self.layer_dock], [280], Qt.Horizontal)

        self.doc_actions = []
        self._build_actions()
        self.status_pos = QLabel("")
        self.status_target = QLabel("")
        self.status_target.setObjectName("muted")
        self.status_size = QLabel("")
        self.status_zoom = QLabel("")
        for w in (self.status_target, self.status_pos, self.status_size, self.status_zoom):
            self.statusBar().addPermanentWidget(w)
        self.statusBar().setSizeGripEnabled(False)
        self.apply_theme(self.theme_mode)
        self.select_tool(self.tool)
        self._update_ui()
        state = self.settings.value("window/state")
        if state is not None:
            self.restoreState(state)
        if self.settings.value("update/auto", True) in (True, "true"):
            QTimer.singleShot(3000, lambda: self.check_updates(manual=False))

    # ================================================================ ajustes guardados
    def _load_opts(self):
        opts = json.loads(json.dumps(DEFAULT_OPTS))
        try:
            saved = json.loads(self.settings.value("tool/opts", "{}"))
            for k, v in saved.items():
                if k in opts and isinstance(v, dict):
                    opts[k].update({kk: vv for kk, vv in v.items() if kk in opts[k]})
        except Exception:
            pass
        return opts

    def _save_opts(self):
        self.settings.setValue("tool/opts", json.dumps(self.opts))

    # ================================================================ documento actual
    @property
    def canvas(self):
        w = self.tabs.currentWidget()
        return w if isinstance(w, Canvas) else None

    @property
    def doc(self):
        c = self.canvas
        return c.doc if c else None

    def canvases(self):
        return [self.tabs.widget(i) for i in range(self.tabs.count())]

    # ================================================================ tema e iconos
    def _ic(self, obj, name, size=20):
        obj.setIcon(icons.icon(name, self.pal, size))
        self._iconed.append((obj, name, size))
        return obj

    def apply_theme(self, mode):
        self.theme_mode = mode
        self.settings.setValue("theme", mode)
        self.pal = theme.apply(QApplication.instance(), mode)
        alive = []
        for obj, name, size in self._iconed:
            try:
                obj.setIcon(icons.icon(name, self.pal, size))
                alive.append((obj, name, size))
            except RuntimeError:
                pass
        self._iconed = alive
        self.theme_btn.setIcon(icons.icon("sun" if self.pal["dark"] else "moon", self.pal))
        for c in self.canvases():
            c.set_theme(self.pal)
        self.layers.set_theme(self.pal)
        for k, a in self.theme_actions.items():
            a.setChecked(k == mode)
        self._build_welcome()

    def toggle_theme(self):
        self.apply_theme("light" if self.pal["dark"] else "dark")

    # ================================================================ bienvenida
    def recent_files(self):
        v = self.settings.value("recent", [])
        if isinstance(v, str):
            v = [v]
        return [p for p in (v or []) if os.path.exists(p)]

    def add_recent(self, path):
        path = os.path.abspath(path)
        r = [p for p in self.recent_files() if os.path.abspath(p) != path]
        self.settings.setValue("recent", ([path] + r)[:MAX_RECENT])

    def _build_welcome(self):
        lay = self.welcome_host.layout()
        while lay.count():
            w = lay.takeAt(0).widget()
            if w:
                w.deleteLater()
        outer = QWidget()
        ol = QHBoxLayout(outer)
        ol.addStretch(1)
        col = QWidget()
        col.setMaximumWidth(780)
        col.setMinimumWidth(560)
        cl = QVBoxLayout(col)
        cl.setSpacing(18)
        cl.addStretch(1)
        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(make_pixmap(128).scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        head.addWidget(logo)
        tl = QVBoxLayout()
        t = QLabel(APP)
        t.setObjectName("title")
        s = QLabel("Retoca tus fotos y crea imágenes con capas, pinceles, ajustes y filtros.")
        s.setObjectName("subtitle")
        tl.addWidget(t)
        tl.addWidget(s)
        head.addLayout(tl)
        head.addStretch()
        cl.addLayout(head)
        row = QHBoxLayout()
        row.setSpacing(12)
        for text, ic, slot, primary in (("Abrir imagen", "open", self.open_dialog, True),
                                        ("Nueva imagen", "file_plus", self.new_dialog, False),
                                        ("Pegar imagen", "copy", self.paste_new, False)):
            b = QPushButton("  " + text)
            b.setObjectName("bigaction")
            b.setIconSize(QSize(22, 22))
            if primary:
                b.setProperty("primary", True)
                b.setIcon(icons.icon(ic, dict(self.pal, text=self.pal["accent_text"]), 22))
            else:
                self._ic(b, ic, 22)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(slot)
            row.addWidget(b, 1)
        cl.addLayout(row)
        drop = QFrame()
        drop.setObjectName("dropzone")
        dl = QVBoxLayout(drop)
        dl.setContentsMargins(20, 26, 20, 26)
        di = QLabel()
        di.setPixmap(icons.pixmap("drop", self.pal["muted"], 34))
        di.setAlignment(Qt.AlignCenter)
        dt = QLabel("Arrastra aquí tus fotos (JPG, PNG, WebP, PSD…)")
        dt.setObjectName("subtitle")
        dt.setAlignment(Qt.AlignCenter)
        dl.addWidget(di)
        dl.addWidget(dt)
        cl.addWidget(drop)
        rec = self.recent_files()
        if rec:
            sec = QLabel("RECIENTES")
            sec.setObjectName("section")
            cl.addWidget(sec)
            card = QFrame()
            card.setObjectName("card")
            rl = QVBoxLayout(card)
            rl.setContentsMargins(6, 6, 6, 6)
            rl.setSpacing(0)
            for p in rec:
                b = QPushButton(f"  {os.path.basename(p)}")
                b.setFlat(True)
                b.setProperty("flat", True)
                b.setToolTip(p)
                b.setIconSize(QSize(18, 18))
                self._ic(b, "image", 18)
                b.setCursor(Qt.PointingHandCursor)
                b.clicked.connect(lambda _=False, p=p: self.open_path(p))
                h = QHBoxLayout()
                h.setContentsMargins(0, 0, 0, 0)
                h.addWidget(b, 1)
                folder = QLabel()
                folder.setObjectName("muted")
                folder.setMaximumWidth(330)
                folder.setText(folder.fontMetrics().elidedText(os.path.dirname(p), Qt.ElideMiddle, 320))
                h.addWidget(folder)
                h.addSpacing(10)
                rl.addLayout(h)
            cl.addWidget(card)
        cl.addStretch(2)
        foot = QLabel(f"Versión {__version__} · {__publisher__}")
        foot.setObjectName("muted")
        foot.setAlignment(Qt.AlignCenter)
        cl.addWidget(foot)
        ol.addWidget(col, 4)
        ol.addStretch(1)
        lay.addWidget(outer)

    # ================================================================ acciones, menús y barras
    def _act(self, text, slot, shortcut=None, needs_doc=True, tip=None, icon=None):
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if tip or shortcut:
            sc = QKeySequence(shortcut).toString(QKeySequence.NativeText) if shortcut else ""
            a.setToolTip(f"{tip or text.rstrip('…')}" + (f"  ({sc})" if sc else ""))
        if icon:
            self._ic(a, icon)
        a.triggered.connect(lambda _=False: slot())
        if needs_doc:
            self.doc_actions.append(a)
        return a

    def _tbtn(self, action):
        b = QToolButton()
        b.setDefaultAction(action)
        b.setIconSize(QSize(18, 18))
        b.setAutoRaise(True)
        return b

    def _build_actions(self):
        A = self._act
        mb = self.menuBar()
        # ----- Archivo
        m = mb.addMenu("&Archivo")
        self.a_new = A("Nueva…", self.new_dialog, "Ctrl+N", False, icon="file_plus")
        self.a_open = A("Abrir…", self.open_dialog, "Ctrl+O", False, icon="open")
        m.addAction(self.a_new)
        m.addAction(self.a_open)
        self.recent_menu = m.addMenu("Abrir recientes")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addSeparator()
        self.a_save = A("Guardar", self.save, "Ctrl+S", icon="save")
        m.addAction(self.a_save)
        m.addAction(A("Guardar como…", self.save_as, "Ctrl+Shift+S"))
        self.a_export = A("Exportar como…", self.export, "Ctrl+Alt+Shift+W", icon="export",
                          tip="Exportar una copia en PNG, JPG o WebP")
        m.addAction(self.a_export)
        self.a_print = A("Imprimir…", self.print_image, "Ctrl+P", icon="print", tip="Imprimir la imagen (Ctrl+P)")
        m.addAction(self.a_print)
        m.addSeparator()
        m.addAction(A("Colocar imagen como capa…", self.place_image, "Ctrl+Shift+P"))
        m.addSeparator()
        m.addAction(A("Cerrar", lambda: self.close_tab(self.tabs.currentIndex()), "Ctrl+W"))
        m.addAction(A("Salir", self.close, "Ctrl+Q", False))
        # ----- Editar
        m = mb.addMenu("&Editar")
        self.a_undo = A("Deshacer", lambda: self.doc.undo(), "Ctrl+Z", icon="undo")
        self.a_redo = A("Rehacer", lambda: self.doc.redo(), "Ctrl+Y", icon="redo")
        self.a_redo2 = A("Rehacer", lambda: self.doc.redo(), "Ctrl+Shift+Z")
        self.addAction(self.a_redo2)
        m.addAction(self.a_undo)
        m.addAction(self.a_redo)
        m.addSeparator()
        m.addAction(A("Cortar", self.cut, "Ctrl+X"))
        m.addAction(A("Copiar", self.copy, "Ctrl+C"))
        m.addAction(A("Copiar combinado", self.copy_merged, "Ctrl+Shift+C"))
        m.addAction(A("Pegar", self.paste, "Ctrl+V", False))
        m.addAction(A("Pegar como imagen nueva", self.paste_new, "Ctrl+Alt+V", False))
        m.addSeparator()
        m.addAction(A("Borrar lo seleccionado", self.clear_selection_pixels, "Delete"))
        m.addAction(A("Rellenar con el color principal", lambda: self.fill(False), "Alt+Backspace"))
        m.addAction(A("Rellenar con el color secundario", lambda: self.fill(True), "Ctrl+Backspace"))
        m.addSeparator()
        m.addAction(A("Intercambiar colores", self.swap_colors, "X", False))
        m.addAction(A("Colores por defecto (negro y blanco)", self.reset_colors, "D", False))
        # ----- Imagen
        m = mb.addMenu("&Imagen")
        adj = m.addMenu("Ajustes")
        for text, key, sc in (("Brillo y contraste…", "brightness", None), ("Niveles…", "levels", "Ctrl+L"),
                              ("Curvas…", "curves", "Ctrl+M"), ("Exposición…", "exposure", None),
                              ("Tono y saturación…", "hue", "Ctrl+U"), ("Intensidad…", "vibrance", None),
                              ("Temperatura y tinte…", "temperature", None), (None, None, None),
                              ("Blanco y negro", "grayscale", "Ctrl+Shift+U"), ("Sepia…", "sepia", None),
                              ("Invertir colores", "invert", "Ctrl+I"), ("Umbral…", "threshold", None),
                              ("Posterizar…", "posterize", None)):
            if text is None:
                adj.addSeparator()
                continue
            adj.addAction(A(text, lambda k=key: self.adjust(k), sc))
        m.addAction(A("Corrección automática", lambda: self.adjust("auto"), "Ctrl+Shift+L"))
        m.addSeparator()
        m.addAction(A("Tamaño de imagen…", self.image_size, "Ctrl+Alt+I"))
        m.addAction(A("Tamaño del lienzo…", self.canvas_size, "Ctrl+Alt+C"))
        rot = m.addMenu("Girar imagen")
        rot.addAction(A("90° a la derecha", lambda: self.rotate_image(90)))
        rot.addAction(A("90° a la izquierda", lambda: self.rotate_image(270)))
        rot.addAction(A("180°", lambda: self.rotate_image(180)))
        rot.addSeparator()
        rot.addAction(A("Voltear horizontal", lambda: self.flip_image(True)))
        rot.addAction(A("Voltear vertical", lambda: self.flip_image(False)))
        m.addSeparator()
        m.addAction(A("Recortar a la selección", self.crop_to_selection))
        m.addAction(A("Recortar bordes transparentes", self.trim))
        # ----- Capa
        m = mb.addMenu("&Capa")
        m.addAction(A("Nueva capa", lambda: self.layer_action("nueva"), "Ctrl+Shift+N"))
        m.addAction(A("Duplicar capa", lambda: self.layer_action("duplicar")))
        m.addAction(A("Capa vía copiar", lambda: self.layer_action("via_copiar"), "Ctrl+J"))
        m.addAction(A("Capa vía cortar", lambda: self.layer_action("via_cortar"), "Ctrl+Shift+J"))
        m.addAction(A("Eliminar capa", lambda: self.layer_action("borrar")))
        m.addSeparator()
        self.adjust_menu = m.addMenu("Nueva capa de ajuste")
        self._fill_adjust_menu(self.adjust_menu)
        mm = m.addMenu("Máscara de capa")
        mm.addAction(A("Añadir: mostrar todo", lambda: self.layer_action("mascara")))
        mm.addAction(A("Añadir: ocultar todo", lambda: self.layer_action("mascara_ocultar")))
        mm.addAction(A("Añadir a partir de la selección", lambda: self.layer_action("mascara_sel")))
        mm.addSeparator()
        self.a_edit_mask = A("Pintar en la máscara", lambda: self.layer_action("editar_mascara"))
        self.a_edit_mask.setCheckable(True)
        mm.addAction(self.a_edit_mask)
        mm.addAction(A("Activar o desactivar la máscara", lambda: self.layer_action("mascara_on")))
        mm.addAction(A("Invertir la máscara", lambda: self.layer_action("mascara_invertir")))
        mm.addSeparator()
        mm.addAction(A("Aplicar la máscara", lambda: self.layer_action("mascara_aplicar")))
        mm.addAction(A("Eliminar la máscara", lambda: self.layer_action("mascara_borrar")))
        m.addAction(A("Estilo de capa…", self.layer_style, tip="Sombra, resplandor, trazo y color"))
        m.addAction(A("Quitar el estilo de capa", self.clear_layer_style))
        m.addAction(A("Eliminar fondo", self.remove_background,
                      tip="Oculta el fondo con una máscara (calculado en este PC, sin internet)"))
        m.addSeparator()
        m.addAction(A("Propiedades de la capa…", lambda: self.layer_action("propiedades")))
        m.addAction(A("Transformar capa…", self.transform_layer, "Ctrl+T"))
        tr = m.addMenu("Girar o voltear capa")
        tr.addAction(A("90° a la derecha", lambda: self.quick_transform(angle=90)))
        tr.addAction(A("90° a la izquierda", lambda: self.quick_transform(angle=-90)))
        tr.addAction(A("180°", lambda: self.quick_transform(angle=180)))
        tr.addSeparator()
        tr.addAction(A("Voltear horizontal", lambda: self.quick_transform(sx=-1)))
        tr.addAction(A("Voltear vertical", lambda: self.quick_transform(sy=-1)))
        m.addSeparator()
        m.addAction(A("Subir la capa", lambda: self.layer_action("subir"), "Ctrl+]"))
        m.addAction(A("Bajar la capa", lambda: self.layer_action("bajar"), "Ctrl+["))
        m.addSeparator()
        m.addAction(A("Combinar hacia abajo", lambda: self.layer_action("combinar"), "Ctrl+E"))
        m.addAction(A("Combinar visibles", lambda: self.layer_action("visibles"), "Ctrl+Shift+E"))
        m.addAction(A("Aplanar imagen", lambda: self.layer_action("aplanar")))
        # ----- Selección
        m = mb.addMenu("&Selección")
        m.addAction(A("Todo", self.select_all, "Ctrl+A"))
        m.addAction(A("Deseleccionar", self.deselect, "Ctrl+D"))
        m.addAction(A("Invertir", self.invert_selection, "Ctrl+Shift+I"))
        m.addAction(A("Seleccionar el contenido de la capa", self.select_layer_pixels))
        m.addAction(A("Sujeto", self.select_subject, tip="Selecciona la persona u objeto principal de la foto"))
        m.addAction(A("Rango de color…", self.color_range))
        m.addSeparator()
        m.addAction(A("Calar (bordes suaves)…", lambda: self.modify_selection("feather"), "Shift+F6"))
        m.addAction(A("Expandir…", lambda: self.modify_selection("grow")))
        m.addAction(A("Contraer…", lambda: self.modify_selection("shrink")))
        # ----- Filtro
        m = mb.addMenu("&Filtro")
        for text, key in (("Desenfoque gaussiano…", "blur"), ("Desenfoque de movimiento…", "motion"),
                          ("Enfocar…", "sharpen"), (None, None), ("Añadir ruido…", "noise"),
                          ("Reducir ruido…", "denoise"), ("Mediana…", "median"), (None, None),
                          ("Pixelar…", "pixelate"), ("Viñeta…", "vignette"), ("Relieve…", "emboss"),
                          ("Bordes (dibujo)", "edges")):
            if text is None:
                m.addSeparator()
                continue
            m.addAction(A(text, lambda k=key: self.adjust(k)))
        m.addSeparator()
        m.addAction(A("Licuar…", self.liquify, "Ctrl+Shift+X"))
        # ----- Ver
        m = mb.addMenu("&Ver")
        self.a_zin = A("Acercar", lambda: self.canvas.zoom_step(1), "Ctrl++", icon="zoom_in")
        self.a_zout = A("Alejar", lambda: self.canvas.zoom_step(-1), "Ctrl+-", icon="zoom_out")
        self.a_fit = A("Ajustar a la ventana", lambda: self.canvas.fit(allow_up=True), "Ctrl+0", icon="fit")
        self.a_100 = A("Tamaño real (100 %)", lambda: self.canvas.actual_size(), "Ctrl+1")
        za = A("Acercar", lambda: self.canvas.zoom_step(1), "Ctrl+=")
        self.addAction(za)
        for a in (self.a_zin, self.a_zout, self.a_fit, self.a_100):
            m.addAction(a)
        m.addSeparator()
        self.view_actions = {}
        for key, text, sc in (("rulers", "Reglas", "Ctrl+R"), ("guides", "Mostrar las guías", "Ctrl+;"),
                              ("snap", "Ajustar a guías y bordes", "Ctrl+Shift+;")):
            a = QAction(text, self, checkable=True)
            a.setShortcut(QKeySequence(sc))
            a.setChecked(self.view[key])
            a.toggled.connect(lambda v, k=key: self.set_view(k, v))
            m.addAction(a)
            self.view_actions[key] = a
        m.addAction(A("Nueva guía…", self.new_guide))
        m.addAction(A("Borrar las guías", self.clear_guides))
        m.addSeparator()
        m.addAction(self.layer_dock.toggleViewAction())
        m.addAction(self.hist_dock.toggleViewAction())
        m.addSeparator()
        tm = m.addMenu("Tema")
        self.theme_actions = {}
        grp = QActionGroup(self)
        for key, text in (("system", "Como Windows"), ("light", "Claro"), ("dark", "Oscuro")):
            a = QAction(text, self, checkable=True)
            a.triggered.connect(lambda _=False, k=key: self.apply_theme(k))
            grp.addAction(a)
            tm.addAction(a)
            self.theme_actions[key] = a
        # ----- Ayuda
        m = mb.addMenu("A&yuda")
        m.addAction(A("Atajos de teclado", self.show_shortcuts, "F1", False))
        m.addSeparator()
        m.addAction(A("Buscar actualizaciones…", lambda: self.check_updates(manual=True), None, False, icon="update"))
        self.a_autoupd = QAction("Buscar actualizaciones al iniciar", self, checkable=True)
        self.a_autoupd.setChecked(self.settings.value("update/auto", True) in (True, "true"))
        self.a_autoupd.toggled.connect(lambda v: self.settings.setValue("update/auto", v))
        m.addAction(self.a_autoupd)
        m.addSeparator()
        m.addAction(A("Acerca de FotoFácil", self.about, None, False))

        # ----- atajos sin menú: herramientas, tamaño del pincel
        self.tool_actions = {}
        for t in TOOLS:
            if t is None:
                continue
            key, ic, sc = t
            a = QAction(TOOL_NAMES[key], self, checkable=True)
            a.setShortcut(QKeySequence(sc))
            a.setToolTip(f"{TOOL_NAMES[key]}  ({QKeySequence(sc).toString(QKeySequence.NativeText)})")
            self._ic(a, ic)
            a.triggered.connect(lambda _=False, k=key: self.select_tool(k))
            self.tool_actions[key] = a
            self.addAction(a)
        grp = QActionGroup(self)
        for a in self.tool_actions.values():
            grp.addAction(a)
        for sc, d in (("[", -1), ("]", 1)):
            a = QAction(self)
            a.setShortcut(QKeySequence(sc))
            a.triggered.connect(lambda _=False, d=d: self.change_size(d))
            self.addAction(a)

        # ----- barra superior
        tb = QToolBar("Principal")
        tb.setObjectName("header")
        tb.setMovable(False)
        tb.setIconSize(QSize(20, 20))
        self.addToolBar(Qt.TopToolBarArea, tb)
        for a in (self.a_new, self.a_open, self.a_save, self.a_export, self.a_print):
            tb.addAction(a)
        tb.addSeparator()
        tb.addAction(self.a_undo)
        tb.addAction(self.a_redo)
        tb.addWidget(_spacer())
        pill = QWidget()
        pill.setObjectName("pill")
        pl = QHBoxLayout(pill)
        pl.setContentsMargins(4, 2, 4, 2)
        pl.setSpacing(2)
        pl.addWidget(self._tbtn(self.a_zout))
        self.zoom_label = QLabel("100 %")
        self.zoom_label.setMinimumWidth(56)
        self.zoom_label.setAlignment(Qt.AlignCenter)
        pl.addWidget(self.zoom_label)
        pl.addWidget(self._tbtn(self.a_zin))
        pl.addWidget(self._tbtn(self.a_fit))
        tb.addWidget(pill)
        tb.addWidget(_spacer())
        self.theme_btn = QToolButton()
        self.theme_btn.setToolTip("Cambiar entre tema claro y oscuro")
        self.theme_btn.clicked.connect(self.toggle_theme)
        tb.addWidget(self.theme_btn)
        self.addToolBarBreak(Qt.TopToolBarArea)
        # ----- barra de opciones de la herramienta
        self.props = QToolBar("Opciones de la herramienta")
        self.props.setObjectName("props")
        self.props.setMovable(False)
        self.addToolBar(Qt.TopToolBarArea, self.props)
        # ----- barra de herramientas (izquierda)
        rail = QToolBar("Herramientas")
        rail.setObjectName("rail")
        rail.setMovable(False)
        rail.setIconSize(QSize(20, 20))
        self.addToolBar(Qt.LeftToolBarArea, rail)
        for t in TOOLS:
            if t is None:
                rail.addSeparator()
            else:
                rail.addAction(self.tool_actions[t[0]])
        rail.addSeparator()
        self.well = ColorWell()
        self.well.set_colors(self.fg, self.bg)
        self.well.clickedColor.connect(self.choose_color)
        self.well.swapRequested.connect(self.swap_colors)
        self.well.resetRequested.connect(self.reset_colors)
        wrap = QWidget()
        wl = QHBoxLayout(wrap)
        wl.setContentsMargins(0, 4, 0, 4)
        wl.addWidget(self.well)
        rail.addWidget(wrap)

    def _fill_adjust_menu(self, menu):
        for key in ops.ADJUST_LAYER_KEYS:
            title = ops.ADJUST[key][0]
            menu.addAction(self._act(title + ("…" if ops.ADJUST[key][2] else ""),
                                     lambda k=key: self.new_adjust_layer(k)))

    def _fill_recent(self):
        self.recent_menu.clear()
        rec = self.recent_files()
        if not rec:
            a = self.recent_menu.addAction("(ninguno)")
            a.setEnabled(False)
        for p in rec:
            a = self.recent_menu.addAction(os.path.basename(p))
            a.setToolTip(p)
            a.triggered.connect(lambda _=False, p=p: self.open_path(p))

    # ================================================================ herramientas y opciones
    def select_tool(self, key):
        self.tool = key
        self.settings.setValue("tool", key)
        if key in self.tool_actions:
            self.tool_actions[key].setChecked(True)
        for c in self.canvases():
            c.set_tool(key)
        self._build_props()
        if key == "crop" and self.canvas:
            self.canvas.crop_start_full()

    def _build_props(self):
        tb = self.props
        tb.clear()
        key = self.tool
        o = self.opts[key]
        name = QLabel(TOOL_NAMES[key])
        name.setObjectName("toolname")
        tb.addWidget(name)
        tb.addSeparator()

        def label(text):
            l = QLabel(text)
            l.setObjectName("muted")
            tb.addWidget(l)

        def spin(k, text, lo, hi, suffix=""):
            label(text)
            s = QSpinBox()
            s.setRange(lo, hi)
            s.setSuffix(suffix)
            s.setValue(int(o[k]))
            s.valueChanged.connect(lambda v: (o.__setitem__(k, v), self._save_opts(), self._refresh_cursor()))
            s.setFixedWidth(84)
            tb.addWidget(s)
            sp = QWidget()
            sp.setFixedWidth(10)
            tb.addWidget(sp)
            return s

        def check(k, text):
            c = QCheckBox(text)
            c.setChecked(bool(o[k]))
            c.toggled.connect(lambda v: (o.__setitem__(k, v), self._save_opts()))
            tb.addWidget(c)
            sp = QWidget()
            sp.setFixedWidth(10)
            tb.addWidget(sp)

        def combo(k, text, items):
            if text:
                label(text)
            c = QComboBox()
            for val, t in items:
                c.addItem(t, val)
            vals = [v for v, _ in items]
            c.setCurrentIndex(vals.index(o[k]) if o[k] in vals else 0)
            c.currentIndexChanged.connect(lambda i: (o.__setitem__(k, c.itemData(i)), self._save_opts()))
            tb.addWidget(c)
            sp = QWidget()
            sp.setFixedWidth(10)
            tb.addWidget(sp)
            return c

        if key in ("brush", "eraser", "clone", "heal", "spot"):
            self.size_spin = spin("size", "Tamaño", 1, 1000, " px")
            spin("hardness", "Dureza", 0, 100, " %")
            spin("opacity", "Opacidad", 1, 100, " %")
        elif key == "tone":
            combo("effect", "Efecto", [("dodge", "Sobreexponer (aclarar)"), ("burn", "Subexponer (oscurecer)"),
                                       ("sponge", "Esponja: saturar"), ("desaturate", "Esponja: desaturar")])
            combo("range", "Zona", [("shadows", "Sombras"), ("midtones", "Medios tonos"), ("highlights", "Luces")])
            self.size_spin = spin("size", "Tamaño", 1, 1000, " px")
            spin("hardness", "Dureza", 0, 100, " %")
            spin("exposure", "Intensidad", 1, 100, " %")
        elif key == "focus":
            combo("effect", "Efecto", [("blur", "Desenfocar"), ("sharpen", "Enfocar"), ("smudge", "Dedo")])
            self.size_spin = spin("size", "Tamaño", 1, 1000, " px")
            spin("hardness", "Dureza", 0, 100, " %")
            spin("strength", "Intensidad", 1, 100, " %")
        elif key == "move":
            check("auto_select", "Elegir la capa al hacer clic")
        elif key in ("wand", "bucket"):
            spin("tolerance", "Tolerancia", 0, 255)
            check("contiguous", "Contiguo")
            check("sample_all", "Todas las capas")
            if key == "bucket":
                spin("opacity", "Opacidad", 1, 100, " %")
        elif key == "gradient":
            combo("type", "Tipo", [("linear", "Lineal"), ("radial", "Radial")])
            combo("colors", "Colores", [("fg_bg", "Principal → secundario"), ("fg_clear", "Principal → transparente")])
            check("reverse", "Invertir")
            spin("opacity", "Opacidad", 1, 100, " %")
        elif key == "shape":
            combo("kind", "Forma", [("rect", "Rectángulo"), ("round", "Rectángulo redondeado"),
                                    ("ellipse", "Elipse"), ("line", "Línea"), ("arrow", "Flecha")])
            check("fill", "Relleno")
            check("stroke", "Contorno (color secundario)")
            spin("width", "Grosor", 1, 500, " px")
            spin("opacity", "Opacidad", 1, 100, " %")
        elif key == "pen":
            for text, slot in (("Hacer selección", self.path_selection), ("Rellenar", lambda: self.path_paint(False)),
                               ("Contornear", lambda: self.path_paint(True))):
                b = QPushButton(text)
                b.clicked.connect(slot)
                tb.addWidget(b)
                sp = QWidget()
                sp.setFixedWidth(6)
                tb.addWidget(sp)
            spin("width", "Grosor del contorno", 1, 200, " px")
            b = QPushButton("Borrar trazado")
            b.clicked.connect(lambda: self.canvas and self.canvas.clear_path())
            tb.addWidget(b)
            sp = QWidget()
            sp.setFixedWidth(10)
            tb.addWidget(sp)
        elif key == "crop":
            combo("ratio", "Proporción", [(None, "Libre"), ("original", "Original"), (1.0, "1:1"), (4 / 3, "4:3"),
                                          (3 / 4, "3:4"), (3 / 2, "3:2"), (16 / 9, "16:9"), (9 / 16, "9:16")])
            self.crop_apply = QPushButton("Recortar")
            self.crop_apply.setProperty("primary", True)
            self.crop_apply.clicked.connect(lambda: self.canvas and self.canvas.cropApply())
            self.crop_cancel = QPushButton("Cancelar")
            self.crop_cancel.clicked.connect(lambda: self.canvas and self.canvas.cropCancel())
            tb.addWidget(self.crop_apply)
            sp = QWidget()
            sp.setFixedWidth(6)
            tb.addWidget(sp)
            tb.addWidget(self.crop_cancel)
            self._crop_buttons(self.canvas is not None and self.canvas.crop_rect is not None)
            label("    Enter: recortar · Esc: cancelar")
        hint = HINTS.get(key)
        if hint:
            h = QLabel(hint)
            h.setObjectName("hint")
            tb.addWidget(h)

    def _crop_buttons(self, on):
        for n in ("crop_apply", "crop_cancel"):
            b = getattr(self, n, None)
            try:
                if b is not None:
                    b.setEnabled(on)
            except RuntimeError:
                pass

    def _refresh_cursor(self):
        if self.canvas:
            self.canvas._update_cursor()
            self.canvas.update()

    def change_size(self, direction):
        if self.tool not in PAINT_TOOLS:
            return
        o = self.opts[self.tool]
        s = o["size"]
        step = 1 if s < 10 else 5 if s < 50 else 10 if s < 200 else 50
        o["size"] = max(1, min(1000, s + direction * step))
        try:
            self.size_spin.setValue(o["size"])
        except (AttributeError, RuntimeError):
            pass
        self._save_opts()
        self._refresh_cursor()

    # ================================================================ colores
    def colors(self):
        return self.fg, self.bg

    def set_color(self, c, secondary=False):
        if secondary:
            self.bg = QColor(c)
        else:
            self.fg = QColor(c)
        self.well.set_colors(self.fg, self.bg)
        self.settings.setValue("color/fg", self.fg.name())
        self.settings.setValue("color/bg", self.bg.name())

    def choose_color(self, secondary):
        cur = self.bg if secondary else self.fg
        c = QColorDialog.getColor(cur, self, "Color secundario" if secondary else "Color principal")
        if c.isValid():
            self.set_color(c, secondary)

    def swap_colors(self):
        self.fg, self.bg = self.bg, self.fg
        self.set_color(self.fg)

    def reset_colors(self):
        self.fg, self.bg = QColor("black"), QColor("white")
        self.set_color(self.fg)

    # ================================================================ pestañas y estado
    def add_doc(self, doc):
        c = Canvas(doc, self.opts, self.colors, self.pal)
        c.view = self.view
        c.set_tool(self.tool)
        c.message.connect(lambda m: self.statusBar().showMessage(m, 6000))
        c.cursorInfo.connect(self.status_pos.setText)
        c.zoomChanged.connect(lambda z, c=c: c is self.canvas and self._show_zoom(z))
        c.colorPicked.connect(self.set_color)
        c.textRequested.connect(self.text_tool)
        c.cropRequested.connect(self.apply_crop)
        c.cropChanged.connect(self._crop_buttons)
        doc.historyChanged.connect(lambda c=c: self._doc_state(c))
        doc.layersChanged.connect(lambda c=c: c is self.canvas and self._update_ui())
        doc.sizeChanged.connect(lambda c=c: c is self.canvas and self._update_status())
        i = self.tabs.addTab(c, doc.name)
        self.tabs.setTabToolTip(i, doc.path or doc.name)
        self.tabs.setCurrentIndex(i)
        self.stack.setCurrentWidget(self.tabs)
        if self.tool == "crop":
            c.crop_start_full()
        c.setFocus()
        return c

    def _tab_changed(self, i):
        c = self.canvas
        self.layers.set_doc(c.doc if c else None)
        self.history.set_doc(c.doc if c else None)
        if c:
            c.set_tool(self.tool)
            self._show_zoom(c.zoom)
            self._crop_buttons(c.crop_rect is not None)
        else:
            self.stack.setCurrentWidget(self.welcome_host)
            self._build_welcome()
        self._update_ui()

    def _doc_state(self, c):
        i = self.tabs.indexOf(c)
        if i >= 0:
            self.tabs.setTabText(i, ("● " if c.doc.dirty else "") + c.doc.name)
        if c is self.canvas:
            self._update_ui()

    def _show_zoom(self, z):
        self.zoom_label.setText(f"{z * 100:.0f} %" if z >= 0.1 else f"{z * 100:.1f} %")
        self.status_zoom.setText(self.zoom_label.text())

    def _update_status(self):
        d = self.doc
        self.status_size.setText(f"{d.width} × {d.height} px" if d else "")

    def _update_ui(self):
        d = self.doc
        on = d is not None
        for a in self.doc_actions:
            a.setEnabled(on)
        if on:
            self.a_undo.setEnabled(d.can_undo())
            self.a_redo.setEnabled(d.can_redo())
            self.a_redo2.setEnabled(d.can_redo())
            self.a_undo.setText(f"Deshacer «{d.history[d.pos].label}»" if d.can_undo() else "Deshacer")
            self.a_redo.setText(f"Rehacer «{d.history[d.pos + 1].label}»" if d.can_redo() else "Rehacer")
            self.setWindowTitle(f"{'● ' if d.dirty else ''}{d.name} — {APP}")
            on_mask = d.painting_mask()
            self.status_target.setText("Pintando en la máscara (negro oculta, blanco muestra)" if on_mask else "")
            self.a_edit_mask.setChecked(on_mask)
        else:
            self.status_target.setText("")
            self.setWindowTitle(APP)
            self.status_zoom.setText("")
            self.status_pos.setText("")
            self.zoom_label.setText("—")
        self._update_status()

    # ================================================================ abrir, nuevo y guardar
    def _last_dir(self):
        d = self.settings.value("last_dir", "")
        if d and os.path.isdir(d):
            return d
        pics = os.path.join(os.path.expanduser("~"), "Pictures")
        return pics if os.path.isdir(pics) else os.path.expanduser("~")

    def new_dialog(self):
        clip = QApplication.clipboard().image()
        cs = (clip.width(), clip.height()) if not clip.isNull() else None
        w = int(self.settings.value("new/w", 1920))
        h = int(self.settings.value("new/h", 1080))
        dlg = NewImageDialog(self, w, h, cs)
        if dlg.exec() != NewImageDialog.Accepted:
            return
        w, h = dlg.w.value(), dlg.h.value()
        self.settings.setValue("new/w", w)
        self.settings.setValue("new/h", h)
        bg = [QColor("white"), None, QColor("black"), QColor(self.fg)][dlg.bg.currentIndex()]
        n = sum(1 for c in self.canvases() if c.doc.path is None) + 1
        doc = ImageDoc(w, h, f"Sin título {n}", bg)
        self.add_doc(doc)

    def open_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Abrir imagen", self._last_dir(), fileio.OPEN_FILTER)
        for p in paths:
            self.open_path(p)

    def open_path(self, path):
        path = os.path.abspath(path)
        for c in self.canvases():
            if c.doc.path and os.path.abspath(c.doc.path) == path:
                self.tabs.setCurrentWidget(c)
                return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            doc = fileio.open_image(path)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, APP, f"No se pudo abrir «{os.path.basename(path)}»:\n{e}")
            return
        QApplication.restoreOverrideCursor()
        self.settings.setValue("last_dir", os.path.dirname(path))
        self.add_recent(path)
        self.add_doc(doc)

    def save(self):
        d = self.doc
        if not d:
            return False
        if not d.path:
            return self.save_as()
        ext = os.path.splitext(d.path)[1].lower()
        if ext not in fileio.LAYERED and ext in fileio.FLAT_WRITE and self._has_layers(d):
            box = QMessageBox(self)
            box.setWindowTitle(APP)
            box.setIcon(QMessageBox.Question)
            box.setText(f"<b>La imagen tiene capas</b>, y el formato {ext[1:].upper()} no puede guardarlas.")
            box.setInformativeText("Puedes guardarla como PSD para seguir editando las capas, o combinarlas "
                                   f"en el {ext[1:].upper()} (en FotoFácil seguirán separadas).")
            b_psd = box.addButton("Guardar como PSD…", QMessageBox.AcceptRole)
            b_flat = box.addButton(f"Combinar en {ext[1:].upper()}", QMessageBox.DestructiveRole)
            box.addButton("Cancelar", QMessageBox.RejectRole)
            box.setDefaultButton(b_psd)
            theme.fit_buttons(box)
            box.exec()
            if box.clickedButton() == b_psd:
                return self.save_as(os.path.splitext(d.path)[0] + ".psd")
            if box.clickedButton() != b_flat:
                return False
        return self._save_to(d, d.path)

    @staticmethod
    def _has_layers(d):
        return len(d.layers) > 1 or d.has_extras() or any(not l.visible or l.opacity < 1 for l in d.layers)

    def save_as(self, suggested=None):
        d = self.doc
        if not d:
            return False
        if suggested is None:
            base = os.path.splitext(d.path)[0] if d.path else os.path.join(self._last_dir(), d.name)
            ext = os.path.splitext(d.path)[1].lower() if d.path else ""
            if self._has_layers(d) and ext not in fileio.LAYERED:
                ext = ".psd"
            suggested = base + (ext or ".png")
        filters = ["Photoshop (*.psd)", "PNG (*.png)", "JPEG (*.jpg *.jpeg)", "WebP (*.webp)", "AVIF (*.avif)",
                   "OpenRaster (*.ora)", "BMP (*.bmp)", "TIFF (*.tif *.tiff)"]
        sel_ext = os.path.splitext(suggested)[1].lower()
        sel = next((f for f in filters if f"*{sel_ext}" in f), filters[0])
        path, chosen = QFileDialog.getSaveFileName(self, "Guardar como", suggested, ";;".join(filters), sel)
        if not path:
            return False
        ext = os.path.splitext(path)[1].lower()
        if ext not in fileio.LAYERED and ext not in fileio.FLAT_WRITE:
            ext = "." + chosen.split("*.")[1].split()[0].rstrip(")")
            path += ext
        if ext not in fileio.LAYERED and self._has_layers(d):
            r = QMessageBox.question(self, APP, f"{ext[1:].upper()} no guarda capas: se combinarán en el archivo "
                                     "(en FotoFácil seguirán separadas). ¿Continuar?")
            if r != QMessageBox.Yes:
                return False
        if not self._save_to(d, path):
            return False
        d.path = path
        d.name = os.path.basename(path)
        self.settings.setValue("last_dir", os.path.dirname(path))
        self.add_recent(path)
        i = self.tabs.indexOf(self.canvas)
        self.tabs.setTabToolTip(i, path)
        self._doc_state(self.canvas)
        return True

    def _save_to(self, d, path):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            fileio.save(d, path, int(self.settings.value("jpeg_quality", 92)))
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, APP, f"No se pudo guardar:\n{e}")
            return False
        QApplication.restoreOverrideCursor()
        d.mark_saved()
        if path.lower().endswith(".psd") and any(l.adjust for l in d.layers):
            self.statusBar().showMessage(f"Guardado: {path}. Las capas de ajuste se conservan para FotoFácil; "
                                         "Photoshop las mostrará como capas vacías.", 9000)
        else:
            self.statusBar().showMessage(f"Guardado: {path}", 5000)
        return True

    def print_image(self):
        """Cuadro de impresión de Windows con la vista previa (winprint)."""
        from . import winprint
        d = self.doc
        if not d:
            return
        img = d.flattened(Qt.white)
        dpi = img.dotsPerMeterX() * 0.0254
        dpi = dpi if dpi >= 30 else 96

        class Pages:
            count = staticmethod(lambda: 1)
            page = staticmethod(lambda i, _dpi: (img, (img.width() / dpi, img.height() / dpi)))

        try:
            sent = winprint.print_pages(self, d.name, Pages(), landscape=img.width() > img.height(),
                                        page_ranges=False)
        except winprint.Unsupported:
            return self._print_qt(img)
        except Exception as e:
            QMessageBox.warning(self, APP, f"No se pudo imprimir:\n{e}")
            return
        if sent:
            self.statusBar().showMessage("Enviado a la impresora.", 5000)

    def _print_qt(self, img):
        """Impresión de Qt (Windows sin el cuadro moderno)."""
        from PySide6.QtGui import QPageLayout
        from PySide6.QtPrintSupport import QPrinter, QPrintPreviewDialog
        d = self.doc
        pr = QPrinter(QPrinter.HighResolution)
        pr.setDocName(d.name)
        pr.setPageOrientation(QPageLayout.Landscape if img.width() > img.height() else QPageLayout.Portrait)
        dlg = QPrintPreviewDialog(pr, self)
        dlg.setWindowTitle(f"{APP} - Vista previa de impresión")
        dlg.resize(max(900, self.width() * 3 // 4), max(700, self.height() * 9 // 10))
        dlg.paintRequested.connect(lambda p: self._paint_image(img, p))
        if dlg.exec():                   # la vista previa se cierra aceptada al imprimir
            self.statusBar().showMessage("Enviado a la impresora.", 5000)

    @staticmethod
    def _paint_image(img, pr):
        """La imagen centrada y ajustada a la hoja; nunca más grande que su tamaño real (sus ppp, o 96)."""
        p = QPainter()
        if not p.begin(pr):
            return
        area = p.viewport()
        dpi = img.dotsPerMeterX() * 0.0254
        dpi = dpi if dpi >= 30 else 96
        real = pr.resolution() / dpi
        k = min(area.width() / img.width(), area.height() / img.height(), real)
        w, h = int(img.width() * k), int(img.height() * k)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(QRect(area.x() + (area.width() - w) // 2, area.y() + (area.height() - h) // 2, w, h), img)
        p.end()

    def export(self):
        d = self.doc
        if not d:
            return
        base = os.path.splitext(d.path)[0] if d.path else os.path.join(self._last_dir(), os.path.splitext(d.name)[0])
        last = self.settings.value("export/ext", ".png")
        filters = ["PNG (*.png)", "JPEG (*.jpg *.jpeg)", "WebP (*.webp)", "AVIF (*.avif)", "BMP (*.bmp)",
                   "TIFF (*.tif *.tiff)"]
        sel = next((f for f in filters if f"*{last}" in f), filters[0])
        path, chosen = QFileDialog.getSaveFileName(self, "Exportar como", base + last, ";;".join(filters), sel)
        if not path:
            return
        ext = os.path.splitext(path)[1].lower()
        if ext not in fileio.FLAT_WRITE or ext in (".psd", ".ora"):
            ext = "." + chosen.split("*.")[1].split()[0].rstrip(")")
            path = os.path.splitext(path)[0] + ext
        dlg = ExportDialog(self, ext, d.width, d.height)
        if dlg.exec() != ExportDialog.Accepted:
            return
        img = d.flattened(Qt.white if ext in fileio.NO_ALPHA else None)
        s = dlg.scale.value() / 100
        if s != 1:
            img = ops.resize_premul(img, max(1, round(d.width * s)), max(1, round(d.height * s)))
        try:
            data = fileio.write_flat(d, ext, dlg.quality.value(), image=img)
            with open(path, "wb") as f:
                f.write(data)
        except Exception as e:
            QMessageBox.warning(self, APP, f"No se pudo exportar:\n{e}")
            return
        self.settings.setValue("export/ext", ext)
        self.statusBar().showMessage(f"Exportado: {path} ({len(data) / 1024:.0f} KB)", 6000)

    def maybe_save(self, c):
        if not c.doc.dirty:
            return True
        self.tabs.setCurrentWidget(c)
        box = QMessageBox(self)
        box.setWindowTitle(APP)
        box.setIcon(QMessageBox.Question)
        box.setText(f"¿Guardar los cambios de «{c.doc.name}»?")
        b_save = box.addButton("Guardar", QMessageBox.AcceptRole)
        b_no = box.addButton("No guardar", QMessageBox.DestructiveRole)
        box.addButton("Cancelar", QMessageBox.RejectRole)
        box.setDefaultButton(b_save)
        theme.fit_buttons(box)
        box.exec()
        if box.clickedButton() == b_save:
            return self.save()
        return box.clickedButton() == b_no

    def close_tab(self, i):
        if i < 0:
            return
        c = self.tabs.widget(i)
        if not self.maybe_save(c):
            return
        self.tabs.removeTab(self.tabs.indexOf(c))
        c.deleteLater()

    def closeEvent(self, e):
        for c in self.canvases():
            if not self.maybe_save(c):
                e.ignore()
                return
        self.settings.setValue("window/state", self.saveState())
        e.accept()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasImage():
            e.acceptProposedAction()

    def dropEvent(self, e):
        md = e.mimeData()
        paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile() and os.path.isfile(u.toLocalFile())]
        if paths:
            for p in paths:
                self.open_path(p)
        elif md.hasImage():
            img = QImage(md.imageData())
            if not img.isNull():
                self._new_from_image(img, "Imagen soltada")

    # ================================================================ portapapeles
    def _clip_image(self):
        cb = QApplication.clipboard()
        md = cb.mimeData()
        img = cb.image()
        if img.isNull() and md is not None and md.hasUrls():
            for u in md.urls():
                if u.isLocalFile() and os.path.isfile(u.toLocalFile()):
                    try:
                        with open(u.toLocalFile(), "rb") as f:
                            img = fileio.image_from_bytes(f.read())
                        break
                    except Exception:
                        pass
        return None if img.isNull() else img.convertToFormat(QImage.Format_ARGB32_Premultiplied)

    def _new_from_image(self, img, name):
        img = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        doc = ImageDoc(img.width(), img.height(), name)
        doc.layers[0].image = img
        doc.composite()
        doc.reset_history("Pegar")
        doc.dirty = True
        self.add_doc(doc)

    def copy(self, cut=False):
        d = self.doc
        res = d.layer_from_selection(cut=cut)
        if not res:
            self.statusBar().showMessage("No hay nada que copiar en la capa.", 4000)
            return
        QApplication.clipboard().setImage(res[0])
        self._clip_pos = (res[1], res[2], res[0].cacheKey())
        if cut:
            d.commit("Cortar")
        self.statusBar().showMessage(f"Copiado ({res[0].width()} × {res[0].height()} px)", 3000)

    def cut(self):
        self.copy(cut=True)

    def copy_merged(self):
        d = self.doc
        img = d.flattened()
        if d.selection is not None:
            sel = d.selection_for_layer(Layer("", img))
            p = QPainter(img)
            p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            p.drawImage(0, 0, sel)
            p.end()
            b = d.selection_bounds()
            img = img.copy(b)
        QApplication.clipboard().setImage(img)
        self.statusBar().showMessage(f"Copiado ({img.width()} × {img.height()} px)", 3000)

    def paste(self):
        img = self._clip_image()
        if img is None:
            self.statusBar().showMessage("No hay ninguna imagen en el portapapeles.", 4000)
            return
        if not self.doc:
            self._new_from_image(img, "Pegado")
            return
        self._add_image_layer(img, "Pegado")

    def _add_image_layer(self, img, name, fit=False):
        d = self.doc
        c = self.canvas
        if fit and (img.width() > d.width or img.height() > d.height):
            s = min(d.width / img.width(), d.height / img.height())
            img = ops.resize_premul(img, max(1, round(img.width() * s)), max(1, round(img.height() * s)))
        pos = getattr(self, "_clip_pos", None)
        if pos and pos[2] == img.cacheKey():
            x, y = pos[0], pos[1]
        else:
            # centrado en lo que se ve
            center = c.to_img(QPoint(c.width() // 2, c.height() // 2))
            cx = min(max(center.x(), 0), d.width)
            cy = min(max(center.y(), 0), d.height)
            x, y = round(cx - img.width() / 2), round(cy - img.height() / 2)
        d.add_layer(Layer(d.unique_name(name), img, x, y))
        d.set_selection(None)
        d.commit("Pegar")
        self.select_tool("move")

    def paste_new(self):
        img = self._clip_image()
        if img is None:
            QMessageBox.information(self, APP, "No hay ninguna imagen en el portapapeles.")
            return
        self._new_from_image(img, "Pegado")

    def place_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Colocar imagen", self._last_dir(), fileio.OPEN_FILTER)
        if not path:
            return
        try:
            other = fileio.open_image(path)
        except Exception as e:
            QMessageBox.warning(self, APP, f"No se pudo abrir la imagen:\n{e}")
            return
        self._add_image_layer(other.flattened(), os.path.splitext(os.path.basename(path))[0], fit=True)

    # ================================================================ edición
    def _need_selection(self):
        if self.doc.selection is None:
            self.statusBar().showMessage("Primero selecciona una zona.", 4000)
            return False
        return True

    def clear_selection_pixels(self):
        d = self.doc
        if not self._need_selection():
            return
        l = d.layer
        sel = d.selection_for_layer(l)
        img = l.image.copy()
        p = QPainter(img)
        p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
        p.drawImage(0, 0, sel)
        p.end()
        l.image, l.text = img, None
        d.commit("Borrar")

    def fill(self, secondary):
        d = self.doc
        l = d.layer
        d.ensure_covers_canvas(l)
        color = self.bg if secondary else self.fg
        solid = new_image(l.image.width(), l.image.height(), color)
        img = l.image.copy()
        p = QPainter(img)
        if d.selection is not None:
            sel = d.selection_for_layer(l)
            q = QPainter(solid)
            q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            q.drawImage(0, 0, sel)
            q.end()
        p.drawImage(0, 0, solid)
        p.end()
        l.image, l.text = img, None
        d.commit("Rellenar")

    # ================================================================ selección
    def select_all(self):
        import numpy as np
        d = self.doc
        d.set_selection(np.full((d.height, d.width), 255, np.uint8))
        d.commit("Seleccionar todo")

    def deselect(self):
        d = self.doc
        if d.selection is not None:
            d.set_selection(None)
            d.commit("Deseleccionar")

    def invert_selection(self):
        import numpy as np
        d = self.doc
        m = np.full((d.height, d.width), 255, np.uint8) if d.selection is None else 255 - d.selection
        d.set_selection(m)
        d.commit("Invertir selección")

    def select_layer_pixels(self):
        import numpy as np
        d = self.doc
        l = d.layer
        img = new_image(d.width, d.height)
        p = QPainter(img)
        p.drawImage(QPoint(l.x, l.y), l.image)
        p.end()
        a = ops.to_premul(img)[..., 3]
        d.set_selection(np.ascontiguousarray(a))
        d.commit("Seleccionar contenido")

    def modify_selection(self, kind):
        d = self.doc
        if not self._need_selection():
            return
        title = {"feather": "Calar", "grow": "Expandir", "shrink": "Contraer"}[kind]
        v, ok = QInputDialog.getInt(self, title, "Píxeles:", 5, 1, 500)
        if not ok:
            return
        if kind == "feather":
            m = ops.feather(d.selection, v)
        else:
            m = ops.grow(d.selection, v if kind == "grow" else -v)
        d.set_selection(m)
        d.commit(title)

    # ================================================================ ajustes y filtros
    ADJUST = ops.ADJUST

    # ================================================================ 1.2: vista, pluma, estilos, sujeto, licuar
    def set_view(self, key, on):
        self.view[key] = on
        self.settings.setValue(f"view/{key}", on)
        for c in self.canvases():
            c.update()

    def new_guide(self):
        d = self.doc
        items = ["Vertical", "Horizontal"]
        o, ok = QInputDialog.getItem(self, "Nueva guía", "Orientación:", items, 0, False)
        if not ok:
            return
        lim = d.width if o == "Vertical" else d.height
        v, ok = QInputDialog.getInt(self, "Nueva guía", "Posición (px):", lim // 2, 0, lim)
        if not ok:
            return
        d.guides.append(("v" if o == "Vertical" else "h", v))
        if not self.view["guides"]:
            self.view_actions["guides"].setChecked(True)
        d.commit("Nueva guía")

    def clear_guides(self):
        d = self.doc
        if d.guides:
            d.guides = []
            d.commit("Borrar guías")

    def path_selection(self):
        c = self.canvas
        if c and c.path_to_selection():
            c.clear_path()

    def path_paint(self, stroke):
        c = self.canvas
        if c:
            c.path_paint(stroke, self.opts["pen"]["width"])

    def layer_style(self):
        d = self.doc
        l = d.layer
        if l.adjust:
            self.statusBar().showMessage("Las capas de ajuste no tienen estilo.", 4000)
            return
        old = l.style
        dlg = LayerStyleDialog(self, old)

        def preview(st):
            l.style = st or old
            if not st:
                l.style = None
            d.composite()
        dlg.preview.connect(preview)
        dlg.start()
        if dlg.exec() == QDialog.Accepted:
            st = dlg.values()
            l.style = st if ops.style_active(st) else None
            d.commit("Estilo de capa")
        else:
            l.style = old
            d.composite()

    def clear_layer_style(self):
        d = self.doc
        if d.layer.style:
            d.layer.style = None
            d.commit("Quitar estilo de capa")

    def _subject(self, rgba):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            return ops.subject_mask(rgba)
        except Exception as e:
            QMessageBox.warning(self, APP, f"No se pudo detectar el sujeto:\n{e}")
            return None
        finally:
            QApplication.restoreOverrideCursor()

    def select_subject(self):
        d = self.doc
        m = self._subject(ops.to_rgba(d.flattened()))
        if m is None:
            return
        if not (m > 127).any():
            self.statusBar().showMessage("No se ha encontrado ningún sujeto claro en la imagen.", 5000)
            return
        d.set_selection(m)
        d.commit("Seleccionar sujeto")

    def remove_background(self):
        d = self.doc
        l = d.layer
        if l.adjust or not l.visible:
            self.statusBar().showMessage("Elige una capa con la foto (visible).", 4000)
            return
        m = self._subject(ops.to_rgba(l.image))
        if m is None:
            return
        if not (m > 127).any():
            self.statusBar().showMessage("No se ha encontrado ningún sujeto claro en la capa.", 5000)
            return
        l.mask = m if l.mask is None else np.minimum(l.mask, m)
        l.mask_on = True
        d.edit_mask = True
        d.commit("Eliminar fondo")
        self.statusBar().showMessage("Fondo ocultado con una máscara: píntala de blanco o negro para retocar el borde.",
                                     8000)

    def color_range(self):
        d = self.doc
        rgba = ops.to_rgba(d.flattened())
        dlg = ColorRangeDialog(self, rgba, self.fg)
        if dlg.exec() != QDialog.Accepted:
            return
        v = dlg.values()
        m = ops.color_range(rgba, v["color"], v["fuzziness"])
        old = d.selection
        if v["mode"] == "add" and old is not None:
            m = np.maximum(old, m)
        elif v["mode"] == "sub" and old is not None:
            m = np.minimum(old, 255 - m)
        elif v["mode"] == "sub":
            return
        if not (m > 0).any():
            self.statusBar().showMessage("Ningún píxel tiene ese color: sube la tolerancia.", 5000)
            return
        d.set_selection(m)
        d.commit("Rango de color")

    def liquify(self):
        d = self.doc
        l = d.layer
        if l.adjust or not l.visible:
            self.statusBar().showMessage("Elige una capa con píxeles (visible).", 4000)
            return
        dlg = LiquifyDialog(self, l.image)
        if dlg.exec() != QDialog.Accepted or not dlg.changed():
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            w_, h_ = l.image.width(), l.image.height()
            fx, fy = dlg.field(w_, h_)
            l.image = ops.from_premul(ops.liquify_apply(ops.to_premul(l.image), fx, fy))
            if l.mask is not None:
                l.mask = np.ascontiguousarray(ops.liquify_apply(l.mask, fx, fy))
            l.text = None
        finally:
            QApplication.restoreOverrideCursor()
        d.commit("Licuar")

    def _adjust_dialog(self, key, values=None, rgba=None):
        title, _func, params = ops.ADJUST[key]
        if params == "curves":
            return CurvesDialog(self, title, values=values, rgba=rgba)
        return AdjustDialog(self, title, params, values=values)

    def adjust(self, key):
        d = self.doc
        if not d:
            return
        layer = d.layer
        if not layer.visible:
            self.statusBar().showMessage("La capa está oculta: muéstrala para ajustarla.", 5000)
            return
        on_mask = d.painting_mask()
        if layer.adjust and not on_mask:
            self.statusBar().showMessage("Es una capa de ajuste: haz doble clic en ella para cambiarla.", 5000)
            return
        title, func, params = ops.ADJUST[key]
        QApplication.setOverrideCursor(Qt.WaitCursor)
        if on_mask:
            g = layer.mask
            rgba = np.dstack([g, g, g, np.full_like(g, 255)])
        else:
            rgba = ops.to_rgba(layer.image)
        sel = d.selection_for_layer(layer)
        QApplication.restoreOverrideCursor()
        state = {"vals": None, "img": None}

        def compute(vals):
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                out = func(rgba, **vals)
                if on_mask:
                    m = out[..., 0]
                    if sel is not None:
                        k = ops.to_gray(sel).astype(np.float32) / 255
                        m = np.round(layer.mask + (m.astype(np.float32) - layer.mask) * k).astype(np.uint8)
                    return np.ascontiguousarray(m)
                return d.apply_masked(layer, ops.from_rgba(out), sel)
            finally:
                QApplication.restoreOverrideCursor()

        def show(res):
            if on_mask:
                d.set_live_mask(d.active, res, layer.rect())
            else:
                d.set_live(d.active, res, layer.rect())

        def keep(res):
            if on_mask:
                layer.mask = res
            else:
                layer.image, layer.text = res, None
            d.commit(title + (" (máscara)" if on_mask else ""))

        if not params:
            keep(compute({}))
            return

        def preview(vals):
            if not vals:
                d.clear_live()
                return
            state["vals"], state["img"] = vals, compute(vals)
            show(state["img"])

        dlg = self._adjust_dialog(key, rgba=rgba)
        dlg.preview.connect(preview)
        dlg.start()
        if dlg.exec() == QDialog.Accepted:
            vals = dlg.values()
            res = state["img"] if state["vals"] == vals and state["img"] is not None else compute(vals)
            keep(res)
        else:
            d.clear_live()

    # ================================================================ capas de ajuste y máscaras
    def new_adjust_layer(self, key):
        d = self.doc
        if not d:
            return
        title, _func, params = ops.ADJUST[key]
        vals = ops.default_values(key)
        if params:
            prev_active, prev_sel = d.active, d.selection
            d.new_adjust_layer(key, vals)
            d.composite()
            d.layersChanged.emit()
            if not self._edit_adjust(d.active, new=True):
                del d.layers[d.active]          # cancelado: se quita sin dejar paso en el historial
                d.active = prev_active
                d.selection = prev_sel
                d.composite()
                d.layersChanged.emit()
                return
        else:
            d.new_adjust_layer(key, vals)
        d.commit(f"Capa de ajuste: {title}")

    def _edit_adjust(self, index, new=False):
        """Abre el ajuste de una capa de ajuste con vista previa. Devuelve True si se aceptó."""
        d = self.doc
        l = d.layers[index]
        key = l.adjust["key"]
        old = dict(l.adjust)
        params = ops.ADJUST[key][2]
        if not params:
            return True
        below = new_image(d.width, d.height)
        p = QPainter(below)
        d.render(p, layers=d.layers[:index])
        p.end()
        rgba = ops.to_rgba(below)

        def preview(vals):
            l.adjust = {"key": key, "vals": vals or ops.default_values(key)}
            d.composite()

        dlg = self._adjust_dialog(key, values=old["vals"], rgba=rgba)
        dlg.preview.connect(preview)
        dlg.start()
        ok = dlg.exec() == QDialog.Accepted
        l.adjust = {"key": key, "vals": dlg.values()} if ok else old
        d.composite()
        if ok and not new:
            d.commit(f"Cambiar {ops.ADJUST[key][0].lower()}")
        return ok

    def choose_target(self, index, mask):
        d = self.doc
        if not d or not (0 <= index < len(d.layers)):
            return
        d.active = index
        d.edit_mask = bool(mask and d.layers[index].mask is not None)
        d.layersChanged.emit()

    # ================================================================ imagen
    def image_size(self):
        d = self.doc
        dlg = ImageSizeDialog(self, d.width, d.height)
        if dlg.exec() != ImageSizeDialog.Accepted:
            return
        w, h = dlg.pixels()
        if (w, h) == (d.width, d.height):
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        d.resize_image(w, h, dlg.method.currentData())
        QApplication.restoreOverrideCursor()
        d.commit("Tamaño de imagen")

    def canvas_size(self):
        d = self.doc
        dlg = CanvasSizeDialog(self, d.width, d.height)
        if dlg.exec() != CanvasSizeDialog.Accepted:
            return
        ax, ay = dlg.anchor_xy()
        fill = [None, QColor("white"), QColor("black"), QColor(self.bg)][dlg.fill.currentIndex()]
        d.resize_canvas(dlg.w.value(), dlg.h.value(), ax, ay, fill)
        d.commit("Tamaño del lienzo")

    def rotate_image(self, deg):
        self.doc.rotate_image(deg)
        self.doc.commit("Girar imagen")

    def flip_image(self, horizontal):
        self.doc.flip_image(horizontal)
        self.doc.commit("Voltear imagen")

    def apply_crop(self, rect):
        d = self.doc
        if rect.isEmpty() or rect == d.canvas_rect():
            return
        d.crop(rect)
        d.commit("Recortar")
        if self.tool == "crop":
            QTimer.singleShot(0, self.canvas.crop_start_full)

    def crop_to_selection(self):
        if not self._need_selection():
            return
        self.apply_crop(self.doc.selection_bounds())

    def trim(self):
        d = self.doc
        b = ops.alpha_bounds(d.flattened())
        if not b:
            return
        r = QRect(*b)
        if r == d.canvas_rect():
            self.statusBar().showMessage("No hay bordes transparentes que recortar.", 4000)
            return
        self.apply_crop(r)

    # ================================================================ capas
    def layer_action(self, key):
        d = self.doc
        if not d:
            return
        l = d.layer
        if key == "nueva":
            d.add_layer(Layer(d.unique_name(), new_image(d.width, d.height)))
            d.commit("Nueva capa")
        elif key == "duplicar":
            c = l.copy()
            c.name = f"{l.name} copia"
            d.add_layer(c)
            d.commit("Duplicar capa")
        elif key in ("via_copiar", "via_cortar"):
            res = d.layer_from_selection(cut=key == "via_cortar")
            if not res:
                self.statusBar().showMessage("No hay píxeles en la selección.", 4000)
                return
            d.add_layer(Layer(d.unique_name(), res[0], res[1], res[2]))
            d.set_selection(None)
            d.commit("Capa vía copiar" if key == "via_copiar" else "Capa vía cortar")
        elif key == "borrar":
            if len(d.layers) <= 1:
                return
            del d.layers[d.active]
            d.active = max(0, d.active - 1)
            d.commit("Eliminar capa")
        elif key == "subir" and d.active < len(d.layers) - 1:
            i = d.active
            d.layers[i], d.layers[i + 1] = d.layers[i + 1], d.layers[i]
            d.active = i + 1
            d.commit("Subir capa")
        elif key == "bajar" and d.active > 0:
            i = d.active
            d.layers[i], d.layers[i - 1] = d.layers[i - 1], d.layers[i]
            d.active = i - 1
            d.commit("Bajar capa")
        elif key == "combinar":
            if d.active > 0 and d.layers[d.active - 1].adjust:
                self.statusBar().showMessage("No se puede combinar sobre una capa de ajuste.", 5000)
            elif d.merge_down():
                d.commit("Combinar hacia abajo")
        elif key == "visibles":
            if d.merge_visible():
                d.commit("Combinar visibles")
        elif key == "aplanar":
            d.flatten()
            d.commit("Aplanar imagen")
        elif key in ("mascara", "mascara_ocultar", "mascara_sel"):
            if l.mask is not None:
                self.statusBar().showMessage("La capa ya tiene máscara.", 4000)
                return
            if key == "mascara_sel" and not self._need_selection():
                return
            mode = {"mascara": "reveal", "mascara_ocultar": "hide", "mascara_sel": "selection"}[key]
            if l.adjust is None:
                d.ensure_covers_canvas(l)
            d.add_mask(l, mode)
            d.edit_mask = True
            if mode == "selection":
                d.set_selection(None)
            d.commit("Añadir máscara")
        elif key.startswith("mascara_") or key == "editar_mascara":
            if l.mask is None:
                self.statusBar().showMessage("La capa no tiene máscara (Capa > Máscara de capa).", 4000)
                self._update_ui()
                return
            if key == "editar_mascara":
                d.edit_mask = not d.edit_mask or bool(l.adjust)
                d.layersChanged.emit()
            elif key == "mascara_on":
                l.mask_on = not l.mask_on
                d.commit("Activar máscara" if l.mask_on else "Desactivar máscara")
            elif key == "mascara_invertir":
                l.mask = 255 - l.mask
                d.commit("Invertir máscara")
            elif key == "mascara_aplicar":
                if l.adjust:
                    self.statusBar().showMessage("Las capas de ajuste necesitan su máscara.", 4000)
                    return
                d.apply_layer_mask(l)
                d.commit("Aplicar máscara")
            elif key == "mascara_borrar":
                if l.adjust:
                    l.mask = np.full_like(l.mask, 255)
                else:
                    l.mask = None
                d.commit("Eliminar máscara")
        elif key == "estilo":
            self.layer_style()
        elif key == "ajuste" and l.adjust:
            self._edit_adjust(d.active)
        elif key == "propiedades":
            if l.adjust and self.sender() is self.layers:
                self._edit_adjust(d.active)
                return
            dlg = LayerPropsDialog(self, l)
            if dlg.exec() == LayerPropsDialog.Accepted:
                l.name = dlg.name.text().strip() or l.name
                l.opacity = dlg.opacity.value() / 100
                l.blend = dlg.blend.currentData()
                l.visible = dlg.visible.isChecked()
                d.commit("Propiedades de capa")

    def transform_layer(self):
        d = self.doc
        l = d.layer
        if l.adjust:
            self.statusBar().showMessage("Una capa de ajuste no se puede transformar.", 4000)
            return
        orig = (l.image, l.x, l.y, l.text, l.mask)
        dlg = TransformDialog(self, l.image.width(), l.image.height())

        def preview(sx, sy, ang):
            l.image, l.x, l.y, l.mask = orig[0], orig[1], orig[2], orig[4]
            old = l.rect()
            d.transform_layer(l, sx, sy, ang)
            d.composite(old.united(l.rect()))
        dlg.preview.connect(preview)
        ok = dlg.exec() == TransformDialog.Accepted
        if ok:
            l.image, l.x, l.y, l.mask = orig[0], orig[1], orig[2], orig[4]
            d.transform_layer(l, dlg.sx.value() / 100, dlg.sy.value() / 100, dlg.angle.value())
            d.commit("Transformar capa")
        else:
            l.image, l.x, l.y, l.text, l.mask = orig
            d.composite()

    def quick_transform(self, sx=1, sy=1, angle=0):
        d = self.doc
        l = d.layer
        if l.adjust:
            return
        if angle in (90, -90, 180):
            d.rotate_layer_90(l, angle)
        else:
            d.transform_layer(l, sx, sy, 0)
        d.commit("Voltear capa" if angle == 0 else "Girar capa")

    # ================================================================ texto
    def text_tool(self, pos, index):
        d = self.doc
        editing = index >= 0
        info = d.layers[index].text if editing else None
        dlg = TextDialog(self, info, self.fg)
        if dlg.exec() != TextDialog.Accepted:
            return
        info = dlg.info()
        if not info["text"].strip():
            return
        img = render_text(info)
        if editing:
            l = d.layers[index]
            l.image, l.text = img, info
            d.active = index
            d.commit("Editar texto")
        else:
            name = info["text"].strip().split("\n")[0][:30]
            pad = int(info.get("outline", 0) + 4)
            d.add_layer(Layer(name, img, pos.x() - pad, pos.y() - pad, text=info))
            d.commit("Texto")

    # ================================================================ ayuda
    def show_shortcuts(self):
        rows = [("Herramientas", "")]
        for t in TOOLS:
            if t:
                rows.append((TOOL_NAMES[t[0]], QKeySequence(t[2]).toString(QKeySequence.NativeText)))
        rows += [("", ""), ("Pincel", ""), ("Tamaño más pequeño / grande", "[  /  ]"),
                 ("Línea recta desde el último punto", "Mayús + clic"), ("Tomar un color", "Alt + clic"),
                 ("Origen del tampón o del corrector", "Alt + clic"), ("Curvas", "Ctrl+M"),
                 ("Reglas / guías / ajustar", "Ctrl+R  /  Ctrl+;  /  Ctrl+Mayús+;"),
                 ("Nueva guía", "Arrastrar desde una regla"), ("Licuar", "Ctrl+Mayús+X"),
                 ("Intercambiar colores / por defecto", "X  /  D"), ("", ""), ("Vista", ""),
                 ("Moverse por la imagen", "Barra espaciadora + arrastrar"), ("Zoom", "Ctrl + rueda"),
                 ("Ajustar / 100 %", "Ctrl+0  /  Ctrl+1"), ("", ""), ("Selección y capas", ""),
                 ("Seleccionar todo / deseleccionar", "Ctrl+A  /  Ctrl+D"), ("Invertir selección", "Ctrl+Mayús+I"),
                 ("Capa vía copiar", "Ctrl+J"), ("Combinar hacia abajo", "Ctrl+E"), ("Transformar capa", "Ctrl+T"),
                 ("Nueva capa", "Ctrl+Mayús+N"), ("Rellenar con el color principal", "Alt+Retroceso")]
        html = "<table cellspacing='0' cellpadding='3'>"
        for a, b in rows:
            if a and not b:
                html += f"<tr><td colspan='2'><b>{a}</b></td></tr>"
            elif a:
                html += f"<tr><td>{a}</td><td style='padding-left:24px'>{b}</td></tr>"
            else:
                html += "<tr><td>&nbsp;</td></tr>"
        html += "</table>"
        QMessageBox.information(self, "Atajos de teclado", html)

    def about(self):
        QMessageBox.about(self, f"Acerca de {APP}",
                          f"<h3>{APP}</h3><p>Versión {__version__}<br>© 2026 {__publisher__}</p>"
                          "<p>Editor de imágenes con capas.<br>Abre y guarda PSD (Photoshop), PNG, JPG, WebP y "
                          "OpenRaster.</p>")

    # ================================================================ actualizaciones
    def check_updates(self, manual=False):
        from . import updater

        def done(info, err):
            if err:
                if manual:
                    QMessageBox.warning(self, APP, f"No se pudo comprobar si hay actualizaciones:\n{err}")
                return
            if not info or not updater.is_newer(info["version"]):
                if manual:
                    QMessageBox.information(self, APP, f"Tienes la última versión ({__version__}).")
                return
            if not manual and self.settings.value("update/skipped", "") == info["version"]:
                return
            self._offer_update(info)
        if manual:
            self.statusBar().showMessage("Buscando actualizaciones…", 4000)
        self._upd_thread = updater.check_async(self, done)

    def _offer_update(self, info):
        from . import updater
        box = QMessageBox(self)
        box.setWindowTitle("Actualización disponible")
        box.setIcon(QMessageBox.Information)
        box.setText(f"<b>Hay una versión nueva de {APP}: {info['version']}</b><br>Tienes la {__version__}.")
        if info["notes"]:
            box.setInformativeText("Novedades:\n" + info["notes"][:1200])
        can = updater.can_self_update() and info["url"]
        b_now = box.addButton("Actualizar ahora" if can else "Abrir la página de descarga", QMessageBox.AcceptRole)
        b_skip = box.addButton("Saltar esta versión", QMessageBox.DestructiveRole)
        box.addButton("Más tarde", QMessageBox.RejectRole)
        box.setDefaultButton(b_now)
        theme.fit_buttons(box)
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()
        box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        box.show()
        box.raise_()
        box.activateWindow()
        box.exec()
        if box.clickedButton() == b_skip:
            self.settings.setValue("update/skipped", info["version"])
            return
        if box.clickedButton() != b_now:
            return
        if not can:
            import webbrowser
            webbrowser.open(info["page"])
            return
        for c in self.canvases():
            if not self.maybe_save(c):
                return
        prog = QProgressDialog("Descargando la actualización…", "Cancelar", 0, 100, self)
        prog.setWindowTitle(APP)
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(0)

        def progress(done, total):
            if total:
                prog.setValue(int(done * 100 / total))
                prog.setLabelText(f"Descargando la actualización… {done / 1048576:.0f} de {total / 1048576:.0f} MB")
            QApplication.processEvents()
        try:
            path = updater.download(info["url"], info["name"], progress, prog.wasCanceled)
        except Exception as e:
            prog.close()
            if "cancel" not in str(e).lower():
                QMessageBox.warning(self, APP, f"No se pudo descargar la actualización:\n{e}")
            return
        prog.close()
        updater.run_installer(path)
        for c in self.canvases():
            c.doc.dirty = False
        QApplication.quit()
