"""Operaciones con píxeles: conversión QImage ↔ numpy, ajustes de color, filtros, relleno y máscaras.

Las capas son QImage ARGB32 premultiplicadas. Los ajustes trabajan con RGBA sin premultiplicar (uint8);
los desenfoques y escalados, con los píxeles premultiplicados para que no salgan halos oscuros en los bordes.
"""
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
