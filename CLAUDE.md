# FotoFácil

Editor de imágenes con capas para Windows, al estilo de Photoshop. Editor: Agencia Daga (no poner nombres de personas en la app).
Hermano de PDFácil (`..\editor-pdf`): misma base (tema, iconos, actualizador, instalador). Toda la interfaz va en español.
Python 3.11 + PySide6 + NumPy + OpenCV (headless) + Pillow.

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
- `canvas.py`: el lienzo (zoom, desplazamiento) y todas las herramientas.
- `imageops.py`: numpy ↔ QImage, ajustes, filtros, varita mágica, máscaras.
- `fileio.py`: PSD (lector y escritor propios), ORA, formatos planos.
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
- PSD: se escribe sin comprimir (RGB 8 bits, capas con nombre unicode `luni`). El lector propio entiende sin comprimir,
  RLE y ZIP; Pillow no sirve para las capas (falla con capas que se salen del lienzo).

## Publicación
- Repositorio previsto: https://github.com/yourfree343-tech/fotofacil (`GITHUB_REPO` en `__init__.py`).
- No cambiar: el AppId del instalador, `QSettings("FotoFacil", "FotoFacil")` y el ProgId `FotoFacil.Imagen`.
- Commits firmados como «Agencia Daga» con el correo noreply de GitHub (como en PDFácil). Sin datos personales.
