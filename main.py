#!/usr/bin/env python3
"""Pure-stdlib 1024x1024 PNG renderer: Corgi Astronaut Zero-G Ramen."""

import math
import os
import struct
import zlib

W = 1024
H = 1024


# ---------------------------------------------------------------------------
# Pure-stdlib PNG encoder (RGB 8-bit, adaptive Up/Sub/None filtering)
# ---------------------------------------------------------------------------
def _png_chunk(tag: bytes, data: bytes) -> bytes:
    body = tag + data
    return (
        struct.pack(">I", len(data))
        + body
        + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    )


def write_png(path: str, w: int, h: int, r_plane: bytearray, g_plane: bytearray, b_plane: bytearray) -> None:
    row_bytes = w * 3
    raw = bytearray((row_bytes + 1) * h)
    prev = bytearray(row_bytes)
    cur = bytearray(row_bytes)

    out_pos = 0
    for y in range(h):
        p0 = y * w
        p1 = p0 + w
        cur[0::3] = r_plane[p0:p1]
        cur[1::3] = g_plane[p0:p1]
        cur[2::3] = b_plane[p0:p1]

        # Filter type 2 (Up) compresses smooth 2D gradients & vector art tightly
        raw[out_pos] = 2
        out_pos += 1
        for i in range(row_bytes):
            raw[out_pos + i] = (cur[i] - prev[i]) & 0xFF
        out_pos += row_bytes
        prev[:] = cur

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw), 9)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )
    with open(path, "wb") as f:
        f.write(png_bytes)


# ---------------------------------------------------------------------------
# Bounding-box Alpha Mask & Operations
# ---------------------------------------------------------------------------
class Mask:
    __slots__ = ("x0", "y0", "w", "h", "data")

    def __init__(self, x0: int, y0: int, w: int, h: int, data: bytearray):
        self.x0 = x0
        self.y0 = y0
        self.w = w
        self.h = h
        self.data = data


EMPTY_MASK = Mask(0, 0, 0, 0, bytearray())


def mask_intersect(a: Mask, b: Mask) -> Mask:
    if a.w <= 0 or b.w <= 0:
        return EMPTY_MASK
    ix0 = max(a.x0, b.x0)
    iy0 = max(a.y0, b.y0)
    ix1 = min(a.x0 + a.w, b.x0 + b.w)
    iy1 = min(a.y0 + a.h, b.y0 + b.h)
    if ix1 <= ix0 or iy1 <= iy0:
        return EMPTY_MASK
    iw = ix1 - ix0
    ih = iy1 - iy0
    out = bytearray(iw * ih)
    ad = a.data
    bd = b.data
    aw = a.w
    bw = b.w
    ax_off = ix0 - a.x0
    bx_off = ix0 - b.x0
    for y in range(ih):
        ao = (iy0 - a.y0 + y) * aw + ax_off
        bo = (iy0 - b.y0 + y) * bw + bx_off
        oo = y * iw
        for x in range(iw):
            va = ad[ao + x]
            if va:
                vb = bd[bo + x]
                if vb:
                    out[oo + x] = 255 if (va == 255 and vb == 255) else ((va * vb + 127) // 255)
    return Mask(ix0, iy0, iw, ih, out)


def mask_offset(m: Mask, dx: int, dy: int) -> Mask:
    if m.w <= 0:
        return EMPTY_MASK
    nx0 = max(0, m.x0 + dx)
    ny0 = max(0, m.y0 + dy)
    nx1 = min(W, m.x0 + m.w + dx)
    ny1 = min(H, m.y0 + m.h + dy)
    if nx1 <= nx0 or ny1 <= ny0:
        return EMPTY_MASK
    nw = nx1 - nx0
    nh = ny1 - ny0
    out = bytearray(nw * nh)
    sx0 = nx0 - (m.x0 + dx)
    sy0 = ny0 - (m.y0 + dy)
    for y in range(nh):
        so = (sy0 + y) * m.w + sx0
        do = y * nw
        out[do : do + nw] = m.data[so : so + nw]
    return Mask(nx0, ny0, nw, nh, out)


def blur_mask(m: Mask, radius: int, passes: int = 2) -> Mask:
    if m.w <= 0 or radius <= 0:
        return m
    pad = radius * passes + 2
    nx0 = max(0, m.x0 - pad)
    ny0 = max(0, m.y0 - pad)
    nx1 = min(W, m.x0 + m.w + pad)
    ny1 = min(H, m.y0 + m.h + pad)
    nw = nx1 - nx0
    nh = ny1 - ny0
    if nw <= 0 or nh <= 0:
        return EMPTY_MASK

    src = bytearray(nw * nh)
    ox = m.x0 - nx0
    oy = m.y0 - ny0
    for y in range(m.h):
        dy = oy + y
        if 0 <= dy < nh:
            sx_start = max(0, -ox)
            sx_end = min(m.w, nw - ox)
            if sx_end > sx_start:
                src[dy * nw + ox + sx_start : dy * nw + ox + sx_end] = m.data[
                    y * m.w + sx_start : y * m.w + sx_end
                ]

    tmp = bytearray(nw * nh)
    for _ in range(passes):
        # Horizontal pass via row prefix sums
        ps = [0] * (nw + 1)
        for y in range(nh):
            ro = y * nw
            s = 0
            ps[0] = 0
            for x in range(nw):
                s += src[ro + x]
                ps[x + 1] = s
            for x in range(nw):
                xl = 0 if x - radius < 0 else x - radius
                xr = nw if x + radius + 1 > nw else x + radius + 1
                tmp[ro + x] = (ps[xr] - ps[xl]) // (xr - xl)

        # Vertical pass via column prefix sums
        cps = [0] * ((nh + 1) * nw)
        for y in range(nh):
            ro = y * nw
            pro = (y + 1) * nw
            for x in range(nw):
                cps[pro + x] = cps[ro + x] + tmp[ro + x]
        for y in range(nh):
            yl = 0 if y - radius < 0 else y - radius
            yr = nh if y + radius + 1 > nh else y + radius + 1
            cnt = yr - yl
            ro = y * nw
            ylo = yl * nw
            yro = yr * nw
            for x in range(nw):
                src[ro + x] = (cps[yro + x] - cps[ylo + x]) // cnt

    return Mask(nx0, ny0, nw, nh, src)


# ---------------------------------------------------------------------------
# Analytic & Supersampled Shape Mask Builders
# ---------------------------------------------------------------------------
def circle_mask(cx: float, cy: float, r: float) -> Mask:
    if r <= 0.0:
        return EMPTY_MASK
    x0 = max(0, int(math.floor(cx - r - 1.5)))
    y0 = max(0, int(math.floor(cy - r - 1.5)))
    x1 = min(W, int(math.ceil(cx + r + 1.5)))
    y1 = min(H, int(math.ceil(cy + r + 1.5)))
    if x1 <= x0 or y1 <= y0:
        return EMPTY_MASK
    bw = x1 - x0
    bh = y1 - y0
    out = bytearray(bw * bh)
    r_out = r + 0.5
    r_in = max(0.0, r - 0.5)
    r_out2 = r_out * r_out
    r_in2 = r_in * r_in
    has_in = r > 0.5
    sqrt = math.sqrt

    for py in range(bh):
        dy = (y0 + py + 0.5) - cy
        dy2 = dy * dy
        if dy2 >= r_out2:
            continue
        ro = py * bw
        for px in range(bw):
            dx = (x0 + px + 0.5) - cx
            d2 = dx * dx + dy2
            if d2 >= r_out2:
                continue
            if has_in and d2 <= r_in2:
                out[ro + px] = 255
            else:
                a = int((r_out - sqrt(d2)) * 255.0 + 0.5)
                if a > 0:
                    out[ro + px] = 255 if a >= 255 else a
    return Mask(x0, y0, bw, bh, out)


def ring_mask(cx: float, cy: float, r_outer: float, r_inner: float) -> Mask:
    if r_outer <= 0.0 or r_outer <= r_inner:
        return EMPTY_MASK
    x0 = max(0, int(math.floor(cx - r_outer - 1.5)))
    y0 = max(0, int(math.floor(cy - r_outer - 1.5)))
    x1 = min(W, int(math.ceil(cx + r_outer + 1.5)))
    y1 = min(H, int(math.ceil(cy + r_outer + 1.5)))
    if x1 <= x0 or y1 <= y0:
        return EMPTY_MASK
    bw = x1 - x0
    bh = y1 - y0
    out = bytearray(bw * bh)
    ro_max2 = (r_outer + 0.5) ** 2
    ri_min2 = max(0.0, r_inner - 0.5) ** 2
    ro_in2 = max(0.0, r_outer - 0.5) ** 2
    ri_out2 = (r_inner + 0.5) ** 2
    sqrt = math.sqrt

    for py in range(bh):
        dy = (y0 + py + 0.5) - cy
        dy2 = dy * dy
        if dy2 >= ro_max2:
            continue
        ro = py * bw
        for px in range(bw):
            dx = (x0 + px + 0.5) - cx
            d2 = dx * dx + dy2
            if d2 >= ro_max2 or d2 <= ri_min2:
                continue
            if ri_out2 <= d2 <= ro_in2:
                out[ro + px] = 255
            else:
                d = sqrt(d2)
                ao = r_outer + 0.5 - d
                ai = d - (r_inner - 0.5)
                a = int(min(1.0, ao, ai) * 255.0 + 0.5)
                if a > 0:
                    out[ro + px] = 255 if a >= 255 else a
    return Mask(x0, y0, bw, bh, out)


def ellipse_mask(cx: float, cy: float, rx: float, ry: float, angle_deg: float = 0.0) -> Mask:
    if rx <= 0.0 or ry <= 0.0:
        return EMPTY_MASK
    ang = math.radians(angle_deg)
    ca = math.cos(ang)
    sa = math.sin(ang)
    ext_x = math.hypot(rx * ca, ry * sa) + 2.0
    ext_y = math.hypot(rx * sa, ry * ca) + 2.0
    x0 = max(0, int(math.floor(cx - ext_x)))
    y0 = max(0, int(math.floor(cy - ext_y)))
    x1 = min(W, int(math.ceil(cx + ext_x)))
    y1 = min(H, int(math.ceil(cy + ext_y)))
    if x1 <= x0 or y1 <= y0:
        return EMPTY_MASK
    bw = x1 - x0
    bh = y1 - y0
    out = bytearray(bw * bh)
    inv_rx = 1.0 / rx
    inv_ry = 1.0 / ry
    inv_rx2 = inv_rx * inv_rx
    inv_ry2 = inv_ry * inv_ry
    min_r = min(rx, ry)
    f_out = (1.0 + 1.2 / max(1.0, min_r)) ** 2 - 1.0
    f_in = max(0.0, 1.0 - 1.2 / max(1.0, min_r)) ** 2 - 1.0
    sqrt = math.sqrt

    for py in range(bh):
        dy = (y0 + py + 0.5) - cy
        ro = py * bw
        for px in range(bw):
            dx = (x0 + px + 0.5) - cx
            ux = dx * ca + dy * sa
            uy = -dx * sa + dy * ca
            f = ux * ux * inv_rx2 + uy * uy * inv_ry2 - 1.0
            if f >= f_out:
                continue
            if f <= f_in:
                out[ro + px] = 255
            else:
                gx = 2.0 * ux * inv_rx2
                gy = 2.0 * uy * inv_ry2
                gm = sqrt(gx * gx + gy * gy)
                dist = f / gm if gm > 1e-9 else -min_r
                a = int((0.5 - dist) * 255.0 + 0.5)
                if a > 0:
                    out[ro + px] = 255 if a >= 255 else a
    return Mask(x0, y0, bw, bh, out)


def round_rect_mask(cx: float, cy: float, hw: float, hh: float, cr: float, angle_deg: float = 0.0) -> Mask:
    cr = max(0.0, min(cr, hw, hh))
    ang = math.radians(angle_deg)
    ca = math.cos(ang)
    sa = math.sin(ang)
    ext_x = abs(hw * ca) + abs(hh * sa) + 2.0
    ext_y = abs(hw * sa) + abs(hh * ca) + 2.0
    x0 = max(0, int(math.floor(cx - ext_x)))
    y0 = max(0, int(math.floor(cy - ext_y)))
    x1 = min(W, int(math.ceil(cx + ext_x)))
    y1 = min(H, int(math.ceil(cy + ext_y)))
    if x1 <= x0 or y1 <= y0:
        return EMPTY_MASK
    bw = x1 - x0
    bh = y1 - y0
    out = bytearray(bw * bh)
    ihw = hw - cr
    ihh = hh - cr
    hypot = math.hypot

    for py in range(bh):
        dy = (y0 + py + 0.5) - cy
        ro = py * bw
        for px in range(bw):
            dx = (x0 + px + 0.5) - cx
            ux = abs(dx * ca + dy * sa) - ihw
            uy = abs(-dx * sa + dy * ca) - ihh
            if ux <= 0.0 and uy <= 0.0:
                d = (ux if ux > uy else uy) - cr
            else:
                d = hypot(ux if ux > 0.0 else 0.0, uy if uy > 0.0 else 0.0) - cr
            if d >= 0.5:
                continue
            if d <= -0.5:
                out[ro + px] = 255
            else:
                out[ro + px] = int((0.5 - d) * 255.0 + 0.5)
    return Mask(x0, y0, bw, bh, out)


def stroke_mask(pts_r: list[tuple[float, float, float]]) -> Mask:
    """Variable-radius smooth round-capped capsule polyline stroke."""
    n = len(pts_r)
    if n == 0:
        return EMPTY_MASK
    if n == 1:
        return circle_mask(pts_r[0][0], pts_r[0][1], pts_r[0][2])

    min_x = min(p[0] - p[2] for p in pts_r)
    max_x = max(p[0] + p[2] for p in pts_r)
    min_y = min(p[1] - p[2] for p in pts_r)
    max_y = max(p[1] + p[2] for p in pts_r)
    bx0 = max(0, int(math.floor(min_x - 1.5)))
    by0 = max(0, int(math.floor(min_y - 1.5)))
    bx1 = min(W, int(math.ceil(max_x + 1.5)))
    by1 = min(H, int(math.ceil(max_y + 1.5)))
    if bx1 <= bx0 or by1 <= by0:
        return EMPTY_MASK
    bw = bx1 - bx0
    bh = by1 - by0
    out = bytearray(bw * bh)
    sqrt = math.sqrt

    for i in range(n - 1):
        ax, ay, ra = pts_r[i]
        bx, by, rb = pts_r[i + 1]
        rmax = (ra if ra > rb else rb) + 1.0
        sx0 = max(bx0, int(math.floor((ax if ax < bx else bx) - rmax)))
        sy0 = max(by0, int(math.floor((ay if ay < by else by) - rmax)))
        sx1 = min(bx1, int(math.ceil((ax if ax > bx else bx) + rmax)))
        sy1 = min(by1, int(math.ceil((ay if ay > by else by) + rmax)))
        if sx1 <= sx0 or sy1 <= sy0:
            continue
        vx = bx - ax
        vy = by - ay
        l2 = vx * vx + vy * vy
        inv_l2 = 1.0 / l2 if l2 > 1e-9 else 0.0
        dr = rb - ra

        for wy in range(sy0, sy1):
            py = wy + 0.5
            ody = py - ay
            ro = (wy - by0) * bw - bx0
            for wx in range(sx0, sx1):
                cur = out[ro + wx]
                if cur == 255:
                    continue
                px = wx + 0.5
                odx = px - ax
                if inv_l2 > 0.0:
                    t = (odx * vx + ody * vy) * inv_l2
                    if t < 0.0:
                        t = 0.0
                    elif t > 1.0:
                        t = 1.0
                    ddx = odx - t * vx
                    ddy = ody - t * vy
                    r = ra + t * dr
                else:
                    ddx = odx
                    ddy = ody
                    r = ra
                ro_lim = r + 0.5
                d2 = ddx * ddx + ddy * ddy
                if d2 >= ro_lim * ro_lim:
                    continue
                ri_lim = r - 0.5
                if r > 0.5 and d2 <= ri_lim * ri_lim:
                    out[ro + wx] = 255
                else:
                    a = int((ro_lim - sqrt(d2)) * 255.0 + 0.5)
                    if a > cur:
                        out[ro + wx] = 255 if a >= 255 else a

    return Mask(bx0, by0, bw, bh, out)


def poly_mask(pts: list[tuple[float, float]]) -> Mask:
    """4x4 supersampled non-zero winding polygon rasterizer."""
    n = len(pts)
    if n < 3:
        return EMPTY_MASK
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    bx0 = max(0, int(math.floor(min(xs))) - 1)
    by0 = max(0, int(math.floor(min(ys))) - 1)
    bx1 = min(W, int(math.ceil(max(xs))) + 2)
    by1 = min(H, int(math.ceil(max(ys))) + 2)
    if bx1 <= bx0 or by1 <= by0:
        return EMPTY_MASK

    bw = bx1 - bx0
    bh = by1 - by0
    sub_h = bh * 4
    sub_w = bw * 4
    events: list[list[tuple[float, int]]] = [[] for _ in range(sub_h)]
    ceil = math.ceil

    px0, py0 = pts[-1]
    for px1, py1 in pts:
        if py0 != py1:
            if py0 < py1:
                yt, xt, yb, xb, d = py0, px0, py1, px1, 1
            else:
                yt, xt, yb, xb, d = py1, px1, py0, px0, -1
            ub = (yb - by0) * 4.0 - 0.5
            if ub > 0.0:
                ut = (yt - by0) * 4.0 - 0.5
                s0 = int(ceil(ut))
                if s0 < 0:
                    s0 = 0
                s1 = int(ceil(ub))
                if s1 > sub_h:
                    s1 = sub_h
                if s1 > s0:
                    slope = (xb - xt) / (yb - yt)
                    wx = xt + (by0 + (s0 + 0.5) * 0.25 - yt) * slope
                    step = 0.25 * slope
                    for sy in range(s0, s1):
                        events[sy].append((wx, d))
                        wx += step
        px0, py0 = px1, py1

    out = bytearray(bw * bh)
    for py in range(bh):
        cov = [0] * (bw + 1)
        diff = [0] * (bw + 1)
        has_any = False
        base_sy = py * 4
        for sub in range(4):
            ev = events[base_sy + sub]
            if not ev:
                continue
            has_any = True
            ev.sort()
            w_acc = 0
            span_x0 = 0.0
            for wx, d in ev:
                prev = w_acc
                w_acc += d
                if prev == 0 and w_acc != 0:
                    span_x0 = wx
                elif prev != 0 and w_acc == 0:
                    sx0 = int((span_x0 - bx0) * 4.0 + 0.5)
                    sx1 = int((wx - bx0) * 4.0 + 0.5)
                    if sx0 < 0:
                        sx0 = 0
                    if sx1 > sub_w:
                        sx1 = sub_w
                    if sx1 <= sx0:
                        continue
                    ix0 = sx0 >> 2
                    ix1 = sx1 >> 2
                    if ix0 == ix1:
                        cov[ix0] += sx1 - sx0
                    else:
                        cov[ix0] += 4 - (sx0 & 3)
                        rem = sx1 & 3
                        if rem:
                            cov[ix1] += rem
                        if ix0 + 1 < ix1:
                            diff[ix0 + 1] += 4
                            diff[ix1] -= 4
        if not has_any:
            continue
        ro = py * bw
        run = 0
        for x in range(bw):
            run += diff[x]
            c = run + cov[x]
            if c > 0:
                out[ro + x] = 255 if c >= 16 else ((c * 255 + 8) >> 4)

    return Mask(bx0, by0, bw, bh, out)


# ---------------------------------------------------------------------------
# Path & Spline Geometry Builders
# ---------------------------------------------------------------------------
def build_path(cmds: list[tuple]) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    cx, cy = 0.0, 0.0
    for cmd in cmds:
        op = cmd[0]
        if op == "M":
            cx, cy = float(cmd[1]), float(cmd[2])
            pts.append((cx, cy))
        elif op == "L":
            cx, cy = float(cmd[1]), float(cmd[2])
            pts.append((cx, cy))
        elif op == "Q":
            qx, qy, x1, y1 = float(cmd[1]), float(cmd[2]), float(cmd[3]), float(cmd[4])
            steps = max(10, int((math.hypot(qx - cx, qy - cy) + math.hypot(x1 - qx, y1 - qy)) / 4.0))
            for i in range(1, steps + 1):
                t = i / steps
                mt = 1.0 - t
                px = mt * mt * cx + 2.0 * mt * t * qx + t * t * x1
                py = mt * mt * cy + 2.0 * mt * t * qy + t * t * y1
                pts.append((px, py))
            cx, cy = x1, y1
        elif op == "C":
            c1x, c1y, c2x, c2y, x1, y1 = (
                float(cmd[1]),
                float(cmd[2]),
                float(cmd[3]),
                float(cmd[4]),
                float(cmd[5]),
                float(cmd[6]),
            )
            est = (
                math.hypot(c1x - cx, c1y - cy)
                + math.hypot(c2x - c1x, c2y - c1y)
                + math.hypot(x1 - c2x, y1 - c2y)
            )
            steps = max(12, int(est / 4.0))
            for i in range(1, steps + 1):
                t = i / steps
                mt = 1.0 - t
                b0 = mt * mt * mt
                b1 = 3.0 * mt * mt * t
                b2 = 3.0 * mt * t * t
                b3 = t * t * t
                px = b0 * cx + b1 * c1x + b2 * c2x + b3 * x1
                py = b0 * cy + b1 * c1y + b2 * c2y + b3 * y1
                pts.append((px, py))
            cx, cy = x1, y1
    return pts


def catmull_rom(ctrl: list[tuple[float, float]], samples: int = 14, closed: bool = False) -> list[tuple[float, float]]:
    n = len(ctrl)
    if n < 2:
        return list(ctrl)
    out: list[tuple[float, float]] = []
    if closed:
        ext = [ctrl[-1]] + list(ctrl) + [ctrl[0], ctrl[1]]
        seg_count = n
    else:
        p0 = (2 * ctrl[0][0] - ctrl[1][0], 2 * ctrl[0][1] - ctrl[1][1])
        pn = (2 * ctrl[-1][0] - ctrl[-2][0], 2 * ctrl[-1][1] - ctrl[-2][1])
        ext = [p0] + list(ctrl) + [pn]
        seg_count = n - 1

    for i in range(seg_count):
        x0, y0 = ext[i]
        x1, y1 = ext[i + 1]
        x2, y2 = ext[i + 2]
        x3, y3 = ext[i + 3]
        if i == 0:
            out.append((x1, y1))
        for s in range(1, samples + 1):
            t = s / samples
            t2 = t * t
            t3 = t2 * t
            px = 0.5 * (
                (2.0 * x1)
                + (-x0 + x2) * t
                + (2.0 * x0 - 5.0 * x1 + 4.0 * x2 - x3) * t2
                + (-x0 + 3.0 * x1 - 3.0 * x2 + x3) * t3
            )
            py = 0.5 * (
                (2.0 * y1)
                + (-y0 + y2) * t
                + (2.0 * y0 - 5.0 * y1 + 4.0 * y2 - y3) * t2
                + (-y0 + 3.0 * y1 - 3.0 * y2 + y3) * t3
            )
            out.append((px, py))
    return out


def polyline_to_stroke(
    pts: list[tuple[float, float]],
    r_start: float,
    r_end: float | None = None,
    closed: bool = False,
    r_mid: float | None = None,
) -> Mask:
    if not pts:
        return EMPTY_MASK
    work = list(pts) + ([pts[0]] if closed else [])
    m = len(work)
    if r_end is None:
        r_end = r_start
    pts_r: list[tuple[float, float, float]] = []
    for i, (x, y) in enumerate(work):
        t = i / max(1, m - 1)
        if r_mid is not None:
            if t < 0.5:
                u = t * 2.0
                r = r_start + (r_mid - r_start) * math.sin(u * math.pi * 0.5)
            else:
                u = (t - 0.5) * 2.0
                r = r_mid + (r_end - r_mid) * (1.0 - math.cos(u * math.pi * 0.5))
        else:
            r = r_start + (r_end - r_start) * t
        pts_r.append((x, y, r))
    return stroke_mask(pts_r)


# ---------------------------------------------------------------------------
# Color & Gradient Helpers + Canvas
# ---------------------------------------------------------------------------
Color = tuple[int, int, int]


def lerp_color(c0: Color, c1: Color, t: float) -> Color:
    if t <= 0.0:
        return c0
    if t >= 1.0:
        return c1
    return (
        int(c0[0] + (c1[0] - c0[0]) * t + 0.5),
        int(c0[1] + (c1[1] - c0[1]) * t + 0.5),
        int(c0[2] + (c1[2] - c0[2]) * t + 0.5),
    )


def build_grad_lut(stops: list[tuple[float, Color]], size: int = 1024) -> tuple[bytearray, bytearray, bytearray]:
    lr = bytearray(size)
    lg = bytearray(size)
    lb = bytearray(size)
    stops = sorted(stops, key=lambda s: s[0])
    n = len(stops)
    idx_stop = 0
    for i in range(size):
        t = i / (size - 1)
        while idx_stop + 1 < n and stops[idx_stop + 1][0] < t:
            idx_stop += 1
        if t <= stops[0][0]:
            c = stops[0][1]
        elif t >= stops[-1][0]:
            c = stops[-1][1]
        else:
            t0, c0 = stops[idx_stop]
            t1, c1 = stops[idx_stop + 1]
            u = (t - t0) / max(1e-6, t1 - t0)
            c = lerp_color(c0, c1, u)
        lr[i] = c[0]
        lg[i] = c[1]
        lb[i] = c[2]
    return lr, lg, lb


class Canvas:
    def __init__(self, w: int = W, h: int = H):
        self.w = w
        self.h = h
        self.r = bytearray(w * h)
        self.g = bytearray(w * h)
        self.b = bytearray(w * h)

    def fill_background_grad(
        self, x0: float, y0: float, x1: float, y1: float, stops: list[tuple[float, Color]]
    ) -> None:
        lr, lg, lb = build_grad_lut(stops, 1024)
        dx = x1 - x0
        dy = y1 - y0
        l2 = max(1e-6, dx * dx + dy * dy)
        gx = (dx / l2) * 1023.0
        gy = (dy / l2) * 1023.0
        g0 = -(x0 * gx + y0 * gy)
        r_buf, g_buf, b_buf = self.r, self.g, self.b
        w = self.w
        for y in range(self.h):
            base_t = (y + 0.5) * gy + g0 + 0.5 * gx
            ro = y * w
            for x in range(w):
                ti = int(base_t + x * gx)
                if ti < 0:
                    ti = 0
                elif ti > 1023:
                    ti = 1023
                r_buf[ro + x] = lr[ti]
                g_buf[ro + x] = lg[ti]
                b_buf[ro + x] = lb[ti]

    def fill(
        self,
        mask: Mask,
        color: Color,
        opacity: float = 1.0,
        clip: Mask | None = None,
    ) -> None:
        if clip is not None:
            mask = mask_intersect(mask, clip)
        if mask.w <= 0 or opacity <= 0.0:
            return
        cr, cg, cb = color
        op256 = int(min(1.0, opacity) * 256.0 + 0.5)
        if op256 <= 0:
            return
        r_buf, g_buf, b_buf = self.r, self.g, self.b
        md = mask.data
        mw = mask.w
        mx0 = mask.x0
        my0 = mask.y0
        w = self.w

        for y in range(mask.h):
            co = (my0 + y) * w + mx0
            mo = y * mw
            for x in range(mw):
                a = md[mo + x]
                if not a:
                    continue
                ea = ((a + 1) * op256) >> 8
                idx = co + x
                if ea >= 256:
                    r_buf[idx] = cr
                    g_buf[idx] = cg
                    b_buf[idx] = cb
                elif ea > 0:
                    ia = 256 - ea
                    r_buf[idx] = (cr * ea + r_buf[idx] * ia) >> 8
                    g_buf[idx] = (cg * ea + g_buf[idx] * ia) >> 8
                    b_buf[idx] = (cb * ea + b_buf[idx] * ia) >> 8

    def fill_linear_grad(
        self,
        mask: Mask,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        stops: list[tuple[float, Color]],
        opacity: float = 1.0,
        clip: Mask | None = None,
    ) -> None:
        if clip is not None:
            mask = mask_intersect(mask, clip)
        if mask.w <= 0 or opacity <= 0.0:
            return
        op256 = int(min(1.0, opacity) * 256.0 + 0.5)
        if op256 <= 0:
            return
        lr, lg, lb = build_grad_lut(stops, 1024)
        dx = x1 - x0
        dy = y1 - y0
        l2 = max(1e-6, dx * dx + dy * dy)
        gx = (dx / l2) * 1023.0
        gy = (dy / l2) * 1023.0
        g0 = -(x0 * gx + y0 * gy)
        r_buf, g_buf, b_buf = self.r, self.g, self.b
        md = mask.data
        mw = mask.w
        mx0 = mask.x0
        my0 = mask.y0
        w = self.w

        for y in range(mask.h):
            wy = my0 + y + 0.5
            co = (my0 + y) * w + mx0
            mo = y * mw
            row_t = wy * gy + g0 + (mx0 + 0.5) * gx
            for x in range(mw):
                a = md[mo + x]
                if not a:
                    continue
                ti = int(row_t + x * gx)
                if ti < 0:
                    ti = 0
                elif ti > 1023:
                    ti = 1023
                cr = lr[ti]
                cg = lg[ti]
                cb = lb[ti]
                ea = ((a + 1) * op256) >> 8
                idx = co + x
                if ea >= 256:
                    r_buf[idx] = cr
                    g_buf[idx] = cg
                    b_buf[idx] = cb
                elif ea > 0:
                    ia = 256 - ea
                    r_buf[idx] = (cr * ea + r_buf[idx] * ia) >> 8
                    g_buf[idx] = (cg * ea + g_buf[idx] * ia) >> 8
                    b_buf[idx] = (cb * ea + b_buf[idx] * ia) >> 8

    def fill_radial_grad(
        self,
        mask: Mask,
        cx: float,
        cy: float,
        r_in: float,
        r_out: float,
        stops: list[tuple[float, Color]],
        opacity: float = 1.0,
        clip: Mask | None = None,
    ) -> None:
        if clip is not None:
            mask = mask_intersect(mask, clip)
        if mask.w <= 0 or opacity <= 0.0:
            return
        op256 = int(min(1.0, opacity) * 256.0 + 0.5)
        if op256 <= 0:
            return
        lr, lg, lb = build_grad_lut(stops, 1024)
        span = max(1e-6, r_out - r_in)
        scale = 1023.0 / span
        r_buf, g_buf, b_buf = self.r, self.g, self.b
        md = mask.data
        mw = mask.w
        mx0 = mask.x0
        my0 = mask.y0
        w = self.w
        sqrt = math.sqrt

        for y in range(mask.h):
            dy = (my0 + y + 0.5) - cy
            dy2 = dy * dy
            co = (my0 + y) * w + mx0
            mo = y * mw
            for x in range(mw):
                a = md[mo + x]
                if not a:
                    continue
                dx = (mx0 + x + 0.5) - cx
                d = sqrt(dx * dx + dy2)
                ti = int((d - r_in) * scale)
                if ti < 0:
                    ti = 0
                elif ti > 1023:
                    ti = 1023
                cr = lr[ti]
                cg = lg[ti]
                cb = lb[ti]
                ea = ((a + 1) * op256) >> 8
                idx = co + x
                if ea >= 256:
                    r_buf[idx] = cr
                    g_buf[idx] = cg
                    b_buf[idx] = cb
                elif ea > 0:
                    ia = 256 - ea
                    r_buf[idx] = (cr * ea + r_buf[idx] * ia) >> 8
                    g_buf[idx] = (cg * ea + g_buf[idx] * ia) >> 8
                    b_buf[idx] = (cb * ea + b_buf[idx] * ia) >> 8


# ---------------------------------------------------------------------------
# Built-in 5x7 Bitmap Font (supports rotation & curved cylindrical wrap)
# ---------------------------------------------------------------------------
FONT_5X7: dict[str, tuple[str, ...]] = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01111", "10000", "10000", "10000", "10000", "10000", "01111"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01111", "10000", "10000", "10011", "10001", "10001", "01111"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "!": ("00100", "00100", "00100", "00100", "00100", "00000", "00100"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "00000", "00100"),
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
}


def draw_bitmap_text(
    cv: Canvas,
    text: str,
    cx: float,
    cy: float,
    cell: float,
    color: Color,
    angle_deg: float = 0.0,
    curve_sag: float = 0.0,
    opacity: float = 1.0,
    clip: Mask | None = None,
    bold: float = 0.62,
) -> None:
    """Render built-in 5x7 bitmap text centered at (cx, cy) with rotation & cup-wrap sag."""
    if not text:
        return
    cols_total = len(text) * 6 - 1
    rows_total = 7
    ang = math.radians(angle_deg)
    ca = math.cos(ang)
    sa = math.sin(ang)
    half_w = max(1.0, (cols_total - 1) * 0.5)

    for ci, ch in enumerate(text.upper()):
        glyph = FONT_5X7.get(ch, FONT_5X7[" "])
        col_base = ci * 6
        for r_idx, row_bits in enumerate(glyph):
            for c_idx, bit in enumerate(row_bits):
                if bit != "1":
                    continue
                gx = (col_base + c_idx) - (cols_total - 1) * 0.5
                gy = r_idx - (rows_total - 1) * 0.5
                norm_x = gx / half_w
                lx = gx * cell
                ly = gy * cell + curve_sag * (1.0 - norm_x * norm_x)
                wx = cx + lx * ca - ly * sa
                wy = cy + lx * sa + ly * ca
                m = round_rect_mask(wx, wy, cell * bold, cell * bold, cell * 0.36, angle_deg)
                cv.fill(m, color, opacity=opacity, clip=clip)


# ---------------------------------------------------------------------------
# Coordinate Transform Helper
# ---------------------------------------------------------------------------
def make_xform(cx: float, cy: float, angle_deg: float):
    ang = math.radians(angle_deg)
    ca = math.cos(ang)
    sa = math.sin(ang)

    def xf(lx: float, ly: float) -> tuple[float, float]:
        return (cx + lx * ca - ly * sa, cy + lx * sa + ly * ca)

    return xf


# ---------------------------------------------------------------------------
# Layer 1: Spacecraft Cabin Interior & Gag Sticky Note
# ---------------------------------------------------------------------------
def draw_cabin_background(cv: Canvas) -> None:
    # Base spacecraft cabin bulkhead: cool deep slate-blue on left (Earthshine)
    # transitioning to warm twilight steel on upper-right (interior cabin lamp)
    cv.fill_background_grad(
        60,
        120,
        960,
        620,
        [
            (0.0, (23, 36, 58)),
            (0.45, (30, 41, 62)),
            (0.80, (42, 47, 67)),
            (1.0, (54, 52, 70)),
        ],
    )

    # Soft cool Earthshine ambient bounce around the left window area
    earth_glow = circle_mask(235, 250, 420)
    cv.fill_radial_grad(
        earth_glow,
        235,
        250,
        80,
        420,
        [(0.0, (66, 152, 224)), (0.5, (42, 95, 155)), (1.0, (28, 42, 66))],
        opacity=0.34,
    )

    # Warm overhead cabin light wash from upper-right fixture
    warm_wash = circle_mask(840, 60, 560)
    cv.fill_radial_grad(
        warm_wash,
        840,
        60,
        20,
        560,
        [(0.0, (255, 214, 150)), (0.35, (165, 122, 94)), (1.0, (42, 44, 62))],
        opacity=0.32,
    )

    # Layered ISS-inspired chamfered bulkhead wall panels
    # Upper-right structural recess panel
    panel_ur = poly_mask([(530, 0), (1024, 0), (1024, 340), (595, 340), (530, 275)])
    cv.fill_linear_grad(
        panel_ur,
        600,
        20,
        980,
        320,
        [(0.0, (46, 53, 74)), (1.0, (58, 57, 76))],
        opacity=0.65,
    )

    # Lower dado / equipment wainscot bulkhead band across bottom
    panel_bot = poly_mask([(0, 775), (210, 775), (265, 830), (740, 830), (805, 765), (1024, 765), (1024, 1024), (0, 1024)])
    cv.fill_linear_grad(
        panel_bot,
        0,
        775,
        0,
        1024,
        [(0.0, (22, 30, 46)), (1.0, (16, 22, 35))],
        opacity=0.82,
    )

    # Left vertical structural rib panel
    panel_left = poly_mask([(0, 455), (135, 455), (175, 495), (175, 775), (0, 775)])
    cv.fill_linear_grad(
        panel_left,
        0,
        460,
        175,
        760,
        [(0.0, (26, 40, 62)), (1.0, (21, 31, 49))],
        opacity=0.72,
    )

    # Panel seam grooves (dark recess + subtle lit bevel highlight)
    seams = [
        [(530, 0), (530, 275), (595, 340), (1024, 340)],
        [(0, 775), (210, 775), (265, 830), (740, 830), (805, 765), (1024, 765)],
        [(0, 455), (135, 455), (175, 495), (175, 775)],
        [(595, 340), (595, 830)],
        [(455, 0), (515, 95), (515, 250)],
    ]
    for pts in seams:
        cv.fill(polyline_to_stroke(pts, 2.2), (14, 19, 30), opacity=0.85)
        shifted = [(x + 1.5, y + 1.8) for (x, y) in pts]
        cv.fill(polyline_to_stroke(shifted, 1.2), (88, 108, 140), opacity=0.32)

    # Subtle bulkhead rivets along panel corners
    rivets = [
        (552, 262), (608, 318), (990, 318), (618, 364), (618, 804),
        (28, 478), (124, 478), (152, 508), (152, 752),
        (825, 788), (990, 788), (40, 800), (195, 800),
    ]
    for rx, ry in rivets:
        cv.fill(circle_mask(rx, ry, 4.2), (16, 22, 34), opacity=0.8)
        cv.fill(circle_mask(rx - 0.8, ry - 0.8, 2.4), (74, 90, 118), opacity=0.55)

    # Sleek warm cabin overhead light fixture (upper right)
    lamp_housing = round_rect_mask(805, 42, 148, 20, 10, angle_deg=0.0)
    cv.fill(lamp_housing, (24, 29, 42))
    cv.fill(round_rect_mask(805, 42, 145, 17, 9), (64, 72, 92))
    lamp_lens = round_rect_mask(805, 43, 126, 10, 5)
    lamp_halo = blur_mask(lamp_lens, 14, passes=2)
    cv.fill(lamp_halo, (255, 208, 132), opacity=0.55)
    cv.fill_linear_grad(
        lamp_lens,
        680,
        43,
        930,
        43,
        [(0.0, (255, 228, 172)), (0.5, (255, 248, 224)), (1.0, (255, 222, 160))],
    )

    # Small recessed avionics status sub-panel on lower-left dado wall
    console_bg = round_rect_mask(112, 902, 72, 46, 10)
    cv.fill(console_bg, (13, 18, 28))
    cv.fill(round_rect_mask(112, 902, 68, 42, 8), (28, 38, 56))
    # Screen + soft indicator LEDs (clean large shapes, zero noise)
    scr = round_rect_mask(94, 902, 38, 26, 5)
    cv.fill(scr, (18, 52, 72))
    wave_pts = [(64, 905), (78, 895), (94, 909), (110, 896), (124, 904)]
    cv.fill(polyline_to_stroke(wave_pts, 1.8), (88, 224, 240), opacity=0.85, clip=scr)
    for ly, col in [(886, (94, 232, 158)), (902, (255, 192, 82)), (918, (250, 104, 96))]:
        led = circle_mask(156, ly, 5.5)
        cv.fill(blur_mask(led, 4, passes=2), col, opacity=0.45)
        cv.fill(led, col)
        cv.fill(circle_mask(154.5, ly - 1.5, 1.8), (255, 255, 255), opacity=0.8)

    # Spacecraft EVA grab-bar / handrail on left wall (anchor for corgi's tether!)
    for by in (512, 642):
        mnt = round_rect_mask(44, by, 20, 13, 5)
        cv.fill(mnt, (20, 27, 40))
        cv.fill(round_rect_mask(44, by, 17, 10, 4), (132, 148, 174))
    bar_pts = [(54, 512), (76, 524), (76, 630), (54, 642)]
    cv.fill(polyline_to_stroke(bar_pts, 8.5), (22, 30, 44))
    cv.fill(polyline_to_stroke(bar_pts, 6.0), (168, 186, 212))
    cv.fill(polyline_to_stroke([(54, 510), (74, 522), (74, 628)], 2.2), (226, 242, 255), opacity=0.8)

    # Gag Sticky Note on upper-right cabin wall: "DO NOT SHAKE!"
    note_cx, note_cy, note_ang = 852.0, 174.0, 6.5
    xf_n = make_xform(note_cx, note_cy, note_ang)
    # Curled sticky-note polygon so bottom-right lifts slightly off the bulkhead
    note_pts = build_path(
        [
            ("M", *xf_n(-78, -66)),
            ("L", *xf_n(78, -66)),
            ("Q", *xf_n(80, 10), *xf_n(85, 64)),
            ("Q", *xf_n(12, 70), *xf_n(-76, 66)),
            ("Z",)[0:0] if False else ("L", *xf_n(-78, -66)),
        ]
    )
    note_m = poly_mask(note_pts)
    note_shadow = blur_mask(mask_offset(note_m, 7, 11), 8, passes=2)
    cv.fill(note_shadow, (10, 13, 22), opacity=0.58)
    cv.fill(polyline_to_stroke(note_pts, 2.5, closed=True), (38, 34, 28))
    cv.fill_linear_grad(
        note_m,
        *xf_n(-70, -65),
        *xf_n(82, 68),
        [(0.0, (255, 236, 108)), (0.72, (252, 218, 78)), (1.0, (255, 244, 152))],
    )
    # Subtle top adhesive band shading on sticky note
    top_band = round_rect_mask(*xf_n(0, -54), 78, 12, 2, note_ang)
    cv.fill(top_band, (236, 196, 54), opacity=0.35, clip=note_m)

    # Piece of red-orange space masking tape holding the note at top center
    tape_m = round_rect_mask(*xf_n(2, -67), 34, 10, 2.5, note_ang - 4.0)
    cv.fill(polyline_to_stroke([xf_n(-32, -76), xf_n(36, -78), xf_n(35, -58), xf_n(-33, -56)], 1.6, closed=True), (60, 24, 18), opacity=0.55)
    cv.fill(tape_m, (236, 88, 56), opacity=0.92)
    cv.fill(round_rect_mask(*xf_n(2, -70), 30, 3, 1, note_ang - 4.0), (255, 164, 136), opacity=0.55)

    # Bold dark marker lettering: "DO NOT" / "SHAKE!" + underline
    tx1, ty1 = xf_n(0, -24)
    tx2, ty2 = xf_n(2, 16)
    draw_bitmap_text(cv, "DO NOT", tx1, ty1, 3.8, (36, 28, 26), angle_deg=note_ang, bold=0.66)
    draw_bitmap_text(cv, "SHAKE!", tx2, ty2, 3.9, (192, 36, 28), angle_deg=note_ang, bold=0.68)
    uline = [xf_n(-54, 42), xf_n(0, 39), xf_n(56, 43)]
    cv.fill(polyline_to_stroke(uline, 2.4, 1.8), (192, 36, 28), opacity=0.9)


# ---------------------------------------------------------------------------
# Layer 2: Round Spacecraft Window Overlooking Blue Earth, Clouds & Stars
# ---------------------------------------------------------------------------
def draw_earth_window(cv: Canvas) -> None:
    wcx, wcy = 232.0, 248.0
    r_bezel_out = 194.0
    r_bezel_mid = 174.0
    r_glass = 158.0

    # Soft drop shadow of heavy window frame on cabin wall
    bezel_m = circle_mask(wcx, wcy, r_bezel_out)
    cv.fill(blur_mask(mask_offset(bezel_m, 8, 10), 10, passes=2), (8, 12, 22), opacity=0.65)

    # Outer dark outline + brushed titanium frame gradient
    cv.fill(circle_mask(wcx, wcy, r_bezel_out + 3.0), (16, 22, 34))
    cv.fill_linear_grad(
        bezel_m,
        wcx - 160,
        wcy - 160,
        wcx + 160,
        wcy + 160,
        [
            (0.0, (132, 164, 202)),
            (0.45, (86, 104, 134)),
            (0.80, (54, 66, 88)),
            (1.0, (116, 112, 126)),
        ],
    )

    # Inner recessed metallic chamfer ring
    mid_m = circle_mask(wcx, wcy, r_bezel_mid)
    cv.fill(circle_mask(wcx, wcy, r_bezel_mid + 2.2), (22, 30, 46))
    cv.fill_linear_grad(
        mid_m,
        wcx + 140,
        wcy + 140,
        wcx - 140,
        wcy - 140,
        [(0.0, (152, 196, 236)), (0.55, (64, 82, 112)), (1.0, (32, 42, 62))],
    )

    # 12 radially spaced recessed flange bolts
    r_bolt_ring = 184.0
    for i in range(12):
        ang = math.radians(i * 30.0 + 15.0)
        bx = wcx + r_bolt_ring * math.cos(ang)
        by = wcy + r_bolt_ring * math.sin(ang)
        cv.fill(circle_mask(bx, by, 5.4), (24, 32, 48))
        cv.fill(circle_mask(bx - 0.7, by - 0.7, 3.6), (138, 158, 186))
        cv.fill(circle_mask(bx - 1.3, by - 1.3, 1.4), (210, 228, 248), opacity=0.75)

    # Glass aperture mask (all space & Earth artwork clips cleanly to this!)
    glass_m = circle_mask(wcx, wcy, r_glass)
    cv.fill(circle_mask(wcx, wcy, r_glass + 2.8), (14, 20, 32))
    cv.fill_linear_grad(
        glass_m,
        wcx + 110,
        wcy - 130,
        wcx - 110,
        wcy + 130,
        [(0.0, (5, 9, 22)), (0.55, (8, 16, 36)), (1.0, (14, 30, 62))],
    )

    # Crisp deterministic stars in the upper-right deep-space portion of window
    stars = [
        (258, 118, 1.8), (304, 126, 2.4), (344, 156, 1.6), (282, 162, 1.4),
        (325, 192, 2.1), (366, 204, 1.7), (350, 242, 2.5), (376, 266, 1.4),
        (214, 112, 1.9), (168, 118, 1.5), (128, 146, 2.2), (195, 145, 1.3),
        (316, 148, 1.2), (242, 150, 1.5), (362, 178, 1.2), (336, 286, 1.6),
        (104, 182, 1.5), (148, 172, 1.2), (272, 104, 1.4), (312, 222, 1.3),
    ]
    for sx, sy, sr in stars:
        cv.fill(circle_mask(sx, sy, sr), (240, 248, 255), opacity=0.92, clip=glass_m)

    # 3 four-point twinkle sparkle stars
    for sx, sy, arm in [(306, 128, 8.5), (350, 242, 7.5), (130, 146, 6.5)]:
        cv.fill(blur_mask(circle_mask(sx, sy, 3.5), 3, passes=2), (165, 220, 255), opacity=0.6, clip=glass_m)
        cv.fill(polyline_to_stroke([(sx - arm, sy), (sx, sy), (sx + arm, sy)], 0.5, 0.5, r_mid=1.8), (255, 255, 255), clip=glass_m)
        cv.fill(polyline_to_stroke([(sx, sy - arm), (sx, sy), (sx, sy + arm)], 0.5, 0.5, r_mid=1.8), (255, 255, 255), clip=glass_m)

    # Curved Blue Earth in lower-left of window
    ecx, ecy, er = 154.0, 336.0, 192.0
    # Luminous cyan atmospheric halo outside Earth limb
    atmo_halo = blur_mask(circle_mask(ecx, ecy, er + 10.0), 12, passes=2)
    cv.fill(atmo_halo, (76, 212, 255), opacity=0.62, clip=glass_m)
    cv.fill(circle_mask(ecx, ecy, er + 3.5), (126, 232, 255), opacity=0.55, clip=glass_m)

    earth_m = mask_intersect(circle_mask(ecx, ecy, er), glass_m)
    # Rich spherical ocean gradient (sunlit turquoise-azure at upper-left limb, deep cobalt below)
    cv.fill_radial_grad(
        earth_m,
        ecx + 25,
        ecy - 95,
        10,
        250,
        [
            (0.0, (54, 182, 246)),
            (0.35, (24, 126, 218)),
            (0.75, (14, 74, 162)),
            (1.0, (9, 42, 104)),
        ],
    )

    # Lush continents + turquoise shallow shelf glow
    continent_1 = catmull_rom(
        [(82, 245), (126, 224), (168, 236), (192, 268), (176, 304), (142, 318), (118, 354), (84, 344), (72, 292)],
        samples=10,
        closed=True,
    )
    continent_2 = catmull_rom(
        [(218, 264), (256, 256), (288, 282), (304, 326), (282, 372), (236, 386), (212, 346), (224, 304)],
        samples=10,
        closed=True,
    )
    island_3 = catmull_rom([(172, 368), (196, 362), (204, 386), (180, 396)], samples=8, closed=True)

    for c_pts in (continent_1, continent_2, island_3):
        cm = poly_mask(c_pts)
        # Turquoise coastal shallows
        cv.fill(blur_mask(cm, 6, passes=2), (72, 226, 236), opacity=0.52, clip=earth_m)
        # Green & warm tan landmass gradient
        cv.fill_linear_grad(
            cm,
            90,
            220,
            295,
            390,
            [(0.0, (112, 202, 106)), (0.55, (74, 166, 88)), (1.0, (176, 164, 102))],
            clip=earth_m,
        )

    # Swirling white zero-g orbital cumulus cloud clusters with soft ocean shadows
    cloud_clusters = [
        # Upper sweeping cloud system
        [(84, 214, 15), (104, 204, 19), (128, 197, 22), (154, 195, 20), (178, 199, 17), (200, 206, 14), (218, 214, 10)],
        # Mid-latitude cumulus swirl
        [(92, 294, 13), (114, 286, 18), (138, 281, 21), (162, 283, 17), (184, 289, 14), (204, 297, 10)],
        # Eastern horizon cloud band
        [(208, 240, 11), (228, 244, 16), (248, 253, 18), (268, 266, 15), (284, 280, 11)],
        # Southern cloud puffs
        [(142, 362, 12), (164, 355, 17), (188, 354, 19), (212, 359, 16), (234, 368, 13), (254, 378, 10)],
    ]
    for cluster in cloud_clusters:
        # Soft dark-blue shadow first
        for px, py, pr in cluster:
            sh = ellipse_mask(px + 4, py + 6, pr * 1.22, pr * 0.82, angle_deg=16)
            cv.fill(sh, (8, 38, 92), opacity=0.18, clip=earth_m)
        # Crisp bright cloud puffs on top
        for px, py, pr in cluster:
            puff = ellipse_mask(px, py, pr * 1.24, pr * 0.84, angle_deg=16)
            cv.fill(puff, (248, 253, 255), opacity=0.92, clip=earth_m)
        # Soft sunlit cloud tops
        for px, py, pr in cluster[1:-1]:
            hi = ellipse_mask(px - 2, py - 3, pr * 0.85, pr * 0.55, angle_deg=14)
            cv.fill(hi, (255, 255, 255), opacity=0.95, clip=earth_m)

    # Bright atmospheric rim glow hugging Earth's inner sunlit horizon
    limb_ring = ring_mask(ecx, ecy, er + 1.0, er - 11.0)
    cv.fill(blur_mask(limb_ring, 4, passes=2), (156, 238, 255), opacity=0.68, clip=earth_m)

    # Subtle diagonal glass sheen + inner frame shadow inside porthole
    sheen_1 = poly_mask([(95, 185), (195, 85), (232, 85), (95, 222)])
    sheen_2 = poly_mask([(95, 242), (252, 85), (266, 85), (95, 256)])
    cv.fill(sheen_1, (220, 244, 255), opacity=0.14, clip=glass_m)
    cv.fill(sheen_2, (220, 244, 255), opacity=0.10, clip=glass_m)
    inner_rim = ring_mask(wcx, wcy, r_glass + 2.0, r_glass - 6.0)
    cv.fill(inner_rim, (12, 22, 38), opacity=0.55, clip=glass_m)


# ---------------------------------------------------------------------------
# Layer 3: Safety Tether, Backpack, Spacesuit Body & Stubby Paddling Limbs
# ---------------------------------------------------------------------------
def draw_outlined_shape(
    cv: Canvas,
    fill_mask_obj: Mask,
    outline_pts: list[tuple[float, float]],
    outline_r: float,
    outline_col: Color = (28, 30, 44),
    closed: bool = True,
) -> None:
    cv.fill(polyline_to_stroke(outline_pts, outline_r, closed=closed), outline_col)
    cv.fill(fill_mask_obj, (245, 247, 252))


def draw_corgi_suit_and_tether(cv: Canvas) -> None:
    ink = (28, 28, 40)
    suit_white = (244, 247, 252)
    suit_shade = (196, 210, 230)
    suit_cool = (162, 206, 242)
    suit_orange = (240, 98, 42)
    suit_orange_dk = (192, 64, 24)
    suit_orange_lt = (255, 148, 88)

    # 1. Zero-G Braided Safety Tether curling from left handrail (76, 578) to backpack (252, 636)
    tether_ctrl = [
        (76, 578),
        (124, 558),
        (156, 610),
        (114, 678),
        (154, 728),
        (216, 694),
        (254, 636),
    ]
    tether_pts = catmull_rom(tether_ctrl, samples=16, closed=False)
    tether_shadow = blur_mask(mask_offset(polyline_to_stroke(tether_pts, 8.0), 5, 9), 6, passes=2)
    cv.fill(tether_shadow, (10, 14, 24), opacity=0.45)
    cv.fill(polyline_to_stroke(tether_pts, 8.2), ink)
    tether_core = polyline_to_stroke(tether_pts, 5.4)
    cv.fill(tether_core, (232, 238, 248))
    # Cool blue underside shading + diagonal orange/slate braid stripes clipped to tether
    tether_hi = [(x - 1.2, y - 1.5) for (x, y) in tether_pts]
    cv.fill(polyline_to_stroke(tether_hi, 2.2), (255, 255, 255), opacity=0.85, clip=tether_core)
    for idx in range(4, len(tether_pts) - 4, 7):
        bx, by = tether_pts[idx]
        cv.fill(circle_mask(bx, by, 5.5), (176, 194, 218), opacity=0.65, clip=tether_core)
    # Orange carabiner clips at handrail & backpack ends
    for cx, cy, ang in [(80, 577, -15), (248, 640, -35)]:
        cb_m = round_rect_mask(cx, cy, 12, 7, 4, ang)
        cv.fill(round_rect_mask(cx, cy, 14.5, 9.5, 5.5, ang), ink)
        cv.fill(cb_m, suit_orange)
        cv.fill(round_rect_mask(cx, cy, 6, 2.5, 1.2, ang), (40, 48, 66))

    # 2. Astronaut PLSS Backpack behind corgi's left shoulder/torso
    bp_cx, bp_cy, bp_ang = 282.0, 624.0, -14.0
    xf_bp = make_xform(bp_cx, bp_cy, bp_ang)
    bp_shadow = blur_mask(round_rect_mask(bp_cx - 6, bp_cy + 12, 56, 94, 24, bp_ang), 10, passes=2)
    cv.fill(bp_shadow, (10, 14, 24), opacity=0.55)

    # Top antenna stub on backpack (positioned cleanly in open cabin space above left arm)
    ant_pts = [xf_bp(-4, -88), (246, 466)]
    cv.fill(polyline_to_stroke(ant_pts, 5.0), ink)
    cv.fill(polyline_to_stroke(ant_pts, 2.6), (190, 204, 224))
    tip_x, tip_y = 246.0, 464.0
    cv.fill(circle_mask(tip_x, tip_y, 7.8), ink)
    cv.fill(circle_mask(tip_x, tip_y, 5.2), suit_orange)
    cv.fill(circle_mask(tip_x - 1.5, tip_y - 1.5, 1.8), (255, 220, 190))

    cv.fill(round_rect_mask(bp_cx, bp_cy, 57, 94, 24, bp_ang), ink)
    bp_m = round_rect_mask(bp_cx, bp_cy, 53, 90, 21, bp_ang)
    cv.fill_linear_grad(
        bp_m,
        *xf_bp(-52, -20),
        *xf_bp(45, 25),
        [(0.0, suit_cool), (0.28, suit_white), (0.85, (216, 224, 238)), (1.0, (176, 188, 208))],
    )
    # Orange hazard stripe & oxygen tank detail on backpack
    cv.fill(round_rect_mask(*xf_bp(-10, -42), 48, 13, 3, bp_ang), suit_orange, clip=bp_m)
    cv.fill(round_rect_mask(*xf_bp(-10, 46), 48, 11, 3, bp_ang), suit_orange, clip=bp_m)
    cv.fill(round_rect_mask(*xf_bp(-18, 4), 16, 26, 7, bp_ang), (168, 182, 204), clip=bp_m)
    gx_led, gy_led = xf_bp(-22, -10)
    cv.fill(circle_mask(gx_led, gy_led, 4.5), (72, 228, 142), clip=bp_m)

    # Cute fluffy Pembroke corgi nubby tail peeking out in a little clear/orange tail-pouch at lower left!
    tail_cx, tail_cy = 278.0, 756.0
    cv.fill(circle_mask(tail_cx, tail_cy, 27.0), ink)
    tail_m = circle_mask(tail_cx, tail_cy, 23.5)
    cv.fill_linear_grad(tail_m, tail_cx - 18, tail_cy - 18, tail_cx + 18, tail_cy + 18, [(0.0, (255, 248, 236)), (0.55, (238, 138, 56)), (1.0, (198, 96, 28))])

    # 3. Two Stubby Hind Legs Paddling in Zero-G (drawn just before/integrated with lower suit)
    # 3A. Left hind leg (kicking downward-left)
    lh_pts = build_path(
        [
            ("M", 312, 742),
            ("Q", 268, 774, 248, 822),
            ("Q", 232, 858, 258, 882),
            ("Q", 288, 904, 322, 874),
            ("Q", 348, 846, 372, 782),
            ("L", 312, 742),
        ]
    )
    lh_m = poly_mask(lh_pts)
    cv.fill(polyline_to_stroke(lh_pts, 3.8, closed=True), ink)
    cv.fill_linear_grad(lh_m, 245, 780, 355, 865, [(0.0, suit_cool), (0.3, suit_white), (1.0, suit_shade)])
    # Orange knee rib & boot toe cap on left hind leg
    cv.fill(ellipse_mask(296, 804, 38, 11, 34), suit_orange, clip=lh_m)
    boot_l = circle_mask(276, 864, 40)
    cv.fill(boot_l, suit_orange, clip=lh_m)
    cv.fill(circle_mask(272, 868, 30), suit_white, clip=mask_intersect(lh_m, boot_l))
    cv.fill(polyline_to_stroke([(248, 838), (316, 878)], 2.6), ink, clip=lh_m)

    # 3B. Right hind leg (paddling up-right, tilted to show adorable corgi paw-pad treads on boot sole!)
    rh_pts = build_path(
        [
            ("M", 424, 756),
            ("Q", 450, 812, 486, 858),
            ("Q", 516, 894, 558, 876),
            ("Q", 594, 856, 578, 814),
            ("Q", 558, 774, 500, 730),
            ("L", 424, 756),
        ]
    )
    rh_m = poly_mask(rh_pts)
    cv.fill(polyline_to_stroke(rh_pts, 3.8, closed=True), ink)
    cv.fill_linear_grad(rh_m, 440, 845, 555, 765, [(0.0, suit_shade), (0.55, suit_white), (1.0, (255, 248, 236))])
    cv.fill(ellipse_mask(488, 792, 42, 11, -38), suit_orange, clip=rh_m)

    # Right space-boot sole facing viewer with cute paw-pad grip!
    sole_cx, sole_cy, sole_ang = 542.0, 846.0, -34.0
    cv.fill(ellipse_mask(sole_cx, sole_cy, 38, 28, sole_ang), ink)
    sole_m = ellipse_mask(sole_cx, sole_cy, 34.5, 24.5, sole_ang)
    cv.fill(sole_m, suit_orange)
    cv.fill(ellipse_mask(sole_cx + 1, sole_cy + 1, 28, 19, sole_ang), (252, 238, 228))
    # Cute coral-orange paw pad treads on the space boot sole!
    xf_s = make_xform(sole_cx + 1, sole_cy + 1, sole_ang)
    cv.fill(ellipse_mask(*xf_s(0, 5), 11, 8, sole_ang), (234, 98, 74))
    for px_o, py_o in [(-12, -5), (0, -9), (12, -5)]:
        cv.fill(circle_mask(*xf_s(px_o, py_o), 4.6), (234, 98, 74))

    # Playful zero-g paddling motion arcs near kicking hind boots
    for arc in [
        [(218, 864), (224, 892), (248, 910)],
        [(204, 876), (212, 902)],
        [(586, 864), (604, 840), (604, 810)],
        [(600, 856), (616, 832)],
    ]:
        cv.fill(polyline_to_stroke(catmull_rom(arc, 8), 1.2, 1.2, r_mid=2.4), (170, 214, 250), opacity=0.62)

    # 4. Left Stubby Forearm (paddling out-left for balance in zero-g!)
    la_pts = build_path(
        [
            ("M", 326, 562),
            ("Q", 272, 540, 226, 514),
            ("Q", 188, 494, 174, 520),
            ("Q", 160, 548, 196, 574),
            ("Q", 244, 604, 308, 622),
            ("L", 326, 562),
        ]
    )
    la_m = poly_mask(la_pts)
    cv.fill(polyline_to_stroke(la_pts, 3.8, closed=True), ink)
    cv.fill_linear_grad(la_m, 175, 510, 305, 610, [(0.0, suit_cool), (0.35, suit_white), (1.0, suit_shade)])
    # Ribbed elbow & orange wrist cuff on left arm
    cv.fill(ellipse_mask(254, 562, 10, 34, 26), suit_orange, clip=la_m)
    cv.fill(ellipse_mask(216, 542, 9, 30, 26), (54, 66, 92), clip=la_m)
    # Cute puffy astronaut mitt + pink paw pad peeking on palm
    mitt_l = circle_mask(194, 530, 26)
    cv.fill(mitt_l, suit_orange, clip=la_m)
    cv.fill(circle_mask(190, 528, 21), suit_white, clip=la_m)
    # Little thumb bump on left mitt
    cv.fill(circle_mask(210, 508, 13.5), ink)
    cv.fill(circle_mask(210, 508, 10.2), suit_white)
    cv.fill(ellipse_mask(190, 531, 8.5, 6.5, 25), (244, 134, 136))

    # 5. Plump Corgi Spacesuit Torso (chunky loaf proportions, tucked seamlessly under collar!)
    torso_pts = build_path(
        [
            ("M", 324, 544),
            ("Q", 418, 558, 508, 538),
            ("C", 548, 584, 556, 686, 514, 756),
            ("Q", 470, 804, 396, 796),
            ("Q", 316, 788, 290, 726),
            ("C", 268, 664, 282, 582, 324, 544),
        ]
    )
    torso_m = poly_mask(torso_pts)
    cv.fill(polyline_to_stroke(torso_pts, 4.0, closed=True), ink)
    # Dual-lit spacesuit shading: cool cyan Earthshine on left edge, warm cream key light on right, soft slate core shadow
    cv.fill_linear_grad(
        torso_m,
        278,
        640,
        544,
        610,
        [
            (0.0, (158, 206, 244)),
            (0.18, (214, 228, 244)),
            (0.55, (248, 250, 254)),
            (0.88, (255, 247, 236)),
            (1.0, (236, 220, 206)),
        ],
    )
    # Soft under-belly shading for 3D roundness
    belly_shade = blur_mask(ellipse_mask(398, 784, 125, 48, -8), 16, passes=2)
    cv.fill(belly_shade, (156, 174, 204), opacity=0.45, clip=torso_m)

    # Space-orange shoulder yokes & dynamic waist harness bands
    yoke_l = poly_mask([(308, 540), (366, 542), (348, 608), (280, 592)])
    yoke_r = poly_mask([(468, 540), (522, 536), (542, 608), (484, 604)])
    cv.fill_linear_grad(yoke_l, 285, 530, 360, 600, [(0.0, suit_orange_dk), (1.0, suit_orange)], clip=torso_m)
    cv.fill_linear_grad(yoke_r, 470, 530, 535, 600, [(0.0, suit_orange), (1.0, suit_orange_lt)], clip=torso_m)

    belt_m = round_rect_mask(408, 718, 138, 16, 6, -7.0)
    cv.fill(round_rect_mask(408, 718, 140, 19, 6, -7.0), ink, clip=torso_m)
    cv.fill_linear_grad(belt_m, 290, 725, 530, 705, [(0.0, suit_orange_dk), (0.5, suit_orange), (1.0, suit_orange_lt)], clip=torso_m)
    # Metallic belt buckle
    cv.fill(round_rect_mask(424, 716, 22, 19, 5, -7.0), ink, clip=torso_m)
    cv.fill(round_rect_mask(424, 716, 19, 16, 4, -7.0), (196, 210, 228), clip=torso_m)
    cv.fill(round_rect_mask(424, 716, 10, 8, 2, -7.0), (68, 84, 110), clip=torso_m)

    # Suit seam lines for crisp tailored astronaut detail
    cv.fill(polyline_to_stroke([(348, 606), (358, 704)], 1.8), (156, 172, 196), clip=torso_m)
    cv.fill(polyline_to_stroke([(484, 602), (476, 696)], 1.8), (156, 172, 196), clip=torso_m)

    # Chest Life-Support Control Module (PLSS chest box)
    box_cx, box_cy, box_ang = 426.0, 628.0, -7.0
    xf_bx = make_xform(box_cx, box_cy, box_ang)
    cv.fill(blur_mask(round_rect_mask(box_cx + 2, box_cy + 6, 52, 40, 12, box_ang), 5, passes=2), (120, 138, 168), opacity=0.45, clip=torso_m)
    cv.fill(round_rect_mask(box_cx, box_cy, 52, 40, 12, box_ang), ink)
    box_m = round_rect_mask(box_cx, box_cy, 48.5, 36.5, 10, box_ang)
    cv.fill_linear_grad(box_m, *xf_bx(-45, -30), *xf_bx(45, 30), [(0.0, (232, 238, 248)), (1.0, (202, 214, 232))])
    # Mini display & colorful control buttons on chest module
    cv.fill(round_rect_mask(*xf_bx(-16, -8), 22, 14, 4, box_ang), (28, 44, 68))
    cv.fill(round_rect_mask(*xf_bx(-16, -8), 18, 10, 3, box_ang), (68, 198, 232))
    for bx_o, col in [(18, (244, 86, 64)), (32, (74, 206, 132))]:
        cv.fill(circle_mask(*xf_bx(bx_o, -10), 6.2), ink)
        cv.fill(circle_mask(*xf_bx(bx_o, -10), 4.5), col)
    # Little pressure gauge & toggle stripes at bottom of chest box
    cv.fill(round_rect_mask(*xf_bx(6, 16), 32, 7, 3, box_ang), (84, 98, 124))
    cv.fill(circle_mask(*xf_bx(-26, 16), 8.0), (54, 68, 92))
    cv.fill(circle_mask(*xf_bx(-26, 16), 5.8), (245, 250, 255))
    cv.fill(polyline_to_stroke([xf_bx(-26, 16), xf_bx(-22, 12)], 1.6), (228, 64, 48))

    # Mission Patch #1 on Left Shoulder/Chest: Circular Blue & Gold "Corgi Paw Orbit" Patch!
    p1_x, p1_y = 330.0, 628.0
    cv.fill(circle_mask(p1_x, p1_y, 25.0), ink, clip=torso_m)
    cv.fill(circle_mask(p1_x, p1_y, 22.5), (248, 196, 64), clip=torso_m)
    p1_in = circle_mask(p1_x, p1_y, 18.8)
    cv.fill(p1_in, (24, 78, 168), clip=torso_m)
    # Red swoosh vector + golden paw print inside mission patch
    cv.fill(polyline_to_stroke([(p1_x - 16, p1_y + 6), (p1_x, p1_y - 4), (p1_x + 17, p1_y - 8)], 2.2), (238, 72, 56), clip=mask_intersect(torso_m, p1_in))
    cv.fill(ellipse_mask(p1_x, p1_y + 4, 6.2, 4.8, -10), (255, 224, 112), clip=torso_m)
    for dx_p, dy_p in [(-6.5, -3.5), (0.0, -6.2), (6.5, -3.5)]:
        cv.fill(circle_mask(p1_x + dx_p, p1_y + dy_p, 2.7), (255, 224, 112), clip=torso_m)

    # Mission Patch #2 on Upper Right Chest: Winged Gold Ramen Star Emblem!
    p2_x, p2_y = 496.0, 642.0
    wing_m = round_rect_mask(p2_x, p2_y, 21, 11, 5, -10)
    cv.fill(round_rect_mask(p2_x, p2_y, 23, 13, 6, -10), ink, clip=torso_m)
    cv.fill(wing_m, (38, 56, 94), clip=torso_m)
    cv.fill(polyline_to_stroke([(p2_x - 13, p2_y + 2), (p2_x + 13, p2_y - 2)], 2.6), (252, 202, 72), clip=torso_m)
    cv.fill(circle_mask(p2_x, p2_y, 6.0), (242, 92, 52), clip=torso_m)
    cv.fill(circle_mask(p2_x, p2_y, 3.0), (255, 238, 152), clip=torso_m)


# ---------------------------------------------------------------------------
# Layer 4: Hero Corgi Head, Markings, Blissful Expression & Glass Helmet Bubble
# ---------------------------------------------------------------------------
def draw_corgi_head_and_helmet(cv: Canvas) -> tuple[float, float, float]:
    hcx, hcy, hr = 438.0, 384.0, 172.0
    ink = (30, 22, 22)

    # 1. Back Interior of Clear Glass Helmet + Back Half of Neck Collar Ring
    dome_m = circle_mask(hcx, hcy, hr)
    # Subtle cool refraction tint on background behind corgi
    cv.fill_radial_grad(
        dome_m,
        hcx - 30,
        hcy - 30,
        30,
        hr,
        [(0.0, (180, 232, 255)), (0.72, (130, 210, 250)), (1.0, (110, 224, 255))],
        opacity=0.11,
    )
    # Back dark recess of neck collar ring
    col_cx, col_cy, col_ang = 418.0, 530.0, -7.0
    cv.fill(ellipse_mask(col_cx, col_cy, 104, 30, col_ang), ink)
    cv.fill(ellipse_mask(col_cx, col_cy, 98, 25, col_ang), (46, 56, 78))
    cv.fill(ellipse_mask(col_cx, col_cy + 3, 86, 18, col_ang), (24, 30, 44))

    # 2. Fluffy Cream Chest Ruff tucking into collar
    ruff_pts = build_path(
        [
            ("M", 356, 486),
            ("Q", 342, 528, 378, 542),
            ("Q", 426, 552, 476, 534),
            ("Q", 502, 520, 484, 480),
            ("L", 356, 486),
        ]
    )
    ruff_m = poly_mask(ruff_pts)
    cv.fill(polyline_to_stroke(ruff_pts, 3.2, closed=True), ink)
    cv.fill_linear_grad(ruff_m, 355, 495, 485, 535, [(0.0, (226, 216, 206)), (0.4, (255, 249, 238)), (1.0, (242, 228, 210))])

    # 3. Huge Perky Pembroke Corgi Ears (comfortably inside the clear glass dome!)
    orange_dk = (196, 94, 26)
    orange_mid = (234, 132, 46)
    orange_lt = (250, 168, 76)
    cream = (255, 248, 236)
    cream_shade = (234, 218, 200)

    # 3A. Far (right) ear
    ear_r_pts = build_path(
        [
            ("M", 446, 344),
            ("Q", 464, 288, 498, 258),
            ("Q", 516, 244, 524, 266),
            ("Q", 532, 306, 512, 368),
            ("L", 446, 344),
        ]
    )
    ear_r_m = poly_mask(ear_r_pts)
    cv.fill(polyline_to_stroke(ear_r_pts, 3.8, closed=True), ink, clip=dome_m)
    cv.fill_linear_grad(ear_r_m, 455, 350, 524, 254, [(0.0, orange_mid), (0.65, orange_lt), (1.0, orange_dk)], clip=dome_m)
    ear_r_in = poly_mask(
        build_path(
            [
                ("M", 466, 346),
                ("Q", 480, 300, 504, 274),
                ("Q", 514, 266, 516, 282),
                ("Q", 518, 314, 502, 358),
                ("L", 466, 346),
            ]
        )
    )
    cv.fill_linear_grad(ear_r_in, 470, 350, 516, 270, [(0.0, (242, 166, 152)), (1.0, (222, 128, 122))], clip=ear_r_m)
    tuft_r = poly_mask(build_path([("M", 462, 348), ("Q", 482, 330, 492, 342), ("Q", 504, 336, 506, 358), ("L", 462, 348)]))
    cv.fill(tuft_r, cream, clip=ear_r_m)

    # 3B. Near (left) ear (tucked comfortably inside dome with ~18px glass clearance)
    ear_l_pts = build_path(
        [
            ("M", 350, 382),
            ("Q", 326, 330, 326, 280),
            ("Q", 326, 256, 348, 264),
            ("Q", 388, 282, 418, 336),
            ("L", 350, 382),
        ]
    )
    ear_l_m = poly_mask(ear_l_pts)
    cv.fill(polyline_to_stroke(ear_l_pts, 3.8, closed=True), ink, clip=dome_m)
    cv.fill_linear_grad(ear_l_m, 324, 266, 412, 365, [(0.0, orange_dk), (0.35, orange_mid), (1.0, orange_lt)], clip=dome_m)
    # Cool cyan Earthshine rim highlight along left outer edge of left ear
    cv.fill(polyline_to_stroke([(346, 372), (328, 320), (328, 274)], 3.5), (168, 224, 255), opacity=0.45, clip=ear_l_m)
    ear_l_in = poly_mask(
        build_path(
            [
                ("M", 360, 370),
                ("Q", 342, 328, 342, 286),
                ("Q", 342, 274, 356, 280),
                ("Q", 384, 296, 404, 340),
                ("L", 360, 370),
            ]
        )
    )
    cv.fill_linear_grad(ear_l_in, 342, 280, 398, 360, [(0.0, (226, 132, 126)), (1.0, (248, 178, 164))], clip=ear_l_m)
    tuft_l = poly_mask(build_path([("M", 356, 372), ("Q", 368, 344, 382, 354), ("Q", 394, 338, 406, 350), ("L", 356, 372)]))
    cv.fill(tuft_l, cream, clip=ear_l_m)

    # 4. Corgi Cranium, Cheek Ruffs & Projecting Happy Snout (3/4 View Facing Right)
    head_pts = build_path(
        [
            ("M", 378, 334),
            ("Q", 436, 312, 490, 342),
            ("Q", 516, 358, 520, 392),
            # Projecting rounded corgi snout bridge out to the nose!
            ("Q", 554, 398, 558, 420),
            ("Q", 560, 442, 530, 450),
            # Open smiling lower jaw & fluffy chin tufts
            ("Q", 536, 474, 510, 488),
            ("Q", 482, 502, 434, 504),
            # Fluffy left cheek ruff tufts!
            ("Q", 372, 504, 338, 474),
            ("L", 322, 468),
            ("Q", 334, 452, 326, 442),
            ("L", 316, 434),
            ("Q", 332, 414, 346, 374),
            ("Q", 356, 346, 378, 334),
        ]
    )
    head_m = poly_mask(head_pts)
    # Soft warm shadow cast by chin onto fluffy neck ruff
    cv.fill(blur_mask(mask_offset(head_m, 0, 7), 5, passes=2), (186, 158, 134), opacity=0.55, clip=ruff_m)
    cv.fill(polyline_to_stroke(head_pts, 3.8, closed=True), ink)
    # Rich warm golden-orange corgi fur gradient across head
    cv.fill_linear_grad(
        head_m,
        324,
        340,
        540,
        485,
        [
            (0.0, (204, 102, 32)),
            (0.32, (236, 136, 46)),
            (0.75, (248, 162, 68)),
            (1.0, (254, 184, 96)),
        ],
    )

    # Classic Pembroke White/Cream Forehead Blaze flaring into Fluffy Cream Cheeks & Muzzle!
    blaze_pts = build_path(
        [
            ("M", 442, 326),
            ("Q", 454, 326, 460, 348),
            ("Q", 468, 382, 492, 396),
            ("Q", 554, 396, 560, 422),
            ("L", 560, 506),
            ("L", 342, 506),
            ("Q", 336, 468, 368, 454),
            ("Q", 418, 438, 436, 392),
            ("Q", 436, 354, 442, 326),
        ]
    )
    blaze_m = poly_mask(blaze_pts)
    cv.fill(blur_mask(blaze_m, 3, passes=1), (255, 232, 198), opacity=0.65, clip=head_m)
    cv.fill_linear_grad(
        blaze_m,
        348,
        475,
        548,
        415,
        [
            (0.0, cream_shade),
            (0.35, cream),
            (0.85, (255, 252, 245)),
            (1.0, (255, 244, 224)),
        ],
        clip=head_m,
    )
    # Fluffy chin-ruff overlap tufts softening the chin-to-chest transition!
    chin_fluff = poly_mask(
        build_path(
            [
                ("M", 374, 494),
                ("L", 392, 512),
                ("L", 408, 499),
                ("L", 428, 516),
                ("L", 446, 500),
                ("L", 464, 512),
                ("L", 476, 494),
                ("L", 374, 494),
            ]
        )
    )
    cv.fill(chin_fluff, cream)
    cv.fill(
        polyline_to_stroke([(380, 501), (392, 512), (408, 500), (428, 516), (446, 501), (464, 512), (474, 498)], 1.8),
        (188, 162, 138),
    )

    # Cool blue Earthshine bounce on left cheek ruff
    cool_rim = ring_mask(448, 412, 134, 114)
    cv.fill(blur_mask(cool_rim, 5, passes=2), (140, 212, 255), opacity=0.26, clip=head_m)

    # Cute Pembroke Buff-Cream Eyebrow Pips ("pumpkin seeds")
    cv.fill(ellipse_mask(408, 370, 12.5, 6.8, -14), (255, 236, 196), clip=head_m)
    cv.fill(ellipse_mask(486, 367, 10.0, 6.0, 14), (255, 236, 196), clip=head_m)

    # Soft Airbrushed Rosy-Coral Cheek Blush Ovals (placed cleanly on both cheeks below eyes!)
    blush_l = blur_mask(ellipse_mask(392, 426, 23, 13, -6), 7, passes=2)
    blush_r = blur_mask(ellipse_mask(496, 412, 13, 8, 8), 5, passes=2)
    cv.fill(blush_l, (255, 108, 112), opacity=0.60, clip=head_m)
    cv.fill(blush_r, (255, 108, 112), opacity=0.45, clip=head_m)

    # Blissful Squeezed-Shut Smiling Eyes (^  ^)
    eye_l = catmull_rom([(386, 405), (400, 391), (416, 390), (430, 404)], samples=10)
    eye_r = catmull_rom([(472, 401), (484, 388), (497, 388), (507, 400)], samples=10)
    cv.fill(polyline_to_stroke(eye_l, 2.2, 2.4, r_mid=4.2), ink)
    cv.fill(polyline_to_stroke(eye_r, 2.0, 2.0, r_mid=3.7), ink)
    cv.fill(polyline_to_stroke([(386, 404), (377, 400)], 2.2, 1.0), ink)
    cv.fill(polyline_to_stroke([(506, 399), (513, 395)], 1.9, 0.9), ink)

    # Open Joyful Smiling Mouth + Eager Upward-Curling Pink Tongue Chasing the Noodle!
    mouth_pts = build_path(
        [
            ("M", 476, 444),
            ("Q", 506, 448, 532, 442),
            ("Q", 530, 474, 504, 480),
            ("Q", 482, 482, 476, 444),
        ]
    )
    mouth_m = poly_mask(mouth_pts)
    cv.fill(polyline_to_stroke(mouth_pts, 2.8, closed=True), ink)
    cv.fill(mouth_m, (98, 28, 38))
    tooth_m = poly_mask([(514, 445), (522, 444), (519, 453)])
    cv.fill(tooth_m, (255, 255, 255), clip=mouth_m)

    # Lively upward-licking coral-pink tongue reaching toward the floating noodle!
    tongue_pts = build_path(
        [
            ("M", 492, 456),
            ("Q", 528, 448, 558, 440),
            ("Q", 578, 435, 578, 452),
            ("Q", 576, 474, 540, 478),
            ("Q", 510, 480, 490, 468),
            ("L", 492, 456),
        ]
    )
    tongue_m = poly_mask(tongue_pts)
    cv.fill(polyline_to_stroke(tongue_pts, 3.0, closed=True), ink)
    cv.fill_linear_grad(
        tongue_m,
        494,
        466,
        576,
        446,
        [(0.0, (218, 72, 96)), (0.45, (255, 108, 130)), (1.0, (255, 146, 160))],
    )
    cv.fill(polyline_to_stroke([(502, 463), (534, 458), (562, 449)], 1.8, 1.0), (194, 56, 80), clip=tongue_m)
    cv.fill(ellipse_mask(562, 446, 6.2, 3.0, -14), (255, 228, 234), opacity=0.88, clip=tongue_m)

    # Plump Upper Muzzle Lip Overlapping Top of Open Mouth
    lip_upper = poly_mask(
        build_path(
            [
                ("M", 464, 434),
                ("Q", 505, 424, 548, 426),
                ("Q", 548, 444, 526, 445),
                ("Q", 502, 448, 468, 444),
                ("L", 464, 434),
            ]
        )
    )
    cv.fill(lip_upper, cream)
    smile_line = catmull_rom([(460, 438), (476, 446), (506, 446), (534, 442), (546, 432)], samples=10)
    cv.fill(polyline_to_stroke(smile_line, 2.0, 2.2, r_mid=2.8), ink)
    cv.fill(polyline_to_stroke([(456, 432), (463, 441)], 2.0, 1.4), ink)

    # Shiny Dark Chocolate-Bean Nose + Crisp Highlight
    nose_cx, nose_cy = 550.0, 417.0
    cv.fill(ellipse_mask(nose_cx, nose_cy, 15.5, 11.5, 10), ink)
    nose_m = ellipse_mask(nose_cx, nose_cy, 13.0, 9.2, 10)
    cv.fill_linear_grad(nose_m, nose_cx - 8, nose_cy - 8, nose_cx + 8, nose_cy + 8, [(0.0, (74, 56, 56)), (1.0, (28, 18, 20))])
    cv.fill(ellipse_mask(nose_cx - 3.5, nose_cy - 3.5, 5.2, 2.8, -12), (255, 250, 248), opacity=0.88)

    # Whisker Dots & Delicate Curved Whiskers
    for wx, wy in [(512, 432), (522, 437), (504, 438)]:
        cv.fill(circle_mask(wx, wy, 1.8), (186, 158, 136))
    whiskers = [
        [(482, 430), (446, 424), (414, 428)],
        [(486, 436), (448, 436), (418, 445)],
        [(482, 442), (450, 448), (426, 460)],
        [(552, 428), (576, 420), (596, 422)],
        [(550, 434), (576, 431), (597, 435)],
    ]
    for w_pts in whiskers:
        sw = catmull_rom(w_pts, samples=8)
        cv.fill(polyline_to_stroke(sw, 1.7, 0.7), (76, 56, 48), opacity=0.78)
        sw_hi = [(x, y - 0.8) for (x, y) in sw]
        cv.fill(polyline_to_stroke(sw_hi, 1.1, 0.5), (255, 250, 242), opacity=0.82)

    # 5. Front Half of Metallic & Space-Orange Neck Collar Ring
    collar_front_pts = build_path(
        [
            ("M", 314, 536),
            ("Q", 418, 568, 522, 522),
            ("L", 524, 542),
            ("Q", 420, 590, 314, 558),
            ("L", 314, 536),
        ]
    )
    cf_m = poly_mask(collar_front_pts)
    cv.fill(polyline_to_stroke(collar_front_pts, 3.6, closed=True), ink)
    cv.fill_linear_grad(
        cf_m,
        314,
        548,
        524,
        530,
        [
            (0.0, (148, 186, 224)),
            (0.28, (232, 240, 250)),
            (0.65, (248, 250, 254)),
            (1.0, (196, 206, 224)),
        ],
    )
    orange_band = poly_mask(
        build_path(
            [
                ("M", 320, 546),
                ("Q", 418, 578, 520, 532),
                ("L", 520, 540),
                ("Q", 418, 586, 320, 554),
                ("L", 320, 546),
            ]
        )
    )
    cv.fill(orange_band, (240, 98, 42), clip=cf_m)
    for lx, ly, lang in [(320, 545, -6), (518, 530, -10), (420, 562, -8)]:
        cv.fill(round_rect_mask(lx, ly, 13, 11, 4, lang), ink)
        cv.fill(round_rect_mask(lx, ly, 10, 8, 3, lang), (212, 222, 238))
        cv.fill(circle_mask(lx, ly, 3.2), (240, 98, 42))

    # 6. Clear Glass Helmet Bubble Front Rim, Fresnel Edge Glow & Curved Reflections
    fresnel = ring_mask(hcx, hcy, hr, hr - 19.0)
    cv.fill_linear_grad(
        blur_mask(fresnel, 5, passes=2),
        hcx - hr,
        hcy - 40,
        hcx + hr,
        hcy + 40,
        [(0.0, (152, 234, 255)), (0.5, (210, 244, 255)), (1.0, (255, 226, 172))],
        opacity=0.34,
        clip=dome_m,
    )

    cv.fill(ring_mask(hcx, hcy, hr + 3.6, hr - 1.2), (24, 30, 44))
    cv.fill(ring_mask(hcx, hcy, hr - 1.2, hr - 3.6), (206, 244, 255), opacity=0.65)

    # Primary curved porthole reflection arc on upper-left of glass bubble
    refl_1 = catmull_rom([(284, 356), (302, 298), (346, 250), (404, 228)], samples=14)
    cv.fill(polyline_to_stroke(refl_1, 3.5, 4.0, r_mid=10.5), (255, 255, 255), opacity=0.72, clip=dome_m)
    cv.fill(circle_mask(428, 226, 6.8), (255, 255, 255), opacity=0.68, clip=dome_m)

    # Secondary warm cabin reflection arc near upper-right & lower-right edge of glass bubble
    refl_2 = catmull_rom([(546, 268), (582, 312), (596, 362)], samples=12)
    cv.fill(polyline_to_stroke(refl_2, 2.0, 2.0, r_mid=5.0), (255, 246, 224), opacity=0.52, clip=dome_m)
    refl_3 = catmull_rom([(558, 498), (588, 460)], samples=8)
    cv.fill(polyline_to_stroke(refl_3, 1.8, 3.2), (210, 242, 255), opacity=0.45, clip=dome_m)

    return hcx, hcy, hr


# ---------------------------------------------------------------------------
# Helper: 3D Glossy Tubular Golden Ramen Noodle Strand
# ---------------------------------------------------------------------------
def draw_noodle_strand(
    cv: Canvas,
    ctrl_pts: list[tuple[float, float]],
    radius: float = 7.2,
    wave_amp: float = 5.5,
    wave_freq: float = 5.0,
    phase: float = 0.0,
    clip: Mask | None = None,
) -> None:
    base_curve = catmull_rom(ctrl_pts, samples=18, closed=False)
    n = len(base_curve)
    if n < 3:
        return

    # Add classic crinkly instant-ramen wave perpendicular to the strand tangent!
    wavy: list[tuple[float, float]] = []
    for i in range(n):
        x, y = base_curve[i]
        x_prev, y_prev = base_curve[max(0, i - 1)]
        x_next, y_next = base_curve[min(n - 1, i + 1)]
        tx = x_next - x_prev
        ty = y_next - y_prev
        tl = math.hypot(tx, ty)
        if tl > 1e-6:
            nx, ny = -ty / tl, tx / tl
        else:
            nx, ny = 0.0, 1.0
        t = i / (n - 1)
        # Taper wave slightly at ends so tips curl naturally
        env = math.sin(min(1.0, t * 4.0) * math.pi * 0.5) * math.sin(min(1.0, (1.0 - t) * 4.0) * math.pi * 0.5)
        off = wave_amp * env * math.sin(t * wave_freq * 2.0 * math.pi + phase)
        wavy.append((x + nx * off, y + ny * off))

    # 1. Warm dark umber outline
    out_m = polyline_to_stroke(wavy, radius * 0.78 + 2.4, radius * 0.72 + 2.4, r_mid=radius + 2.5)
    cv.fill(out_m, (62, 34, 16), clip=clip)

    # 2. Rich golden-ochre noodle body
    body_m = polyline_to_stroke(wavy, radius * 0.78, radius * 0.72, r_mid=radius)
    cv.fill(body_m, (228, 152, 44), clip=clip)

    # 3. Bright butter-gold lit core shifted toward upper-right warm light
    lit_pts = [(x - 0.8, y - 1.4) for (x, y) in wavy]
    lit_m = polyline_to_stroke(lit_pts, radius * 0.55, radius * 0.50, r_mid=radius * 0.72)
    cv.fill(lit_m, (252, 212, 92), clip=mask_intersect(body_m, clip) if clip else body_m)

    # 4. Glossy broth-coated cream specular highlight ridge
    hi_pts = [(x - 1.6, y - 2.3) for (x, y) in wavy]
    hi_m = polyline_to_stroke(hi_pts, radius * 0.22, radius * 0.18, r_mid=radius * 0.30)
    cv.fill(hi_m, (255, 250, 218), opacity=0.88, clip=mask_intersect(body_m, clip) if clip else body_m)


def draw_broth_droplet(cv: Canvas, cx: float, cy: float, r: float) -> None:
    # Glowing translucent amber ramen broth sphere
    cv.fill(circle_mask(cx, cy, r + 1.8), (64, 34, 14), opacity=0.88)
    drop_m = circle_mask(cx, cy, r)
    cv.fill_radial_grad(
        drop_m,
        cx + r * 0.25,
        cy + r * 0.28,
        r * 0.05,
        r * 1.15,
        [
            (0.0, (255, 216, 98)),
            (0.55, (234, 142, 36)),
            (1.0, (176, 82, 18)),
        ],
    )
    # Crisp white specular dot
    cv.fill(circle_mask(cx - r * 0.34, cy - r * 0.34, max(1.4, r * 0.28)), (255, 252, 236), opacity=0.92)


def draw_scallion_ring(cv: Canvas, cx: float, cy: float, rx: float, ry: float, ang: float) -> None:
    ink = (26, 48, 22)
    outer = ellipse_mask(cx, cy, rx + 2.0, ry + 2.0, ang)
    cv.fill(outer, ink)
    body = ellipse_mask(cx, cy, rx, ry, ang)
    cv.fill_linear_grad(
        body,
        cx - rx,
        cy - ry,
        cx + rx,
        cy + ry,
        [(0.0, (144, 224, 96)), (0.55, (76, 182, 68)), (1.0, (44, 132, 48))],
    )
    # Pale green inner ring + hollow cutout look
    cv.fill(ellipse_mask(cx, cy, rx * 0.62, ry * 0.62, ang), (206, 246, 168))
    cv.fill(ellipse_mask(cx, cy, rx * 0.36, ry * 0.36, ang), (38, 72, 44))


# ---------------------------------------------------------------------------
# Layer 5: Ramen Cup, Zero-G Noodle Spiral, Orbiting Toppings & Whiffing Chopsticks
# ---------------------------------------------------------------------------
def draw_ramen_chopsticks_and_toppings(cv: Canvas) -> None:
    ink = (32, 24, 24)

    # -----------------------------------------------------------------------
    # A. Tilted Floating "SPACE RAMEN" Cup (Lower-Right, Tilted -22 deg)
    # -----------------------------------------------------------------------
    cup_cx, cup_cy, cup_ang = 804.0, 728.0, -22.0
    xf_c = make_xform(cup_cx, cup_cy, cup_ang)

    # Curled-back foil lid attached to back-right of top rim
    lid_pts = build_path(
        [
            ("M", *xf_c(48, -108)),
            ("C", *xf_c(78, -148), *xf_c(122, -172), *xf_c(150, -148)),
            ("C", *xf_c(166, -132), *xf_c(138, -96), *xf_c(92, -98)),
            ("L", *xf_c(48, -108)),
        ]
    )
    lid_m = poly_mask(lid_pts)
    cv.fill(polyline_to_stroke(lid_pts, 3.2, closed=True), ink)
    cv.fill_linear_grad(
        lid_m,
        *xf_c(55, -105),
        *xf_c(152, -155),
        [(0.0, (192, 204, 222)), (0.5, (242, 246, 252)), (1.0, (164, 178, 200))],
    )
    # Red pull-tab tip on curled lid
    tab_m = circle_mask(*xf_c(150, -148), 11.0)
    cv.fill(tab_m, (226, 56, 44), clip=lid_m)

    # Cup frustum body (conical paper cup with rounded bottom ellipse)
    cup_body_pts = build_path(
        [
            ("M", *xf_c(-94, -102)),
            ("L", *xf_c(-64, 98)),
            ("C", *xf_c(-62, 124), *xf_c(62, 124), *xf_c(64, 98)),
            ("L", *xf_c(94, -102)),
            ("L", *xf_c(-94, -102)),
        ]
    )
    cup_m = poly_mask(cup_body_pts)
    cup_shadow = blur_mask(mask_offset(cup_m, 10, 14), 12, passes=2)
    cv.fill(cup_shadow, (8, 12, 22), opacity=0.52)

    cv.fill(polyline_to_stroke(cup_body_pts, 3.8, closed=True), ink)
    # Cylindrical 3D shading across cup body
    cv.fill_linear_grad(
        cup_m,
        *xf_c(-94, 0),
        *xf_c(94, 0),
        [
            (0.0, (218, 228, 242)),
            (0.24, (255, 252, 244)),
            (0.68, (252, 246, 234)),
            (0.90, (212, 218, 230)),
            (1.0, (232, 226, 222)),
        ],
    )

    # Curved red graphic bands & gold trim following cylindrical perspective!
    def cup_band_mask(y_top: float, y_bot: float, sag_top: float, sag_bot: float) -> Mask:
        p = build_path(
            [
                ("M", *xf_c(-100, y_top)),
                ("Q", *xf_c(0, y_top + sag_top), *xf_c(100, y_top)),
                ("L", *xf_c(100, y_bot)),
                ("Q", *xf_c(0, y_bot + sag_bot), *xf_c(-100, y_bot)),
                ("L", *xf_c(-100, y_top)),
            ]
        )
        return poly_mask(p)

    upper_red = cup_band_mask(-88, -46, 24, 22)
    gold_trim_1 = cup_band_mask(-46, -38, 22, 21)
    lower_gold = cup_band_mask(48, 56, 18, 18)
    lower_red = cup_band_mask(56, 92, 18, 16)

    red_stops = [(0.0, (186, 36, 28)), (0.35, (232, 58, 44)), (0.85, (192, 38, 30)), (1.0, (164, 30, 24))]
    gold_stops = [(0.0, (206, 152, 38)), (0.4, (252, 208, 74)), (1.0, (188, 134, 28))]
    cv.fill_linear_grad(upper_red, *xf_c(-90, 0), *xf_c(90, 0), red_stops, clip=cup_m)
    cv.fill_linear_grad(gold_trim_1, *xf_c(-85, 0), *xf_c(85, 0), gold_stops, clip=cup_m)
    cv.fill_linear_grad(lower_gold, *xf_c(-75, 0), *xf_c(75, 0), gold_stops, clip=cup_m)
    cv.fill_linear_grad(lower_red, *xf_c(-75, 0), *xf_c(75, 0), red_stops, clip=cup_m)

    # Decorative white stars on upper red cup band
    for sx_l in (-52, 0, 52):
        sy_l = -65 + 11 * (1.0 - (sx_l / 80.0) ** 2)
        cv.fill(circle_mask(*xf_c(sx_l, sy_l), 4.2), (255, 244, 212), clip=cup_m)

    # Bold curved cup label: "SPACE" / "RAMEN"
    lx1, ly1 = xf_c(0, -10)
    lx2, ly2 = xf_c(0, 24)
    draw_bitmap_text(cv, "SPACE", lx1, ly1, 3.8, (206, 38, 30), angle_deg=cup_ang, curve_sag=9.0, clip=cup_m, bold=0.68)
    draw_bitmap_text(cv, "RAMEN", lx2, ly2, 3.8, (26, 44, 82), angle_deg=cup_ang, curve_sag=8.0, clip=cup_m, bold=0.68)

    # Rolled top rim ellipse + rich swirling ramen broth inside cup mouth!
    rim_cx, rim_cy = xf_c(0, -102)
    cv.fill(ellipse_mask(rim_cx, rim_cy, 101, 31, cup_ang), ink)
    cv.fill_linear_grad(
        ellipse_mask(rim_cx, rim_cy, 97.5, 27.5, cup_ang),
        *xf_c(-96, -102),
        *xf_c(96, -102),
        [(0.0, (226, 234, 246)), (0.4, (255, 254, 250)), (1.0, (214, 220, 232))],
    )
    mouth_open = ellipse_mask(*xf_c(0, -101), 87, 22, cup_ang)
    cv.fill(mouth_open, (112, 48, 18))
    # Zero-g bulging golden-amber broth dome swelling out of the tilted cup mouth!
    broth_swell = ellipse_mask(*xf_c(-2, -105), 82, 24, cup_ang)
    cv.fill_radial_grad(
        broth_swell,
        *xf_c(-12, -110),
        8,
        88,
        [(0.0, (252, 198, 78)), (0.55, (224, 126, 32)), (1.0, (164, 68, 18))],
    )
    # Broth surface swirl highlight
    swirl_pts = catmull_rom([xf_c(-56, -102), xf_c(-18, -114), xf_c(26, -108), xf_c(58, -98)], samples=10)
    cv.fill(polyline_to_stroke(swirl_pts, 1.5, 1.5, r_mid=3.2), (255, 236, 158), opacity=0.75)

    # -----------------------------------------------------------------------
    # B. Background Noodle Strands (behind chopsticks for 3D intertwining!)
    # -----------------------------------------------------------------------
    # Back strand spiraling upward out of broth along right side
    draw_noodle_strand(
        cv,
        [
            xf_c(-24, -106),
            (786, 566),
            (846, 486),
            (828, 390),
            (754, 336),
            (684, 360),
        ],
        radius=6.8,
        wave_amp=5.0,
        wave_freq=5.5,
        phase=0.8,
    )
    # Mid-lower strand curling playfully below the chopstick gap
    draw_noodle_strand(
        cv,
        [
            xf_c(22, -104),
            (796, 584),
            (748, 548),
            (694, 574),
            (668, 536),
        ],
        radius=6.5,
        wave_amp=4.8,
        wave_freq=4.0,
        phase=2.1,
    )

    # -----------------------------------------------------------------------
    # C. Corgi's Outstretched Right Arm & Paw Gripping Chopsticks (MISSING!)
    # -----------------------------------------------------------------------
    # Right spacesuit arm curving organically out of the right shoulder ring to paw (634, 552)
    ra_pts = build_path(
        [
            ("M", 502, 544),
            ("Q", 560, 534, 624, 526),
            ("Q", 654, 524, 656, 554),
            ("Q", 656, 584, 620, 588),
            ("Q", 560, 598, 504, 608),
            ("Q", 482, 578, 502, 544),
        ]
    )
    ra_m = poly_mask(ra_pts)
    cv.fill(blur_mask(mask_offset(ra_m, 4, 8), 7, passes=2), (12, 16, 26), opacity=0.45)
    cv.fill(polyline_to_stroke(ra_pts, 3.8, closed=True), ink)
    cv.fill_linear_grad(ra_m, 500, 530, 635, 592, [(0.0, (248, 250, 254)), (0.65, (255, 248, 238)), (1.0, (204, 214, 232))])
    # Orange shoulder cuff & elbow rib + dark wrist seal ring
    cv.fill(ellipse_mask(504, 576, 12, 34, -8), (240, 98, 42), clip=ra_m)
    cv.fill(ellipse_mask(564, 565, 10, 34, 4), (240, 98, 42), clip=ra_m)
    cv.fill(ellipse_mask(608, 558, 8, 32, 2), (52, 64, 88), clip=ra_m)

    # Back palm of puffy spacesuit paw
    paw_cx, paw_cy = 636.0, 554.0
    cv.fill(circle_mask(paw_cx, paw_cy, 30.0), ink)
    cv.fill_linear_grad(circle_mask(paw_cx, paw_cy, 26.2), 614, 532, 658, 576, [(0.0, (255, 252, 246)), (1.0, (212, 222, 238))])

    # Two Tapered Wooden Chopsticks extending cleanly through paw & pinching empty air!
    stick_1 = [(570, 594), (758, 478)]  # lower stick
    stick_2 = [(564, 572), (752, 463)]  # upper stick
    for s_p0, s_p1 in (stick_1, stick_2):
        cv.fill(polyline_to_stroke([s_p0, s_p1], 6.2, 3.6), ink)
        s_core = polyline_to_stroke([s_p0, s_p1], 4.0, 1.9)
        cv.fill_linear_grad(s_core, s_p0[0], s_p0[1] - 4, s_p0[0] + 4, s_p0[1] + 5, [(0.0, (242, 192, 122)), (1.0, (186, 122, 58))])
        # Red & gold lacquer band on rear handle end protruding behind paw
        hx = s_p0[0] + (s_p1[0] - s_p0[0]) * 0.19
        hy = s_p0[1] + (s_p1[1] - s_p0[1]) * 0.19
        cv.fill(polyline_to_stroke([s_p0, (hx, hy)], 4.2, 3.8), (212, 48, 38), clip=s_core)

    # Front Spacesuit Fingers & Thumb Mitt gripping firmly over the chopsticks!
    for fx, fy, fr in [(642, 535, 12.5), (651, 550, 13.0), (647, 567, 12.0)]:
        cv.fill(circle_mask(fx, fy, fr + 3.0), ink)
    for fx, fy, fr in [(642, 535, 12.5), (651, 550, 13.0), (647, 567, 12.0)]:
        cv.fill_linear_grad(circle_mask(fx, fy, fr), fx - 8, fy - 8, fx + 8, fy + 8, [(0.0, (255, 253, 248)), (1.0, (218, 226, 240))])
    # Puffy thumb clamping down across the sticks from top-left of palm
    cv.fill(ellipse_mask(627, 544, 17, 11.5, 26), ink)
    cv.fill_linear_grad(ellipse_mask(627, 544, 13.8, 8.6, 26), 616, 536, 638, 554, [(0.0, (255, 152, 92)), (1.0, (234, 92, 38))])

    # Crisp Comic "*CLACK / WHIFF*" Motion Arcs around the empty chopstick tips!
    whiff_arcs = [
        [(764, 450), (774, 462), (772, 478)],
        [(774, 452), (784, 466), (781, 482)],
        [(740, 449), (748, 441), (760, 443)],
        [(746, 490), (756, 496), (768, 490)],
    ]
    for wa in whiff_arcs:
        pts_w = catmull_rom(wa, samples=8)
        cv.fill(polyline_to_stroke(pts_w, 2.8, 2.8, r_mid=3.6), ink, opacity=0.75)
        cv.fill(polyline_to_stroke(pts_w, 1.4, 1.4, r_mid=2.1), (255, 244, 184))

    # -----------------------------------------------------------------------
    # D. Hero Foreground Noodle Spiral Escaping Upward & Looping to Corgi's Tongue!
    # -----------------------------------------------------------------------
    # Companion strand arching high over the chopsticks
    draw_noodle_strand(
        cv,
        [
            xf_c(-6, -108),
            (768, 540),
            (820, 454),
            (796, 354),
            (718, 312),
            (648, 350),
            (634, 404),
        ],
        radius=7.2,
        wave_amp=5.4,
        wave_freq=6.0,
        phase=2.4,
    )

    # THE HERO NOODLE STRAND: erupts from cup, spirals gracefully over the whiffing
    # chopsticks, and curls right down just outside the corgi's glass helmet at (615, 440)
    # teasingly opposite the corgi's upward-licking pink tongue at (578, 445)!
    draw_noodle_strand(
        cv,
        [
            xf_c(-40, -104),
            (736, 560),
            (806, 474),
            (786, 374),
            (704, 332),
            (634, 376),
            (614, 438),
            (632, 482),
        ],
        radius=7.8,
        wave_amp=5.6,
        wave_freq=6.5,
        phase=0.3,
    )

    # Short lively noodle curl erupting at cup rim
    draw_noodle_strand(
        cv,
        [
            xf_c(44, -102),
            (838, 586),
            (874, 534),
            (858, 482),
        ],
        radius=6.6,
        wave_amp=4.6,
        wave_freq=3.5,
        phase=1.2,
    )

    # -----------------------------------------------------------------------
    # E. Orbiting Ramen Toppings: Soft-Boiled Egg Half, Narutomaki & Scallions!
    # -----------------------------------------------------------------------
    # 1. Soft-Boiled Ramen Egg Half (Ajitama) floating upper-right of noodle spiral
    egg_cx, egg_cy, egg_ang = 892.0, 412.0, 24.0
    xf_e = make_xform(egg_cx, egg_cy, egg_ang)
    egg_pts = build_path(
        [
            ("M", *xf_e(0, -40)),
            ("C", *xf_e(26, -38), *xf_e(36, -6), *xf_e(34, 18)),
            ("C", *xf_e(32, 38), *xf_e(-32, 38), *xf_e(-34, 18)),
            ("C", *xf_e(-36, -6), *xf_e(-26, -38), *xf_e(0, -40)),
        ]
    )
    egg_m = poly_mask(egg_pts)
    cv.fill(blur_mask(mask_offset(egg_m, 6, 9), 7, passes=2), (10, 14, 24), opacity=0.45)
    cv.fill(polyline_to_stroke(egg_pts, 3.4, closed=True), ink)
    # Soy-marinated tan outer rim + creamy white albumen
    cv.fill(egg_m, (206, 152, 98))
    egg_white = poly_mask(
        build_path(
            [
                ("M", *xf_e(0, -34)),
                ("C", *xf_e(21, -32), *xf_e(29, -4), *xf_e(28, 16)),
                ("C", *xf_e(26, 32), *xf_e(-26, 32), *xf_e(-28, 16)),
                ("C", *xf_e(-29, -4), *xf_e(-21, -32), *xf_e(0, -34)),
            ]
        )
    )
    cv.fill_linear_grad(egg_white, *xf_e(-24, -24), *xf_e(24, 28), [(0.0, (255, 253, 246)), (1.0, (236, 228, 214))], clip=egg_m)
    # Rich jammy orange-gold yolk!
    yx, yy = xf_e(0, 8)
    yolk_m = ellipse_mask(yx, yy, 18.5, 16.5, egg_ang)
    cv.fill(ellipse_mask(yx, yy, 20.2, 18.2, egg_ang), (218, 118, 24), clip=egg_m)
    cv.fill_radial_grad(
        yolk_m,
        yx - 4,
        yy - 4,
        2,
        20,
        [(0.0, (255, 198, 54)), (0.6, (242, 122, 24)), (1.0, (204, 78, 16))],
        clip=egg_m,
    )
    cv.fill(ellipse_mask(yx - 5, yy - 5, 5.2, 3.0, egg_ang - 20), (255, 248, 216), opacity=0.88, clip=egg_m)

    # 2. Scalloped Narutomaki (Fish Cake Slice with Pink Spiral) floating above noodle arch!
    naru_cx, naru_cy = 676.0, 266.0
    naru_pts: list[tuple[float, float]] = []
    teeth = 16
    for i in range(teeth * 2):
        ang = (i / (teeth * 2)) * 2.0 * math.pi
        rad = 31.0 if (i % 2 == 0) else 26.2
        # Slight elliptical tilt for 3D perspective
        lx = rad * math.cos(ang)
        ly = rad * 0.86 * math.sin(ang)
        ca_n, sa_n = math.cos(-0.25), math.sin(-0.25)
        naru_pts.append((naru_cx + lx * ca_n - ly * sa_n, naru_cy + lx * sa_n + ly * ca_n))

    naru_smooth = catmull_rom(naru_pts, samples=4, closed=True)
    naru_m = poly_mask(naru_smooth)
    cv.fill(blur_mask(mask_offset(naru_m, 5, 8), 6, passes=2), (10, 14, 24), opacity=0.45)
    cv.fill(polyline_to_stroke(naru_smooth, 3.2, closed=True), ink)
    cv.fill_linear_grad(naru_m, naru_cx - 24, naru_cy - 20, naru_cx + 24, naru_cy + 20, [(0.0, (255, 254, 252)), (1.0, (228, 232, 242))])
    # Cute pink spiral inside narutomaki!
    spiral_pts: list[tuple[float, float]] = []
    for s in range(38):
        u = s / 37.0
        th = u * 3.7 * math.pi + 0.4
        rr = 2.0 + u * 15.5
        lx = rr * math.cos(th)
        ly = rr * 0.86 * math.sin(th)
        ca_n, sa_n = math.cos(-0.25), math.sin(-0.25)
        spiral_pts.append((naru_cx + lx * ca_n - ly * sa_n, naru_cy + lx * sa_n + ly * ca_n))
    cv.fill(polyline_to_stroke(spiral_pts, 2.2, 3.2), (248, 96, 134), clip=naru_m)

    # 3. Orbiting Green Onion / Scallion Rings
    scallions = [
        (728, 386, 13.5, 9.5, -24),
        (866, 526, 14.0, 10.0, 32),
        (618, 336, 11.5, 8.2, 18),
        (662, 594, 13.0, 9.0, -15),
        (842, 318, 11.0, 7.8, -36),
        (734, 628, 10.5, 7.2, 22),
    ]
    for sx, sy, srx, sry, sang in scallions:
        draw_scallion_ring(cv, sx, sy, srx, sry, sang)

    # 4. Zero-G Floating Golden Broth Droplets (including a cheeky bead right outside the helmet snoot!)
    droplets = [
        (606, 404, 7.2),
        (618, 514, 8.8),
        (664, 452, 6.2),
        (712, 424, 10.2),
        (756, 286, 8.0),
        (838, 362, 11.5),
        (896, 488, 7.8),
        (812, 526, 9.2),
        (718, 514, 6.8),
        (766, 602, 12.0),
        (884, 594, 8.5),
        (652, 214, 5.5),
        (922, 350, 5.8),
        (602, 458, 5.6),  # tiny broth droplet floating right at the glass opposite the licking tongue!
    ]
    for dx, dy, dr in droplets:
        draw_broth_droplet(cv, dx, dy, dr)

    # Subtle warm zero-g steam wisps rising gently above the escaping ramen
    for wisp in [
        [(718, 294), (708, 264), (722, 232)],
        [(786, 330), (802, 296), (790, 262)],
    ]:
        wp = catmull_rom(wisp, samples=10)
        cv.fill(blur_mask(polyline_to_stroke(wp, 1.5, 1.5, r_mid=4.2), 3, passes=1), (255, 246, 224), opacity=0.28)


# ---------------------------------------------------------------------------
# Main Entrypoint
# ---------------------------------------------------------------------------
def render_scene() -> Canvas:
    cv = Canvas(W, H)
    draw_cabin_background(cv)
    draw_earth_window(cv)
    draw_corgi_suit_and_tether(cv)
    draw_corgi_head_and_helmet(cv)
    draw_ramen_chopsticks_and_toppings(cv)
    return cv


def main() -> None:
    out_dir = os.environ.get("OUTPUT_DIR") or "/output"
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "entry.png")
    cv = render_scene()
    write_png(out_path, cv.w, cv.h, cv.r, cv.g, cv.b)


if __name__ == "__main__":
    main()
