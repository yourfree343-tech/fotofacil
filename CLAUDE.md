# FotoFácil

Editor de imágenes con capas para Windows, al estilo de Photoshop. Editor: Agencia Daga (no poner nombres de personas en la app).
Hermano de PDFácil (`..\editor-pdf`): misma base (tema, iconos, actualizador, instalador). Toda la interfaz va en español.
Python 3.11 + PySide6 + NumPy + OpenCV (headless) + Pillow + pi-heif.

## Comandos
- Ejecutar: `.venv\Scripts\python main.py [imagen]`
- Compilar: `.venv\Scripts\python build.py` → `dist\FotoFacil\FotoFacil.exe` y `dist\FotoFacil-<versión>-instalador.exe`.
- Pruebas: `tests\prueba_auto.py <carpeta>` (sin pantalla; `PYTHONIOENCODING=utf-8`). Debe terminar con `TODO OK`.
  Usa `FOTOFACIL_INI` para no tocar los ajustes reales.
- Las capturas en modo offscreen salen sin letras: para ver la interfaz real abre la ventana y usa `grab()`.
- Diagnóstico del .exe: `dist\FotoFacil\FotoFacil.exe --diagnostico salida.txt` (OpenCV, filtros, PSD/PNG/JPG/WebP/ORA).
- El .exe guarda los fallos al arrancar en `%TEMP%\FotoFacil-error.txt`. Con la variable `FOTOFACIL_TRAZA=<archivo>`
  anota inicio y cierre (con la pila). En las pruebas del 2026-12-10 el .exe se cerró solo 3 veces de ~25, con código 0
  y sin error; después no se reprodujo en 12 intentos con la traza. Si vuelve a pasar, usar la traza.
- Actualizaciones: la comprobación va en un hilo de Python daemon y el resultado llega por una señal a un QObject
  del hilo principal (`updater._Receiver`). Con un QThread, cerrar mientras buscaba hacía que Windows matara el
  proceso con 0xC0000409 (arreglado en 1.0.1).

## Estructura (`fotofacil/`)
- `document.py`: `ImageDoc` (capas, selección, historial, composición) y `Layer`. Modos de fusión en `BLEND_MODES`.
- `canvas.py`: el lienzo (zoom, desplazamiento) y todas las herramientas (pinceles de efecto con `_update_effect`;
  corrector y corrector puntual se calculan al soltar en `_finish_heal`; el dedo, en `_smudge`).
- `imageops.py`: numpy ↔ QImage, ajustes, filtros, varita mágica, máscaras.
- `fileio.py`: PSD (lector y escritor propios), ORA, formatos planos. HEIC con `pi-heif` (solo lectura; no uses
  `pillow-heif`, que trae el codificador x265, GPL) y AVIF con Pillow (Qt no lo trae: se guarda con Pillow).
- `main_window.py` (menús, operaciones, ajustes con `ADJUST`), `panels.py` (capas, historial, colores), `dialogs.py`.
- `theme.py`, `icons.py`, `updater.py`: copiados de PDFácil (cambian los nombres de carpetas temporales).

## Reglas del núcleo (no las rompas)
- Capas: QImage **ARGB32 premultiplicada** con posición (x, y); pueden salirse del lienzo. Antes de pintar, `ensure_covers_canvas`.
- **Historial por instantáneas**: las QImage se comparten hasta que se pinta en ellas. Nunca modifiques en el sitio una imagen
  o una máscara (`doc.selection`, numpy) que pueda estar en el historial: crea siempre una nueva. QPainter separa solo.
- Cada cambio termina con `doc.commit("Nombre")`. Las vistas previas van en `doc.live[índice]` (o mutando la capa y
  restaurándola, como en Transformar).
- Al pintar, el trazo va a un búfer del tamaño del lienzo y se combina con la capa original en cada movimiento
  (`_update_live`): así la opacidad es uniforme y la selección recorta.
- Selección: máscara numpy uint8 del tamaño del lienzo, o None.
- Máscara de capa (`Layer.mask`): numpy uint8 del **mismo tamaño que la imagen de la capa** (o None), inmutable como
  la selección. Toda operación que cambie el tamaño o la posición de la imagen (ensure_covers_canvas, recortar,
  escalar, girar, voltear, transformar) debe hacer lo mismo con la máscara. `doc.painting_mask()` dice si las
  herramientas pintan en ella (pincel y borrador en grises; mientras se pinta, la vista previa va en `doc.live_mask`).
- Capa de ajuste (`Layer.adjust = {"key", "vals"}`, claves de `imageops.ADJUST_LAYER_KEYS`): imagen vacía del tamaño
  del lienzo y siempre con máscara. `ImageDoc._render_adjust` lee lo ya pintado en el dispositivo del pintor y lo
  reescribe: `render` debe pintar sobre una QImage y recibir `rect` para no recalcular todo.
- Estilos de capa (`Layer.style`, claves de `imageops.STYLE_DEFAULTS`): se pintan al componer (`_styled_image`, con
  caché) y salen de los bordes de la capa (`style_pad`). PSD: bloque propio `FFst` (Photoshop no los ve). ORA: la
  capa ya con estilo para otros programas y `fotofacil-src` con la original.
- Guías: `doc.guides` [("v"|"h", px)], van en el historial (State) y en el PSD (recurso 1032, Photoshop las lee;
  para comprobarlo usa `DoJavaScript`, la propiedad Guides por COM devuelve nada).
- Sujeto / eliminar fondo: `imageops.subject_mask` con `fotofacil/modelos/u2netp.onnx` (U²-Net, Apache 2.0) por
  `cv2.dnn`, sin onnxruntime. build.py lo añade con `--add-data`.
- La tabla de ajustes y filtros está en `imageops.ADJUST` (Curvas usa su propio diálogo, `CurvesDialog`).
- PSD: las máscaras van como en Photoshop (canal -2; comprobado que Photoshop 2025 las abre igual). Las capas de ajuste
  van vacías con un bloque propio `FFaj` (JSON): Photoshop las ve vacías. En ORA, atributos `fotofacil-*`.
- PSD: se escribe sin comprimir (RGB 8 bits, capas con nombre unicode `luni`). El lector propio entiende sin comprimir,
  RLE y ZIP; Pillow no sirve para las capas (falla con capas que se salen del lienzo).

## Publicación
- Repositorio previsto: https://github.com/yourfree343-tech/fotofacil (`GITHUB_REPO` en `__init__.py`).
- No cambiar: el AppId del instalador, `QSettings("FotoFacil", "FotoFacil")` y el ProgId `FotoFacil.Imagen`.
- Commits firmados como «Agencia Daga» con el correo noreply de GitHub (como en PDFácil). Sin datos personales.
