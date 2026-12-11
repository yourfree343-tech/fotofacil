import os
import sys

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication


def diagnostico(out):
    """Comprueba el programa empaquetado (OpenCV, filtros, PSD y PNG) y escribe el resultado en un archivo."""
    import tempfile
    import traceback
    lines = []
    try:
        from PySide6.QtGui import QColor, QGuiApplication
        _app = QGuiApplication.instance() or QGuiApplication([])
        from fotofacil import __version__, fileio
        from fotofacil import imageops as ops
        from fotofacil.document import ImageDoc, Layer, new_image
        lines.append(f"Versión {__version__} ({_app.platformName()})")
        d = ImageDoc(320, 200, "diag", QColor("white"))
        d.add_layer(Layer("Roja ñ", new_image(80, 60, QColor("red")), 40, 30, opacity=0.7, blend="multiply"))
        a = ops.to_rgba(d.flattened())
        for f in (ops.gaussian_blur, ops.sharpen, ops.hue_saturation, ops.denoise, ops.motion_blur):
            f(a)
        m = ops.color_region(a, 5, 5, 10)
        lines.append(f"OpenCV y filtros: bien (varita: {int((m > 0).sum())} px)")
        import numpy as np
        mk = np.zeros(a.shape[:2], np.uint8)
        mk[40:80, 60:120] = 255
        pm = ops.to_premul(d.flattened())
        ops.heal(pm, pm, mk, mk / 255.0)
        ops.spot_heal(pm, mk, 4)
        ops.curves(a, rgb=[[0, 0], [128, 170], [255, 255]])
        lines.append("Corrector, corrector puntual y curvas: bien")
        sm = ops.subject_mask(a)
        st = {k: dict(v, on=True) for k, v in ops.STYLE_DEFAULTS.items()}
        ops.apply_style(pm, st)
        lines.append(f"Modelo de sujeto ({sm.shape[1]}x{sm.shape[0]}) y estilos de capa: bien")
        d.new_adjust_layer("invert", {})
        d.layers[1].mask = np.full((60, 80), 255, np.uint8)
        d.composite()
        folder = tempfile.mkdtemp()
        for ext in (".psd", ".png", ".jpg", ".webp", ".ora"):
            pth = os.path.join(folder, "diag" + ext)
            fileio.save(d, pth)
            e = fileio.open_image(pth)
            lines.append(f"{ext}: {len(e.layers)} capas, {e.width}x{e.height}")
            os.remove(pth)
        os.rmdir(folder)
    except Exception:
        lines.append("ERROR " + traceback.format_exc())
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--diagnostico":   # app sin consola: escribe en un archivo
        diagnostico(sys.argv[2])
        return
    try:  # icono propio en la barra de tareas
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FotoFacil.App")
    except Exception:
        pass
    app = QApplication(sys.argv)
    from fotofacil import APP_NAME, SETTINGS, __publisher__, __version__, theme
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(__publisher__)
    theme.install_spanish(app)
    theme.apply(app, QSettings(*SETTINGS).value("theme", "system"))
    from fotofacil.main_window import MainWindow
    w = MainWindow()
    traza = os.environ.get("FOTOFACIL_TRAZA")
    if traza:  # solo para diagnosticar cierres inesperados
        import traceback

        def log(msg):
            with open(traza, "a", encoding="utf-8") as f:
                f.write(f"[{os.getpid()}] {msg}\n")
        log("inicio")
        app.aboutToQuit.connect(lambda: log("aboutToQuit\n" + "".join(traceback.format_stack())))
        app.lastWindowClosed.connect(lambda: log("lastWindowClosed"))
        old_close = w.closeEvent
        w.closeEvent = lambda e: (log("closeEvent espontaneo=%s" % e.spontaneous()), old_close(e))
    w.show()
    for a in sys.argv[1:]:
        if os.path.isfile(a):
            w.open_path(a)
    sys.exit(app.exec())


def _log_errors():
    """El .exe no tiene consola: los fallos al arrancar se guardan en %TEMP%\\FotoFacil-error.txt."""
    import faulthandler
    import tempfile
    path = os.path.join(tempfile.gettempdir(), "FotoFacil-error.txt")
    f = open(path, "w", encoding="utf-8")
    faulthandler.enable(f)

    def hook(t, v, tb):
        import traceback
        traceback.print_exception(t, v, tb, file=f)
        f.flush()
        sys.__excepthook__(t, v, tb)
    sys.excepthook = hook


if __name__ == "__main__":
    if getattr(sys, "frozen", False):
        _log_errors()
    main()
