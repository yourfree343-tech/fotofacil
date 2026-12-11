"""Operaciones con píxeles: conversión QImage ↔ numpy, ajustes de color, filtros, relleno y máscaras.

Las capas son QImage ARGB32 premultiplicadas. Los ajustes trabajan con RGBA sin premultiplicar (uint8);
los desenfoques y escalados, con los píxeles premultiplicados para que no salgan halos oscuros en los bordes.
"""
import os

import cv2
import numpy as np
from PySide6.QtCore import QPointF
from PySide6.QtGui import QImage, QPainterPath, QPolygonF

PREMUL = QImage.Format_ARGB32_Premultiplied


# ================================================================ conversiones
def _view(img, channels):
    h, w = img.height(), img.width()
    arr = np.frombuffer(img.constBits(), np.uint8, count=img.sizeInBytes()).reshape(h, img.bytesPerLine())
    return arr[:, :w * channels].reshape(h, w, channels) if channels > 1 else arr[:, :w]


def to_rgba(img):
    """QImage → array HxWx4 RGBA sin premultiplicar (copia)."""
    if img.isNull() or img.width() == 0:
        return np.zeros((0, 0, 4), np.uint8)
    c = img.convertToFormat(QImage.Format_RGBA8888)
    return _view(c, 4).copy()


def from_rgba(arr):
    """Array HxWx4 RGBA sin premultiplicar → QImage ARGB32 premultiplicada."""
    arr = np.ascontiguousarray(arr, dtype=np.uint8)
    h, w = arr.shape[:2]
    img = QImage(arr.data, w, h, w * 4, QImage.Format_RGBA8888)
    return img.convertToFormat(PREMUL)  # convertToFormat copia: arr ya puede liberarse


def to_premul(img):
    """QImage → array HxWx4 BGRA premultiplicado (copia)."""
    c = img if img.format() == PREMUL else img.convertToFormat(PREMUL)
    return _view(c, 4).copy()


def from_premul(arr):
    arr = np.ascontiguousarray(arr, dtype=np.uint8)
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, w * 4, PREMUL).copy()


def to_gray(img):
    """QImage (Alpha8 o Grayscale8) → array HxW uint8 (copia)."""
    return _view(img, 1).copy()


def mask_to_qimage(mask):
    """Máscara HxW uint8 → QImage Alpha8 (para recortar con QPainter)."""
    m = np.ascontiguousarray(mask, dtype=np.uint8)
    h, w = m.shape
    return QImage(m.data, w, h, w, QImage.Format_Alpha8).copy()


# ================================================================ máscaras
def mask_outline(mask):
    """Contorno de una máscara como QPainterPath (para las «hormigas» de la selección)."""
    path = QPainterPath()
    if mask is None:
        return path
    binary = (mask > 127).astype(np.uint8)
    contours, _ = cv2.findContours(binary, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    for c in contours:
        pts = c.reshape(-1, 2)
        if len(pts) < 2:
            continue
        # el contorno de OpenCV pasa por el centro de los píxeles del borde: se ensancha medio píxel
        poly = QPolygonF([QPointF(float(x) + 0.5, float(y) + 0.5) for x, y in pts])
        path.addPolygon(poly)
        path.closeSubpath()
    return path


def mask_bounds(mask):
    """(x, y, w, h) de la parte seleccionada, o None si está vacía."""
    if mask is None:
        return None
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
    return x0, y0, x1 - x0 + 1, y1 - y0 + 1


def feather(mask, radius):
    if radius <= 0:
        return mask
    k = int(radius * 3) | 1
    return cv2.GaussianBlur(mask, (k, k), radius)


def grow(mask, px):
    """Expande (px > 0) o contrae (px < 0) la selección."""
    if px == 0:
        return mask
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * abs(px) + 1, 2 * abs(px) + 1))
    return cv2.dilate(mask, k) if px > 0 else cv2.erode(mask, k)


def color_region(rgba, x, y, tolerance, contiguous=True):
    """Máscara (uint8 0/255) de los píxeles parecidos al del punto (x, y): varita mágica y bote de pintura."""
    h, w = rgba.shape[:2]
    if not (0 <= x < w and 0 <= y < h):
        return np.zeros((h, w), np.uint8)
    seed = rgba[y, x].astype(np.int16)
    a = rgba.astype(np.int16)
    # los píxeles transparentes se comparan solo por su transparencia
    diff_rgb = np.abs(a[..., :3] - seed[:3]).max(axis=2)
    both_clear = (a[..., 3] < 8) & (seed[3] < 8)
    diff = np.where(both_clear, 0, np.maximum(diff_rgb, np.abs(a[..., 3] - seed[3])))
    within = (diff <= tolerance).astype(np.uint8) * 255
    if not contiguous:
        return within
    ff = np.zeros((h + 2, w + 2), np.uint8)
    cv2.floodFill(within.copy(), ff, (int(x), int(y)), 128, 0, 0, 4 | (255 << 8) | cv2.FLOODFILL_MASK_ONLY)
    return ff[1:-1, 1:-1]


# ================================================================ ajustes (RGBA uint8 → RGBA uint8)
def _rgb(a):
    return a[..., :3].astype(np.float32)


def _merge(a, rgb):
    out = a.copy()
    out[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    return out


def _lut(a, table):
    out = a.copy()
    out[..., :3] = cv2.LUT(np.ascontiguousarray(a[..., :3]), table.astype(np.uint8))
    return out


def brightness_contrast(a, brightness=0, contrast=0):
    x = np.arange(256, dtype=np.float32)
    x = x + brightness * 1.5
    f = (259 * (contrast * 1.28 + 255)) / (255 * (259 - contrast * 1.28))
    x = f * (x - 128) + 128
    return _lut(a, np.clip(x, 0, 255))


def levels(a, black=0, white=255, gamma=1.0, out_black=0, out_white=255):
    x = np.arange(256, dtype=np.float32)
    x = np.clip((x - black) / max(1, white - black), 0, 1) ** (1.0 / max(0.05, gamma))
    x = out_black + x * (out_white - out_black)
    return _lut(a, np.clip(x, 0, 255))


def hue_saturation(a, hue=0, saturation=0, lightness=0):
    rgb = np.ascontiguousarray(a[..., :3]).astype(np.float32) / 255
    hls = cv2.cvtColor(rgb, cv2.COLOR_RGB2HLS)
    hls[..., 0] = (hls[..., 0] + hue) % 360
    s = saturation / 100
    sat = hls[..., 2]
    hls[..., 2] = np.clip(sat * (1 + s) if s < 0 else sat + (1 - sat) * s * np.sqrt(sat), 0, 1)
    l = lightness / 100
    hls[..., 1] = np.clip(hls[..., 1] * (1 + l) if l < 0 else hls[..., 1] + (1 - hls[..., 1]) * l, 0, 1)
    rgb = cv2.cvtColor(hls, cv2.COLOR_HLS2RGB) * 255
    return _merge(a, rgb)


def vibrance(a, amount=0):
    """Intensidad: satura más los colores apagados que los ya saturados."""
    rgb = _rgb(a)
    mx, mn = rgb.max(axis=2, keepdims=True), rgb.min(axis=2, keepdims=True)
    sat = (mx - mn) / 255
    mean = rgb.mean(axis=2, keepdims=True)
    k = amount / 100 * (1 - sat) * 1.5
    return _merge(a, mean + (rgb - mean) * (1 + k))


def temperature(a, temp=0, tint=0):
    rgb = _rgb(a)
    rgb[..., 0] += temp * 0.6
    rgb[..., 2] -= temp * 0.6
    rgb[..., 1] -= tint * 0.5
    return _merge(a, rgb)


def exposure(a, ev=0.0):
    x = np.arange(256, dtype=np.float32) / 255
    x = (x ** 2.2 * (2 ** ev)) ** (1 / 2.2) * 255
    return _lut(a, np.clip(x, 0, 255))


def grayscale(a):
    rgb = _rgb(a)
    y = rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114
    return _merge(a, np.repeat(y[..., None], 3, axis=2))


def sepia(a, amount=100):
    rgb = _rgb(a)
    m = np.array([[0.393, 0.769, 0.189], [0.349, 0.686, 0.168], [0.272, 0.534, 0.131]], np.float32)
    sep = rgb @ m.T
    t = amount / 100
    return _merge(a, rgb * (1 - t) + sep * t)


def invert(a):
    out = a.copy()
    out[..., :3] = 255 - a[..., :3]
    return out


def threshold(a, level=128):
    g = grayscale(a)[..., 0]
    v = np.where(g >= level, 255, 0).astype(np.uint8)
    out = a.copy()
    out[..., 0] = out[..., 1] = out[..., 2] = v
    return out


def posterize(a, n=4):
    n = max(2, int(n))
    x = np.arange(256, dtype=np.float32)
    x = np.round(x / 255 * (n - 1)) / (n - 1) * 255
    return _lut(a, x)


def auto_levels(a):
    """Corrección automática: estira cada canal entre sus percentiles 0,5 % y 99,5 % (sin contar lo transparente)."""
    vis = a[..., 3] > 16
    if vis.sum() < 16:
        return a.copy()
    out = a.copy()
    for c in range(3):
        ch = a[..., c][vis]
        lo, hi = np.percentile(ch, 0.5), np.percentile(ch, 99.5)
        if hi - lo < 8:
            continue
        x = np.clip((np.arange(256, dtype=np.float32) - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8)
        out[..., c] = x[a[..., c]]
    return out


def _monotone(points):
    """LUT de 256 valores que pasa por los puntos (x, y) con una curva suave que no oscila (Fritsch-Carlson)."""
    pts = sorted({int(round(min(255, max(0, x)))): float(min(255, max(0, y))) for x, y in points}.items())
    if len(pts) == 1:
        return np.full(256, pts[0][1], np.float32)
    xs = np.array([p[0] for p in pts], np.float64)
    ys = np.array([p[1] for p in pts], np.float64)
    h = np.diff(xs)
    d = np.diff(ys) / h
    m = np.empty(len(xs))
    m[0], m[-1] = d[0], d[-1]
    for i in range(1, len(xs) - 1):
        m[i] = 0.0 if d[i - 1] * d[i] <= 0 else (d[i - 1] + d[i]) / 2
    for i in range(len(d)):
        if d[i] == 0:
            m[i] = m[i + 1] = 0.0
        else:
            a, b = m[i] / d[i], m[i + 1] / d[i]
            s = a * a + b * b
            if s > 9:
                t = 3 / np.sqrt(s)
                m[i], m[i + 1] = t * a * d[i], t * b * d[i]
    x = np.arange(256, dtype=np.float64)
    i = np.clip(np.searchsorted(xs, x, side="right") - 1, 0, len(xs) - 2)
    t = np.clip((x - xs[i]) / h[i], 0, 1)
    t2, t3 = t * t, t * t * t
    y = ((2 * t3 - 3 * t2 + 1) * ys[i] + (t3 - 2 * t2 + t) * h[i] * m[i] + (-2 * t3 + 3 * t2) * ys[i + 1]
         + (t3 - t2) * h[i] * m[i + 1])
    y = np.where(x < xs[0], ys[0], np.where(x > xs[-1], ys[-1], y))
    return np.clip(y, 0, 255).astype(np.float32)


LINEAR = [[0, 0], [255, 255]]


def curves(a, rgb=None, r=None, g=None, b=None):
    """Curvas: una curva para los tres canales y otra para cada canal (listas de puntos [entrada, salida])."""
    base = _monotone(rgb or LINEAR)
    out = a.copy()
    for c, pts in enumerate((r, g, b)):
        lut = _monotone(pts or LINEAR)
        table = lut[np.clip(np.round(base), 0, 255).astype(np.int32)]
        out[..., c] = np.clip(np.round(table), 0, 255).astype(np.uint8)[a[..., c]]
    return out


def channel_matrix(a, rr=100, rg=0, rb=0, gr=0, gg=100, gb=0, br=0, bg=0, bb=100):
    """Mezclador de canales (no se usa en el menú todavía)."""
    m = np.array([[rr, rg, rb], [gr, gg, gb], [br, bg, bb]], np.float32) / 100
    return _merge(a, _rgb(a) @ m.T)


# ================================================================ filtros
def _premul_f(a):
    f = a.astype(np.float32)
    al = f[..., 3:4] / 255
    f[..., :3] *= al
    return f


def _unpremul(f):
    al = f[..., 3:4]
    out = np.empty_like(f)
    out[..., 3:4] = al
    safe = np.where(al > 0.5, al, 1)
    out[..., :3] = np.where(al > 0.5, f[..., :3] * 255 / safe, 0)
    return np.clip(out, 0, 255).astype(np.uint8)


def gaussian_blur(a, radius=4.0):
    if radius <= 0:
        return a.copy()
    f = _premul_f(a)
    f = cv2.GaussianBlur(f, (0, 0), radius, borderType=cv2.BORDER_REPLICATE)
    return _unpremul(f)


def motion_blur(a, distance=20, angle=0):
    d = max(1, int(distance))
    k = np.zeros((2 * d + 1, 2 * d + 1), np.float32)
    k[d, :] = 1
    rot = cv2.getRotationMatrix2D((d, d), angle, 1.0)
    k = cv2.warpAffine(k, rot, k.shape[::-1])
    k /= max(k.sum(), 1e-6)
    f = cv2.filter2D(_premul_f(a), -1, k, borderType=cv2.BORDER_REPLICATE)
    return _unpremul(f)


def sharpen(a, amount=80, radius=1.5):
    rgb = _rgb(a)
    blur = cv2.GaussianBlur(rgb, (0, 0), max(0.3, radius))
    return _merge(a, rgb + (rgb - blur) * (amount / 100))


def add_noise(a, amount=10, mono=True):
    h, w = a.shape[:2]
    rng = np.random.default_rng()
    if mono:
        n = rng.normal(0, amount * 1.2, (h, w, 1)).astype(np.float32)
    else:
        n = rng.normal(0, amount * 1.2, (h, w, 3)).astype(np.float32)
    return _merge(a, _rgb(a) + n)


def denoise(a, strength=5):
    s = int(strength)
    if s <= 0:
        return a.copy()
    rgb = np.ascontiguousarray(a[..., :3])
    out = cv2.bilateralFilter(rgb, d=0, sigmaColor=s * 6, sigmaSpace=max(1, s // 2 + 1))
    r = a.copy()
    r[..., :3] = out
    return r


def median(a, size=3):
    k = max(3, int(size) | 1)
    r = a.copy()
    r[..., :3] = cv2.medianBlur(np.ascontiguousarray(a[..., :3]), k)
    return r


def pixelate(a, size=10):
    s = max(2, int(size))
    h, w = a.shape[:2]
    small = cv2.resize(_premul_f(a), (max(1, w // s), max(1, h // s)), interpolation=cv2.INTER_AREA)
    big = cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)
    return _unpremul(big)


def vignette(a, amount=50, size=60):
    h, w = a.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    nx, ny = (xx - w / 2) / (w / 2), (yy - h / 2) / (h / 2)
    d = np.sqrt(nx * nx + ny * ny) / np.sqrt(2)
    start = size / 100 * 0.9
    t = np.clip((d - start) / max(0.05, 1 - start), 0, 1) ** 1.6
    k = 1 - t * amount / 100
    return _merge(a, _rgb(a) * k[..., None])


def emboss(a, strength=1.0):
    k = np.array([[-2, -1, 0], [-1, 1, 1], [0, 1, 2]], np.float32) * strength
    g = cv2.cvtColor(np.ascontiguousarray(a[..., :3]), cv2.COLOR_RGB2GRAY).astype(np.float32)
    e = np.clip(cv2.filter2D(g, -1, k) - g + 128, 0, 255)
    return _merge(a, np.repeat(e[..., None], 3, axis=2))


def edges(a):
    g = cv2.cvtColor(np.ascontiguousarray(a[..., :3]), cv2.COLOR_RGB2GRAY)
    e = 255 - cv2.Canny(g, 60, 160)
    return _merge(a, np.repeat(e[..., None].astype(np.float32), 3, axis=2))


# ================================================================ geometría
def resize_premul(img, w, h, method="auto"):
    """Escala una QImage con buena calidad (área para reducir, bicúbica para ampliar)."""
    if w == img.width() and h == img.height():
        return img.copy()
    arr = to_premul(img)
    if method == "nearest":
        interp = cv2.INTER_NEAREST
    elif method == "bilinear":
        interp = cv2.INTER_LINEAR
    elif w < img.width() and h < img.height():
        interp = cv2.INTER_AREA
    else:
        interp = cv2.INTER_CUBIC
    out = cv2.resize(arr, (max(1, w), max(1, h)), interpolation=interp)
    if interp == cv2.INTER_CUBIC:  # la bicúbica puede pasarse de rango en premultiplicado
        al = out[..., 3:4]
        out[..., :3] = np.minimum(out[..., :3], al)
    return from_premul(out)


def alpha_bounds(img):
    """(x, y, w, h) de la parte no transparente de una QImage, o None."""
    if img.isNull():
        return None
    a = to_premul(img)[..., 3]
    return mask_bounds(np.where(a > 0, 255, 0).astype(np.uint8))


# ================================================================ máscaras de capa
def gray_image(mask):
    """Máscara HxW uint8 → QImage opaca en grises (para pintar en ella con QPainter)."""
    m = np.ascontiguousarray(mask, dtype=np.uint8)
    h, w = m.shape
    arr = np.empty((h, w, 4), np.uint8)
    arr[..., 0] = arr[..., 1] = arr[..., 2] = m
    arr[..., 3] = 255
    return from_premul(arr)


def luminance(bgra):
    """Luminosidad (uint8) de un array BGRA premultiplicado y opaco."""
    f = bgra[..., 2] * 0.299 + bgra[..., 1] * 0.587 + bgra[..., 0] * 0.114
    return np.clip(np.round(f), 0, 255).astype(np.uint8)


def fit_mask(mask, w, h, fill=255):
    """Ajusta una máscara a w×h (recorta o rellena por la derecha y por abajo)."""
    if mask.shape == (h, w):
        return mask
    out = np.full((h, w), fill, np.uint8)
    mh, mw = min(h, mask.shape[0]), min(w, mask.shape[1])
    out[:mh, :mw] = mask[:mh, :mw]
    return out


def mask_region(mask, x, y, w, h, fill=255):
    """Trozo w×h de la máscara empezando en (x, y); lo que cae fuera vale `fill`."""
    out = np.full((h, w), fill, np.uint8)
    mh, mw = mask.shape
    x0, y0, x1, y1 = max(0, x), max(0, y), min(mw, x + w), min(mh, y + h)
    if x1 > x0 and y1 > y0:
        out[y0 - y:y1 - y, x0 - x:x1 - x] = mask[y0:y1, x0:x1]
    return out


def mask_as_image(mask):
    """Máscara → QImage blanca cuya transparencia es la máscara (para girarla o escalarla como la capa)."""
    m = np.ascontiguousarray(mask, dtype=np.uint8)
    h, w = m.shape
    arr = np.empty((h, w, 4), np.uint8)
    arr[..., 0] = arr[..., 1] = arr[..., 2] = m
    arr[..., 3] = m
    return from_premul(arr)


def image_alpha(img):
    return np.ascontiguousarray(to_premul(img)[..., 3])


def apply_mask(img, mask):
    """Copia de la imagen con la máscara aplicada a su transparencia."""
    out = img.copy()
    from PySide6.QtGui import QPainter
    p = QPainter(out)
    p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    p.drawImage(0, 0, mask_to_qimage(fit_mask(mask, img.width(), img.height())))
    p.end()
    return out


# ================================================================ herramientas de retoque
def heal(base, src, mask, soft):
    """Pincel corrector: mezcla la textura `src` sobre `base` ajustando el tono a lo que la rodea (Poisson).

    base, src: BGRA premultiplicado del mismo tamaño; mask: uint8 (dónde se pintó); soft: float 0-1 (borde suave
    del pincel por la opacidad). Devuelve el BGRA resultante.
    """
    if not mask.any():
        return base.copy()
    pad = 10
    b3 = cv2.copyMakeBorder(np.ascontiguousarray(base[..., :3]), pad, pad, pad, pad, cv2.BORDER_REFLECT)
    s3 = cv2.copyMakeBorder(np.ascontiguousarray(src[..., :3]), pad, pad, pad, pad, cv2.BORDER_REFLECT)
    m = cv2.copyMakeBorder(np.where(mask > 0, 255, 0).astype(np.uint8), pad, pad, pad, pad,
                           cv2.BORDER_CONSTANT, value=0)
    x, y, w, h = cv2.boundingRect(m)
    try:
        out3 = cv2.seamlessClone(s3, b3, m, (x + w // 2, y + h // 2), cv2.NORMAL_CLONE)
    except cv2.error:
        out3 = s3
    out3 = out3[pad:-pad, pad:-pad].astype(np.float32)
    res = base.astype(np.float32)
    healed = np.minimum(out3, res[..., 3:4])          # premultiplicado: el color no puede pasar de la opacidad
    k = soft[..., None]
    res[..., :3] = res[..., :3] + (healed - res[..., :3]) * k
    return np.clip(np.round(res), 0, 255).astype(np.uint8)


def spot_heal(base, mask, radius=5):
    """Corrector puntual: rellena lo pintado con lo que lo rodea (inpaint)."""
    if not mask.any():
        return base.copy()
    m = np.where(mask > 0, 255, 0).astype(np.uint8)
    m = cv2.dilate(m, np.ones((3, 3), np.uint8))
    out = base.copy()
    out[..., :3] = cv2.inpaint(np.ascontiguousarray(base[..., :3]), m, max(1, int(radius)), cv2.INPAINT_TELEA)
    out[..., :3] = np.minimum(out[..., :3], out[..., 3:4])
    return out


def _tone_weights(lum, rng):
    """Peso por píxel según la zona tonal elegida (sombras, medios tonos o luces)."""
    x = lum / 255
    if rng == "shadows":
        return np.clip(1 - x * 1.6, 0, 1) ** 1.2
    if rng == "highlights":
        return np.clip(x * 1.6 - 0.6, 0, 1) ** 1.2
    return np.clip(1 - np.abs(x - 0.5) * 2, 0, 1) ** 0.8


def tone_effect(a, effect="dodge", rng="midtones"):
    """Versión «al 100 %» de sobreexponer, subexponer o esponja sobre RGBA; el pincel la mezcla con su fuerza."""
    rgb = _rgb(a)
    lum = rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114
    if effect in ("sponge", "desaturate"):
        k = -1.0 if effect == "desaturate" else 0.8
        mean = lum[..., None]
        return _merge(a, mean + (rgb - mean) * (1 + k))
    wgt = _tone_weights(lum, rng)[..., None]
    if effect == "dodge":
        out = rgb + (255 - rgb) * 0.6 * wgt
    else:
        out = rgb * (1 - 0.6 * wgt)
    return _merge(a, out)


# ================================================================ tabla de ajustes y filtros
# clave → (título, función, parámetros). Parámetro: (clave, etiqueta, mínimo, máximo, por defecto[, tipo])
ADJUST = {
    "brightness": ("Brillo y contraste", brightness_contrast,
                   [("brightness", "Brillo", -100, 100, 0), ("contrast", "Contraste", -100, 100, 0)]),
    "levels": ("Niveles", levels,
               [("black", "Negro", 0, 254, 0), ("white", "Blanco", 1, 255, 255),
                ("gamma", "Medios tonos", 0.1, 5.0, 1.0, "float")]),
    "curves": ("Curvas", curves, "curves"),
    "exposure": ("Exposición", exposure, [("ev", "Exposición (pasos)", -5.0, 5.0, 0.0, "float")]),
    "hue": ("Tono y saturación", hue_saturation,
            [("hue", "Tono", -180, 180, 0), ("saturation", "Saturación", -100, 100, 0),
             ("lightness", "Luminosidad", -100, 100, 0)]),
    "vibrance": ("Intensidad", vibrance, [("amount", "Intensidad", -100, 100, 30)]),
    "temperature": ("Temperatura y tinte", temperature,
                    [("temp", "Temperatura (frío ↔ cálido)", -100, 100, 0),
                     ("tint", "Tinte (verde ↔ magenta)", -100, 100, 0)]),
    "grayscale": ("Blanco y negro", grayscale, []),
    "sepia": ("Sepia", sepia, [("amount", "Intensidad", 0, 100, 100)]),
    "invert": ("Invertir colores", invert, []),
    "threshold": ("Umbral", threshold, [("level", "Nivel", 1, 255, 128)]),
    "posterize": ("Posterizar", posterize, [("n", "Niveles por canal", 2, 32, 4)]),
    "auto": ("Corrección automática", auto_levels, []),
    "blur": ("Desenfoque gaussiano", gaussian_blur, [("radius", "Radio (px)", 0.1, 200.0, 4.0, "float")]),
    "motion": ("Desenfoque de movimiento", motion_blur,
               [("distance", "Distancia (px)", 1, 300, 20), ("angle", "Ángulo (°)", -180, 180, 0)]),
    "sharpen": ("Enfocar", sharpen,
                [("amount", "Cantidad (%)", 1, 500, 80), ("radius", "Radio (px)", 0.3, 20.0, 1.5, "float")]),
    "noise": ("Añadir ruido", add_noise,
              [("amount", "Cantidad", 1, 100, 10), ("mono", "Monocromático", 0, 1, True, "bool")]),
    "denoise": ("Reducir ruido", denoise, [("strength", "Intensidad", 1, 20, 5)]),
    "median": ("Mediana", median, [("size", "Radio", 3, 31, 3)]),
    "pixelate": ("Pixelar", pixelate, [("size", "Tamaño de celda (px)", 2, 200, 12)]),
    "vignette": ("Viñeta", vignette,
                 [("amount", "Intensidad", 0, 100, 50), ("size", "Centro libre (%)", 0, 100, 60)]),
    "emboss": ("Relieve", emboss, [("strength", "Intensidad", 0.2, 5.0, 1.0, "float")]),
    "edges": ("Bordes (dibujo)", edges, []),
}

# los que pueden ser capa de ajuste (solo dependen de cada píxel, no de los vecinos)
ADJUST_LAYER_KEYS = ["brightness", "levels", "curves", "exposure", "hue", "vibrance", "temperature",
                     "grayscale", "sepia", "invert", "threshold", "posterize"]


def default_values(key):
    params = ADJUST[key][2]
    if params == "curves":
        return {"rgb": LINEAR, "r": LINEAR, "g": LINEAR, "b": LINEAR}
    return {p[0]: p[4] for p in params}


def run_adjust(key, rgba, vals):
    return ADJUST[key][1](rgba, **vals)


# ================================================================ sujeto y fondo (modelo U²-Net local)
_net = None
MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modelos", "u2netp.onnx")


def subject_mask(rgba):
    """Máscara (uint8) del sujeto principal de la foto, calculada sin internet con U²-Net (u2netp)."""
    global _net
    if _net is None:
        _net = cv2.dnn.readNetFromONNX(MODEL)
    h, w = rgba.shape[:2]
    rgb = rgba[..., :3].astype(np.float32)
    al = rgba[..., 3:4].astype(np.float32) / 255
    rgb = rgb * al + 255 * (1 - al)                     # lo transparente se trata como blanco
    x = cv2.resize(rgb, (320, 320), interpolation=cv2.INTER_AREA) / 255
    x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
    _net.setInput(np.ascontiguousarray(x.transpose(2, 0, 1)[None], dtype=np.float32))
    m = _net.forward()[0, 0]
    m = (m - m.min()) / max(1e-6, float(m.max() - m.min()))
    m = cv2.resize(m, (w, h), interpolation=cv2.INTER_CUBIC)
    m = np.clip((m - 0.12) / 0.76, 0, 1)                # bordes un poco más definidos
    m = (m * 255).astype(np.uint8)
    return np.minimum(m, rgba[..., 3])


# ================================================================ rango de color
def color_range(rgba, color, fuzziness=40):
    """Selección suave de los píxeles parecidos a `color` (r, g, b), medido en Lab. fuzziness: 0-200."""
    lab = cv2.cvtColor(np.ascontiguousarray(rgba[..., :3]), cv2.COLOR_RGB2LAB).astype(np.float32)
    ref = cv2.cvtColor(np.array([[color]], np.uint8), cv2.COLOR_RGB2LAB).astype(np.float32)[0, 0]
    d = np.sqrt(((lab - ref) ** 2).sum(axis=2))
    f = max(1.0, float(fuzziness))
    m = np.clip(1 - (d - f * 0.5) / (f * 0.5 + 1e-6), 0, 1) if f > 1 else (d < 1).astype(np.float32)
    m = m * (rgba[..., 3] > 0)
    return (m * 255).astype(np.uint8)


# ================================================================ estilos de capa
STYLE_DEFAULTS = {
    "shadow": {"on": False, "color": "#000000", "opacity": 60, "angle": 120, "distance": 8, "size": 10},
    "glow": {"on": False, "color": "#ffe680", "opacity": 75, "size": 14},
    "stroke": {"on": False, "color": "#000000", "size": 3, "opacity": 100},
    "overlay": {"on": False, "color": "#e5484d", "opacity": 100},
}


def style_active(style):
    return bool(style) and any(v.get("on") for v in style.values() if isinstance(v, dict))


def style_pad(style):
    p = 0
    s = style.get("shadow", {})
    if s.get("on"):
        p = max(p, int(s["distance"] + s["size"] * 2 + 2))
    g = style.get("glow", {})
    if g.get("on"):
        p = max(p, int(g["size"] * 2 + 2))
    k = style.get("stroke", {})
    if k.get("on"):
        p = max(p, int(k["size"] + 2))
    return p


def _hex(c):
    c = c.lstrip("#")
    return np.array([int(c[4:6], 16), int(c[2:4], 16), int(c[0:2], 16)], np.float32)   # BGR


def _effect_layer(alpha, color, opacity):
    """Capa BGRA premultiplicada (float) de un color con una transparencia dada."""
    a = alpha * (opacity / 100)
    out = np.empty(alpha.shape + (4,), np.float32)
    out[..., :3] = _hex(color) * a[..., None]
    out[..., 3] = a * 255
    return out


def _over(dst, src):
    """src sobre dst (BGRA premultiplicado float 0-255)."""
    return src + dst * (1 - src[..., 3:4] / 255)


def apply_style(bgra, style):
    """Aplica sombra, resplandor, trazo y superposición de color. Devuelve (BGRA uint8 premultiplicado, margen)."""
    pad = style_pad(style)
    src = cv2.copyMakeBorder(bgra, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(0, 0, 0, 0)).astype(np.float32)
    alpha = src[..., 3] / 255
    out = np.zeros_like(src)
    s = style.get("shadow", {})
    if s.get("on"):
        ang = np.deg2rad(s["angle"])
        dx, dy = -np.cos(ang) * s["distance"], np.sin(ang) * s["distance"]
        a = cv2.warpAffine(alpha, np.float32([[1, 0, dx], [0, 1, dy]]), (alpha.shape[1], alpha.shape[0]))
        if s["size"] > 0:
            a = cv2.GaussianBlur(a, (0, 0), s["size"] / 2)
        out = _over(out, _effect_layer(a, s["color"], s["opacity"]))
    g = style.get("glow", {})
    if g.get("on") and g["size"] > 0:
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(g["size"] // 2) * 2 + 1,) * 2)
        a = cv2.GaussianBlur(cv2.dilate(alpha, k), (0, 0), g["size"] / 2)
        out = _over(out, _effect_layer(np.clip(a * 1.4, 0, 1), g["color"], g["opacity"]))
    k_ = style.get("stroke", {})
    if k_.get("on") and k_["size"] > 0:
        inside = (alpha > 0.5).astype(np.uint8)
        dist = cv2.distanceTransform(1 - inside, cv2.DIST_L2, 5)
        a = np.clip(k_["size"] + 0.5 - dist, 0, 1)
        a = np.maximum(a, alpha)
        out = _over(out, _effect_layer(a, k_["color"], k_["opacity"]))
    layer = src
    o = style.get("overlay", {})
    if o.get("on"):
        t = o["opacity"] / 100
        col = _hex(o["color"])[None, None, :] * src[..., 3:4] / 255
        layer = src.copy()
        layer[..., :3] = src[..., :3] * (1 - t) + col * t
    out = _over(out, layer)
    return np.clip(np.round(out), 0, 255).astype(np.uint8), pad


# ================================================================ licuar
def liquify_brush(dx, dy, cx, cy, radius, mode, strength, vx=0.0, vy=0.0):
    """Modifica en el sitio el campo de desplazamiento (dx, dy) con una pincelada de Licuar.

    mode: push (empujar en la dirección vx, vy), bloat (engordar), pucker (encoger), restore (reconstruir).
    El campo dice, para cada píxel de destino, de dónde se toma el color: destino(x) = origen(x + d(x)).
    """
    h, w = dx.shape
    r = int(radius)
    x0, x1, y0, y1 = max(0, int(cx) - r), min(w, int(cx) + r + 1), max(0, int(cy) - r), min(h, int(cy) + r + 1)
    if x1 <= x0 or y1 <= y0:
        return
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    ox, oy = xx - cx, yy - cy
    d = np.sqrt(ox * ox + oy * oy) / max(1.0, radius)
    f = np.clip(1 - d, 0, 1)
    f = f * f * (3 - 2 * f) * strength
    sx, sy = dx[y0:y1, x0:x1], dy[y0:y1, x0:x1]
    if mode == "push":
        sx -= vx * f
        sy -= vy * f
    elif mode in ("bloat", "pucker"):
        k = 0.12 * f * (1 if mode == "bloat" else -1)
        sx -= ox * k
        sy -= oy * k
    elif mode == "restore":
        sx *= 1 - f * 0.5
        sy *= 1 - f * 0.5


def liquify_apply(bgra, dx, dy):
    """Aplica el campo de desplazamiento a una imagen BGRA premultiplicada del mismo tamaño."""
    h, w = dx.shape
    gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    return cv2.remap(bgra, gx + dx, gy + dy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
