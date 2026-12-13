# Copied from Gradus (server/app/theory/tonnetz.py) by tools/vendor_gradus.py -- change it there, then copy again.
"""The Tonnetz and the neo-Riemannian transformations — the pure core.

Everything here is arithmetic on pitch classes; the cited statements of the
theory (what each complex is called, the names of the transformations, the
cycles, the convention a word is read in) are data in `tonnetz/*.json`, read
through the shared header (`app.theory.header`). The client carries the same
core in TypeScript (`client/src/lib/tonnetz/`), held to this one by the shared
fixtures in `tests/conformance/tonnetz/` — a fixture is regenerated from here
(`scripts.tonnetz_fixtures`), never edited to make a side pass.

The parts:

* PITCH-CLASS SETS as bit masks over Z_n (n = 12, or 7 for the diatonic
  complexes): transposition, inversion, normal and prime form, interval
  vector.
* THE GENERALIZED TONNETZE T[a,b,c], a + b + c = n (Catanzaro 2011): the
  triangles are every transposition and inversion of {0, a, a+b}. Unfolded,
  a complex is a triangular lattice; vertex (i, j) of sheet s carries the
  pitch class s + (a+b)·i + b·j, so the horizontal axis is the interval a+b
  (the fifth in T[3,4,5]), up-right is b (the major third) and up-left is -a
  (down a minor third). The lattice has gcd(a, b, n) sheets — the connected
  components (T[2,4,6] two, T[3,3,6] three, T[4,4,4] four).
* THE THREE-DIMENSIONAL TONNETZE T[a,b,c,d], a + b + c + d = n (Bigo,
  Ghisi, Spicher & Andreatta 2014's chord complexes K[a,b,c,d]; K[2,3,3,4],
  the dominant-seventh and half-diminished chords, is Gollin's 1998 3-D
  Tonnetz): the tetrahedra are every transposition and inversion of a
  four-note chord {0, a, a+b, a+b+c}, one complex per tetrachord class (29
  over Z12, four over Z7). Folded only — what the 3-compactness counts.
* TRIADS in Lewin's notation, `C+` / `c-` in ASCII, spelled on the line of
  fifths; P, L, R as functions on the 24 consonant triads, the compounds
  N, S, H, words over them, the shortest word between two triads.
* THE ORDER OF A WORD: left to right, in the order of application —
  `LP` applies L, then P (Cohn 1997; Hook 2007). Crans, Fiore & Satyendra
  2009 write the composition the other way round; `tonnetz/transformations.json`
  states the convention with both citations, and every surface shows a word
  expanded step by step, so it never has to be guessed.
* A TRAJECTORY (Bigo 2013, ch. 6): a sequence of pitch-class sets placed in
  the unfolded lattice, every pitch class of a segment at exactly one vertex,
  the placement as compact as the complex allows and near the previous one;
  its TRACE is the union of the cells it visited, each weighted by the time
  it sounded. Bigo's construction chooses at random among equal candidates;
  this one breaks every tie in a stated order, so a trajectory is a pure
  function of its input.
* TRANSFORMATIONS OF A TRAJECTORY (Bigo, Ghisi, Spicher & Andreatta 2015):
  a translation is a transposition; a point reflection about a vertex is the
  inversion that keeps that vertex's pitch class; a rotation by k·60° and the
  embedding of the trajectory in another complex move the vertices, and the
  new pitch classes are the labels found there.
* COMPACTNESS (Bigo & Andreatta 2016, pp. 69-75): the share of a chord's
  d-simplices that a complex contains (d up to 2 in T[a,b,c], up to 3 in
  T[a,b,c,d]); of a piece, the mean over its chords weighted by duration;
  the random baseline f_{d+1}(K) / C(n, d+1).
* A PARSIMONIOUS REALIZATION of a triad progression: four voices, the upper
  three moving as little as possible — what the workspace plays and writes
  out as text2music.
"""
from __future__ import annotations

import json
import math
import re
from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import combinations, permutations
from pathlib import Path
from typing import Any, Literal

CORE_VERSION = "0.1.0"

_DATA_DIR = Path(__file__).resolve().parent / "tonnetz"

# --- pitch-class sets ---------------------------------------------------------------


def mask_of(pcs: Iterable[int], n: int = 12) -> int:
    """The bit mask of a set of pitch classes (bit p = pitch class p)."""
    m = 0
    for p in pcs:
        m |= 1 << (int(p) % n)
    return m


def members(mask: int, n: int = 12) -> tuple[int, ...]:
    """The pitch classes of a mask, ascending."""
    return tuple(p for p in range(n) if mask >> p & 1)


def transpose(pcs: Iterable[int], t: int, n: int = 12) -> tuple[int, ...]:
    """T_t: every pitch class moved up t (sorted)."""
    return tuple(sorted({(p + t) % n for p in pcs}))


def invert(pcs: Iterable[int], s: int = 0, n: int = 12) -> tuple[int, ...]:
    """I_s: p -> s - p (sorted). I_0 mirrors about C; the contextual
    inversions P, L, R are I_s with s the sum of the two tones they keep."""
    return tuple(sorted({(s - p) % n for p in pcs}))


def _rotations(pcs: tuple[int, ...], n: int) -> list[tuple[int, ...]]:
    return [pcs[k:] + pcs[:k] for k in range(len(pcs))]


def normal_form(pcs: Iterable[int], n: int = 12) -> tuple[int, ...]:
    """Rahn's normal form: the rotation of the sorted set with the smallest
    span, ties broken by the smaller interval from the first tone to each
    later tone, from the last but one inwards."""
    s = tuple(sorted({p % n for p in pcs}))
    if len(s) <= 1:
        return s
    best: tuple[int, ...] | None = None
    best_key: tuple[int, ...] | None = None
    for rot in _rotations(s, n):
        span = [(rot[k] - rot[0]) % n for k in range(len(rot))]
        key = (span[-1], *reversed(span[1:-1]))
        if best_key is None or key < best_key:
            best, best_key = rot, key
    assert best is not None
    return best


def prime_form(pcs: Iterable[int], n: int = 12) -> tuple[int, ...]:
    """The prime form (Rahn): the more packed of the normal forms of the set
    and its inversion, transposed to begin on 0."""
    s = tuple(sorted({p % n for p in pcs}))
    if not s:
        return ()
    cands = []
    for form in (normal_form(s, n), normal_form(invert(s, 0, n), n)):
        cands.append(tuple((p - form[0]) % n for p in form))
    return min(cands, key=lambda f: (f[-1], *reversed(f[1:-1])) if len(f) > 1 else (0,))


def interval_vector(pcs: Iterable[int], n: int = 12) -> tuple[int, ...]:
    """How many of each interval class 1 .. n//2 the set holds."""
    s = sorted({p % n for p in pcs})
    vec = [0] * (n // 2)
    for x, y in combinations(s, 2):
        ic = min((y - x) % n, (x - y) % n)
        vec[ic - 1] += 1
    return tuple(vec)


def interval_class(x: int, n: int = 12) -> int:
    d = x % n
    return min(d, n - d)


# --- the generalized Tonnetze -------------------------------------------------------

Vertex = tuple[int, int, int]          # (sheet, i, j)


@dataclass(frozen=True)
class Complex:
    """T[a,b,c] over Z_n, a <= b <= c, a + b + c = n."""
    a: int
    b: int
    c: int
    n: int = 12

    def __post_init__(self) -> None:
        if not (0 < self.a <= self.b <= self.c) or self.a + self.b + self.c != self.n:
            raise ValueError(f"T[{self.a},{self.b},{self.c}] is not a Tonnetz over Z{self.n}")

    @property
    def id(self) -> str:
        prefix = "T" if self.n == 12 else f"T{self.n}"
        return f"{prefix}[{self.a},{self.b},{self.c}]"

    @property
    def u(self) -> int:
        """The interval along the horizontal axis (e1)."""
        return (self.a + self.b) % self.n

    @property
    def v(self) -> int:
        """The interval up-right (e2)."""
        return self.b % self.n

    @property
    def components(self) -> int:
        return math.gcd(math.gcd(self.a, self.b), self.n)

    @property
    def edge_classes(self) -> tuple[int, ...]:
        """The interval classes of the edges, ascending, without repeats."""
        return tuple(sorted({interval_class(x, self.n) for x in (self.a, self.b, self.c)}))

    def pc_at(self, vertex: Vertex) -> int:
        s, i, j = vertex
        return (s + self.u * i + self.v * j) % self.n

    def sheet_of(self, pc: int) -> int:
        return pc % self.n % self.components

    def is_edge(self, p: int, q: int) -> bool:
        return p % self.n != q % self.n and interval_class(q - p, self.n) in self.edge_classes

    def triangles(self) -> frozenset[frozenset[int]]:
        return _triangles(self)

    def edges(self) -> frozenset[frozenset[int]]:
        return _edges(self)

    def is_triangle(self, pcs: Iterable[int]) -> bool:
        return frozenset(p % self.n for p in pcs) in self.triangles()

    @property
    def dimension(self) -> int:
        """The dimension of the largest simplex: a triangle."""
        return 2

    def simplices(self, pcs: Iterable[int], d: int) -> int:
        """f_{d+1} of the chord's subcomplex: how many of its (d+1)-note
        subsets are simplices of the complex (d = 0 vertices, 1 edges,
        2 triangles)."""
        s = sorted({p % self.n for p in pcs})
        if d == 0:
            return len(s)
        if d == 1:
            return sum(1 for x, y in combinations(s, 2) if self.is_edge(x, y))
        if d == 2:
            tri = self.triangles()
            return sum(1 for t in combinations(s, 3) if frozenset(t) in tri)
        raise ValueError(f"{self.id} is two-dimensional: d is 0, 1 or 2")

    def count(self, d: int) -> int:
        """f_{d+1}(K): how many d-simplices the folded complex has."""
        if d == 0:
            return self.n
        if d == 1:
            return len(self.edges())
        if d == 2:
            return len(self.triangles())
        raise ValueError(f"{self.id} is two-dimensional: d is 0, 1 or 2")

    def flip(self, triangle: Iterable[int], keep: Iterable[int]) -> tuple[int, ...]:
        """The triangle across the edge `keep` of `triangle`: the two kept
        tones and the third mirrored about them (the contextual inversion
        I_{p+q})."""
        t = sorted({x % self.n for x in triangle})
        k = sorted({x % self.n for x in keep})
        if len(t) != 3 or len(k) != 2 or not set(k) <= set(t):
            raise ValueError("flip needs a triangle and two of its tones")
        (r,) = set(t) - set(k)
        return tuple(sorted({k[0], k[1], (k[0] + k[1] - r) % self.n}))


@lru_cache(maxsize=None)
def _triangles(c: Complex) -> frozenset[frozenset[int]]:
    n = c.n
    out: set[frozenset[int]] = set()
    for x in range(n):
        out.add(frozenset({x, (x + c.a) % n, (x + c.a + c.b) % n}))
        out.add(frozenset({x, (x + c.b) % n, (x + c.a + c.b) % n}))
    return frozenset(t for t in out if len(t) == 3)


@lru_cache(maxsize=None)
def _edges(c: Complex) -> frozenset[frozenset[int]]:
    return frozenset(
        frozenset({x, y}) for x in range(c.n) for y in range(c.n) if x < y and c.is_edge(x, y)
    )


def _complexes(n: int) -> tuple[Complex, ...]:
    out = []
    for a in range(1, n):
        for b in range(a, n):
            c = n - a - b
            if c >= b:
                out.append(Complex(a, b, c, n))
    return tuple(out)


#: The twelve chromatic complexes and the four diatonic ones, in this order.
CHROMATIC: tuple[Complex, ...] = _complexes(12)
DIATONIC: tuple[Complex, ...] = _complexes(7)
TONNETZ = Complex(3, 4, 5)


def complex_by_id(cid: str) -> Complex:
    for c in CHROMATIC + DIATONIC:
        if c.id == cid:
            return c
    raise ValueError(f"no Tonnetz {cid!r}")


# --- the three-dimensional Tonnetze -------------------------------------------------

def bracelet(intervals: Iterable[int]) -> tuple[int, ...]:
    """The name of a cycle of intervals up to rotation and reflection: the
    smallest of its rotations and of its reversal's (Bigo's intervallic
    structure; [4,3,3,2], [3,3,2,4] and [2,3,3,4] are one class)."""
    xs = tuple(int(x) for x in intervals)
    forms = [seq[k:] + seq[:k] for seq in (xs, xs[::-1]) for k in range(len(xs))]
    return min(forms) if forms else ()


@dataclass(frozen=True)
class Complex3:
    """T[a,b,c,d] over Z_n, a + b + c + d = n: the three-dimensional Tonnetz
    of a four-note chord class (Bigo et al. 2014's chord complex K[a,b,c,d]).
    Its tetrahedra are every transposition and inversion of the tetrachord
    {0, a, a+b, a+b+c}; its triangles, edges and vertices are their faces.
    [a,b,c,d] is the cycle of intervals between the chord's tones, written as
    the smallest of its rotations and reflections (`bracelet`), so each of
    the 29 tetrachord classes over Z12 (and the four over Z7) has one name.
    Folded only: the vertices are the n pitch classes, where a chord has one
    subcomplex — what compactness counts."""
    a: int
    b: int
    c: int
    d: int
    n: int = 12

    def __post_init__(self) -> None:
        xs = self.intervals
        if min(xs) <= 0 or sum(xs) != self.n or bracelet(xs) != xs:
            raise ValueError(f"T[{self.a},{self.b},{self.c},{self.d}] is not a three-dimensional Tonnetz over Z{self.n}")

    @property
    def intervals(self) -> tuple[int, int, int, int]:
        return (self.a, self.b, self.c, self.d)

    @property
    def id(self) -> str:
        prefix = "T" if self.n == 12 else f"T{self.n}"
        return f"{prefix}[{self.a},{self.b},{self.c},{self.d}]"

    @property
    def dimension(self) -> int:
        """The dimension of the largest simplex: a tetrahedron."""
        return 3

    @property
    def tetrachord(self) -> tuple[int, int, int, int]:
        """The chord the complex is built on: {0, a, a+b, a+b+c}."""
        return (0, self.a, self.a + self.b, self.a + self.b + self.c)

    @property
    def components(self) -> int:
        return math.gcd(math.gcd(math.gcd(self.a, self.b), math.gcd(self.c, self.d)), self.n)

    @property
    def edge_classes(self) -> tuple[int, ...]:
        """The interval classes of the edges, ascending: every interval class
        the tetrachord holds."""
        return _edge_classes3(self)

    @property
    def skeleton(self) -> tuple[Complex, ...]:
        """The two-dimensional Tonnetze whose triangles together are this
        complex's: one per face of the tetrachord (merging two neighbouring
        intervals of the cycle), in the table's order, without repeats."""
        a, b, c, d = self.intervals
        faces = {tuple(sorted(f)) for f in ((a, b, c + d), (b, c, d + a), (c, d, a + b), (d, a, b + c))}
        return tuple(Complex(x, y, z, self.n) for x, y, z in sorted(faces))

    def sheet_of(self, pc: int) -> int:
        return pc % self.n % self.components

    def is_edge(self, p: int, q: int) -> bool:
        return p % self.n != q % self.n and interval_class(q - p, self.n) in self.edge_classes

    def tetrahedra(self) -> frozenset[frozenset[int]]:
        return _tetrahedra(self)

    def triangles(self) -> frozenset[frozenset[int]]:
        return _faces3(self, 3)

    def edges(self) -> frozenset[frozenset[int]]:
        return _faces3(self, 2)

    def is_tetrahedron(self, pcs: Iterable[int]) -> bool:
        return frozenset(p % self.n for p in pcs) in self.tetrahedra()

    def simplices(self, pcs: Iterable[int], d: int) -> int:
        """f_{d+1} of the chord's subcomplex: how many of its (d+1)-note
        subsets are simplices of the complex (d = 0 vertices, 1 edges,
        2 triangles, 3 tetrahedra)."""
        s = sorted({p % self.n for p in pcs})
        if d == 0:
            return len(s)
        if d == 1:
            return sum(1 for x, y in combinations(s, 2) if self.is_edge(x, y))
        if d in (2, 3):
            cells = self.triangles() if d == 2 else self.tetrahedra()
            return sum(1 for t in combinations(s, d + 1) if frozenset(t) in cells)
        raise ValueError(f"{self.id} is three-dimensional: d is 0, 1, 2 or 3")

    def count(self, d: int) -> int:
        """f_{d+1}(K): how many d-simplices the folded complex has."""
        if d == 0:
            return self.n
        if d in (1, 2, 3):
            return len(self.edges() if d == 1 else self.triangles() if d == 2 else self.tetrahedra())
        raise ValueError(f"{self.id} is three-dimensional: d is 0, 1, 2 or 3")


@lru_cache(maxsize=None)
def _edge_classes3(c: Complex3) -> tuple[int, ...]:
    return tuple(sorted({interval_class(y - x, c.n) for x, y in combinations(c.tetrachord, 2)}))


@lru_cache(maxsize=None)
def _tetrahedra(c: Complex3) -> frozenset[frozenset[int]]:
    n = c.n
    out: set[frozenset[int]] = set()
    for x in range(n):
        out.add(frozenset((x + p) % n for p in c.tetrachord))
        out.add(frozenset((x - p) % n for p in c.tetrachord))
    return frozenset(out)


@lru_cache(maxsize=None)
def _faces3(c: Complex3, size: int) -> frozenset[frozenset[int]]:
    """The `size`-note faces of the tetrahedra (3: the triangles, 2: the edges)."""
    return frozenset(frozenset(f) for t in c.tetrahedra() for f in combinations(sorted(t), size))


def _complexes3(n: int) -> tuple[Complex3, ...]:
    out = []
    for a in range(1, n):
        for b in range(1, n):
            for c in range(1, n):
                d = n - a - b - c
                if d >= 1 and bracelet((a, b, c, d)) == (a, b, c, d):
                    out.append(Complex3(a, b, c, d, n))
    return tuple(sorted(out, key=lambda k: k.intervals))


#: The 29 three-dimensional complexes over Z12 (one per tetrachord class) and
#: the four over Z7, ordered by their intervals.
CHROMATIC3: tuple[Complex3, ...] = _complexes3(12)
DIATONIC3: tuple[Complex3, ...] = _complexes3(7)

#: A complex of either dimension: what compactness is counted in.
AnyComplex = Complex | Complex3


def complex3_by_id(cid: str) -> Complex3:
    for c in CHROMATIC3 + DIATONIC3:
        if c.id == cid:
            return c
    raise ValueError(f"no three-dimensional Tonnetz {cid!r}")


# --- the lattice ----------------------------------------------------------------------

#: The six neighbours of a vertex, in a fixed order (right, up-right,
#: up-left, left, down-left, down-right).
NEIGHBOURS: tuple[tuple[int, int], ...] = ((1, 0), (0, 1), (-1, 1), (-1, 0), (0, -1), (1, -1))


def hex_distance(p: Vertex, q: Vertex) -> int:
    """Steps between two vertices of one sheet (other sheets are far)."""
    if p[0] != q[0]:
        return 1000
    di, dj = q[1] - p[1], q[2] - p[2]
    return (abs(di) + abs(dj) + abs(di + dj)) // 2


def adjacent(p: Vertex, q: Vertex) -> bool:
    return hex_distance(p, q) == 1


@lru_cache(maxsize=None)
def _ball(radius: int) -> tuple[tuple[int, int, int], ...]:
    """The offsets (di, dj, steps) within `radius` steps, nearest first, ties
    by di, then dj."""
    out = []
    for di in range(-radius, radius + 1):
        for dj in range(-radius, radius + 1):
            d = (abs(di) + abs(dj) + abs(di + dj)) // 2
            if d <= radius:
                out.append((di, dj, d))
    out.sort(key=lambda o: (o[2], o[0], o[1]))
    return tuple(out)


def vertices_near(c: Complex, pc: int, anchor: Vertex, radius: int) -> list[Vertex]:
    """Every vertex labelled `pc` within `radius` steps of `anchor` on the
    pitch class's own sheet (the sheet's origin stands in for an anchor on
    another sheet), nearest first, ties by the offset (di, then dj)."""
    s = c.sheet_of(pc)
    ai, aj = (anchor[1], anchor[2]) if anchor[0] == s else (0, 0)
    base = c.pc_at((s, ai, aj))
    want = pc % c.n
    return [
        (s, ai + di, aj + dj) for di, dj, _ in _ball(radius)
        if (base + c.u * di + c.v * dj) % c.n == want
    ]


def candidates(c: Complex, pc: int, around: Sequence[Vertex], radius: int) -> list[Vertex]:
    """The vertices labelled `pc` within `radius` of any vertex of `around`,
    nearest to the set first (ties by i, then j)."""
    s = c.sheet_of(pc)
    here = [v for v in around if v[0] == s] or [(s, 0, 0)]
    found: set[Vertex] = set()
    for a in here:
        found.update(vertices_near(c, pc, a, radius))
    return sorted(found, key=lambda v: (min(hex_distance(v, a) for a in here), v[1], v[2]))


def cells_of(vertices: Iterable[Vertex]) -> tuple[list[tuple[Vertex, Vertex]], list[tuple[Vertex, Vertex, Vertex]]]:
    """The edges and triangles of the lattice spanned by a set of vertices
    (the subcomplex they induce), in sorted order."""
    vs = sorted(set(vertices))
    edges = [(p, q) for p, q in combinations(vs, 2) if adjacent(p, q)]
    tris = [
        (p, q, r) for p, q, r in combinations(vs, 3)
        if adjacent(p, q) and adjacent(q, r) and adjacent(p, r)
    ]
    return edges, tris


def translation(c: Complex, sheet: int, amount: int) -> tuple[int, int, int]:
    """The shortest lattice vector carrying sheet `sheet` up `amount`
    semitones: (the new sheet, di, dj), ties by the offset order."""
    target_sheet = (sheet + amount) % c.components
    need = (amount - (target_sheet - sheet)) % c.n
    for di, dj, _ in _ball(12):
        if (c.u * di + c.v * dj) % c.n == need:
            return (target_sheet, di, dj)
    raise AssertionError("every multiple of the components' step is reachable")


# --- triads ---------------------------------------------------------------------------

_LETTERS_FIFTHS = "FCGDAEB"
_LETTER_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def lof_pc(lof: int) -> int:
    """The pitch class at a line-of-fifths position (C = 0, G = 1, F = -1)."""
    return (7 * lof) % 12


def lof_name(lof: int) -> str:
    """The spelled name at a line-of-fifths position: C, F#, Bb, Fx is F##."""
    letter = _LETTERS_FIFTHS[(lof + 1) % 7]
    acc = (lof + 1) // 7
    return letter + ("#" * acc if acc >= 0 else "b" * -acc)


def lof_of_name(name: str) -> int:
    """The inverse of `lof_name` (`#`/`s`, `b`, `x` = ##; ♯ ♭ too)."""
    t = name.strip().replace("♯", "#").replace("♭", "b").replace("x", "##")
    if not t or t[0].upper() not in _LETTER_PC:
        raise ValueError(f"not a pitch name: {name!r}")
    base = _LETTERS_FIFTHS.index(t[0].upper()) - 1
    acc = 0
    for ch in t[1:]:
        if ch == "#":
            acc += 1
        elif ch == "b":
            acc -= 1
        else:
            raise ValueError(f"not a pitch name: {name!r}")
    return base + 7 * acc


def nearest_lof(pc: int, near: int) -> int:
    """The line-of-fifths position of `pc` nearest `near` (ties: the flat
    side)."""
    base = (pc * 7) % 12          # 7 is its own inverse mod 12: lof_pc(base) == pc
    cands = sorted({base - 12 * k for k in range(-3, 4)}, key=lambda x: (abs(x - near), x))
    return cands[0]


@dataclass(frozen=True, order=True)
class Triad:
    """A consonant triad: its root's pitch class and its quality."""
    root: int
    major: bool

    @property
    def pcs(self) -> tuple[int, int, int]:
        third = 4 if self.major else 3
        return (self.root % 12, (self.root + third) % 12, (self.root + 7) % 12)

    @property
    def key(self) -> int:
        """0..23: C+ c- C#+ c#- … (root·2, minor + 1)."""
        return (self.root % 12) * 2 + (0 if self.major else 1)

    def default_lof(self) -> int:
        """The usual spelling of the root: Db … F# for a major triad, eb … g#
        for a minor one (the key names up to six accidentals)."""
        lo = -5 if self.major else -3
        base = (self.root * 7) % 12
        for k in range(-2, 3):
            x = base + 12 * k
            if lo <= x <= lo + 11:
                return x
        raise AssertionError("unreachable")

    def name(self, lof: int | None = None) -> str:
        """Lewin's notation in ASCII: `D#+`, `eb-`."""
        pos = self.default_lof() if lof is None else lof
        if lof_pc(pos) != self.root % 12:
            raise ValueError(f"line-of-fifths {pos} does not spell root {self.root}")
        nm = lof_name(pos)
        return (nm + "+") if self.major else (nm[0].lower() + nm[1:] + "-")


TRIADS: tuple[Triad, ...] = tuple(Triad(r, q) for r in range(12) for q in (True, False))

#: Which of a triad's tones each transformation keeps — by role.
KEEPS: dict[str, tuple[str, str]] = {"P": ("root", "fifth"), "L": ("third", "fifth"), "R": ("root", "third")}


@dataclass(frozen=True)
class Spelled:
    """A triad with the line-of-fifths position of its root."""
    triad: Triad
    lof: int

    @property
    def name(self) -> str:
        return self.triad.name(self.lof)

    def member_lofs(self) -> tuple[int, int, int]:
        """root, third, fifth on the line of fifths."""
        return (self.lof, self.lof + (4 if self.triad.major else -3), self.lof + 1)


def spelled(triad: Triad, lof: int | None = None) -> Spelled:
    return Spelled(triad, triad.default_lof() if lof is None else lof)


def parse_triad(text: str) -> Spelled:
    """A chord name as a student types it: `C+` `c-` `C` (major) `c` (minor)
    `Cm` `CM` `Cmaj` `C major` `c minor` `Eb` `eb-` `F#+` `D#m`, `♯ ♭` too.
    An uppercase letter with no quality is major, a lowercase one minor."""
    raw = text.strip().replace("♯", "#").replace("♭", "b").replace("−", "-")
    if not raw:
        raise ValueError("empty chord name")
    letter = raw[0]
    if letter.upper() not in _LETTER_PC:
        raise ValueError(f"{text!r}: a chord name begins with a letter A-G")
    rest = raw[1:]
    acc = ""
    while rest and rest[0] in "#b":
        acc += rest[0]
        rest = rest[1:]
    q = rest.strip().lower().replace(" ", "")
    major: bool
    if q in ("+", "maj", "major", "dur", "ma"):
        major = True
    elif q == "m" and rest.strip() == "M":
        major = True
    elif q in ("-", "m", "min", "minor", "moll", "mi"):
        major = False
    elif q == "":
        major = letter.isupper()
    else:
        raise ValueError(f"{text!r}: unknown quality {rest.strip()!r}")
    lof = lof_of_name(letter.upper() + acc)
    return Spelled(Triad(lof_pc(lof), major), lof)


def triad_of_pcs(pcs: Iterable[int]) -> Triad | None:
    """The consonant triad a set of exactly its three pitch classes forms."""
    s = frozenset(p % 12 for p in pcs)
    for t in TRIADS:
        if frozenset(t.pcs) == s:
            return t
    return None


# --- the transformations --------------------------------------------------------------

PRIMITIVES: tuple[str, ...] = ("P", "L", "R")

#: The named compounds, written in the order of application.
COMPOUNDS: dict[str, str] = {"N": "RLP", "S": "LPR", "H": "LPL"}

#: How each primitive moves the root on the line of fifths (major, minor).
_LOF_STEP: dict[str, tuple[int, int]] = {"P": (0, 0), "L": (4, -4), "R": (3, -3)}

#: The line-of-fifths step nearest each interval of 0..11 semitones (the
#: tritone up, F#): how any other uniform transformation moves a spelled root.
#: It agrees with `_LOF_STEP` on P, L and R.
INTERVAL_LOF: tuple[int, ...] = (0, -5, 2, -3, 4, -1, 6, 1, -4, 3, -2, 5)


@dataclass(frozen=True)
class Utt:
    """A uniform triadic transformation (Hook 2002) <sigma, t+, t->: the root
    of a major triad moves up t+ semitones, the root of a minor one t-, and
    the mode flips when sigma is - (`flips`). Every transformation a word can
    name is one: P = <-,0,0>, L = <-,4,8>, R = <-,9,3>, Lewin's DOM = <+,5,5>,
    his MED = <-,9,8>. A UTT is DUALIST — it moves a minor triad as the mirror
    image of a major one — exactly when t+ + t- = 0 (mod 12): those 24 are the
    PLR group, every one a word over P, L, R."""
    flips: bool
    up: int
    down: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "up", self.up % 12)
        object.__setattr__(self, "down", self.down % 12)

    @property
    def dualist(self) -> bool:
        return (self.up + self.down) % 12 == 0

    def apply(self, t: Triad) -> Triad:
        return Triad((t.root + (self.up if t.major else self.down)) % 12, t.major != self.flips)

    def then(self, other: Utt) -> Utt:
        """This, then `other` — left to right, as a word is read. After a
        mode flip the second applies its minor move to what was major."""
        if self.flips:
            return Utt(not other.flips, self.up + other.down, self.down + other.up)
        return Utt(other.flips, self.up + other.up, self.down + other.down)

    def inverse(self) -> Utt:
        if self.flips:
            return Utt(True, -self.down, -self.up)
        return Utt(False, -self.up, -self.down)

    def text(self) -> str:
        """Hook's notation in ASCII: `<-,9,8>`."""
        return f"<{'-' if self.flips else '+'},{self.up},{self.down}>"


IDENTITY = Utt(False, 0, 0)

#: P, L and R as uniform transformations.
PRIMITIVE_UTT: dict[str, Utt] = {"P": Utt(True, 0, 0), "L": Utt(True, 4, 8), "R": Utt(True, 9, 3)}

_UTT_RE = re.compile(r"^[<⟨]\s*([+\-−])\s*,\s*(-?\d{1,3})\s*,\s*(-?\d{1,3})\s*[>⟩]$")
_TN_RE = re.compile(r"^T(\d{1,2})$")
#: What a name in the data may look like: a letter, then letters and digits.
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")


def parse_utt(text: str) -> Utt:
    """`<-,9,8>` (or ⟨−,9,8⟩) as a UTT; ValueError otherwise."""
    m = _UTT_RE.match(text.strip())
    if m is None:
        raise ValueError(f"{text!r} is not a uniform transformation <s,t+,t->")
    return Utt(m.group(1) != "+", int(m.group(2)), int(m.group(3)))


def apply_primitive(t: Triad, op: str) -> Triad:
    if op == "P":
        return Triad(t.root, not t.major)
    if op == "L":
        return Triad((t.root + 4) % 12, False) if t.major else Triad((t.root + 8) % 12, True)
    if op == "R":
        return Triad((t.root + 9) % 12, False) if t.major else Triad((t.root + 3) % 12, True)
    raise ValueError(f"unknown transformation {op!r}")


@dataclass(frozen=True)
class Vocabulary:
    """The names a word may use: every token (upper case) with what it
    expands to — a P, L, R word, or the one step of a transformation that has
    none — and the UTT of every such step by its id."""
    tokens: Mapping[str, tuple[str, ...]]
    steps: Mapping[str, Utt]


#: P, L, R and the compounds: the words the data itself is written in.
CORE = Vocabulary(
    tokens={**{p: (p,) for p in PRIMITIVES}, **{k: tuple(v) for k, v in COMPOUNDS.items()}},
    steps={},
)


def step_utt(op: str, vocab: Vocabulary | None = None) -> Utt:
    """The UTT of one step of an expanded word: P, L, R, a named
    transformation that is no P, L, R word (by its id), `T5`, `<-,9,8>`."""
    if op in PRIMITIVE_UTT:
        return PRIMITIVE_UTT[op]
    v = vocabulary() if vocab is None else vocab
    if op in v.steps:
        return v.steps[op]
    m = _TN_RE.match(op)
    if m is not None and int(m.group(1)) < 12:
        n = int(m.group(1))
        return Utt(False, n, n)
    return parse_utt(op)


def apply_step(t: Triad, op: str) -> Triad:
    return apply_primitive(t, op) if op in PRIMITIVE_UTT else step_utt(op).apply(t)


#: The roots a propagated spelling may keep: Gb … D# on the line of fifths.
#: A step that leaves the window takes the triad's usual name instead
#: (a hexatonic cycle comes back to c-, not to b#-).
READABLE_LOF: tuple[int, int] = (-6, 9)


def apply_spelled(s: Spelled, op: str) -> Spelled:
    """A step on a spelled triad: the root moves on the line of fifths the way
    the transformation moves it (L of B+ is d#-, not eb-); a step that is no
    primitive moves it by the interval's nearest fifths (`INTERVAL_LOF`)."""
    t = apply_step(s.triad, op)
    if op in _LOF_STEP:
        major_step, minor_step = _LOF_STEP[op]
        step = major_step if s.triad.major else minor_step
    else:
        u = step_utt(op)
        step = INTERVAL_LOF[u.up if s.triad.major else u.down]
    lof = s.lof + step
    lo, hi = READABLE_LOF
    return Spelled(t, lof if lo <= lof <= hi else t.default_lof())


def _expand_utt(u: Utt, name: str) -> tuple[str, ...]:
    """A typed UTT as a word: a dualist one as its shortest P, L, R word, any
    other as one step called `name`."""
    if u.dualist:
        c = Triad(0, True)
        return shortest_word(c, u.apply(c))
    return (name,)


def _segment(run: str, vocab: Vocabulary) -> list[str] | None:
    """A run of letters and digits cut into tokens: at each position the
    longest token that lets the rest be read too (`LT` before `L`, but `LP`
    is L, P)."""
    memo: dict[int, list[str] | None] = {}

    def at(i: int) -> list[str] | None:
        if i == len(run):
            return []
        if i in memo:
            return memo[i]
        found: list[str] | None = None
        for j in range(len(run), i, -1):
            tok = run[i:j]
            m = _TN_RE.match(tok)
            if tok in vocab.tokens or (m is not None and int(m.group(1)) < 12):
                rest = at(j)
                if rest is not None:
                    found = [tok, *rest]
                    break
        memo[i] = found
        return found

    return at(0)


def _token_word(tok: str, vocab: Vocabulary) -> tuple[str, ...]:
    if tok in vocab.tokens:
        return vocab.tokens[tok]
    n = int(tok[1:])
    return _expand_utt(Utt(False, n, n), f"T{n}")


def parse_word(text: str, vocab: Vocabulary | None = None) -> tuple[str, ...]:
    """A word as its steps, in the order of application: P, L, R, the
    compounds N, S, H and every named transformation that is a P, L, R word
    expanded into its letters; a named transformation that is none (Lewin's
    MED), `T5` (a transposition) and `<-,9,8>` (Hook's notation) kept as one
    step. Names are read without regard to case (`Quintschritt`, `med`), the
    longest first. Spaces, middle dots (`·`), dashes and commas separate; `(LP)^3` and
    `L^2` repeat; `~` (the label-line prefix) is dropped."""
    v = vocabulary() if vocab is None else vocab
    s = text.strip().lstrip("~").upper()
    pos = 0

    def parse_seq(stop: str | None) -> list[str]:
        nonlocal pos
        out: list[str] = []
        while pos < len(s):
            ch = s[pos]
            if stop and ch == stop:
                pos += 1
                return out
            if ch.isspace() or ch in "·,-":
                pos += 1
                continue
            if ch == "(":
                pos += 1
                group = parse_seq(")")
                out.extend(group * _exponent())
                continue
            if ch in "<⟨":
                end = min((i for i in (s.find(">", pos), s.find("⟩", pos)) if i >= 0), default=-1)
                if end < 0:
                    raise ValueError(f"{text!r}: unclosed {ch}")
                u = parse_utt(s[pos:end + 1])
                pos = end + 1
                out.extend(list(_expand_utt(u, u.text())) * _exponent())
                continue
            if ch in _RUN_CHARS:
                start = pos
                while pos < len(s) and s[pos] in _RUN_CHARS:
                    pos += 1
                run = s[start:pos]
                toks = _segment(run, v)
                if toks is None:
                    raise ValueError(
                        f"{text!r}: {run!r} is not P, L, R, N, S, H or a named transformation"
                    )
                for tok in toks[:-1]:
                    out.extend(_token_word(tok, v))
                out.extend(list(_token_word(toks[-1], v)) * _exponent())
                continue
            raise ValueError(f"{text!r}: {ch!r} cannot stand in a word")
        if stop:
            raise ValueError(f"{text!r}: unclosed parenthesis")
        return out

    def _exponent() -> int:
        nonlocal pos
        if pos < len(s) and s[pos] == "^":
            pos += 1
            start = pos
            while pos < len(s) and s[pos].isdigit():
                pos += 1
            if start == pos:
                raise ValueError(f"{text!r}: `^` needs a number")
            k = int(s[start:pos])
            if not 0 <= k <= 48:
                raise ValueError(f"{text!r}: exponent {k} out of range")
            return k
        return 1

    return tuple(parse_seq(None))


_RUN_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")


def word_text(word: Sequence[str]) -> str:
    """An expanded word written out: the letters of a P, L, R stretch run
    together, any other step stands apart (`LP`, `L MED P`)."""
    groups: list[list[str]] = []
    for op in word:
        if op in PRIMITIVES and groups and groups[-1][0] in PRIMITIVES:
            groups[-1].append(op)
        else:
            groups.append([op])
    return " ".join("".join(g) for g in groups)


def _ops(word: Sequence[str] | str) -> tuple[str, ...]:
    return parse_word(word) if isinstance(word, str) else tuple(word)


def word_utt(word: Sequence[str] | str) -> Utt:
    """The one UTT a whole word acts as."""
    u = IDENTITY
    for op in _ops(word):
        u = u.then(step_utt(op))
    return u


def apply_word(word: Sequence[str] | str, start: Triad) -> list[Triad]:
    """The path a word walks from `start`: the start chord, then one triad
    per step."""
    path = [start]
    for op in _ops(word):
        path.append(apply_step(path[-1], op))
    return path


def apply_word_spelled(word: Sequence[str] | str, start: Spelled) -> list[Spelled]:
    path = [start]
    for op in _ops(word):
        path.append(apply_spelled(path[-1], op))
    return path


def step_name(u: Utt, vocab: Vocabulary | None = None) -> str:
    """The step a UTT that is no P, L, R word is written as: the first named
    transformation in the data that it is, else `T5` for a transposition,
    else Hook's notation."""
    v = vocabulary() if vocab is None else vocab
    for name, w in v.steps.items():
        if w == u:
            return name
    if not u.flips and u.up == u.down:
        return f"T{u.up}"
    return u.text()


def inverse_word(word: Sequence[str]) -> tuple[str, ...]:
    """The word undoing `word`: its steps reversed, each inverted (P, L and R
    are involutions; the inverse of MED is SUBM)."""
    out: list[str] = []
    for op in reversed(tuple(word)):
        if op in PRIMITIVES:
            out.append(op)
            continue
        inv = step_utt(op).inverse()
        out.extend(_expand_utt(inv, step_name(inv)))
    return tuple(out)


def shortest_word(x: Triad, y: Triad) -> tuple[str, ...]:
    """The shortest word from x to y; among equally short ones the first in
    the order P < L < R read left to right (breadth-first, P first)."""
    if x == y:
        return ()
    prev: dict[Triad, tuple[Triad, str]] = {}
    seen = {x}
    queue: deque[Triad] = deque([x])
    while queue:
        t = queue.popleft()
        for op in PRIMITIVES:
            nxt = apply_primitive(t, op)
            if nxt in seen:
                continue
            seen.add(nxt)
            prev[nxt] = (t, op)
            if nxt == y:
                word: list[str] = []
                cur = y
                while cur != x:
                    p, o = prev[cur]
                    word.append(o)
                    cur = p
                return tuple(reversed(word))
            queue.append(nxt)
    raise AssertionError("the PLR group acts transitively on the 24 triads")


def reduce_word(word: Sequence[str] | str) -> tuple[str, ...]:
    """The shortest word acting as `word` does. A dualist product is a P, L, R
    word, fixed by where it sends any one triad (the PLR group acts simply
    transitively; C+ is used); any other is one step (MED MED is DOM)."""
    u = word_utt(word)
    if u.dualist:
        c = Triad(0, True)
        return shortest_word(c, u.apply(c))
    return (step_name(u),)


def _pc_distance(a: int, b: int) -> int:
    return min((a - b) % 12, (b - a) % 12)


def voice_leading(src: Triad, op: str) -> dict[int, int]:
    """How a step moves the tones of `src`. A primitive keeps two tones and
    moves the third to the new tone (P: the third a semitone; L: root or fifth
    a semitone; R: fifth or root a whole tone); any other step joins the
    tones of the two triads so that they move least in all (semitones, each
    the shorter way), ties to the first pairing (root, third, fifth onto the
    new triad's in permutation order) — the primitives' own maps, too."""
    dst = apply_step(src, op)
    if op in PRIMITIVES:
        s, d = set(src.pcs), set(dst.pcs)
        (gone,) = s - d
        (new,) = d - s
        return {p: (new if p == gone else p) for p in src.pcs}
    best: tuple[int, tuple[int, ...]] | None = None
    for perm in permutations(range(3)):
        cost = sum(_pc_distance(p, dst.pcs[k]) for p, k in zip(src.pcs, perm))
        if best is None or cost < best[0]:
            best = (cost, perm)
    assert best is not None
    return {p: dst.pcs[k] for p, k in zip(src.pcs, best[1])}


def word_voice_leading(src: Triad, word: Sequence[str] | str) -> dict[int, int]:
    """The tone-by-tone map of a whole word, step after step."""
    m = {p: p for p in src.pcs}
    cur = src
    for op in _ops(word):
        step = voice_leading(cur, op)
        m = {k: step[v] for k, v in m.items()}
        cur = apply_step(cur, op)
    return m


# --- trajectories and traces -------------------------------------------------------------

Strategy = Literal["nearest", "trace"]

#: How far from the previous placement a tone is looked for.
SEARCH_RADIUS = 6


@dataclass(frozen=True)
class Placement:
    """One segment of a trajectory: each pitch class at one vertex."""
    at: Mapping[int, Vertex]

    @property
    def vertices(self) -> tuple[Vertex, ...]:
        return tuple(sorted(self.at.values()))


def _cluster_score(vertices: Sequence[Vertex]) -> int:
    edges, tris = cells_of(vertices)
    return len(edges) + len(tris)


def _distance_to(vertices: Iterable[Vertex], anchor: Sequence[Vertex]) -> int:
    if not anchor:
        return 0
    return sum(min(hex_distance(v, a) for a in anchor) for v in vertices)


def place(
    c: Complex,
    pcs: Iterable[int],
    previous: Sequence[Vertex] = (),
    trace: frozenset[Vertex] = frozenset(),
    strategy: Strategy = "nearest",
) -> Placement:
    """Place one pitch-class set: every tone at one vertex. The candidates
    are grown from each tone's nearest vertices as seeds; each later tone
    joins at the vertex touching most of the cluster (ties: nearest the
    previous placement, then i, j). Among the clusters the best is the most
    compact (most edges + triangles), then — `nearest` — the closest to the
    previous placement and the one reusing most of the trace, or — `trace` —
    the one reusing most of the trace first; last the smallest vertices."""
    tones = sorted({p % c.n for p in pcs})
    if not tones:
        return Placement({})
    origin: list[Vertex] = list(previous) or [(s, 0, 0) for s in range(c.components)]
    best: tuple[tuple[int, ...], dict[int, Vertex]] | None = None
    for seed_pc in tones:
        for seed in candidates(c, seed_pc, origin, SEARCH_RADIUS)[:3]:
            chosen: dict[int, Vertex] = {seed_pc: seed}
            for _ in range(len(tones) - 1):
                pick: tuple[tuple[int, ...], int, Vertex] | None = None
                placed = list(chosen.values())
                for p in tones:
                    if p in chosen:
                        continue
                    for v in candidates(c, p, placed, 2)[:8] or candidates(c, p, origin, SEARCH_RADIUS)[:1]:
                        touch = sum(1 for w in placed if adjacent(v, w))
                        key = (-touch, _distance_to([v], placed), _distance_to([v], origin), p, v[1], v[2])
                        if pick is None or key < pick[0]:
                            pick = (key, p, v)
                assert pick is not None
                chosen[pick[1]] = pick[2]
            verts = sorted(chosen.values())
            compact = _cluster_score(verts)
            dist = _distance_to(verts, origin)
            reuse = sum(1 for v in verts if v in trace)
            flat = tuple(x for v in verts for x in v)
            key2 = ((-compact, dist, -reuse) if strategy == "nearest" else (-compact, -reuse, dist)) + flat
            if best is None or key2 < best[0]:
                best = (key2, chosen)
    assert best is not None
    return Placement(dict(sorted(best[1].items())))


def trajectory(
    c: Complex,
    segments: Sequence[Iterable[int]],
    strategy: Strategy = "nearest",
) -> list[Placement]:
    """Place a sequence of pitch-class sets one after the other, each near
    the one before (an empty segment — a rest — keeps the previous anchor)."""
    out: list[Placement] = []
    previous: tuple[Vertex, ...] = ()
    visited: set[Vertex] = set()
    for seg in segments:
        pl = place(c, seg, previous, frozenset(visited), strategy)
        out.append(pl)
        if pl.at:
            previous = pl.vertices
            visited.update(previous)
    return out


@dataclass
class Trace:
    """The cells a trajectory visited, each with the time it sounded."""
    vertices: dict[Vertex, float] = field(default_factory=dict)
    edges: dict[tuple[Vertex, Vertex], float] = field(default_factory=dict)
    triangles: dict[tuple[Vertex, Vertex, Vertex], float] = field(default_factory=dict)

    def as_json(self) -> dict[str, Any]:
        return {
            "vertices": [[list(v), w] for v, w in sorted(self.vertices.items())],
            "edges": [[[list(v) for v in e], w] for e, w in sorted(self.edges.items())],
            "triangles": [[[list(v) for v in t], w] for t, w in sorted(self.triangles.items())],
        }


def trace_of(placements: Sequence[Placement], durations: Sequence[float]) -> Trace:
    """The trace (Bigo 2013, ch. 6 §1.2): the union of the subcomplexes of
    the trajectory's segments, every cell weighted by the total duration of
    the segments it belongs to."""
    tr = Trace()
    for pl, dur in zip(placements, durations, strict=True):
        verts = pl.vertices
        edges, tris = cells_of(verts)
        for v in verts:
            tr.vertices[v] = tr.vertices.get(v, 0.0) + float(dur)
        for e in edges:
            tr.edges[e] = tr.edges.get(e, 0.0) + float(dur)
        for t in tris:
            tr.triangles[t] = tr.triangles.get(t, 0.0) + float(dur)
    return tr


TransformKind = Literal["translate", "reflect", "rotate", "embed"]


@dataclass(frozen=True)
class TraceTransform:
    """A transformation of a trajectory. `translate` by `amount` semitones
    (a transposition); `reflect` about `centre` (a vertex; the inversion that
    keeps its pitch class); `rotate` by `amount`·60° about `centre`; `embed`
    the vertices in the complex `target` (the same positions, relabelled).
    `rotate` and `embed` may be combined: rotate first, then relabel."""
    kind: TransformKind
    amount: int = 0
    centre: Vertex = (0, 0, 0)
    target: str | None = None


def _rotate60(v: Vertex, centre: Vertex, k: int) -> Vertex:
    s, i, j = v[0], v[1] - centre[1], v[2] - centre[2]
    for _ in range(k % 6):
        i, j = -j, i + j
    return (s, i + centre[1], j + centre[2])


def transform_placements(
    c: Complex,
    placements: Sequence[Placement],
    op: TraceTransform,
) -> tuple[Complex, list[dict[int, tuple[Vertex, int]]]]:
    """Apply `op` to a trajectory. Returns the complex the result lives in and,
    per segment, each ORIGINAL pitch class mapped to (its new vertex, the new
    pitch class there) — the map a note-level recomposition reads."""
    target = complex_by_id(op.target) if op.target else c
    if target.n != c.n:
        raise ValueError("a trajectory moves between complexes over the same Z_n")
    out: list[dict[int, tuple[Vertex, int]]] = []
    m = c.pc_at(op.centre)
    for pl in placements:
        seg: dict[int, tuple[Vertex, int]] = {}
        for pc, v in pl.at.items():
            if op.kind == "translate":
                s2, di, dj = translation(c, v[0], op.amount)
                seg[pc] = ((s2, v[1] + di, v[2] + dj), (pc + op.amount) % c.n)
            elif op.kind == "reflect":
                new_pc = (2 * m - pc) % c.n
                mirror = (c.sheet_of(new_pc), 2 * op.centre[1] - v[1], 2 * op.centre[2] - v[2])
                nv = mirror if c.pc_at(mirror) == new_pc else candidates(c, new_pc, [mirror], SEARCH_RADIUS)[0]
                seg[pc] = (nv, new_pc)
            elif op.kind == "rotate":
                nv = _rotate60(v, op.centre, op.amount)
                nv = (nv[0] % target.components, nv[1], nv[2])
                seg[pc] = (nv, target.pc_at(nv))
            elif op.kind == "embed":
                nv = (v[0] % target.components, v[1], v[2])
                seg[pc] = (nv, target.pc_at(nv))
            else:
                raise ValueError(f"unknown transformation {op.kind!r}")
        out.append(seg)
    return (target if op.kind in ("rotate", "embed") else c), out


# --- compactness ----------------------------------------------------------------------------

@dataclass(frozen=True)
class Segment:
    """A stretch of time over which the same pitch classes sound."""
    onset: float
    duration: float
    pcs: tuple[int, ...]


def segments_of(notes: Iterable[tuple[float, float, int]]) -> list[Segment]:
    """Cut a piece wherever a pitch class enters or leaves (Bigo 2013,
    p. 123): notes are (onset, duration, pitch class). A stretch where
    nothing sounds is no segment."""
    events: list[tuple[float, int, int]] = []
    for onset, dur, pc in notes:
        if dur <= 0:
            continue
        events.append((float(onset), 1, int(pc) % 12))
        events.append((float(onset) + float(dur), -1, int(pc) % 12))
    if not events:
        return []
    times = sorted({t for t, _, _ in events})
    counts = [0] * 12
    by_time: dict[float, list[tuple[int, int]]] = {}
    for t, d, p in events:
        by_time.setdefault(t, []).append((d, p))
    out: list[Segment] = []
    for k, t in enumerate(times):
        for d, p in by_time[t]:
            counts[p] += d
        if k + 1 == len(times):
            break
        pcs = tuple(p for p in range(12) if counts[p] > 0)
        dur = times[k + 1] - t
        if not pcs or dur <= 0:
            continue
        if out and out[-1].pcs == pcs and abs(out[-1].onset + out[-1].duration - t) < 1e-9:
            last = out[-1]
            out[-1] = Segment(last.onset, last.duration + dur, pcs)
        else:
            out.append(Segment(t, dur, pcs))
    return out


# --- figuration: an Alberti bass is one harmony ------------------------------------------------
#
# Cut at every onset, an Alberti bass (C G E G) is four one-note chords, not
# the triad it spells: later tonal music writes its harmony as such a figure
# and changes it on the quarter, the half bar or the bar. A FIGURE is found in
# one notated line (a stream: a staff's voice) and is held as the chord it
# spells before the piece is cut into segments.

#: Notes per cycle of a figure, inclusive: 1-5-3-5 is four, a 6/8 broken chord six.
FIGURE_PERIODS = (3, 8)
#: Cycles of one shape in a row before the line is a figure.
FIGURE_MIN_CYCLES = 2
#: Pitch classes a cycle spells: a broken chord, or a broken third, fourth or
#: tritone (B D B D under G major, KV 545 I, bar 14).
FIGURE_MIN_PCS = 2
#: The narrowest interval class a two-note figure breaks (semitones): a third.
#: A step oscillating is a trill or a neighbour note, not a harmony.
FIGURE_MIN_DYAD = 3
#: Positions closer than this are one (quarters): triplets round at tpq 1024.
FIGURE_TOLERANCE = 0.01
#: The longest note value a figure moves in (quarters): an Alberti bass moves
#: in eighths or sixteenths, a broken-chord accompaniment at most in quarters
#: (KV 457 III, 3/4); a Renaissance tenor's ostinato in half and whole notes
#: (Busnoys, Anthoni usque limina: D F G) is a melody, not a figure.
FIGURE_MAX_VALUE = 1.0
#: The chords a cycle may spell, as intervals above a root: the four triads,
#: the dominant and the diminished seventh. Read from one line alone, a
#: major-, minor- or half-diminished-seventh shape cannot be told from a
#: triad with a neighbour note (B G F# G over G major); the dominant
#: seventh's one step is its root and seventh (D G F G under V4/3).
FIGURE_CHORDS: tuple[tuple[int, ...], ...] = (
    (0, 4, 7), (0, 3, 7), (0, 3, 6), (0, 4, 8), (0, 4, 7, 10), (0, 3, 6, 9),
)
_FIGURE_SETS = tuple(frozenset((r + i) % 12 for i in t) for t in FIGURE_CHORDS for r in range(12))

#: A note for the figures: (onset, duration, MIDI pitch, stream).
FigureNote = tuple[float, float, int, int]


@dataclass(frozen=True)
class Figure:
    """One harmony of a figurated line: the cycles in a row that spell the
    same pitch classes, held over their span."""
    stream: int
    onset: float
    duration: float
    pitches: tuple[int, ...]  # the distinct MIDI pitches, ascending
    period: int               # notes per cycle
    cycles: int
    notes: tuple[int, ...]    # indices of the input notes it holds, ascending


def bar_starts(attacks: Iterable[tuple[int, float]]) -> list[float]:
    """The first attack of each measure as it appears, over (measure number,
    onset) in onset order: the viewer's measure axis
    (`app/services/match_bundle.py::measure_axis`), so a piece is cut into the
    same bars on both sides. Keyed by position: a numbering that restarts
    (a trio) opens new bars."""
    out: list[float] = []
    last: int | None = None
    for m, onset in attacks:
        if not out or (m != last and onset > out[-1]):
            out.append(float(onset))
            last = m
    return out


def _cycle_shape(pitches: Sequence[int]) -> tuple[int, ...]:
    """Each pitch's rank among the cycle's distinct pitches: C G E G is (0, 2, 1, 2)."""
    order = sorted(set(pitches))
    return tuple(order.index(p) for p in pitches)


def _spells_chord(pitches: Sequence[int]) -> bool:
    """A broken chord: at least FIGURE_MIN_PCS pitch classes, all in one of
    FIGURE_CHORDS — two of them no closer than FIGURE_MIN_DYAD, so a trill
    is none — the cycle opening on its lowest note — the figure's bass on
    the beat, as the Alberti bass has it — and moving at every note (a sung
    line repeats one: Schütz's A A D C is a motive, not a D7)."""
    pcs = frozenset(p % 12 for p in pitches)
    if len(pcs) == 2:
        a, b = sorted(pcs)
        if min(b - a, 12 - (b - a)) < FIGURE_MIN_DYAD:
            return False
    return (
        len(pcs) >= FIGURE_MIN_PCS
        and pitches[0] == min(pitches)
        and all(a != b for a, b in zip(pitches, pitches[1:]))
        and any(pcs <= s for s in _FIGURE_SETS)
    )


def figures_of(notes: Sequence[FigureNote], bars: Sequence[float]) -> list[Figure]:
    """The figures of a piece, ordered by (onset, stream, pitches).

    Per stream, the single attacks in onset order (a chord struck in the
    stream cuts it) fall into runs of one inter-onset interval v (at most
    FIGURE_MAX_VALUE). A CYCLE is p
    notes of a run (p in FIGURE_PERIODS, the smaller first), none longer than
    v, starting at its bar's start plus a whole number of cycles in a bar
    that holds a whole number of them: in 4/4 eighths 1-5-3-5 is the half
    bar, sixteenths the quarter, a 3/4 bar of eighths the cycle of six. A
    FIGURE is FIGURE_MIN_CYCLES or more cycles in a row, each a broken chord
    (`_spells_chord`), all of one shape; its harmonies are the cycles in a row
    that spell the same pitch classes. A note in a figure is claimed: a
    longer period does not read it again. No bars, no figures."""
    tol = FIGURE_TOLERANCE
    live = [k for k, n in enumerate(notes) if n[1] > 0]
    if not live or not bars:
        return []
    starts = sorted(set(float(b) for b in bars))
    end = max(notes[k][0] + notes[k][1] for k in live)
    streams: dict[int, list[int]] = {}
    for k in live:
        streams.setdefault(int(notes[k][3]), []).append(k)
    out: list[Figure] = []
    for stream in sorted(streams):
        idx = sorted(streams[stream], key=lambda k: (notes[k][0], notes[k][2], k))
        # the single attacks, cut wherever the stream strikes a chord
        lines: list[list[int]] = [[]]
        i = 0
        while i < len(idx):
            j = i
            while j + 1 < len(idx) and abs(notes[idx[j + 1]][0] - notes[idx[i]][0]) <= tol:
                j += 1
            if j > i:
                lines.append([])
            else:
                lines[-1].append(idx[i])
            i = j + 1
        # runs of one inter-onset interval; neighbouring runs share a note. The
        # value is the run's mean interval: ticks round a triplet, and the
        # error must not add up across a bar
        runs: list[tuple[float, list[int]]] = []
        for line in lines:
            a = 0
            while a + 1 < len(line):
                first = notes[line[a + 1]][0] - notes[line[a]][0]
                b = a + 1
                while b + 1 < len(line) and abs(notes[line[b + 1]][0] - notes[line[b]][0] - first) <= tol:
                    b += 1
                v = (notes[line[b]][0] - notes[line[a]][0]) / (b - a)
                if tol < v <= FIGURE_MAX_VALUE + tol:
                    runs.append((v, line[a:b + 1]))
                a = b
        claimed: set[int] = set()
        for p in range(FIGURE_PERIODS[0], FIGURE_PERIODS[1] + 1):
            for v, run in runs:
                span = p * v
                cycles: list[tuple[int, ...]] = []
                after: dict[int, float] = {}  # a cycle's last note → the run's next onset
                i = 0
                while i + p <= len(run):
                    cyc = tuple(run[i:i + p])
                    if _aligned(notes[cyc[0]][0], span, starts, end) and not claimed.intersection(cyc) \
                            and all(notes[k][1] <= v + tol for k in cyc):
                        cycles.append(cyc)
                        if i + p < len(run):
                            after[cyc[-1]] = notes[run[i + p]][0]
                        i += p
                    else:
                        i += 1
                group: list[tuple[int, ...]] = []
                for cyc in [*cycles, ()]:
                    pitches = [notes[k][2] for k in cyc]
                    keeps = (
                        bool(cyc) and _spells_chord(pitches) and bool(group)
                        and abs(notes[group[-1][0]][0] + span - notes[cyc[0]][0]) <= tol
                        and _cycle_shape([notes[k][2] for k in group[-1]]) == _cycle_shape(pitches)
                    )
                    if not keeps:
                        if len(group) >= FIGURE_MIN_CYCLES:
                            out.extend(_harmonies(notes, stream, p, span, group, after))
                            for g in group:
                                claimed.update(g)
                        group = [cyc] if cyc and _spells_chord(pitches) else []
                    else:
                        group.append(cyc)
    out.sort(key=lambda f: (f.onset, f.stream, f.pitches))
    return out


def _aligned(t: float, span: float, starts: Sequence[float], end: float) -> bool:
    """A cycle of `span` quarters may start at t: its bar holds a whole number
    of cycles and t is a whole number of them past the bar's start."""
    tol = FIGURE_TOLERANCE
    lo, hi = 0, len(starts)
    while lo < hi:  # the last bar starting at or before t
        mid = (lo + hi) // 2
        if starts[mid] <= t + tol:
            lo = mid + 1
        else:
            hi = mid
    if lo == 0:
        return False
    b0 = starts[lo - 1]
    b1 = starts[lo] if lo < len(starts) else end
    length, into = b1 - b0, t - b0
    return (
        length >= span - tol
        and abs(length - round(length / span) * span) <= tol
        and abs(into - round(into / span) * span) <= tol
    )


def _harmonies(
    notes: Sequence[FigureNote], stream: int, p: int, span: float, group: Sequence[tuple[int, ...]],
    after: Mapping[int, float],
) -> list[Figure]:
    """A figure's cycles in a row with the same pitch classes, one harmony
    each. A harmony ends at its last cycle's start + span, or where its last
    note does if that is later; and where its line's next note begins when
    that is within FIGURE_TOLERANCE, so held harmonies and the notes after
    them meet exactly (ticks round a triplet's span)."""
    out: list[Figure] = []
    k = 0
    while k < len(group):
        pcs = {notes[i][2] % 12 for i in group[k]}
        m = k + 1
        while m < len(group) and {notes[i][2] % 12 for i in group[m]} == pcs:
            m += 1
        members = tuple(sorted(i for cyc in group[k:m] for i in cyc))
        onset = notes[group[k][0]][0]
        last = group[m - 1][-1]
        stop = max(notes[group[m - 1][0]][0] + span, notes[last][0] + notes[last][1])
        nxt = after.get(last)
        if nxt is not None and abs(nxt - stop) <= FIGURE_TOLERANCE:
            stop = nxt
        out.append(Figure(
            stream=stream,
            onset=onset,
            duration=stop - onset,
            pitches=tuple(sorted({notes[i][2] for i in members})),
            period=p,
            cycles=m - k,
            notes=members,
        ))
        k = m
    return out


def hold_figures(notes: Sequence[FigureNote], figures: Sequence[Figure]) -> list[FigureNote]:
    """The notes with every figure (`figures_of` the same notes) held as the
    chord it spells: its notes replaced by each of its pitches sounding over
    its whole span. The other notes keep their order, the held ones follow in
    figure order."""
    gone = {k for f in figures for k in f.notes}
    out = [n for k, n in enumerate(notes) if k not in gone]
    for f in figures:
        out.extend((f.onset, f.duration, p, f.stream) for p in f.pitches)
    return out


def chord_compactness(c: AnyComplex, pcs: Iterable[int], d: int = 2) -> float | None:
    """C_d(K, A) = f_{d+1}(K_A) / C(|A|, d+1); None for a chord of fewer than
    d+1 tones (it has no d-simplex to count). d runs to the complex's
    dimension: 2 in T[a,b,c], 3 in T[a,b,c,d], where the 3-compactness is
    the share of the chord's four-note subsets that are tetrahedra."""
    if not 0 <= d <= c.dimension:
        raise ValueError(f"{c.id} is {c.dimension}-dimensional: d runs from 0 to {c.dimension}")
    return _chord_compactness(c, tuple(sorted({p % c.n for p in pcs})), d)


@lru_cache(maxsize=1 << 16)
def _chord_compactness(c: AnyComplex, s: tuple[int, ...], d: int) -> float | None:
    """The value for a sorted set: a piece repeats its chords, and 41
    complexes count each of them."""
    total = math.comb(len(s), d + 1)
    if total == 0:
        return None
    return c.simplices(s, d) / total


def baseline(c: AnyComplex, d: int = 2) -> float:
    """The compactness of a random chord: f_{d+1}(K) / C(n, d+1)."""
    return c.count(d) / math.comb(c.n, d + 1)


def piece_compactness(c: AnyComplex, segments: Sequence[Segment], d: int = 2) -> float | None:
    """The duration-weighted mean of the segments' compactness, counting only
    chords of at least d+1 tones; None when no segment counts."""
    num = 0.0
    den = 0.0
    for seg in segments:
        k = chord_compactness(c, seg.pcs, d)
        if k is None:
            continue
        num += k * seg.duration
        den += seg.duration
    return num / den if den > 0 else None


# --- the parsimonious realization ------------------------------------------------------------

def _nearest_pitch(pc: int, near: int) -> int:
    """The MIDI pitch of class `pc` nearest `near` (a tritone resolves up)."""
    base = near - ((near - pc) % 12)
    lo, hi = base, base + 12
    return lo if near - lo < hi - near else hi


def _below(x: int, pcs: Iterable[int]) -> int:
    """The highest pitch below `x` whose class is in `pcs`."""
    want = {p % 12 for p in pcs}
    y = x - 1
    while y % 12 not in want:
        y -= 1
    return y


def realize(progression: Sequence[Triad], top_start: int = 67) -> list[tuple[int, int, int, int]]:
    """Four voices (S, A, T, B) for a triad progression. The first chord in
    close position, its top the chord tone nearest `top_start` (ties: the
    higher); each later chord's upper voices are the assignment of its three
    tones, one per voice, each at its pitch nearest the voice's last, with
    the least total motion and the voices still in order (ties: the smaller
    motion of the top voice, then the higher top). The bass takes the root
    nearest its last pitch (a tritone resolves up), kept below the tenor and
    no lower than C2."""
    out: list[tuple[int, int, int, int]] = []
    upper: tuple[int, int, int] | None = None
    bass = 48
    for t in progression:
        pcs = t.pcs
        if upper is None:
            tops = sorted((_nearest_pitch(p, top_start) for p in pcs), key=lambda x: (abs(x - top_start), -x))
            top = tops[0]
            mid = _below(top, pcs)
            upper = (top, mid, _below(mid, pcs))
        else:
            best: tuple[tuple[int, int, int], tuple[int, int, int]] | None = None
            for perm in permutations(pcs):
                s_, a_, t_ = (_nearest_pitch(p, u) for p, u in zip(perm, upper, strict=True))
                if not (s_ > a_ > t_):
                    continue
                motion = abs(s_ - upper[0]) + abs(a_ - upper[1]) + abs(t_ - upper[2])
                key = (motion, abs(s_ - upper[0]), -s_)
                if best is None or key < best[0]:
                    best = (key, (s_, a_, t_))
            if best is None:            # nearest pitches collide: close position under the top
                top = _nearest_pitch(pcs[0], upper[0])
                mid = _below(top, pcs)
                upper = (top, mid, _below(mid, pcs))
            else:
                upper = best[1]
        bass = _nearest_pitch(t.root, bass)
        while bass >= upper[2]:
            bass -= 12
        while bass < 36:
            bass += 12
        out.append((upper[0], upper[1], upper[2], bass))
    return out


_SHARP_NAMES = ("c", "c#", "d", "eb", "e", "f", "f#", "g", "ab", "a", "bb", "b")


def _token(midi: int, lof: int | None) -> str:
    if lof is not None and lof_pc(lof) == midi % 12:
        nm = lof_name(lof).lower()
        letter, accs = nm[0].upper(), nm[1:]
        # the octave belongs to the letter (B#3 = 60, Cb4 = 59)
        octave = (midi - (_LETTER_PC[letter] + accs.count("#") - accs.count("b"))) // 12 - 1
        return f"{nm}{octave}"
    return f"{_SHARP_NAMES[midi % 12]}{midi // 12 - 1}"


def to_text2music(
    progression: Sequence[Spelled],
    *,
    title: str = "Tonnetz progression",
    duration: str = "2",
    labels: bool = True,
) -> str:
    """The progression in its parsimonious realization as text2music: four
    voices on the piano staff, each chord a half note by default, the label
    line naming each chord in Lewin's notation (checked against its notes
    like every label: text2music 0.16.0 reads Lewin's names)."""
    if not progression:
        raise ValueError("an empty progression")
    voiced = realize([s.triad for s in progression])
    lines: list[list[str]] = [[], [], [], []]
    for k, (chord, sp) in enumerate(zip(voiced, progression, strict=True)):
        member = dict(zip(sp.triad.pcs, sp.member_lofs(), strict=True))
        for vi, midi in enumerate(chord):
            tok = _token(midi, member.get(midi % 12))
            lines[vi].append(tok + (f"/{duration}" if k == 0 else ""))
    head = [f"title: {title}", "key: C major", "meter: 4/4"]
    body = [
        "S: " + " ".join(lines[0]),
        "A: " + " ".join(lines[1]),
        "T: " + " ".join(lines[2]),
        "B: " + " ".join(lines[3]),
    ]
    if labels:
        body.append(">> " + " ".join(sp.name for sp in progression))
    return "\n".join(head + body) + "\n"


# --- the cited data ----------------------------------------------------------------------------

def _load(name: str) -> dict[str, Any]:
    raw = (_DATA_DIR / f"{name}.json").read_text(encoding="utf-8")
    doc = json.loads(raw)
    if not isinstance(doc, dict):
        raise ValueError(f"tonnetz/{name}.json: expected a JSON object")
    return doc


def complex_facts(c: AnyComplex) -> dict[str, Any]:
    """What a record of tonnetze.json states about its complex and the
    loader checks: the chord it is built on (prime form), its simplex counts,
    its components; for a three-dimensional one the two-dimensional Tonnetze
    its triangles come from."""
    if isinstance(c, Complex3):
        return {
            "tetrachord": list(prime_form(c.tetrachord, c.n)),
            "tetrahedra": len(c.tetrahedra()),
            "triangles": len(c.triangles()),
            "components": c.components,
            "skeleton": [k.id for k in c.skeleton],
        }
    return {
        "trichord": list(prime_form((0, c.a, c.a + c.b), c.n)),
        "triangles": len(c.triangles()),
        "components": c.components,
    }


@lru_cache(maxsize=1)
def tonnetze_doc() -> dict[str, Any]:
    """The complexes, one record per T[a,b,c] (chromatic and diatonic), then
    one per T[a,b,c,d] (chromatic and diatonic)."""
    doc = _load("tonnetze")
    names = [r.get("tonnetz") for r in doc.get("complexes", [])]
    all_complexes: tuple[AnyComplex, ...] = CHROMATIC + DIATONIC + CHROMATIC3 + DIATONIC3
    want = [c.id for c in all_complexes]
    if names != want:
        raise ValueError(f"tonnetz/tonnetze.json: complexes must be {want} in this order, got {names}")
    for r, c in zip(doc["complexes"], all_complexes, strict=True):
        facts = complex_facts(c)
        for key, value in facts.items():
            if r.get(key) != value:
                raise ValueError(f"tonnetz/tonnetze.json: {c.id} says {key} {r.get(key)!r}, the computation {value!r}")
    for key in ("compactness", "trace"):
        if not isinstance(doc.get(key), dict) or not doc[key].get("statement"):
            raise ValueError(f"tonnetz/tonnetze.json: `{key}` must be a record with a statement")
    kinds = [t.get("id") for t in doc.get("trace_transformations", [])]
    if kinds != ["translate", "reflect", "rotate", "embed"]:
        raise ValueError(f"tonnetz/tonnetze.json: trace_transformations must be translate, reflect, rotate, embed, got {kinds}")
    return doc


def _is_chord_name(token: str) -> bool:
    try:
        parse_triad(token)
    except ValueError:
        return False
    return True


@lru_cache(maxsize=1)
def transformations_doc() -> dict[str, Any]:
    """The named transformations, checked: P, L, R, N, S, H are all there;
    every row's `utt` parses and its `system` is one of `systems`; a dualist
    row has a P, L, R `word` acting as its UTT and any other row none; every
    name (id and aliases) is a letter then letters and digits, no chord name,
    no `T5`, and unique without regard to case; every `example` is where the
    UTT takes its `from`."""
    doc = _load("transformations")
    rows = doc.get("transformations", [])
    systems = [s.get("id") for s in doc.get("systems", [])]
    ids = {r.get("id") for r in rows}
    need = set(PRIMITIVES) | set(COMPOUNDS)
    if not need <= ids:
        raise ValueError(f"tonnetz/transformations.json: missing {sorted(need - ids)}")
    names: dict[str, str] = {}
    for r in rows:
        rid = str(r["id"])
        where = f"tonnetz/transformations.json: {rid}"
        if r.get("system") not in systems:
            raise ValueError(f"{where}: system {r.get('system')!r} is none of {systems}")
        u = parse_utt(str(r.get("utt", "")))
        word = r.get("word")
        if rid in COMPOUNDS and word != COMPOUNDS[rid]:
            raise ValueError(f"{where}: must read {COMPOUNDS[rid]!r}")
        if rid in PRIMITIVES and word != rid:
            raise ValueError(f"{where}: the word of a primitive is itself")
        if u.dualist != (word is not None):
            raise ValueError(
                f"{where}: {u.text()} is {'' if u.dualist else 'not '}dualist, so it "
                f"{'needs' if u.dualist else 'has no'} a P, L, R `word`"
            )
        if word is not None and word_utt(parse_word(str(word), CORE)) != u:
            raise ValueError(f"{where}: {word} is {word_utt(parse_word(str(word), CORE)).text()}, not {u.text()}")
        for tok in (rid, *r.get("aliases", [])):
            if not NAME_RE.match(tok) or _TN_RE.match(tok.upper()) or _is_chord_name(tok):
                raise ValueError(f"{where}: {tok!r} cannot be a name in a word")
            if tok.upper() in names:
                raise ValueError(f"{where}: {tok!r} is already {names[tok.upper()]}")
            names[tok.upper()] = rid
        if "riemann_defined" in r and (r.get("system") != "riemann" or not isinstance(r["riemann_defined"], bool)):
            raise ValueError(f"{where}: `riemann_defined` is a yes or no on Riemann's own names")
        ex = r.get("example")
        if ex:
            start, end = parse_triad(ex["from"]), parse_triad(ex["to"])
            got = u.apply(start.triad)
            if got != end.triad:
                raise ValueError(f"{where}: of {ex['from']} is {got.name()}, not {ex['to']}")
    return doc


_vocabulary_memo: tuple[dict[str, Any], Vocabulary] | None = None


def vocabulary() -> Vocabulary:
    """CORE and every name in `transformations.json`: a dualist one stands
    for its word, any other for one step under its id. Built once per load of
    the data."""
    global _vocabulary_memo
    doc = transformations_doc()
    if _vocabulary_memo is not None and _vocabulary_memo[0] is doc:
        return _vocabulary_memo[1]
    tokens: dict[str, tuple[str, ...]] = dict(CORE.tokens)
    steps: dict[str, Utt] = {}
    for r in doc["transformations"]:
        rid = str(r["id"])
        if r.get("word") is not None:
            expansion = parse_word(str(r["word"]), CORE)
        else:
            steps[rid] = parse_utt(str(r["utt"]))
            expansion = (rid,)
        for tok in (rid, *r.get("aliases", [])):
            tokens[str(tok).upper()] = expansion
    v = Vocabulary(tokens=tokens, steps=steps)
    _vocabulary_memo = (doc, v)
    return v


def named_row(token: str) -> dict[str, Any] | None:
    """The row of transformations.json a name (id or alias, any case)
    belongs to, else None."""
    key = token.strip().lstrip("~").upper()
    for r in transformations_doc()["transformations"]:
        if key in (str(n).upper() for n in (r["id"], *r.get("aliases", []))):
            return dict(r)
    return None


def transformations_view() -> dict[str, Any]:
    """The named transformations as the browser reads them (GET
    /api/theory/tonnetz-transformations): the systems, Hook's notation, and
    per row its names, its UTT, its P, L, R word (or none), whether it is
    dualist, and what it does to C+ and c-."""
    doc = transformations_doc()
    c_major, c_minor = parse_triad("C+"), parse_triad("c-")
    rows = []
    for r in doc["transformations"]:
        u = parse_utt(str(r["utt"]))
        word = r.get("word")
        expanded = parse_word(str(word), CORE) if word is not None else (str(r["id"]),)
        rows.append({
            "id": r["id"],
            "aliases": list(r.get("aliases", [])),
            "label": r["label"],
            "german": r.get("german", ""),
            "system": r["system"],
            "utt": u.text(),
            "word": word,
            "dualist": u.dualist,
            "riemann_defined": r.get("riemann_defined"),
            "from_c_major": apply_word_spelled(expanded, c_major)[-1].name,
            "from_c_minor": apply_word_spelled(expanded, c_minor)[-1].name,
            "statement": r["statement"],
            "citations": r.get("citations", []),
        })
    return {
        "systems": doc.get("systems", []),
        "utt": doc.get("utt"),
        "order": doc.get("order"),
        "transformations": rows,
    }


@lru_cache(maxsize=1)
def cycles_doc() -> dict[str, Any]:
    doc = _load("cycles")
    for r in doc.get("cycles", []):
        start = parse_triad(r["start"]).triad
        word = parse_word(r["word"])
        path = apply_word(list(word) * int(r["period"]), start)
        if path[-1] != start:
            raise ValueError(f"tonnetz/cycles.json: {r['id']} does not return to {r['start']}")
        distinct = {t for t in path[:-1]}
        if len(distinct) != int(r["length"]):
            raise ValueError(f"tonnetz/cycles.json: {r['id']} visits {len(distinct)} triads, says {r['length']}")
    return doc


def convention() -> dict[str, Any]:
    """The convention a word is read in (the record `order` of
    transformations.json)."""
    order = transformations_doc().get("order")
    if not isinstance(order, dict):
        raise ValueError("tonnetz/transformations.json: `order` must be a record")
    return order
