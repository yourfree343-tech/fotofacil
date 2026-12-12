"""Abrir y guardar imágenes.

- PSD (Photoshop) con capas: se escribe a mano (RGB de 8 bits, canales sin comprimir) y se lee con un
  analizador propio de los registros de capa (nombre, opacidad, modo, visibilidad) y Pillow para los píxeles.
- ORA (OpenRaster, el formato con capas de GIMP y Krita): un ZIP con stack.xml y un PNG por capa.
- PNG, JPG, WebP, BMP, TIFF, GIF, ICO: con Qt (y Pillow si Qt no puede).
- Fotos del móvil: HEIC/HEIF (iPhone) con pi-heif (solo lee; sin codificadores GPL) y AVIF con Pillow (lee y guarda).
"""
import io
import json
import os
import struct
import xml.etree.ElementTree as ET
import zipfile

import numpy as np
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage, QImageReader, QImageWriter

from . import imageops as ops
from .document import ORA_KEY, ORA_TO_MODE, PSD_KEY, PSD_TO_MODE, ImageDoc, Layer, new_image

PREMUL = QImage.Format_ARGB32_Premultiplied
LAYERED = {".psd", ".ora"}
FLAT_WRITE = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP", ".bmp": "BMP",
              ".tif": "TIFF", ".tiff": "TIFF", ".avif": "AVIF"}
PIL_WRITE = {".avif"}         # Qt no trae AVIF: se guarda con Pillow
NO_ALPHA = {".jpg", ".jpeg", ".bmp"}

OPEN_FILTER = ("Imágenes (*.psd *.ora *.png *.jpg *.jpeg *.webp *.heic *.heif *.avif *.bmp *.gif *.tif *.tiff *.ico "
               "*.jfif);;Photoshop (*.psd);;OpenRaster (*.ora);;PNG (*.png);;JPEG (*.jpg *.jpeg *.jfif);;WebP (*.webp);;"
               "Fotos del móvil (*.heic *.heif *.avif);;"
               "Todos los archivos (*.*)")


class OpenError(Exception):
    pass


# ================================================================ abrir
def open_image(path):
    ext = os.path.splitext(path)[1].lower()
    with open(path, "rb") as f:
        data = f.read()
    name = os.path.basename(path)
    if ext == ".psd" or data[:4] == b"8BPS":
        doc = read_psd(data, name)
    elif ext == ".ora":
        doc = read_ora(data, name)
    else:
        img = _read_flat(data)
        doc = ImageDoc(img.width(), img.height(), name)
        doc.layers[0].image = img
        doc.composite()
    doc.path = path
    doc.reset_history("Abrir")
    return doc


def _read_flat(data):
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QIODevice.ReadOnly)
    r = QImageReader(buf)
    r.setAutoTransform(True)            # gira las fotos del móvil según su EXIF
    r.setAllocationLimit(2048)          # MB
    img = r.read()
    if img.isNull():
        try:
            from PIL import Image, ImageOps
            _heif()
            im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGBA")
            img = ops.from_rgba(np.asarray(im))
        except Exception as e:
            raise OpenError(f"No se reconoce el formato de la imagen ({r.errorString() or e}).")
    return img.convertToFormat(PREMUL)


def _heif():
    """Registra en Pillow el lector de HEIC/HEIF (las fotos del iPhone)."""
    try:
        import pi_heif
        pi_heif.register_heif_opener()
    except Exception:
        pass


def image_from_bytes(data):
    return _read_flat(data)


# ================================================================ guardar
def save(doc, path, quality=92):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".psd":
        data = write_psd(doc)
    elif ext == ".ora":
        data = write_ora(doc)
    elif ext in FLAT_WRITE:
        data = write_flat(doc, ext, quality)
    else:
        raise ValueError(f"Formato no admitido: {ext}")
    tmp = path + ".guardando"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def write_flat(doc, ext, quality=92, image=None):
    img = image if image is not None else doc.flattened(Qt.white if ext in NO_ALPHA else None)
    if ext in PIL_WRITE:
        from PIL import Image
        arr = ops.to_rgba(img.convertToFormat(PREMUL))
        out = io.BytesIO()
        Image.fromarray(np.ascontiguousarray(arr), "RGBA").save(out, "AVIF", quality=int(quality))
        return out.getvalue()
    if ext in NO_ALPHA:
        img = img.convertToFormat(QImage.Format_RGB32)
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    w = QImageWriter(buf, QByteArray(FLAT_WRITE[ext].encode()))
    if ext in (".jpg", ".jpeg", ".webp"):
        w.setQuality(int(quality))
    if not w.write(img):
        raise OSError(w.errorString())
    return bytes(buf.data())


def png_bytes(img):
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


# ================================================================ OpenRaster
def write_ora(doc):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "image/openraster", compress_type=zipfile.ZIP_STORED)
        root = ET.Element("image", w=str(doc.width), h=str(doc.height), version="0.0.5")
        stack = ET.SubElement(root, "stack")
        for i, l in reversed(list(enumerate(doc.layers))):     # en stack.xml la primera es la de arriba
            src = f"data/capa{i}.png"
            extra = {}
            if l.adjust:
                # otras aplicaciones ven una capa vacía; FotoFácil recupera el ajuste
                z.writestr(src, png_bytes(new_image(1, 1)))
                extra["fotofacil-adjust"] = json.dumps(l.adjust)
            elif l.mask is not None or ops.style_active(l.style):
                # otras aplicaciones ven la capa ya acabada (máscara y estilo); FotoFácil, la capa original
                shown = ops.apply_mask(l.image, l.mask) if (l.mask is not None and l.mask_on) else l.image
                pad = 0
                if ops.style_active(l.style):
                    arr, pad = ops.apply_style(ops.to_premul(shown), l.style)
                    shown = ops.from_premul(arr)
                    extra["fotofacil-style"] = json.dumps(l.style)
                    extra["fotofacil-pad"] = str(pad)
                z.writestr(src, png_bytes(shown))
                z.writestr(f"data/capa{i}-original.png", png_bytes(l.image))
                extra["fotofacil-src"] = f"data/capa{i}-original.png"
            else:
                z.writestr(src, png_bytes(l.image))
            if l.mask is not None:
                z.writestr(f"data/capa{i}-mascara.png", png_bytes(ops.gray_image(l.mask)))
                extra["fotofacil-mask"] = f"data/capa{i}-mascara.png"
                extra["fotofacil-mask-on"] = "1" if l.mask_on else "0"
            pad = int(extra.get("fotofacil-pad", 0))
            ET.SubElement(stack, "layer", name=l.name, src=src, x=str(l.x - pad if not l.adjust else 0),
                          y=str(l.y - pad if not l.adjust else 0),
                          opacity=f"{l.opacity:.3f}", visibility="visible" if l.visible else "hidden",
                          **{"composite-op": ORA_KEY.get(l.blend, "svg:src-over")}, **extra)
        z.writestr("stack.xml", ET.tostring(root, encoding="utf-8", xml_declaration=True))
        flat = doc.flattened()
        z.writestr("mergedimage.png", png_bytes(flat))
        z.writestr("Thumbnails/thumbnail.png",
                   png_bytes(flat.scaled(256, 256, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
    return out.getvalue()


def read_ora(data, name):
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        root = ET.fromstring(z.read("stack.xml"))
    except Exception as e:
        raise OpenError(f"El archivo OpenRaster está dañado ({e}).")
    w, h = int(root.get("w")), int(root.get("h"))
    doc = ImageDoc(w, h, name)
    layers = []

    def walk(stack, ox=0, oy=0, hidden=False):
        for el in stack:
            x, y = ox + int(float(el.get("x", 0))), oy + int(float(el.get("y", 0)))
            vis = el.get("visibility", "visible") != "hidden" and not hidden
            if el.tag == "stack":
                walk(el, x, y, not vis)
            elif el.tag == "layer" and el.get("src"):
                adjust = mask = style = None
                if el.get("fotofacil-src"):
                    pad = int(el.get("fotofacil-pad", 0) or 0)
                    x, y = x + pad, y + pad
                    try:
                        style = json.loads(el.get("fotofacil-style")) if el.get("fotofacil-style") else None
                    except Exception:
                        style = None
                src = el.get("fotofacil-src") or el.get("src")
                if el.get("fotofacil-adjust"):
                    try:
                        adjust = json.loads(el.get("fotofacil-adjust"))
                        assert adjust["key"] in ops.ADJUST
                    except Exception:
                        adjust = None
                if adjust:
                    img, x, y = new_image(w, h), 0, 0
                else:
                    img = _read_flat(z.read(src))
                if el.get("fotofacil-mask"):
                    try:
                        mask = ops.fit_mask(ops.to_premul(_read_flat(z.read(el.get("fotofacil-mask"))))[..., 0].copy(),
                                            img.width(), img.height())
                    except Exception:
                        mask = None
                if adjust and mask is None:
                    mask = np.full((h, w), 255, np.uint8)
                layers.append(Layer(el.get("name") or "Capa", img, x, y, vis,
                                    float(el.get("opacity", 1)),
                                    ORA_TO_MODE.get(el.get("composite-op", "svg:src-over"), "normal"),
                                    mask=mask, mask_on=el.get("fotofacil-mask-on", "1") != "0", adjust=adjust,
                                    style=style))
    walk(root.find("stack"))
    if layers:
        doc.layers = list(reversed(layers))
        doc.active = len(doc.layers) - 1
    doc.composite()
    return doc


# ================================================================ Photoshop (PSD)
def _pascal(name):
    b = name.encode("latin-1", "replace")[:255]
    raw = bytes([len(b)]) + b
    return raw + b"\0" * (-len(raw) % 4)


def _luni(name):
    u = name.encode("utf-16-be")
    data = struct.pack(">I", len(name)) + u
    data += b"\0" * (-len(data) % 4)
    return b"8BIMluni" + struct.pack(">I", len(data)) + data


def write_psd(doc):
    """PSD RGB de 8 bits con las capas (nombre, posición, opacidad, modo y visibilidad) y la imagen combinada."""
    W, H = doc.width, doc.height
    if max(W, H) > 30000:
        raise ValueError("Photoshop no admite imágenes de más de 30 000 píxeles de lado.")
    records, chans = [], []
    for l in doc.layers:                       # en el PSD la primera capa es la de abajo
        if l.adjust:
            # capa vacía + bloque propio con el ajuste (Photoshop no lo entiende y la deja vacía)
            planes, h, w, top, left = [b"", b"", b"", b""], 0, 0, 0, 0
        else:
            a = ops.to_rgba(l.image)
            h, w = a.shape[:2]
            top, left = l.y, l.x
            planes = [np.ascontiguousarray(a[..., c]).tobytes() for c in (3, 0, 1, 2)]
        cids = [-1, 0, 1, 2]
        mask_data = struct.pack(">I", 0)
        if l.mask is not None:
            mh, mw = l.mask.shape
            mt, ml = (0, 0) if l.adjust else (top, left)
            mask_data = struct.pack(">IiiiiBBH", 20, mt, ml, mt + mh, ml + mw, 255,
                                    0x02 if not l.mask_on else 0, 0)
            planes.append(np.ascontiguousarray(l.mask).tobytes())
            cids.append(-2)
        rec = struct.pack(">iiiiH", top, left, top + h, left + w, len(cids))
        for cid, pl in zip(cids, planes):
            rec += struct.pack(">hI", cid, 2 + len(pl))
        flags = 0x08 | (0x02 if not l.visible else 0)
        rec += b"8BIM" + PSD_KEY.get(l.blend, "norm").encode() + struct.pack(">BBBB", round(l.opacity * 255), 0, flags, 0)
        extra = mask_data + struct.pack(">I", 0) + _pascal(l.name) + _luni(l.name)
        for key, val in ((b"FFaj", l.adjust), (b"FFst", l.style if ops.style_active(l.style) else None)):
            if val:
                js = json.dumps(val).encode("utf-8")
                js += b" " * (-len(js) % 4)
                extra += b"8BIM" + key + struct.pack(">I", len(js)) + js
        rec += struct.pack(">I", len(extra)) + extra
        records.append(rec)
        chans.append(b"".join(struct.pack(">H", 0) + pl for pl in planes))
    layer_info = struct.pack(">h", -len(doc.layers)) + b"".join(records) + b"".join(chans)
    layer_info += b"\0" * (len(layer_info) % 2)
    lmi = struct.pack(">I", len(layer_info)) + layer_info + struct.pack(">I", 0)
    flat = ops.to_rgba(doc.flattened())
    merged = struct.pack(">H", 0) + b"".join(np.ascontiguousarray(flat[..., c]).tobytes() for c in (0, 1, 2, 3))
    header = b"8BPS" + struct.pack(">H6sHIIHH", 1, b"\0" * 6, 4, H, W, 8, 3)
    resources = b""
    if doc.guides:                              # recurso 1032 de Photoshop: guías y cuadrícula
        g = struct.pack(">IIII", 1, 576, 576, len(doc.guides))
        g += b"".join(struct.pack(">iB", int(round(v * 32)), 0 if o == "v" else 1) for o, v in doc.guides)
        g += b"\0" * (len(g) % 2)
        resources = b"8BIM" + struct.pack(">H", 1032) + b"\0\0" + struct.pack(">I", len(g)) + g
    return (header + struct.pack(">I", 0) + struct.pack(">I", len(resources)) + resources
            + struct.pack(">I", len(lmi)) + lmi + merged)


def _decode_channel(data, comp, w, h, rle_counts=None):
    """Píxeles de un canal de capa de 8 bits (sin comprimir, RLE/PackBits o ZIP)."""
    n = w * h
    if comp == 0:
        return np.frombuffer(data, np.uint8, count=n).reshape(h, w)
    if comp == 1:
        from PIL import Image
        body = data[2 * h:]                     # tabla con la longitud de cada fila
        im = Image.frombytes("L", (w, h), body, "packbits", "L")
        return np.asarray(im)
    import zlib
    raw = np.frombuffer(zlib.decompress(data), np.uint8, count=n).reshape(h, w)
    if comp == 3:                              # ZIP con predicción: cada byte es la diferencia con el anterior
        raw = np.cumsum(raw, axis=1, dtype=np.uint8)
    return raw


def _psd_layers(data):
    """Capas de un PSD de 8 bits: lista de dict(name, opacity, blend, visible, rect, divider, rgba)."""
    o = 12
    nch_img, H, W, depth, mode = struct.unpack_from(">HIIHH", data, o)
    if depth != 8 or mode not in (1, 3):
        return None
    o = 26
    o += 4 + struct.unpack_from(">I", data, o)[0]     # datos del modo de color
    o += 4 + struct.unpack_from(">I", data, o)[0]     # recursos de imagen
    lmi_len = struct.unpack_from(">I", data, o)[0]
    o += 4
    if lmi_len == 0:
        return []
    li_len = struct.unpack_from(">I", data, o)[0]
    o += 4
    if li_len == 0:
        return []
    count = abs(struct.unpack_from(">h", data, o)[0])
    o += 2
    recs = []
    for _ in range(count):
        top, left, bottom, right, nch = struct.unpack_from(">iiiiH", data, o)
        o += 18
        chans = []
        for _c in range(nch):
            cid, ln = struct.unpack_from(">hI", data, o)
            chans.append((cid, ln))
            o += 6
        sig, key, opacity, clip, flags, _f, extra_len = struct.unpack_from(">4s4sBBBBI", data, o)
        o += 16
        end = o + extra_len
        p = o
        mask_len = struct.unpack_from(">I", data, p)[0]
        mask_rect = struct.unpack_from(">iiii", data, p + 4) if mask_len >= 16 else (0, 0, 0, 0)
        mask_default = data[p + 20] if mask_len >= 18 else 255
        mask_flags = data[p + 21] if mask_len >= 18 else 0
        p += 4 + mask_len
        p += 4 + struct.unpack_from(">I", data, p)[0]   # rangos de fusión
        n = data[p]
        name = data[p + 1:p + 1 + n].decode("latin-1", "replace")
        p += 1 + n
        p += -(1 + n) % 4
        divider = 0
        adjust = style = None
        while p + 12 <= end:
            sig2, k2, ln = struct.unpack_from(">4s4sI", data, p)
            p += 12
            if sig2 not in (b"8BIM", b"8B64"):
                break
            if k2 == b"luni":
                nc = struct.unpack_from(">I", data, p)[0]
                name = data[p + 4:p + 4 + nc * 2].decode("utf-16-be", "replace").rstrip("\0")
            elif k2 in (b"lsct", b"lsdk"):
                divider = struct.unpack_from(">I", data, p)[0]
            elif k2 == b"FFst":
                try:
                    style = json.loads(data[p:p + ln].decode("utf-8"))
                except Exception:
                    style = None
            elif k2 == b"FFaj":
                try:
                    adjust = json.loads(data[p:p + ln].decode("utf-8"))
                    if adjust.get("key") not in ops.ADJUST:
                        adjust = None
                except Exception:
                    adjust = None
            p += ln
        o = end
        recs.append(dict(name=name, opacity=opacity / 255, blend=PSD_TO_MODE.get(key.decode("latin-1"), "normal"),
                         visible=not (flags & 0x02), rect=(left, top, right - left, bottom - top),
                         divider=divider, chans=chans, mask_rect=mask_rect, mask_default=mask_default,
                         mask_off=bool(mask_flags & 0x02), adjust=adjust, style=style))
    # datos de los canales, en el mismo orden
    for r in recs:
        x, y, w, h = r["rect"]
        planes = {}
        for cid, ln in r["chans"]:
            comp = struct.unpack_from(">H", data, o)[0]
            body = data[o + 2:o + ln]
            o += ln
            if cid == -2:
                mt, ml, mb, mr = r["mask_rect"]
                if mb > mt and mr > ml and ln > 2:
                    try:
                        r["mask"] = _decode_channel(body, comp, mr - ml, mb - mt)
                    except Exception:
                        pass
                continue
            if w <= 0 or h <= 0 or ln <= 2:
                continue
            try:
                planes[cid] = _decode_channel(body, comp, w, h)
            except Exception:
                pass
        if w > 0 and h > 0 and 0 in planes:
            g = planes[0]
            rgba = np.empty((h, w, 4), np.uint8)
            if mode == 3:
                rgba[..., 0], rgba[..., 1], rgba[..., 2] = g, planes.get(1, g), planes.get(2, g)
            else:
                rgba[..., 0] = rgba[..., 1] = rgba[..., 2] = g
            rgba[..., 3] = planes.get(-1, 255)
            r["rgba"] = rgba
    return recs


def read_psd(data, name):
    try:
        recs = _psd_layers(data)
    except Exception:
        recs = None
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        im.load()
        W, H = im.size
    except Exception as e:
        if not recs:
            raise OpenError(f"No se puede abrir este PSD ({e}). FotoFácil abre PSD en RGB o escala de grises "
                            "de 8 bits.")
        im = None
        W, H = struct.unpack_from(">II", data, 14)[::-1]
    doc = ImageDoc(W, H, name)
    layers = []
    # carpetas: en el PSD son marcadores (divider 1/2 = carpeta, 3 = fin de carpeta) y las capas van de abajo
    # arriba; se recorren de arriba abajo para que una carpeta oculta oculte lo que contiene
    groups = []
    for rec in reversed(recs or []):
        if rec["divider"] in (1, 2):
            groups.append(rec["visible"] and all(groups))
            continue
        if rec["divider"] == 3:
            if groups:
                groups.pop()
            continue
        if rec.get("adjust"):
            x, y, w, h = 0, 0, W, H
            img = new_image(W, H)
        elif "rgba" in rec:
            x, y, w, h = rec["rect"]
            img = ops.from_rgba(rec["rgba"])
        else:
            continue
        mask = None
        if "mask" in rec:
            mt, ml, _mb, _mr = rec["mask_rect"]
            full = np.full((h, w), rec["mask_default"], np.uint8)
            mask = ops.mask_region(rec["mask"], x - ml, y - mt, w, h, rec["mask_default"])
            mask = mask if mask.shape == full.shape else full
        elif rec.get("adjust"):
            mask = np.full((H, W), 255, np.uint8)
        layers.insert(0, Layer(rec["name"] or "Capa", img, x, y, rec["visible"] and all(groups), rec["opacity"],
                               rec["blend"], mask=mask, mask_on=not rec["mask_off"], adjust=rec.get("adjust"),
                               style=rec.get("style")))
    if not layers and im is not None:
        im.seek(0)
        layers = [Layer("Fondo", ops.from_rgba(np.asarray(im.convert("RGBA"))))]
    if not layers:
        raise OpenError("Este PSD no tiene capas que FotoFácil pueda leer.")
    doc.layers = layers
    doc.active = len(layers) - 1
    doc.guides = _psd_guides(data)
    doc.composite()
    return doc


def _psd_guides(data):
    """Guías del recurso 1032 de un PSD (lista de ("v" | "h", píxeles))."""
    try:
        o = 26
        o += 4 + struct.unpack_from(">I", data, o)[0]
        end = o + 4 + struct.unpack_from(">I", data, o)[0]
        o += 4
        while o + 12 <= end:
            if data[o:o + 4] != b"8BIM":
                break
            rid = struct.unpack_from(">H", data, o + 4)[0]
            n = data[o + 6]
            o += 6 + 1 + n + ((1 + n) % 2)
            size = struct.unpack_from(">I", data, o)[0]
            o += 4
            if rid == 1032:
                count = struct.unpack_from(">I", data, o + 12)[0]
                out = []
                for i in range(count):
                    loc, dr = struct.unpack_from(">iB", data, o + 16 + i * 5)
                    out.append(("v" if dr == 0 else "h", round(loc / 32)))
                return out
            o += size + (size % 2)
    except Exception:
        pass
    return []
