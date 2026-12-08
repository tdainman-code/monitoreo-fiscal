"""Generador de códigos QR en Python puro (sin librerías externas), para el QR de ARCA en las facturas.

08/12/2026. Modo byte, corrección de errores M, versión automática (1 a 40), máscara elegida por penalidad.
Basado en el algoritmo estándar ISO/IEC 18004 (mismo esquema que la implementación de referencia de Nayuki).
"""
from __future__ import annotations

# capacidad: (codewords de ECC por bloque, cantidad de bloques) para el nivel M, por versión 1..40
_ECC_M = [None,
          (10, 1), (16, 1), (26, 1), (18, 2), (24, 2), (16, 4), (18, 4), (22, 4), (22, 5), (26, 5),
          (30, 5), (22, 8), (22, 9), (24, 9), (24, 10), (28, 10), (28, 11), (26, 13), (26, 14), (26, 16),
          (26, 17), (28, 17), (28, 18), (28, 20), (28, 21), (28, 23), (28, 25), (28, 26), (28, 28), (28, 29),
          (28, 31), (28, 33), (28, 35), (28, 37), (28, 38), (28, 40), (28, 43), (28, 45), (28, 47), (28, 49)]


def _modulos_datos(ver: int) -> int:
    """Módulos disponibles para datos (bits) en una versión."""
    r = (16 * ver + 128) * ver + 64
    if ver >= 2:
        n = ver // 7 + 2
        r -= (25 * n - 10) * n - 55
        if ver >= 7:
            r -= 36
    return r


def _codewords_datos(ver: int) -> int:
    ecc, bloques = _ECC_M[ver]
    return _modulos_datos(ver) // 8 - ecc * bloques


# ---------------------------------------------------------------- Reed-Solomon en GF(256)
def _mul(x: int, y: int) -> int:
    z = 0
    for i in range(7, -1, -1):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z & 0xFF


def _divisor(grado: int) -> list[int]:
    r = [0] * (grado - 1) + [1]
    raiz = 1
    for _ in range(grado):
        for j in range(grado):
            r[j] = _mul(r[j], raiz)
            if j + 1 < grado:
                r[j] ^= r[j + 1]
        raiz = _mul(raiz, 0x02)
    return r


def _resto(datos: list[int], div: list[int]) -> list[int]:
    r = [0] * len(div)
    for b in datos:
        f = b ^ r.pop(0)
        r.append(0)
        for i, c in enumerate(div):
            r[i] ^= _mul(c, f)
    return r


# ---------------------------------------------------------------- matriz
class _QR:
    def __init__(self, ver: int, codewords: list[int]):
        self.ver = ver
        self.n = ver * 4 + 17
        self.m = [[False] * self.n for _ in range(self.n)]
        self.fijo = [[False] * self.n for _ in range(self.n)]
        self._patrones()
        self._datos(codewords)

    def _poner(self, x, y, v, fijo=True):
        self.m[y][x] = v
        if fijo:
            self.fijo[y][x] = True

    def _patrones(self):
        n = self.n
        for i in range(n):
            self._poner(6, i, i % 2 == 0)
            self._poner(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (n - 4, 3), (3, n - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    d = max(abs(dx), abs(dy))
                    x, y = cx + dx, cy + dy
                    if 0 <= x < n and 0 <= y < n:
                        self._poner(x, y, d not in (2, 4))
        pos = self._alineacion()
        k = len(pos)
        for i in range(k):
            for j in range(k):
                if (i == 0 and j == 0) or (i == 0 and j == k - 1) or (i == k - 1 and j == 0):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self._poner(pos[i] + dx, pos[j] + dy, max(abs(dx), abs(dy)) != 1)
        self._formato(0)                      # reserva (se reescribe con la máscara)
        if self.ver >= 7:
            rem = self.ver
            for _ in range(12):
                rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
            bits = self.ver << 12 | rem
            for i in range(18):
                b = (bits >> i) & 1 == 1
                a, c = n - 11 + i % 3, i // 3
                self._poner(a, c, b)
                self._poner(c, a, b)

    def _alineacion(self):
        if self.ver == 1:
            return []
        k = self.ver // 7 + 2
        paso = 26 if self.ver == 32 else (self.ver * 4 + k * 2 + 1) // (k * 2 - 2) * 2
        r = [6] + [self.n - 7 - i * paso for i in range(k - 1)][::-1]
        return r

    def _formato(self, mascara: int):
        datos = (0 << 3) | mascara            # nivel M = 0b00
        rem = datos
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = (datos << 10 | rem) ^ 0x5412
        n = self.n
        for i in range(6):
            self._poner(8, i, (bits >> i) & 1 == 1)
        self._poner(8, 7, (bits >> 6) & 1 == 1)
        self._poner(8, 8, (bits >> 7) & 1 == 1)
        self._poner(7, 8, (bits >> 8) & 1 == 1)
        for i in range(9, 15):
            self._poner(14 - i, 8, (bits >> i) & 1 == 1)
        for i in range(8):
            self._poner(n - 1 - i, 8, (bits >> i) & 1 == 1)
        for i in range(8, 15):
            self._poner(8, n - 15 + i, (bits >> i) & 1 == 1)
        self._poner(8, n - 8, True)

    def _datos(self, cw: list[int]):
        n, i = self.n, 0
        total = len(cw) * 8
        der = n - 1
        while der >= 1:
            if der == 6:
                der = 5
            for vert in range(n):
                for j in range(2):
                    x = der - j
                    arriba = ((der + 1) & 2) == 0
                    y = n - 1 - vert if arriba else vert
                    if not self.fijo[y][x] and i < total:
                        self.m[y][x] = (cw[i >> 3] >> (7 - (i & 7))) & 1 == 1
                        i += 1
            der -= 2

    def _aplicar(self, k: int):
        f = [lambda x, y: (x + y) % 2 == 0, lambda x, y: y % 2 == 0, lambda x, y: x % 3 == 0,
             lambda x, y: (x + y) % 3 == 0, lambda x, y: (x // 3 + y // 2) % 2 == 0,
             lambda x, y: x * y % 2 + x * y % 3 == 0, lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
             lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0][k]
        for y in range(self.n):
            for x in range(self.n):
                if not self.fijo[y][x] and f(x, y):
                    self.m[y][x] = not self.m[y][x]

    def _penalidad(self) -> int:
        n, m, p = self.n, self.m, 0
        for filas in (m, [list(c) for c in zip(*m)]):
            for fila in filas:
                corrida, ant = 0, None
                for v in fila:
                    if v == ant:
                        corrida += 1
                        if corrida == 5:
                            p += 3
                        elif corrida > 5:
                            p += 1
                    else:
                        corrida, ant = 1, v
                s = "".join("1" if v else "0" for v in fila)
                for pat in ("10111010000", "00001011101"):
                    p += 40 * sum(1 for i in range(len(s) - 10) if s[i:i + 11] == pat)
        for y in range(n - 1):
            for x in range(n - 1):
                if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                    p += 3
        oscuros = sum(v for fila in m for v in fila)
        k = abs(oscuros * 20 - n * n * 10) // (n * n)
        p += k * 10
        return p


def matriz(texto: str) -> list[list[bool]]:
    datos = texto.encode("utf-8")
    for ver in range(1, 41):
        cap = _codewords_datos(ver)
        largo_bits = 8 if ver <= 9 else 16
        if 4 + largo_bits + len(datos) * 8 <= cap * 8:
            break
    else:
        raise ValueError("Texto demasiado largo para un QR")
    bits = [0, 1, 0, 0]
    bits += [(len(datos) >> i) & 1 for i in range(largo_bits - 1, -1, -1)]
    for b in datos:
        bits += [(b >> i) & 1 for i in range(7, -1, -1)]
    bits += [0] * min(4, cap * 8 - len(bits))
    bits += [0] * ((8 - len(bits) % 8) % 8)
    cw = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    relleno = 0xEC
    while len(cw) < cap:
        cw.append(relleno)
        relleno ^= 0xEC ^ 0x11
    # bloques + ECC, intercalados
    ecc, nbloq = _ECC_M[ver]
    total_cw = _modulos_datos(ver) // 8
    cortos = nbloq - total_cw % nbloq
    largo_corto = total_cw // nbloq
    div = _divisor(ecc)
    bloques, k = [], 0
    for i in range(nbloq):
        largo = largo_corto - ecc + (0 if i < cortos else 1)
        d = cw[k:k + largo]
        k += largo
        e = _resto(d, div)
        if i < cortos:
            d = d + [None]
        bloques.append(d + e)
    final = []
    for i in range(len(bloques[0])):
        for j, b in enumerate(bloques):
            if i != largo_corto - ecc or j >= cortos:
                final.append(b[i])
    final = [x for x in final if x is not None]
    mejor, mejor_p = None, None
    for mk in range(8):
        q = _QR(ver, final)
        q._aplicar(mk)
        q._formato(mk)
        p = q._penalidad()
        if mejor_p is None or p < mejor_p:
            mejor, mejor_p = q, p
    return mejor.m


def svg(texto: str, modulo: int = 4, margen: int = 4) -> str:
    m = matriz(texto)
    n = len(m)
    lado = (n + 2 * margen) * modulo
    camino = "".join(f"M{(x + margen) * modulo},{(y + margen) * modulo}h{modulo}v{modulo}h-{modulo}z"
                     for y in range(n) for x in range(n) if m[y][x])
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {lado} {lado}" width="{lado}" height="{lado}" '
            f'shape-rendering="crispEdges"><rect width="100%" height="100%" fill="#fff"/>'
            f'<path d="{camino}" fill="#000"/></svg>')
