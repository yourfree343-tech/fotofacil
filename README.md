![FotoFácil](docs/banner.png)

# FotoFácil

Editor de imágenes con capas para Windows 10 y 11, de **Agencia Daga**.

![FotoFácil en tema claro](docs/captura.png)

## Instalar
1. Descarga `FotoFacil-<versión>-instalador.exe` de la página de [versiones](../../releases/latest).
2. Ábrelo. Si Windows muestra «Windows protegió su PC», pulsa **Más información > Ejecutar de todas formas**
   (el instalador no lleva firma de código).
3. Se instala para tu usuario, sin permisos de administrador.

El programa busca actualizaciones al iniciarse (se puede desactivar en el menú Ayuda).

## Qué hace
- **Capas:** opacidad, modos de fusión, mostrar u ocultar, duplicar, combinar, aplanar, transformar.
- **Herramientas:** mover, selecciones (rectángulo, elipse, lazo, varita mágica), recortar, cuentagotas, pincel,
  borrador, tampón de clonar, bote de pintura, degradado, formas y texto editable.
- **Ajustes:** brillo y contraste, niveles, exposición, tono y saturación, temperatura, blanco y negro, sepia…
  con vista previa.
- **Filtros:** desenfoques, enfocar, ruido, pixelar, viñeta, relieve, bordes.
- **Archivos:** PSD de Photoshop con capas, OpenRaster, PNG, JPG, WebP, BMP y TIFF.
- Varias imágenes en pestañas, historial de 40 pasos, tema claro y oscuro:

![FotoFácil en tema oscuro](docs/captura_oscuro.png)

## Desarrollo
Python 3.11 + PySide6 + NumPy + OpenCV + Pillow.

```
py -3.11 -m venv .venv
.venv\Scripts\pip install pyside6 numpy opencv-python-headless pillow truststore pyinstaller
.venv\Scripts\python main.py
```

- Compilar el programa y el instalador: `.venv\Scripts\python build.py` (necesita Inno Setup 6:
  `winget install JRSoftware.InnoSetup`).
- Pruebas: `.venv\Scripts\python tests\prueba_auto.py <carpeta>` (debe terminar con `TODO OK`).

### Publicar una versión nueva
1. Sube `__version__` en `fotofacil/__init__.py` y añade sus novedades en `NOVEDADES.md`.
2. `.venv\Scripts\python build.py`
3. Haz commit y push.
4. `.venv\Scripts\python publicar.py`: crea la versión en GitHub con el instalador.

© 2026 Agencia Daga
