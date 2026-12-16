"""Generate the Book Desk design figures as fixed-geometry SVG fragments (Pattern G, CAU-2157).

Writes docs/figures/<id>.html for each figure. Every coordinate is computed here, and the script checks
its own geometry and refuses to write a figure that fails a check:

- every text fits its card, heading or gutter, measured with a conservative per-character width table
  (per character the widest of Nunito, system-ui, Helvetica and Arial, plus five percent; 0.62 em per
  character for monospace), and no text is smaller than 11px;
- no two cards overlap, every card sits inside its group or lane, groups nest or stay apart;
- every edge is orthogonal, never enters a card or crosses a heading, starts on a card or group edge or
  on another edge (a junction, drawn with a dot) and ends with its chevron on a card or group edge;
- parallel edges stay 12px apart and edges cross only at right angles, clear of any corner;
- labels stay inside the canvas and clear of cards, edges, headings and each other.

Standard library only, no browser, deterministic: a second run rewrites byte-identical files.

Usage: python3 .claude/skills/draw-figures/scripts/gen_figures.py [<figure id> ...]
"""

from __future__ import annotations

import html
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT_DIR = ROOT / "docs" / "figures"
WIDTH = 1040

TEXT, SEC, TER = "#1a1a1a", "#6b6b6b", "#9a9a9a"
SURF, BG, BORDER = "#ffffff", "#f6f5f3", "#e0dfdd"
# state: fill, stroke, stroke width, dash pattern, legend text
STATES = {
    "auto": ("#f0f5f2", "#4e7566", "1", "", "Automated: built and running on main"),
    "proposed": ("#f0f4fb", "#506fa0", "1.5", "6 4", "Proposed: planned, Linear key named"),
    "manual": ("#faf6f0", "#8a7556", "2", "0.1 4", "Manual: done by a person"),
}
SANS = "Nunito, system-ui, sans-serif"
MONO = "Fira Code, ui-monospace, Menlo, Consolas, monospace"

# ---------------------------------------------------------------------------------------------------
# Text measurement: advance widths in thousandths of an em, the widest of Nunito, system-ui, Helvetica
# and Arial per character (measured once in Chrome, 2026-10-19), for weights 400, 500 and 600.
# ---------------------------------------------------------------------------------------------------
_CHARS = " !\"#$%&'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~"
_CHARS += "\u00b7\u2013\u2014\u2019\u2026\u2192\u2264"
_TABLE = {
    400: (
        "278 278 403 604 604 930 693 254 333 333 450 604 278 429 278 283 606 600 600 600 604 600 617 600 600 "
        "617 278 278 604 604 604 556 1015 729 676 722 742 667 611 778 761 278 500 667 556 855 740 778 667 778 "
        "722 667 611 728 689 1101 667 667 617 322 283 322 604 556 500 556 583 501 583 556 333 586 568 232 236 "
        "500 296 856 568 556 583 583 358 500 350 561 515 841 525 514 500 352 265 352 604 333 556 1000 228 "
        "1000 1000 604"
    ),
    500: (
        "278 283 421 616 619 933 701 259 342 342 451 619 278 433 278 290 623 600 600 604 619 600 629 600 616 "
        "629 278 278 619 619 619 556 1015 733 679 722 747 667 611 778 764 278 516 667 556 858 741 778 667 778 "
        "722 667 611 731 694 1104 667 667 622 342 290 342 619 556 500 556 587 516 587 556 340 590 572 237 241 "
        "508 301 861 572 560 587 587 365 500 358 565 518 844 530 517 500 361 270 361 619 333 556 1000 233 "
        "1000 1000 619"
    ),
    600: (
        "278 333 474 627 633 937 722 265 362 362 452 633 278 437 278 297 639 600 600 617 633 612 641 600 632 "
        "641 333 333 633 633 633 611 975 736 722 722 751 667 611 778 767 278 556 722 611 861 743 778 667 778 "
        "722 667 611 733 700 1107 668 667 626 362 297 362 633 560 500 556 611 556 611 556 347 611 611 278 278 "
        "556 306 889 611 611 611 611 389 556 365 611 556 846 556 556 500 389 280 389 633 333 560 1000 278 "
        "1000 1000 633"
    ),
}


def _advances(row: str) -> dict[str, float]:
    vals = row.split()
    if len(vals) != len(_CHARS):
        raise SystemExit("width table and character list differ in length")
    return {ch: int(vals[i]) / 1000 for i, ch in enumerate(_CHARS)}


_ADV = {wt: _advances(row) for wt, row in _TABLE.items()}
SAFETY = 1.05
MONO_EM = 0.62

# style: font size, weight, monospace, fill
STYLE = {
    "title": (12, 600, False, TEXT),
    "mtitle": (12, 500, True, TEXT),
    "detail": (11, 400, False, SEC),
    "mono": (11, 400, True, SEC),
    "label": (11, 400, False, SEC),
    "mlabel": (11, 400, True, SEC),
    "head": (12, 600, False, TEXT),
    "sub": (11, 400, False, SEC),
    "msub": (11, 400, True, SEC),
    "plat": (11, 500, False, SEC),
    "legend": (11, 400, False, SEC),
}


class RefusedError(Exception):
    """A layout that cannot be drawn faithfully; the figure is not written."""


def text_width(text: str, style: str) -> float:
    size, weight, mono, _ = STYLE[style]
    if mono:
        return len(text) * MONO_EM * size
    adv = _ADV[weight]
    return sum(adv.get(ch, 1.0) for ch in text) * size * SAFETY


def styled(s: str, sans: str, mono: str) -> tuple[str, str]:
    """A line wrapped in backticks is set in the monospace style."""
    if len(s) > 1 and s.startswith("`") and s.endswith("`"):
        s, style = s[1:-1], mono
    else:
        style = sans
    if "`" in s:
        raise RefusedError(f"a backtick inside a line would print: {s!r}; set the whole line in backticks")
    return s, style


def wrap(text: str, style: str, maxw: float) -> list[str]:
    words = text.split(" ")
    lines: list[str] = []
    cur = ""
    for word in words:
        trial = f"{cur} {word}" if cur else word
        if text_width(trial, style) <= maxw:
            cur = trial
            continue
        if not cur:
            raise RefusedError(f"word does not fit: {word!r} needs {text_width(word, style):.0f}px of {maxw:.0f}")
        lines.append(cur)
        cur = word
        if text_width(cur, style) > maxw:
            raise RefusedError(f"word does not fit: {word!r} needs {text_width(word, style):.0f}px of {maxw:.0f}")
    lines.append(cur)
    return lines


def tbox(x: float, y: float, s: str, style: str, anchor: str) -> tuple[float, float, float, float]:
    w = text_width(s, style)
    size = STYLE[style][0]
    x0 = x if anchor == "start" else x - w / 2 if anchor == "middle" else x - w
    return (x0, y - 0.8 * size, x0 + w, y + 0.25 * size)


def fmt(v: float) -> str:
    r = round(v, 2)
    return str(int(r)) if r == int(r) else f"{r:g}"


Rect = tuple[float, float, float, float]
Point = tuple[float, float]


def intersects(a: Rect, b: Rect, margin: float = 0.0) -> bool:
    return not (a[2] <= b[0] - margin or b[2] <= a[0] - margin or a[3] <= b[1] - margin or b[3] <= a[1] - margin)


def contains(outer: Rect, inner: Rect) -> bool:
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def close(a: float, b: float) -> bool:
    return abs(a - b) < 1e-6


# ---------------------------------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------------------------------
@dataclass
class Text:
    dx: float
    dy: float
    s: str
    style: str
    anchor: str = "start"


@dataclass
class Box:
    id: str
    kind: str  # card | group | lane
    x: float
    y: float
    w: float
    h: float
    state: str = "auto"
    texts: list[Text] = field(default_factory=list)
    icons: list[tuple[float, float, float, str]] = field(default_factory=list)
    parent: Box | None = None
    head: float = 0.0
    col: str | None = None

    @property
    def r(self) -> float:
        return self.x + self.w

    @property
    def b(self) -> float:
        return self.y + self.h

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    def rect(self) -> Rect:
        return (self.x, self.y, self.r, self.b)

    def content(self) -> Rect:
        return (self.x + 8, self.y + self.head, self.r - 8, self.b - 8)

    def depth(self) -> int:
        d, p = 0, self.parent
        while p is not None:
            d, p = d + 1, p.parent
        return d

    def ancestors(self) -> list[Box]:
        out, p = [], self.parent
        while p is not None:
            out.append(p)
            p = p.parent
        return out


@dataclass
class Edge:
    id: str
    pts: list[Point]
    state: str = "auto"
    arrow: bool = True

    def segs(self) -> list[tuple[Point, Point]]:
        return [(self.pts[i], self.pts[i + 1]) for i in range(len(self.pts) - 1)]


@dataclass
class Label:
    x: float
    y: float
    s: str
    style: str = "label"
    anchor: str = "middle"

    def box(self) -> Rect:
        return tbox(self.x, self.y, self.s, self.style, self.anchor)


PAD = 10  # card inner padding, left and right


class Fig:
    def __init__(self, fid: str, claim: str) -> None:
        self.fid = fid
        self.claim = claim
        self.boxes: list[Box] = []
        self.edges: list[Edge] = []
        self.labels: list[Label] = []
        self.errs: list[str] = []
        self.height = 0.0
        self.crossings = 0
        self.legend_y = 0.0

    # ---- construction --------------------------------------------------------------------------
    def card(
        self,
        cid: str,
        x: float,
        y: float,
        w: float,
        title: str,
        details: Iterable[str] = (),
        state: str = "auto",
        platform: tuple[str, str] | None = None,
        parent: Box | None = None,
        min_h: float = 0,
        col: str | None = None,
    ) -> Box:
        inner = w - 2 * PAD
        texts: list[Text] = []
        icons: list[tuple[float, float, float, str]] = []
        yy = 10.0
        t, st = styled(title, "title", "mtitle")
        for line in wrap(t, st, inner):
            texts.append(Text(PAD, yy + 12, line, st))
            yy += 16
        details = list(details)
        if details:
            yy += 2
        for d in details:
            t, st = styled(d, "detail", "mono")
            for line in wrap(t, st, inner):
                texts.append(Text(PAD, yy + 11, line, st))
                yy += 14
        if platform:
            sym, name = platform
            yy += 6
            icons.append((PAD, yy, 18, sym))
            if PAD + 24 + text_width(name, "plat") > w - PAD:
                raise RefusedError(f"platform name does not fit {cid}: {name}")
            texts.append(Text(PAD + 24, yy + 13, name, "plat"))
            yy += 22
        yy += 9
        box = Box(cid, "card", x, y, w, max(yy, min_h), state, texts, icons, parent, col=col)
        self.boxes.append(box)
        return box

    def group(
        self,
        gid: str,
        x: float,
        y: float,
        w: float,
        title: str,
        subs: Iterable[str] = (),
        icon: str | None = None,
        parent: Box | None = None,
        kind: str = "group",
    ) -> Box:
        texts: list[Text] = []
        icons: list[tuple[float, float, float, str]] = []
        tx = 12.0
        if icon:
            icons.append((12, 8, 20, icon))
            tx = 38
        texts.append(Text(tx, 23, title, "head"))
        yy = 23.0
        for s in subs:
            t, st = styled(s, "sub", "msub")
            yy += 15
            texts.append(Text(12, yy, t, st))
        box = Box(gid, kind, x, y, w, 0, "auto", texts, icons, parent, head=yy + 12)
        self.boxes.append(box)
        return box

    def fit(self, g: Box, pad: float = 12, min_bottom: float = 0) -> None:
        kids = [b for b in self.boxes if b.parent is g]
        bottom = max([k.b for k in kids] + [g.y + g.head + 8, min_bottom - pad])
        g.h = bottom + pad - g.y

    def edge(self, eid: str, pts: list[Point], state: str = "auto", arrow: bool = True) -> Edge:
        e = Edge(eid, pts, state, arrow)
        self.edges.append(e)
        return e

    def label(self, x: float, y: float, s: str, anchor: str = "middle", style: str = "label") -> Label:
        lb = Label(x, y, s, style, anchor)
        self.labels.append(lb)
        return lb

    def hlabel(self, p: Point, q: Point, s: str, below: bool = False, style: str = "label") -> Label:
        """Centre a label over (or under) the horizontal segment p->q, clear of the chevron at q."""
        if not close(p[1], q[1]):
            raise RefusedError(f"hlabel on a non-horizontal segment: {s}")
        lo, hi = (p[0] + 4, q[0] - 12) if q[0] > p[0] else (q[0] + 12, p[0] - 4)
        need = text_width(s, style)
        if need > hi - lo:
            raise RefusedError(f"label longer than its edge: {s!r} needs {need:.0f}px of {hi - lo:.0f}")
        y = p[1] + 14 if below else p[1] - 6
        # slide off any group or lane border that the centred label would straddle
        borders = [
            x for b in self.boxes if b.kind == "lane" or (b.kind == "group" and b.y < y < b.b) for x in (b.x, b.r)
        ]
        centre = (lo + hi) / 2
        steps = int((hi - lo - need) // 2) + 1
        spots = sorted((lo + need / 2 + 2 * i for i in range(steps)), key=lambda c: (abs(c - centre), c))
        for c in spots:
            if not any(c - need / 2 - 4 < x < c + need / 2 + 4 for x in borders):
                return self.label(c, y, s, "middle", style)
        raise RefusedError(f"label {s!r} cannot sit clear of a border on its edge")

    def vlabel(self, x: float, y0: float, y1: float, s: str, left: bool = False, style: str = "label") -> Label:
        """Set a label beside the vertical segment at x, centred between y0 and y1."""
        y = (y0 + y1) / 2 + 4
        return self.label(x - 7 if left else x + 7, y, s, "end" if left else "start", style)

    # ---- checks --------------------------------------------------------------------------------
    def heading_boxes(self) -> list[tuple[Rect, str]]:
        out = []
        for b in self.boxes:
            if b.kind == "card":
                continue
            for t in b.texts:
                out.append((tbox(b.x + t.dx, b.y + t.dy, t.s, t.style, t.anchor), f"{b.id} heading"))
            for ix, iy, sz, _ in b.icons:
                out.append(((b.x + ix, b.y + iy, b.x + ix + sz, b.y + iy + sz), f"{b.id} icon"))
        return out

    def check(self) -> list[str]:
        errs = list(self.errs)
        cards = [b for b in self.boxes if b.kind == "card"]
        groups = [b for b in self.boxes if b.kind != "card"]
        # canvas, overlap, nesting
        for b in self.boxes:
            if b.x < 0 or b.y < 0 or b.r > WIDTH or b.b > self.height:
                errs.append(f"{b.id} outside the canvas")
        for i, a in enumerate(cards):
            for c in cards[i + 1 :]:
                if intersects(a.rect(), c.rect(), 4):
                    errs.append(f"cards overlap or touch: {a.id} {c.id}")
                if a.col and a.col == c.col and (a.x != c.x or a.w != c.w):
                    errs.append(f"column mismatch: {a.id} {c.id}")
        for b in self.boxes:
            anc = b.ancestors()
            for g in groups:
                if g is b:
                    continue
                if g in anc:
                    if not contains(g.content(), b.rect()):
                        errs.append(f"{b.id} not inside {g.id}")
                elif b in g.ancestors():
                    continue
                elif intersects(g.rect(), b.rect()):
                    errs.append(f"{b.id} overlaps {g.id}")
        # text fit
        for b in self.boxes:
            for t in b.texts:
                if STYLE[t.style][0] < 11:
                    errs.append(f"text below 11px: {t.s}")
                tb = tbox(b.x + t.dx, b.y + t.dy, t.s, t.style, t.anchor)
                if tb[0] < b.x + 8 or tb[2] > b.r - 8 or tb[1] < b.y or tb[3] > b.b:
                    errs.append(f"text does not fit {b.id}: {t.s!r}")
        heads = self.heading_boxes()
        # edges
        segs: list[tuple[Point, Point, Edge]] = []
        for e in self.edges:
            if len(e.pts) < 2:
                errs.append(f"edge {e.id} has fewer than two points")
                continue
            for p, q in e.segs():
                if not (close(p[0], q[0]) or close(p[1], q[1])):
                    errs.append(f"edge {e.id} has a diagonal segment {p}->{q}")
                if close(p[0], q[0]) and close(p[1], q[1]):
                    errs.append(f"edge {e.id} has a zero-length segment at {p}")
                segs.append((p, q, e))
                sb = (min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1]))
                for c in cards:
                    x1, y1, x2, y2 = c.rect()
                    if sb[0] < x2 and sb[2] > x1 and sb[1] < y2 and sb[3] > y1:
                        errs.append(f"edge {e.id} enters {c.id}: {p}->{q}")
                    # running along a border
                    if close(p[0], q[0]) and (close(p[0], x1) or close(p[0], x2)) and sb[1] < y2 and sb[3] > y1:
                        errs.append(f"edge {e.id} runs along {c.id}")
                    if close(p[1], q[1]) and (close(p[1], y1) or close(p[1], y2)) and sb[0] < x2 and sb[2] > x1:
                        errs.append(f"edge {e.id} runs along {c.id}")
                for hb, what in heads:
                    if intersects(sb, hb, 2):
                        errs.append(f"edge {e.id} crosses {what}")
            if e.arrow:
                (ax, ay), (bx, by) = e.pts[-2], e.pts[-1]
                if abs(ax - bx) + abs(ay - by) < 14:
                    errs.append(f"edge {e.id}: last run too short for its chevron")
        for e in self.edges:
            for end, nxt, is_end in ((e.pts[0], e.pts[1], False), (e.pts[-1], e.pts[-2], True)):
                host = self.anchor_of(end, nxt)
                if host == "corner":
                    errs.append(f"edge {e.id} meets a box too close to a corner at {end}")
                elif host is None:
                    if is_end and e.arrow:
                        errs.append(f"edge {e.id}: chevron not on a card edge at {end}")
                    elif not self.on_other_edge(end, e):
                        errs.append(f"edge {e.id}: loose end at {end}")
        crossings = 0
        for i, (p, q, e) in enumerate(segs):
            for r, s, f in segs[i + 1 :]:
                if e is f:
                    continue
                for ax in (0, 1):
                    o = 1 - ax
                    if close(p[ax], q[ax]) and close(r[ax], s[ax]):
                        ov = min(max(p[o], q[o]), max(r[o], s[o])) - max(min(p[o], q[o]), min(r[o], s[o]))
                        if ov > 0 and abs(p[ax] - r[ax]) < 12:
                            errs.append(f"parallel edges closer than 12px: {e.id} {f.id}")
                for a1, a2, b1, b2 in ((p, q, r, s), (r, s, p, q)):
                    if close(a1[0], a2[0]) and close(b1[1], b2[1]):
                        cxp, cyp = a1[0], b1[1]
                        inside_b = min(b1[0], b2[0]) < cxp < max(b1[0], b2[0])
                        inside_a = min(a1[1], a2[1]) < cyp < max(a1[1], a2[1])
                        if inside_a and inside_b:
                            crossings += 1
                            for v in e.pts + f.pts:
                                if abs(v[0] - cxp) + abs(v[1] - cyp) < 8:
                                    errs.append(f"edges {e.id} {f.id} cross next to a corner at {(cxp, cyp)}")
                                    break
        self.crossings = crossings
        # labels
        lboxes = [(lb.box(), lb) for lb in self.labels]
        for i, (bx, lb) in enumerate(lboxes):
            if STYLE[lb.style][0] < 11:
                errs.append(f"label below 11px: {lb.s}")
            if bx[0] < 2 or bx[2] > WIDTH - 2 or bx[1] < 2 or bx[3] > self.height - 2:
                errs.append(f"label outside the canvas: {lb.s!r}")
            for c in cards:
                if intersects(bx, c.rect(), 2):
                    errs.append(f"label {lb.s!r} touches card {c.id}")
            for hb, what in heads:
                if intersects(bx, hb, 2):
                    errs.append(f"label {lb.s!r} touches {what}")
            for p, q, e in segs:
                sb = (min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1]))
                if intersects(bx, sb, 2):
                    errs.append(f"label {lb.s!r} touches edge {e.id}")
            for g in groups:
                gx1, gy1, gx2, gy2 = g.rect()
                straddles_x = bx[0] < gx1 < bx[2] or bx[0] < gx2 < bx[2]
                straddles_y = bx[1] < gy1 < bx[3] or bx[1] < gy2 < bx[3]
                if (straddles_x and bx[3] > gy1 and bx[1] < gy2) or (straddles_y and bx[2] > gx1 and bx[0] < gx2):
                    errs.append(f"label {lb.s!r} sits on the border of {g.id}")
            for bx2, lb2 in lboxes[i + 1 :]:
                if intersects(bx, bx2, 2):
                    errs.append(f"labels overlap: {lb.s!r} {lb2.s!r}")
        return errs

    def anchor_of(self, pt: Point, nxt: Point) -> Box | str | None:
        """The box whose edge pt sits on, with the next point outside that box; 'corner' near a corner."""
        x, y = pt
        for b in self.boxes:
            if b.kind == "lane":
                continue
            on_v = (close(x, b.x) and nxt[0] < b.x) or (close(x, b.r) and nxt[0] > b.r)
            on_h = (close(y, b.y) and nxt[1] < b.y) or (close(y, b.b) and nxt[1] > b.b)
            if on_v and b.y <= y <= b.b:
                return b if b.y + 10 <= y <= b.b - 10 else "corner"
            if on_h and b.x <= x <= b.r:
                return b if b.x + 10 <= x <= b.r - 10 else "corner"
        return None

    def on_other_edge(self, pt: Point, me: Edge) -> bool:
        for e in self.edges:
            if e is me:
                continue
            for p, q in e.segs():
                if (
                    min(p[0], q[0]) - 1e-6 <= pt[0] <= max(p[0], q[0]) + 1e-6
                    and min(p[1], q[1]) - 1e-6 <= pt[1] <= max(p[1], q[1]) + 1e-6
                ):
                    return True
        return False

    # ---- output --------------------------------------------------------------------------------
    def finish(self) -> None:
        bottom = max([b.b for b in self.boxes] + [lb.box()[3] for lb in self.labels])
        self.legend_y = bottom + 24
        self.height = self.legend_y + 12

    def states_used(self) -> list[str]:
        used = {b.state for b in self.boxes if b.kind == "card"} | {e.state for e in self.edges}
        return [s for s in STATES if s in used]

    def fill_at(self, x: float, y: float) -> str:
        best: Box | None = None
        for g in self.boxes:
            if g.kind != "card" and g.x <= x <= g.r and g.y <= y <= g.b and (best is None or g.depth() > best.depth()):
                best = g
        return SURF if best is None else self.group_fill(best)

    @staticmethod
    def group_fill(g: Box) -> str:
        return BG if g.depth() % 2 == 0 else SURF

    def render(self) -> str:
        p = self.fid
        h = fmt(self.height)
        o = [
            f'<div class="dg dg-{p}">',
            f"<style>.dg-{p}{{margin:0}}.dg-{p} svg.{p}-svg{{display:block;width:100%;max-width:{WIDTH}px;"
            f"height:auto}}.dg-{p} .{p}-label{{paint-order:stroke}}"
            f'.dg-{p} .{p}-mono{{font-variant-ligatures:none;font-feature-settings:"calt" 0,"liga" 0}}</style>',
            f'<svg class="diagram {p}-svg" viewBox="0 0 {WIDTH} {h}" role="img" aria-label="{html.escape(self.claim)}"'
            f' font-family="{SANS}" xmlns="http://www.w3.org/2000/svg">',
            f'<defs><marker id="{p}-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="9" markerHeight="9"'
            f' markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M1 1 L9 5 L1 9" fill="none"'
            f' stroke="{SEC}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></marker></defs>',
        ]
        for g in sorted((b for b in self.boxes if b.kind != "card"), key=lambda b: b.depth()):
            o.extend(self.render_group(g))
        for e in self.edges:
            o.append(self.render_edge(e))
        dots: list[Point] = []
        for e in self.edges:
            for end, nxt in ((e.pts[0], e.pts[1]), (e.pts[-1], e.pts[-2])):
                if self.anchor_of(end, nxt) is None and end not in dots:
                    dots.append(end)
        for x, y in dots:
            o.append(f'<circle class="{p}-dot" cx="{fmt(x)}" cy="{fmt(y)}" r="2.5" fill="{SEC}"/>')
        for b in self.boxes:
            if b.kind == "card":
                o.extend(self.render_card(b))
        for lb in self.labels:
            o.append(self.render_text(lb.x, lb.y, lb.s, lb.style, lb.anchor, f"{p}-label", self.fill_at(lb.x, lb.y)))
        o.extend(self.render_legend())
        o.append("</svg>")
        o.append("</div>")
        return "\n".join(o) + "\n"

    def render_text(
        self, x: float, y: float, s: str, style: str, anchor: str, cls: str, halo: str | None = None
    ) -> str:
        size, weight, mono, fill = STYLE[style]
        if mono:
            cls += f" {self.fid}-mono"
        attrs = f'class="{cls}" x="{fmt(x)}" y="{fmt(y)}" font-size="{size}" font-weight="{weight}" fill="{fill}"'
        if anchor != "start":
            attrs += f' text-anchor="{anchor}"'
        if mono:
            attrs += f' font-family="{MONO}"'
        if halo:
            attrs += f' stroke="{halo}" stroke-width="4" stroke-linejoin="round" paint-order="stroke"'
        return f"<text {attrs}>{html.escape(s)}</text>"

    def render_group(self, g: Box) -> list[str]:
        p = self.fid
        if g.kind == "lane":
            stroke, dash, fill = BORDER, "", BG
        else:
            stroke, dash, fill = TER, ' stroke-dasharray="5 4"', self.group_fill(g)
        o = [
            f'<g class="{p}-{g.kind}">',
            f'<rect x="{fmt(g.x)}" y="{fmt(g.y)}" width="{fmt(g.w)}" height="{fmt(g.h)}" rx="12" fill="{fill}"'
            f' stroke="{stroke}" stroke-width="1"{dash}/>',
        ]
        for ix, iy, sz, sym in g.icons:
            o.append(f'<use href="#{sym}" x="{fmt(g.x + ix)}" y="{fmt(g.y + iy)}" width="{sz}" height="{sz}"/>')
        for t in g.texts:
            o.append(self.render_text(g.x + t.dx, g.y + t.dy, t.s, t.style, t.anchor, f"{p}-heading"))
        if g.kind == "lane":
            yl = fmt(g.y + g.head - 4)
            o.append(f'<line x1="{fmt(g.x + 10)}" y1="{yl}" x2="{fmt(g.r - 10)}" y2="{yl}" stroke="{BORDER}"/>')
        o.append("</g>")
        return o

    def render_card(self, b: Box) -> list[str]:
        p = self.fid
        fill, stroke, sw, dash, _ = STATES[b.state]
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        cap = ' stroke-linecap="round"' if b.state == "manual" else ""
        o = [
            f'<g class="{p}-card {p}-{b.state}">',
            f'<rect x="{fmt(b.x)}" y="{fmt(b.y)}" width="{fmt(b.w)}" height="{fmt(b.h)}" rx="8" fill="{fill}"'
            f' stroke="{stroke}" stroke-width="{sw}"{dash_attr}{cap}/>',
        ]
        for ix, iy, sz, sym in b.icons:
            o.append(f'<use href="#{sym}" x="{fmt(b.x + ix)}" y="{fmt(b.y + iy)}" width="{sz}" height="{sz}"/>')
        for t in b.texts:
            o.append(self.render_text(b.x + t.dx, b.y + t.dy, t.s, t.style, t.anchor, f"{p}-text"))
        o.append("</g>")
        return o

    def render_edge(self, e: Edge) -> str:
        d = "M" + " L".join(f"{fmt(x)} {fmt(y)}" for x, y in e.pts)
        dash = {"auto": "", "proposed": ' stroke-dasharray="6 4"', "manual": ' stroke-dasharray="0.1 4"'}[e.state]
        cap = ' stroke-linecap="round"' if e.state == "manual" else ""
        width = "2" if e.state == "manual" else "1.5"
        marker = f' marker-end="url(#{self.fid}-arrow)"' if e.arrow else ""
        return (
            f'<path class="{self.fid}-edge" d="{d}" fill="none" stroke="{SEC}" stroke-width="{width}"'
            f' stroke-linejoin="round"{dash}{cap}{marker}/>'
        )

    def render_legend(self) -> list[str]:
        p = self.fid
        o = [f'<g class="{p}-legend">']
        x = 8.0
        y = self.legend_y
        for s in self.states_used():
            fill, stroke, sw, dash, text = STATES[s]
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            cap = ' stroke-linecap="round"' if s == "manual" else ""
            o.append(
                f'<rect x="{fmt(x)}" y="{fmt(y - 10)}" width="24" height="13" rx="4" fill="{fill}"'
                f' stroke="{stroke}" stroke-width="{sw}"{dash_attr}{cap}/>'
            )
            o.append(self.render_text(x + 31, y, text, "legend", "start", f"{p}-legend-text"))
            x += 31 + text_width(text, "legend") + 26
        if x > WIDTH:
            raise RefusedError("legend wider than the canvas")
        o.append("</g>")
        return o


# ---------------------------------------------------------------------------------------------------
# Helpers shared by the figures
# ---------------------------------------------------------------------------------------------------
def vdown(src: Box, dst: Box, x: float | None = None) -> list[Point]:
    """Straight down from src's bottom to dst's top at x (default: src's centre)."""
    x = src.cx if x is None else x
    return [(x, src.b), (x, dst.y)]


def ldown(src: Box, dst: Box, x: float | None = None) -> list[Point]:
    """Down from src's bottom at x, then across into dst's near side at dst's middle."""
    x = src.cx if x is None else x
    end_x = dst.x if dst.x > x else dst.r
    return [(x, src.b), (x, dst.cy), (end_x, dst.cy)]


def lanes(fig: Fig, top: float, specs: list[tuple[str, list[str], float]], gap: float = 6) -> list[Box]:
    """Swimlanes across the canvas; widths are weights, scaled to fill the canvas between 8px margins."""
    total = WIDTH - 16 - gap * (len(specs) - 1)
    scale = total / sum(w for _, _, w in specs)
    out, x = [], 8.0
    for i, (title, subs, w) in enumerate(specs):
        lw = round(w * scale)
        if i == len(specs) - 1:
            lw = WIDTH - 8 - x
        out.append(fig.group(f"lane-{i}", x, top, lw, title, subs, kind="lane"))
        x += lw + gap
    head = max(lane.head for lane in out)
    for lane in out:
        lane.head = head
    return out


def lane_card(
    fig: Fig,
    lane: Box,
    cid: str,
    y: float,
    title: str,
    details: Iterable[str] = (),
    state: str = "auto",
    inset: tuple[float, float] = (10, 10),
    min_h: float = 0,
) -> Box:
    return fig.card(
        cid, lane.x + inset[0], y, lane.w - inset[0] - inset[1], title, details, state, parent=lane, min_h=min_h
    )


def rdown(src: Box, dst: Box, y: float | None = None) -> list[Point]:
    """Across from src's side at y (default: src's middle) to above dst's centre, then down into dst's top."""
    y = src.cy if y is None else y
    start_x = src.r if dst.cx > src.r else src.x
    return [(start_x, y), (dst.cx, y), (dst.cx, dst.y)]


class Flow:
    """Places a sequence of steps in swimlanes, each below the last card of its lane, and links them."""

    def __init__(self, fig: Fig, top: float) -> None:
        self.fig = fig
        self.top = top
        self.last: dict[str, float] = {}

    def place(
        self,
        lane: Box,
        cid: str,
        y_min: float,
        title: str,
        details: Iterable[str] = (),
        state: str = "auto",
        inset: tuple[float, float] = (10, 10),
        gap: float = 16,
    ) -> Box:
        y = max(y_min, self.last[lane.id] + gap if lane.id in self.last else self.top)
        card = lane_card(self.fig, lane, cid, y, title, details, state, inset)
        self.last[lane.id] = card.b
        return card

    def after(
        self,
        src: Box,
        lane: Box,
        cid: str,
        title: str,
        details: Iterable[str] = (),
        state: str = "auto",
        verb: str = "",
        dy: float = 0,
    ) -> Box:
        """The next step: straight down in the same lane, else across from src's side and down into it."""
        if src.parent is lane:
            dst = self.place(lane, cid, src.b + 30, title, details, state)
            self.fig.edge(f"{src.id}-{cid}", vdown(src, dst), state)
            if verb:
                self.fig.vlabel(src.cx, src.b, dst.y, verb)
            return dst
        y = src.cy + dy
        dst = self.place(lane, cid, y + 24, title, details, state)
        pts = rdown(src, dst, y)
        self.fig.edge(f"{src.id}-{cid}", pts, state)
        if verb:
            self.fig.hlabel(pts[0], pts[1], verb)
        return dst


def fit_lanes(fig: Fig, ls: list[Box]) -> None:
    bottom = max(b.b for b in fig.boxes if b.parent in ls) + 14
    for lane in ls:
        lane.h = bottom - lane.y


# ---------------------------------------------------------------------------------------------------
# Figure 1: system overview
# ---------------------------------------------------------------------------------------------------
def system_overview() -> Fig:
    fig = Fig(
        "system-overview",
        "Dev is the laptop and acc the only Databricks target: one FastAPI app per bank serves the React client "
        "and the API, reads the bank's Delta tables through the serverless warehouse as the signed-in user, and "
        "keeps its state in the Lakebase project through one state seam (CAU-2161), in DuckDB on the laptop.",
    )
    gap = 40
    # left column: laptop (dev) over the outside services
    lap = fig.group("laptop", 8, 8, 312, "Laptop: dev")
    y1 = lap.y + lap.head + 4
    vnn = fig.card("vite-cauchy", 20, y1, 288, "Vite: cauchy client", ["React, port 5176"], parent=lap)
    api = fig.card(
        "fastapi",
        20,
        vnn.b + gap,
        288,
        "FastAPI bookdesk, port 8000",
        ["one API, every bank by header", "Anthropic key from .env"],
        platform=("icon-python", "Python"),
        parent=lap,
    )
    ddb = fig.card("duck-data", 20, api.b + gap, 138, "Bank data", ["`data/out/`", "`<bank>.duckdb`"], parent=lap)
    dst = fig.card("duck-state", 170, api.b + gap, 138, "App state", ["`data/out/`", "`app-state.duckdb`"], parent=lap)
    fig.fit(lap)

    out = fig.group("outside", 8, lap.b + 16, 312, "Outside")
    ant = fig.card("anthropic", 20, out.y + out.head + 4, 200, "Anthropic API", ["Claude"], parent=out, min_h=72)
    ghx = fig.card(
        "gh-deploy",
        20,
        ant.b + 24,
        200,
        "deploy.yml",
        ["signs in by GitHub OIDC as", "`sp-deploy-aibi-demo`", "CAU-2179"],
        "proposed",
        ("icon-githubactions", "GitHub Actions"),
        parent=out,
    )
    gra = fig.card(
        "graph",
        20,
        ghx.b + 24,
        200,
        "Microsoft Graph sendMail",
        ["as noreply@cauchy.io"],
        "proposed",
        ("icon-m365", "Microsoft 365"),
        parent=out,
    )
    fig.fit(out)

    # right: the acc workspace
    acc = fig.group(
        "acc",
        372,
        8,
        660,
        "Databricks acc: cauchy-dev1",
        ["adb-971256932836835.15, Azure East US"],
        icon="icon-databricks",
    )
    top = acc.y + acc.head + 4
    apps = fig.group("apps", 384, top, 244, "Databricks Apps", ["one per bank, own app principal"], parent=acc)
    fig.card("app-cauchy", 396, apps.y + apps.head, 220, "`book-desk-cauchy`", ["FastAPI + cauchy client"], parent=apps)
    fig.fit(apps)
    wh = fig.card("warehouse", 788, 0, 220, "Serverless SQL warehouse", ["`_XXS_SQL_WAREHOUSE`"], parent=acc)
    wh.y = apps.y + 30
    uc = fig.group("uc", 776, wh.b + 36, 244, "Unity Catalog", ["`book_desk_cauchy`"], parent=acc)
    sch = fig.card("schema-bank", 788, uc.y + uc.head, 220, "schema <bank>", ["13 Delta tables, 3 views"], parent=uc)
    sec = fig.card("schema-secrets", 788, sch.b + 10, 220, "schema secrets", ["`anthropic_api_key`"], parent=uc)
    mail = fig.card(
        "mailsender",
        788,
        sec.b + 10,
        220,
        "Service credential mailsender",
        ["CauchyIO/databricks PR #9 merged;", "the mail principal pending"],
        "proposed",
        parent=uc,
    )
    fig.fit(uc)
    lkb = fig.card(
        "lakebase",
        384,
        apps.b + gap,
        244,
        "Lakebase",
        ["`book-desk`", "scales to zero, a database per bank:", "findings, dashboards, schedules, chat"],
        parent=acc,
    )
    jobs = fig.group("jobs", 384, lkb.b + 24, 244, "Lakeflow jobs", parent=acc)
    j1 = fig.card(
        "job-okr",
        396,
        jobs.y + jobs.head,
        220,
        "OKR email",
        ["built (CAU-2155), not deployed:", "waits for the mail principal"],
        "proposed",
        parent=jobs,
    )
    j2 = fig.card("job-refresh", 396, j1.b + 10, 220, "Dashboard refresh", ["CAU-2164"], "proposed", parent=jobs)
    j3 = fig.card(
        "job-smoke", 396, j2.b + 10, 220, "Mail smoke job", ["waits for the mail principal"], "proposed", parent=jobs
    )
    fig.fit(jobs)
    yb = max(jobs.b, uc.b) + 16
    fig.fit(acc, min_bottom=yb + 18)

    # laptop edges
    for v in (vnn,):
        fig.edge(f"{v.id}-api", vdown(v, api))
        fig.vlabel(v.cx, v.b, api.y, "calls")
    fig.edge("api-data", vdown(api, ddb, ddb.cx))
    fig.vlabel(ddb.cx, api.b, ddb.y, "reads")
    fig.edge("api-state", vdown(api, dst, dst.cx))
    fig.vlabel(dst.cx, api.b, dst.y, "writes")
    c1, c2, c3 = 332, 344, 356
    ya = ant.y + 18
    fig.edge("api-anthropic", [(api.r, api.cy), (c1, api.cy), (c1, ya), (ant.r, ya)])
    fig.hlabel((c1, ya), (ant.r, ya), "calls Claude")
    # acc edges
    ay1, ay2 = apps.y + 14, apps.y + 50
    yb2 = ant.b - 18
    fig.edge("apps-anthropic", [(apps.x, ay1), (c2, ay1), (c2, yb2), (ant.r, yb2)])
    fig.hlabel((c2, yb2), (ant.r, yb2), "calls Claude")
    fig.edge("deploy-apps", [(ghx.r, ghx.cy), (c3, ghx.cy), (c3, ay2), (apps.x, ay2)], "proposed")
    fig.hlabel((ghx.r, ghx.cy), (c3, ghx.cy), "deploys")
    fig.edge("apps-warehouse", [(apps.r, wh.cy), (wh.x, wh.cy)])
    fig.hlabel((apps.r, wh.cy), (wh.x, wh.cy), "queries as the user")
    fig.hlabel((apps.r, wh.cy), (wh.x, wh.cy), "user_api_scopes: sql", below=True, style="mlabel")
    xw = wh.r - 36
    fig.edge("warehouse-schema", vdown(wh, sch, xw))
    fig.vlabel(xw, wh.b, uc.y, "reads Delta", left=True)
    xs = 712
    ys = apps.b - 22
    fig.edge("apps-secret", [(apps.r, ys), (xs, ys), (xs, sec.cy), (sec.x, sec.cy)])
    fig.hlabel((xs, sec.cy), (sec.x, sec.cy), "reads key")
    fig.edge("apps-lakebase", vdown(apps, lkb, lkb.cx))
    fig.vlabel(lkb.cx, apps.b, lkb.y, "state")
    xbar = 700
    fig.edge("jobs-mail", [(xbar, j3.cy), (xbar, mail.cy), (mail.x, mail.cy)], "proposed")
    for j in (j1, j2, j3):
        fig.edge(f"{j.id}-bar", [(j.r, j.cy), (xbar, j.cy)], "proposed", arrow=False)
    fig.hlabel((xbar, mail.cy), (mail.x, mail.cy), "send mail")
    fig.edge(
        "mail-graph",
        [(mail.cx, mail.b), (mail.cx, yb), (c1, yb), (c1, gra.cy), (gra.r, gra.cy)],
        "proposed",
    )
    fig.hlabel((c1, gra.cy), (gra.r, gra.cy), "sendMail")
    return fig


# ---------------------------------------------------------------------------------------------------
# Figure 2: data flow
# ---------------------------------------------------------------------------------------------------
def data_flow() -> Fig:
    fig = Fig(
        "data-flow",
        "One generator writes each bank's Parquet once; the laptop reads it through DuckDB, and one command "
        "publishes it to the bank's catalog, where the same SQL files run on the warehouse.",
    )
    cx_, cw = 400, 240  # centre column
    gen = fig.card(
        "bankgen",
        cx_,
        8,
        cw,
        "bankgen generator",
        ["in src/bankgen/, one profile per bank"],
        platform=("icon-python", "Python"),
    )
    pq = fig.card("parquet", cx_, gen.b + 40, cw, "Parquet, one file per table", ["`data/out/<bank>/`"])
    fig.edge("gen-parquet", vdown(gen, pq))
    fig.vlabel(gen.cx, gen.b, pq.y, "writes once per bank")

    sy = pq.b + 48
    script = fig.card(
        "publish-script",
        732,
        sy,
        268,
        "`scripts/publish_data.py --apply`",
        ["run by hand"],
        "manual",
    )
    job = fig.card("publish-job", cx_, sy, cw, "Publish job in the bundle", ["OA-036"], "proposed")
    script.h = job.h = max(script.h, job.h)
    fig.edge("parquet-script", [(pq.r, pq.cy), (script.cx, pq.cy), (script.cx, script.y)])
    fig.hlabel((pq.r, pq.cy), (script.cx, pq.cy), "read by")
    fig.edge("job-script", [(job.r, job.cy), (script.x, job.cy)], "proposed")
    fig.hlabel((job.r, job.cy), (script.x, job.cy), "replaces")

    acc = fig.group("acc", 716, script.b + 36, 300, "Databricks acc", icon="icon-databricks")
    vol = fig.card("volume", 732, acc.y + acc.head, 268, "Volume", ["`book_desk_<bank>.<bank>.raw`"], parent=acc)
    ctas = fig.card(
        "ctas",
        732,
        vol.b + 32,
        268,
        "Serverless warehouse",
        ["`CREATE OR REPLACE TABLE ... AS`", "`SELECT * FROM read_files(...)`"],
        parent=acc,
    )
    dlt = fig.card(
        "delta",
        732,
        ctas.b + 32,
        268,
        "13 Delta tables + 3 views",
        ["`book_desk_<bank>.<bank>`", "comments and keys from the dictionary"],
        parent=acc,
    )
    chk = fig.card("rowcount", 732, dlt.b + 32, 268, "Row counts", ["checked against the DuckDB file"], parent=acc)
    wqs = fig.card("wqs", 732, chk.b + 32, 268, "WarehouseQueryService", parent=acc)
    fig.fit(acc)

    dev = fig.group("dev", 24, script.y, 300, "Laptop: dev")
    duck = fig.card("duckfile", 40, dev.y + dev.head, 268, "DuckDB file", ["`data/out/<bank>.duckdb`"], parent=dev)
    dqs = fig.card("dqs", 40, wqs.y, 268, "DuckDbQueryService", parent=dev, min_h=wqs.h)
    fig.fit(dev)

    sql = fig.card("sql", cx_, 0, cw, "Saved queries", ["`config/queries/*.sql`", "29 shared; 20 and 13 per bank"])
    sql.y = wqs.cy - sql.h / 2
    cons = fig.card("consumers", cx_, max(acc.b, dev.b, sql.b) + 40, cw, "Pages, agents, OKRs")

    fig.edge("script-volume", vdown(script, vol))
    fig.vlabel(script.cx, script.b, acc.y, "uploads")
    for a, b, verb in (
        (vol, ctas, "read_files"),
        (ctas, dlt, "creates"),
        (dlt, chk, "counted"),
        (chk, wqs, "queried by"),
    ):
        fig.edge(f"{a.id}-{b.id}", vdown(a, b))
        fig.vlabel(a.cx, a.b, b.y, verb)
    fig.edge("parquet-duck", [(pq.x, pq.cy), (duck.cx, pq.cy), (duck.cx, duck.y)])
    fig.hlabel((pq.x, pq.cy), (duck.cx, pq.cy), "loaded into")
    fig.edge("duck-dqs", vdown(duck, dqs))
    fig.vlabel(duck.cx, duck.b, dqs.y, "queried by")
    fig.edge("sql-dqs", [(sql.x, sql.cy), (dqs.r, sql.cy)])
    fig.hlabel((sql.x, sql.cy), (dqs.r, sql.cy), "run by")
    fig.edge("sql-wqs", [(sql.r, sql.cy), (wqs.x, sql.cy)])
    fig.hlabel((sql.r, sql.cy), (wqs.x, sql.cy), "run by")
    fig.edge("dqs-consumers", ldown(dqs, cons))
    fig.hlabel((dqs.cx, cons.cy), (cons.x, cons.cy), "serves, dev")
    fig.edge("wqs-consumers", ldown(wqs, cons))
    fig.hlabel((wqs.cx, cons.cy), (cons.r, cons.cy), "serves, acc")
    return fig


# ---------------------------------------------------------------------------------------------------
# Figure 3: agent run sequence
# ---------------------------------------------------------------------------------------------------
def agent_run_sequence() -> Fig:
    fig = Fig(
        "agent-run-sequence",
        "An agent run computes every figure with rules over the saved queries, lets the model rewrite only the "
        "wording under a number guard, and stores the finding with who wrote it.",
    )
    ls = lanes(
        fig,
        8,
        [
            ("Trigger", ["and the Findings inbox"], 196),
            ("AgentRunner", ["one MLflow trace", "per run"], 138),
            ("Agent rules", ["registry: seven", "agents"], 132),
            ("QueryService", ["DuckDB or the", "warehouse"], 130),
            ("Narrator + model", ["Anthropic"], 150),
            ("FindingsStore", [], 140),
            ("Reports", [], 138),
        ],
    )
    trig, run, rules, qs, narr, store, rep = ls
    flow = Flow(fig, trig.y + trig.head + 4)
    tin = (10, 26)
    t1 = flow.place(trig, "t-page", 0, "Findings page", ["`POST /api/agents/run`"], inset=tin)
    t2 = flow.place(
        trig,
        "t-cli",
        0,
        "Agents CLI",
        ["`python -m`", "`bookdesk.agents.cli`", "`--profile <bank>`", "`--as-of <month>`"],
        inset=tin,
        gap=10,
    )
    t3 = flow.place(
        trig,
        "t-sched",
        0,
        "In-process scheduler",
        ["laptop only; off on acc:", "`AGENT_SCHEDULER=off`"],
        inset=tin,
        gap=10,
    )
    t4 = flow.place(trig, "t-job", 0, "Job per agent on acc", ["no Linear key yet"], "proposed", inset=tin, gap=10)
    bar = trig.r - 12
    rn = flow.place(run, "runner", 0, "AgentRunner", ["through the MLflow ResponsesAgent face"])
    rn.y = (t2.cy + t3.cy) / 2 - rn.h / 2
    flow.last[run.id] = rn.b
    fig.edge("bar-runner", [(bar, t1.cy), (bar, rn.cy), (rn.x, rn.cy)])
    for t in (t1, t2, t3, t4):
        fig.edge(f"{t.id}-bar", [(t.r, t.cy), (bar, t.cy)], t.state, arrow=False)
    # the bar continues below the runner's line down to the lowest trigger
    fig.edge("bar-low", [(bar, t4.cy), (bar, rn.cy)], arrow=False)

    r1 = flow.after(rn, rules, "rules", "Agent's rules", ["one of the seven"], verb="calls")
    q1 = flow.after(r1, qs, "queries", "Saved queries", ["on DuckDB or the warehouse"], verb="runs")
    r2 = flow.after(q1, rules, "compute", "Computes", ["figures, severity, explanation, proposal"], verb="rows")
    n1 = flow.after(
        r2, narr, "narrator", "Narrator", ["asks the model to rewrite explanation and proposal"], verb="draft"
    )
    g1 = flow.after(
        n1,
        narr,
        "guard",
        "Number guard",
        ["a rewrite with a figure not in the evidence is rejected; the rules text stays"],
        verb="rewrite",
    )
    s1 = flow.place(
        store,
        "store",
        g1.b + 16,
        "Writes the finding",
        ["DuckDB or Lakebase,", "one state seam (CAU-2161)", "authoredBy: rules or model"],
    )
    fig.edge("guard-store", ldown(g1, s1))
    fig.hlabel((g1.cx, s1.cy), (s1.x, s1.cy), "finding")
    flow.after(
        s1, rep, "reports", "Report HTML", ["one per finding, a digest per run, in data/out/reports/"], verb="renders"
    )
    ib = flow.place(trig, "inbox", s1.b + 16, "Findings inbox", ["reads /api/agents/findings"], inset=tin)
    fig.edge("store-inbox", ldown(s1, ib))
    fig.hlabel((s1.cx, ib.cy), (ib.r, ib.cy), "lists")
    fit_lanes(fig, ls)
    return fig


# ---------------------------------------------------------------------------------------------------
# Figure 4: dashboard build and refresh (built to the schedule, CAU-2161 to CAU-2163; the refresh proposed)
# ---------------------------------------------------------------------------------------------------
def dashboard_build_refresh() -> Fig:
    fig = Fig(
        "dashboard-build-refresh",
        "A user asks for a dashboard, the senior agent writes a JSON specification the app renders, and the user "
        "keeps it and schedules its interpretation (built; the app reaches the agent with CAU-2184); an hourly job "
        "refreshes it and emails what it means (planned, CAU-2164).",
    )
    ls = lanes(
        fig,
        8,
        [
            ("User", [], 150),
            ("App", ["My dashboards", "CAU-2163"], 164),
            ("Senior agent", ["and domain sub-agents", "CAU-2162"], 180),
            ("App state store", ["CAU-2161: Lakebase", "in acc, DuckDB in dev"], 176),
            ("Refresh job", ["hourly, CAU-2164"], 180),
            ("Mail", ["mailsender, Graph"], 164),
        ],
    )
    user, app, agent, store, job, mail = ls
    pr = "proposed"
    flow = Flow(fig, user.y + user.head + 4)
    u1 = flow.place(user, "ask", 0, "Asks a question", ["for a dashboard"])
    # the agent is built (CAU-2162) and runs from its command line; the app reaches it with CAU-2184, so the
    # step from the question to the agent is proposed while the agent's own steps are built
    a1 = flow.place(agent, "plan", u1.cy + 24, "Plans and delegates", ["to domain sub-agents"])
    pts = rdown(u1, a1, u1.cy)
    fig.edge("ask-plan", pts, pr)
    fig.hlabel(pts[0], pts[1], "asks in the app: CAU-2184")
    a2 = flow.after(a1, agent, "sql", "Runs each tile's SQL", ["through the guard"], verb="then")
    a3 = flow.after(a2, agent, "spec", "JSON specification", ["tiles and a hidden context section"], verb="writes")
    p1 = flow.after(a3, app, "render", "Renders the dashboard", ["from the specification"], verb="renders")
    u2 = flow.after(p1, user, "keep", "Keeps it", [], verb="shows")
    flow.after(u2, store, "saved", "Dashboard saved", ["the specification"], verb="saves")
    u3 = flow.after(u2, user, "schedule", "Schedules the interpretation", ["frequency, recipients"], verb="later")
    s2 = flow.after(u3, store, "schedule-saved", "Schedule saved", [], verb="saves")
    j1 = flow.after(s2, job, "due", "Picks up due schedules", ["every hour"], pr, verb="reads")
    j2 = flow.after(j1, job, "rerun", "Re-runs every tile's SQL", ["on the warehouse"], pr, verb="then")
    j3 = flow.after(
        j2,
        job,
        "interpret",
        "Interpretation agent",
        ["reads the context and the figures, number guard"],
        pr,
        verb="then",
    )
    m1 = flow.after(j3, mail, "email", "Email with the link", ["noreply@cauchy.io"], pr, verb="sends")
    u4 = flow.place(user, "open", m1.b + 16, "Opens the refreshed dashboard", [], pr)
    fig.edge("email-open", ldown(m1, u4), pr)
    fig.hlabel((m1.cx, u4.cy), (u4.r, u4.cy), "link")
    fit_lanes(fig, ls)
    return fig


# ---------------------------------------------------------------------------------------------------
# Figure 5: promotion pipeline
# ---------------------------------------------------------------------------------------------------
def promotion_pipeline() -> Fig:
    fig = Fig(
        "promotion-pipeline",
        "Every change reaches acc through a pull request and main: CI checks the branch, and deploy.yml builds "
        "each app folder and deploys both apps as a deploy identity that signs in by GitHub OIDC and holds no secret.",
    )
    top = 8
    pr = fig.card("pr", 16, top, 140, "Pull request", [], platform=("icon-github", "GitHub"))
    ci = fig.card(
        "ci",
        220,
        top,
        200,
        "ci.yml",
        [
            "Biome, tsc, both client builds, vitest, pytest (state tests also on a Postgres 17 service), "
            "scripts' tests and mypy, pre-commit"
        ],
        platform=("icon-githubactions", "GitHub Actions"),
    )
    mg = fig.card("merge", 484, top, 140, "Merge to main", ["Victor, merge commit"], "manual")
    sx, sw = 700, 316
    dp = fig.card(
        "deploy",
        sx,
        top,
        sw,
        "deploy.yml",
        [
            "on a push to main touching the bundle",
            "sign-in fails until CAU-2179:",
            "five runs failed on 2026-10-19",
        ],
        platform=("icon-githubactions", "GitHub Actions"),
    )
    ye = top + 26
    for a, b, verb in ((pr, ci, "runs"), (ci, mg, "checks"), (mg, dp, "triggers")):
        fig.edge(f"{a.id}-{b.id}", [(a.r, ye), (b.x, ye)])
        fig.hlabel((a.r, ye), (b.x, ye), verb)
    vj = fig.card(
        "validate-job", 220, ci.b + 36, 200, "Bundle validate job", ["skipped until the repository variables exist"]
    )
    fig.edge("ci-validate", vdown(ci, vj))
    fig.vlabel(ci.cx, ci.b, vj.y, "also runs")

    g = 30
    b1 = fig.card("build", sx, dp.b + g, sw, "`npm ci`", ["the client tooling in src/"])
    b2 = fig.card("stage", sx, b1.b + g, sw, "`scripts/build_apps.py`", ["builds each src/apps/<bank> in place"])
    b3 = fig.card(
        "signin",
        sx,
        b2.b + g,
        sw,
        "Sign in by GitHub OIDC",
        [
            "`DATABRICKS_AUTH_TYPE=github-oidc`",
            "`sp-deploy-aibi-demo`",
            "declared in CauchyIO/databricks",
            "federation policy subject: main of this repo",
            "CAU-2179",
        ],
        "proposed",
    )
    b4 = fig.card("validate", sx, b3.b + g, sw, "`databricks bundle validate -t acc`", [])
    b5 = fig.card("bdeploy", sx, b4.b + g, sw, "`bundle deploy -t acc`", [])
    b6 = fig.card("brun", sx, b5.b + g, sw, "`bundle run`", ["`book_desk_cauchy`"])
    b7 = fig.card(
        "running",
        sx,
        b6.b + g,
        sw,
        "App RUNNING",
        ["`book-desk-cauchy`"],
        platform=("icon-databricks", "Databricks Apps"),
    )
    chain = [(dp, b1, "runs"), (b1, b2, "then"), (b2, b3, "then"), (b3, b4, "signed in"), (b4, b5, "then")]
    chain += [(b5, b6, "then"), (b6, b7, "starts")]
    for a, b, verb in chain:
        fig.edge(f"{a.id}-{b.id}", vdown(a, b))
        fig.vlabel(a.cx, a.b, b.y, verb)
    nx, nw = 330, 260
    hand = fig.card(
        "by-hand",
        nx,
        0,
        nw,
        "Until CAU-2179",
        ["Victor deploys by hand with", "`--profile aibi-acc`"],
        "manual",
    )
    hand.y = b5.cy - hand.h / 2
    fig.edge("hand-deploy", [(hand.r, b5.cy), (sx, b5.cy)], "manual")
    fig.hlabel((hand.r, b5.cy), (sx, b5.cy), "today")
    vend = fig.card("vending", nx, 0, nw, "End state", ["azure-foundation vending"], "proposed")
    vend.y = b3.cy - vend.h / 2
    fig.edge("signin-vending", [(sx, b3.cy), (vend.r, b3.cy)], "proposed")
    fig.hlabel((sx, b3.cy), (vend.r, b3.cy), "end state")
    return fig


FIGURES: dict[str, Callable[[], Fig]] = {
    "system-overview": system_overview,
    "data-flow": data_flow,
    "agent-run-sequence": agent_run_sequence,
    "dashboard-build-refresh": dashboard_build_refresh,
    "promotion-pipeline": promotion_pipeline,
}


def main(argv: list[str]) -> int:
    ids = argv or list(FIGURES)
    unknown = [i for i in ids if i not in FIGURES]
    if unknown:
        print(f"unknown figure id: {', '.join(unknown)}; known: {', '.join(FIGURES)}", file=sys.stderr)
        return 2
    failed = 0
    for fid in ids:
        try:
            fig = FIGURES[fid]()
            fig.finish()
            errs = fig.check()
            if errs:
                raise RefusedError("\n  ".join(errs))
            text = fig.render()
        except RefusedError as exc:
            print(f"REFUSED {fid}:\n  {exc}", file=sys.stderr)
            failed += 1
            continue
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        out = OUT_DIR / f"{fid}.html"
        out.write_text(text, encoding="utf-8")
        nodes = sum(1 for b in fig.boxes if b.kind == "card")
        print(
            f"ok {fid} {WIDTH}x{fmt(fig.height)}: {nodes} cards, {len(fig.edges)} edges, "
            f"{fig.crossings} crossings -> {out.relative_to(ROOT)}"
        )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
