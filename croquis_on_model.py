# SPDX-License-Identifier: GPL-3.0-or-later
# Croquis on model -- free-hand and geometric annotation over the model, as an
# IngeTrazo EXTENSION.
"""Croquis on model -- pencil, pen, brush, shapes and layers over the model.

The idea is Blender's Grease Pencil: draw with the mouse over the model,
keep the sketch in the document, and have it stay there. Two deliberate
differences, because IngeTrazo is a modeller and not a drawing program:

* **The strokes belong to the model, not to the screen.** Every point is
  stored in world metres, so a scribble made on a wall stays on the wall
  when you orbit, and is in the same place tomorrow. The width belongs to
  the model too: a width chosen in pixels is anchored to the zoom it was
  drawn at, so zooming in makes the stroke grow with the model and
  zooming out makes it shrink, keeping its proportion to the face.
* **A stroke lies in one plane**, the plane facing the camera through the
  point where the press landed. That is what ``drag_plane`` is for: the
  viewport keeps reading the cursor on that plane for the whole stroke, so
  the line does not wobble between a wall and the sky behind it.

What it gives you:

* **Croquis on model pencil** -- a graphite mark that sheds a little powder
  as it goes: grade (hard to soft), powder amount, spread and size, opacity,
  pressure variation, smudge, wobble and taper. The core breaks up like
  graphite on tooth, and loose powder specks settle around the line.
* **Croquis on model pen** -- press, drag, release: one stroke, one undo step. The
  brush is drawn as one continuous, antialiased path (a Catmull-Rom curve
  through the samples), so it is smooth end to end:   no dashes, no clipping pattern, no seams where two segments meet.
* **Croquis on model brush** -- a tool of its own, not a pen setting: a soft halo
  that fades to nothing, like a breath or a cloud of dust. No edge, no
  core line; the widest, faintest shell is the outer limit of the mark.
  A jitter control nudges each shell apart, so the mark reads as airbrush
  instead of a uniform band -- and the wobble is fixed per stroke, so it
  never shimmers as you orbit.
* **Croquis on model shapes** -- straight lines, polylines, rectangles, ellipses,
  circles, three-point arcs, regular polygons and stars, all on the plane
  you start them on, all with snapping (stroke ends, shape centres, a grid
  and 45 deg angle constraint with Shift). Drag to size, or click-click.
  Contour is Pen or None: with None a shape is only its filled colour
  zone, with no outline drawn around it.
* **Open or filled** -- every stroke can be filled. An open line that is
  filled is closed for the fill only: the outline stays open, as drawn.
* **Face to painting** -- after Shapes in the panel, select model faces,
  then turn each into a digital painting on the active layer: its contour
  (outer loop and holes, with the pencil, pen or brush settings), a fill
  painting (the face area, holes left empty, in the fill colour, opacity,
  gradient and pattern from Shapes -- the same fill settings, angled
  pattern textures and two-axis draggable gradient tone a filled shape
  uses; its Fill contour is None by default, or pencil, pen or brush
  when a contour is wanted around the fill), or a
  directional texture of parallel pencil, pen or brush marks clipped to the face at a manually chosen
  angle and spacing. The model face itself is not changed.
* **Instrument patterns** -- each of Pencil, Pen, Brush and Shapes can
  export its current settings as a JSON pattern file and import one back,
  so a way of working can be kept, shared and reused.
* **Pen and brush effects** -- line style (solid, dashed, dotted, dash-dot,
  double or sketchy), cap and join, opacity, tapered ends, grain, width
  variation and glow for the pen; tip shape, texture (smooth, grain,
  splatter, dry bristle or watercolor), scatter, grain, bristles, edge
  darkening and tapered ends for the brush. Effects are stored per stroke,
  so old drawings keep the look they were made with, and a face contour
  assumes the effects of the instrument chosen for it.
* **Croquis on model eraser** -- drag over strokes; they go on release, together.
* **Layers** -- as many as you like, each with a name, visibility, lock and
  opacity, painted bottom to top. Named drawings appear beneath their layer
  in the panel tree, listed top to bottom and draggable above or below one
  another to change their stacking order. They can be selected there and have
  independent visibility toggles. New strokes land on the active layer and
  the eraser only touches that layer.
* **Export** -- PNG (with a scale, transparent, white, dark or over the
  current view), SVG and the clipboard. A best-effort Sheet Composer bridge
  is included, but image insertion is not guaranteed by every IngeTrazo
  build. If the bridge is unavailable, export a PNG and add it with the
  Composer's Image tool.
* **Sheet visibility** -- Croquis marks are viewport overlays; they do not
  automatically appear in Sheet Composer layouts.
* Everything lives in the ``.igz`` (the extension's document data), so it
  travels with the project and survives Save/Open, undo and redo.

Install: copy this file into the plugins folder (Extensions > Open plugins
folder) and restart IngeTrazo -- 'Croquis on model' appears in the Extensions menu and
its tab in the side tray. The plugin API is 0.x: written against API 2.
"""
from __future__ import annotations

import json
import math
import os
import time
import uuid

from PySide6.QtCore import (
    QItemSelectionModel,
    QPointF,
    QRectF,
    Qt,
    Signal,
    QTimer,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QIcon,
    QImage,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QShortcut,
    QRadialGradient,
    QTransform,
    QVector3D,
)
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from tools.base import Tool, ToolContext

TAU = math.pi * 2.0

#: The name the panel and the menus use, in one place. The extension's
#: storage key stays 'scribble', so drawings saved before the rename open.
TITLE = "Croquis on model"

#: Bumped when the document layout changes; version 1 kept a flat
#: ``strokes`` list and is migrated on read.
DOC_VERSION = 5

#: The pen's palette: the label the panel shows and the colour a stroke
#: keeps for good.
PALETTE = (
    ("Red", "#d1433a"),
    ("Crimson", "#a32b3a"),
    ("Orange", "#e0872e"),
    ("Amber", "#e6a817"),
    ("Yellow", "#dfc02c"),
    ("Lime", "#a8c93a"),
    ("Green", "#3fa560"),
    ("Forest", "#2f7a52"),
    ("Teal", "#2b9c8f"),
    ("Cyan", "#2aa7cf"),
    ("Sky", "#6bb6e8"),
    ("Blue", "#3f7fd1"),
    ("Navy", "#2b4c8c"),
    ("Violet", "#8a5bd1"),
    ("Magenta", "#c04f9c"),
    ("Pink", "#e07a9a"),
    ("Brown", "#8a5a3c"),
    ("Sand", "#c9a878"),
    ("Grey", "#6b7280"),
    ("Black", "#20232a"),
    ("White", "#f4f4f1"),
)

#: The shapes the shapes tool can draw, and the label the panel shows.
SHAPES = (
    ("line", "Line"),
    ("polyline", "Polyline"),
    ("rect", "Rectangle"),
    ("ellipse", "Ellipse"),
    ("circle", "Circle"),
    ("arc", "Arc (3 points)"),
    ("polygon", "Regular polygon"),
    ("star", "Star"),
)

#: The pen always smooths its samples this much: the value is kept per
#: stroke so old drawings render exactly as they were made.
PEN_SMOOTH = 2

#: How hard the pen rounds the free-hand samples. The number is the
#: Catmull-Rom tangent factor: 1/6 is the textbook curve.
SMOOTH_TENSION = {1: 0.10, 2: 1.0 / 6.0, 3: 0.30}
#: How far apart (in pixels) the brush keeps its samples. Smoothing a
#: stroke sampled every 2.5 px changes nothing visible; dropping samples is
#: what makes the level tell.
SMOOTH_SPACING = {1: 0.0, 2: 4.0, 3: 9.0}
#: Extra Chaikin passes, for the very smooth levels.
SMOOTH_CHAIKIN = {1: 0, 2: 0, 3: 1}

#: Grid the snaps can fall on, in metres (0 = off).
GRID_CHOICES = (
    ("Grid off", 0.0),
    ("1 cm", 0.01),
    ("5 cm", 0.05),
    ("10 cm", 0.1),
    ("50 cm", 0.5),
    ("1 m", 1.0),
)

#: How close (in pixels) the eraser has to come to a stroke to take it.
PICK_PX = 6.0
#: How close (in pixels) a snap candidate has to be to win.
SNAP_PX = 10.0
#: Points closer than this on screen are dropped: a 60 Hz mouse would
#: otherwise store a few hundred points per centimetre of line.
MIN_STEP_PX = 2.5
MAX_TRACE_SPACING_PX = 18.0
#: A single stroke never keeps more than this many points.
MAX_POINTS = 4000
#: Initial fill opacity when a stroke is filled (Shapes opens at 100%).
FILL_ALPHA = 1.0

#: The pen, as the panel set it (this session's, not the document's).
_PEN = {
    "color": PALETTE[0][1],
    "width": 3,
    "fill": False,
    "fill_color": "",          # empty: the stroke's own colour
    "fill2": "",               # the far end of the fill gradient
    "fill_grad": "solid",
    "fill_pattern": "solid",
    "fill_tone": 0.5,          # gradient midpoint X (drag left/right)
    "fill_tone_y": 0.5,        # gradient midpoint Y (drag up/down)
    "fill_pattern_scale": 1.0,  # texture tile size, 1 = 8 px
    "fill_pattern_angle": 45.0,  # texture direction, degrees
    "fill_alpha": FILL_ALPHA,
    "turbulence": 0.0,
    "style": "solid", "cap": "round", "join": "round",
    "opacity": 1.0, "taper": 0.0, "grain": 0.0,
    "variation": 0.0, "glow": 0.0,
}
#: The pencil: graphite that sheds powder, kept apart from the pen.
_PENCIL = {"color": "#343941", "width": 2.0, "hardness": 0.50,
           "powder": 0.45, "spread": 0.35, "powder_size": 0.40,
           "opacity": 0.90, "pressure": 0.35, "smudge": 0.25,
           "wobble": 0.15, "taper": 0.25}
#: Pencil grades, hard to soft: label and hardness (1 = hardest).
PENCIL_GRADES = (("9H", 0.95), ("6H", 0.85), ("4H", 0.75), ("2H", 0.65),
                 ("H", 0.57), ("HB", 0.50), ("B", 0.43), ("2B", 0.35),
                 ("4B", 0.25), ("6B", 0.15), ("9B", 0.05))


def _nearest_pencil_grade(value) -> float:
    """The grade hardness nearest ``value`` (HB when unusable).

    The panel offers grades only, so a pattern file carrying a
    hardness between grades lands on the nearest one instead of
    falling back to the first entry, 9H.
    """
    try:
        hardness = float(value)
    except (TypeError, ValueError):
        return 0.50
    return min((grade for _label, grade in PENCIL_GRADES),
               key=lambda grade: abs(grade - hardness))
#: The shapes tool's own settings.
_SHAPE = {"kind": "line", "sides": 6, "contour": "pen"}  # pen or none
#: The brush: a soft halo, kept apart from the pen on purpose.
_BRUSH = {"color": "#3f7fd1", "width": 34.0, "soft": 0.75, "alpha": 0.55,
          "profile": "even", "jitter": 0.30,
          "color2": "", "grad": "off",
          "tip": "round", "texture": "smooth", "scatter": 0.0,
          "grain": 0.0, "bristle": 0.0, "edge": 0.0, "taper": 0.0}
#: Higher trace speed skips more small movements for straighter freehand marks.
_TRACE = {"speed": 0}
#: Which instrument a face contour assumes: the pen or the brush.
_FACE_CONTOUR = {"tool": "pen", "fill_tool": "none"}  # fill: none/pencil/pen/brush
#: Directional face texture: instrument, manual angle in the face plane
#: (0 degrees along the face's longest edge) and spacing as a fraction
#: of the face diagonal.
_TEXTURE = {"tool": "pen", "angle": 45.0, "spacing": 0.08}

#: How a filled shape is coloured: one colour, or from one to another.
FILL_GRADIENTS = (
    ("Solid", "solid"),
    ("Linear", "linear"),
    ("Radial", "radial"),
)
#: How the halo is coloured: one colour, or from the middle outwards.
BRUSH_GRADIENTS = (
    ("Off", "off"),
    ("Outward", "out"),
)
FILL_GRADIENT_NAMES = frozenset(value for _label, value in FILL_GRADIENTS)
# The angle parameter economises the directional textures: one Lines
# type is horizontal at 0 degrees, vertical at 90 and diagonal at
# 45/-45; one Crossed lines type is a grid at 0 and a crosshatch at 45.
# The angle rotates every other texture too, so no rotated duplicate
# type is needed.
FILL_PATTERNS = (("Solid", "solid"), ("Lines", "lines"),
                 ("Crossed lines", "crossed"),
                 ("Dots", "dots"), ("Stipple", "stipple"),
                 ("Checker", "checker"), ("Waves", "waves"),
                 ("Zigzag", "zigzag"), ("Brick", "brick"),
                 ("Scales", "scales"))
FILL_PATTERN_NAMES = frozenset(value for _label, value in FILL_PATTERNS)
#: Fill patterns from before the angle parameter, as (type, angle), so
#: old drawings, presets and pattern files keep their exact direction.
LEGACY_FILL_PATTERNS = {
    "diagonal": ("lines", -45.0),
    "horizontal": ("lines", 0.0),
    "vertical": ("lines", 90.0),
    "crosshatch": ("crossed", -45.0),
    "grid": ("crossed", 0.0),
}


def _fill_pattern_angle(value, default=0.0) -> float:
    """A texture angle in degrees, normalised to -180..180."""
    try:
        angle = float(value)
    except (TypeError, ValueError):
        angle = float(default)
    return (angle + 180.0) % 360.0 - 180.0


def _migrated_fill_pattern(pattern, angle=None):
    """``(pattern, angle)`` for current or pre-angle fill settings."""
    name = str(pattern or "solid")
    if name in LEGACY_FILL_PATTERNS:
        migrated, legacy_angle = LEGACY_FILL_PATTERNS[name]
        return migrated, _fill_pattern_angle(
            legacy_angle if angle is None else angle, legacy_angle)
    if name not in FILL_PATTERN_NAMES:
        name = "solid"
    return name, _fill_pattern_angle(0.0 if angle is None else angle)


def _migrated_pattern_scale(pattern, angle, scale) -> float:
    """Pattern scale for current or pre-angle fill settings.

    The old diagonal and crosshatch tiles stepped one tile along the
    edge, so their lines sat tile/sqrt(2) apart measured across them.
    Lines and Crossed lines space by the tile across the angle, so a
    migrated diagonal keeps its old density at 71% of its old scale.
    """
    value = max(0.25, min(3.0, _num(scale, 1.0)))
    if angle is None and str(pattern or "") in ("diagonal", "crosshatch"):
        value = max(0.25, min(3.0, value / math.sqrt(2.0)))
    return value
BRUSH_GRADIENT_NAMES = frozenset(value for _label, value in BRUSH_GRADIENTS)
PEN_STYLES = (("Solid", "solid"), ("Dashed", "dashed"),
              ("Dotted", "dotted"), ("Dash-dot", "dashdot"),
              ("Double", "double"), ("Sketchy", "sketchy"))
PEN_STYLE_NAMES = frozenset(v for _l, v in PEN_STYLES)
PEN_CAPS = (("Round", "round"), ("Square", "square"), ("Flat", "flat"))
PEN_JOINS = (("Round", "round"), ("Bevel", "bevel"), ("Miter", "miter"))
BRUSH_TIPS = (("Round", "round"), ("Flat", "flat"), ("Chisel", "chisel"))
BRUSH_TEXTURES = (("Smooth", "smooth"), ("Grain", "grain"),
                  ("Splatter", "splatter"), ("Dry bristle", "dry"),
                  ("Watercolor", "watercolor"))
BRUSH_TIP_NAMES = frozenset(v for _l, v in BRUSH_TIPS)
BRUSH_TEXTURE_NAMES = frozenset(v for _l, v in BRUSH_TEXTURES)
_FX_NUM = (("tp", 0.0), ("gr", 0.0), ("vr", 0.0), ("gl", 0.0),
           ("sc", 0.0), ("br", 0.0), ("ed", 0.0),
           ("pw", 0.45), ("ps", 0.35), ("pz", 0.40),
           ("hd", 0.50), ("sm", 0.25))


def _fx01(value, default=0.0):
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return default


def _pen_fx():
    """The pen effects as stroke fields, from the panel settings."""
    return {"ls": _PEN["style"] if _PEN["style"] in PEN_STYLE_NAMES
            else "solid",
            "cap": _PEN["cap"], "join": _PEN["join"],
            "a": max(0.05, min(1.0, float(_PEN["opacity"]))),
            "tp": _fx01(_PEN["taper"]), "gr": _fx01(_PEN["grain"]),
            "vr": _fx01(_PEN["variation"]), "gl": _fx01(_PEN["glow"])}


def _pencil_fx():
    """The pencil effects as stroke fields, from the panel settings."""
    return {"a": max(0.05, min(1.0, float(_PENCIL["opacity"]))),
            "tp": _fx01(_PENCIL["taper"]), "vr": _fx01(_PENCIL["pressure"]),
            "pw": _fx01(_PENCIL["powder"]), "ps": _fx01(_PENCIL["spread"]),
            "pz": _fx01(_PENCIL["powder_size"]),
            "hd": _fx01(_PENCIL["hardness"], 0.5),
            "sm": _fx01(_PENCIL["smudge"])}


def _brush_fx():
    """The brush effects as stroke fields, from the panel settings."""
    return {"tip": _BRUSH["tip"] if _BRUSH["tip"] in BRUSH_TIP_NAMES
            else "round",
            "tx": _BRUSH["texture"]
            if _BRUSH["texture"] in BRUSH_TEXTURE_NAMES else "smooth",
            "sc": _fx01(_BRUSH["scatter"]), "gr": _fx01(_BRUSH["grain"]),
            "br": _fx01(_BRUSH["bristle"]), "ed": _fx01(_BRUSH["edge"]),
            "tp": _fx01(_BRUSH["taper"])}

def _fill_snapshot(fallback_color: str = "") -> dict:
    """The Shapes fill settings as stroke fields, in one place.

    A filled shape and a Convert face Fill painting take exactly this
    snapshot -- colour, second colour, gradient, two-axis draggable tone,
    pattern texture, pattern angle and pattern scale -- so the two
    always run in parallel: what the panel shows is what both produce. ``fallback``
    resolves an empty fill colour for the face, whose outline is
    "none" and so has no colour of its own to fall back to.
    """
    return {"fc": str(_PEN["fill_color"] or fallback_color or ""),
            "fc2": str(_PEN["fill2"] or ""),
            "fg": str(_PEN["fill_grad"] or "solid"),
            "fp": _migrated_fill_pattern(
                _PEN["fill_pattern"],
                _PEN.get("fill_pattern_angle"))[0],
            "fa": _migrated_fill_pattern(
                _PEN["fill_pattern"],
                _PEN.get("fill_pattern_angle"))[1],
            "ft": max(0.05, min(0.95, _num(_PEN.get("fill_tone"), 0.5))),
            "fty": max(0.05, min(
                0.95, _num(_PEN.get("fill_tone_y"), 0.5))),
            "fs": max(0.25, min(3.0,
                                _num(_PEN.get("fill_pattern_scale"), 1.0)))}


#: How the halo falls away. The profile decides how much of the width stays
#: dense at full softness, how fast each shell outwards fades, and how many
#: shells it takes to get there.
PROFILES = (
    ("Concentrated", "tight"),
    ("Balanced", "even"),
    ("Diffuse", "soft"),
)
#: 'Concentrated' keeps a narrow dense middle and dies quickly; 'diffuse'
#: keeps most of the width dense and fades slowly. The core drop is how
#: much of the width softness takes away from the dense middle.
PROFILE_CORE_DROP = {"tight": 0.86, "even": 0.70, "soft": 0.35}
PROFILE_DECAY = {"tight": 0.48, "even": 0.58, "soft": 0.67}
#: Enough shells that the steps between them stop being visible: each one
#: is a ring of constant transparency, and too few read as banding.
PROFILE_STEPS = {"tight": 9, "even": 12, "soft": 16}
PROFILE_NAMES = frozenset(PROFILE_CORE_DROP)
#: Snapping.
_SNAP = {"grid": 0.0}
#: Whether the annotations are drawn at all.
_SHOW = {"visible": True}
#: Export defaults.
_EXPORT = {"scale": 4.0, "background": "transparent"}
#: Whether the last render got the viewport's own frame (for 'Model +
#: annotations'); the export says so when it did not.
_LAST = {"frame": False}
#: Which layer new strokes land on (session state, keyed by layer id).
_ACTIVE = {"id": None}
#: Active drawing plane is session state; plane definitions live in the document.
_DRAWING_PLANE = {"scene": None, "id": None}

#: The sheet-composer bridge, once ``_register_sheet`` has run.
_SHEET = {"hooked": False, "method": "", "error": "", "api": ""}

#: The ExtensionApp, from setup(). The tools need it to write the document.
_APP = None

#: Parsed document, memoised per scene version: an overlay runs sixty times
#: a second and re-reading every point of every stroke each frame would be
#: the slowest thing in the plugin.
_CACHE: dict = {"key": None, "doc": None}


# ---------------------------------------------------------------------------
# The document: layers
# ---------------------------------------------------------------------------

def _raw(app, scene):
    """This extension's value in ``scene`` (read in place, never mutated)."""
    data = getattr(scene, "plugin_data", {}) or {}
    return data.get(getattr(app, "key", "scribble"))


def _series(value):
    return value if isinstance(value, (list, tuple)) else []


def _point(raw):
    """``(x, y, z)`` from anything that looks like a point, or ``None``."""
    try:
        return (float(raw[0]), float(raw[1]), float(raw[2]))
    except (TypeError, ValueError, IndexError, KeyError):
        return None


def _num(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _clean_stroke(raw) -> dict | None:
    """One stroke, or ``None`` when it is not a usable one."""
    if not isinstance(raw, dict):
        return None
    pts = []
    for p in _series(raw.get("p")):
        got = _point(p)
        if got is not None:
            pts.append(got)
    if len(pts) < 2:
        return None
    contours = []
    for raw_contour in _series(raw.get("contours")):
        contour = [point for point in (_point(p) for p in _series(raw_contour))
                   if point is not None]
        if len(contour) >= 2:
            contours.append(contour)
    normal = _point(raw.get("normal"))
    if normal is not None:
        length = math.sqrt(sum(value * value for value in normal))
        normal = (tuple(value / length for value in normal)
                  if length > 1e-9 else None)
    try:
        width = float(raw.get("w", _PEN["width"]))
    except (TypeError, ValueError):
        width = float(_PEN["width"])
    # Pixels per metre at the zoom the stroke was drawn at. Missing in
    # drawings made before widths belonged to the model: None anchors
    # the stroke at the scale it is first seen at, so it keeps the
    # look it had and scales with the zoom from then on.
    try:
        width_scale = float(raw.get("ws"))
    except (TypeError, ValueError):
        width_scale = 0.0
    if not 1e-6 < width_scale < 1e9:
        width_scale = None
    try:
        fill = float(raw.get("fill", 0.0))
    except (TypeError, ValueError):
        fill = 0.0
    try:
        smooth = int(raw.get("smooth", 0))
    except (TypeError, ValueError):
        smooth = 0
    try:
        soft = float(raw.get("soft", 0.0))
    except (TypeError, ValueError):
        soft = 0.0
    try:
        jitter = float(raw.get("jt", 0.0))
    except (TypeError, ValueError):
        jitter = 0.0
    try:
        opacity = float(raw.get("a", 0.95))
    except (TypeError, ValueError):
        opacity = 0.95
    profile = str(raw.get("pf") or "even")
    if profile not in PROFILE_NAMES:
        profile = "even"
    fill_grad = str(raw.get("fg") or "solid")
    if fill_grad not in FILL_GRADIENT_NAMES:
        fill_grad = "solid"
    fill_pattern, fill_angle = _migrated_fill_pattern(
        raw.get("fp"), raw.get("fa") if "fa" in raw else None)
    brush_grad = str(raw.get("bg") or "off")
    if brush_grad not in BRUSH_GRADIENT_NAMES:
        brush_grad = "off"
    return {
        "id": str(raw.get("id") or ""),
        "name": str(raw.get("name") or "")[:60],
        "visible": bool(raw.get("visible", True)),
        "c": str(raw.get("c") or _PEN["color"]),
        "w": max(0.5, min(
            200.0 if soft > 0.01 or str(raw.get("kind") or "") in
            ("brush", "face_contour_brush", "face_texture_brush")
            else 40.0, width)),
        "ws": width_scale,
        "p": pts,
        "contours": contours,
        "normal": normal,
        "kind": str(raw.get("kind") or "free"),
        "fc": str(raw.get("fc") or ""),
        "fc2": str(raw.get("fc2") or ""),
        "fg": fill_grad,
        "fp": fill_pattern,
        "fa": fill_angle,
        "ft": max(0.05, min(0.95, _num(raw.get("ft"), 0.5))),
        # Missing in drawings made before the vertical tone scale:
        # None keeps their exact old gradient geometry.
        "fty": (None if raw.get("fty") is None else
                max(0.05, min(0.95, _num(raw.get("fty"), 0.5)))),
        "fs": _migrated_pattern_scale(
            raw.get("fp"), raw.get("fa") if "fa" in raw else None,
            raw.get("fs")),
        "c2": str(raw.get("c2") or ""),
        "bg": brush_grad,
        "fill": max(0.0, min(1.0, fill)),
        "closed": bool(raw.get("closed", False)),
        "smooth": max(0, min(3, smooth)),
        "soft": max(0.0, min(1.0, soft)),
        "a": max(0.05, min(1.0, opacity)),
        "pf": profile,
        "jt": max(0.0, min(1.0, jitter)),
        "ls": (str(raw.get("ls") or "solid")
               if str(raw.get("ls") or "solid") in PEN_STYLE_NAMES
               else "solid"),
        "cap": (str(raw.get("cap") or "round")
                if str(raw.get("cap") or "round")
                in ("round", "square", "flat") else "round"),
        "join": (str(raw.get("join") or "round")
                 if str(raw.get("join") or "round")
                 in ("round", "bevel", "miter") else "round"),
        "tip": (str(raw.get("tip") or "round")
                if str(raw.get("tip") or "round") in BRUSH_TIP_NAMES
                else "round"),
        "tx": (str(raw.get("tx") or "smooth")
               if str(raw.get("tx") or "smooth") in BRUSH_TEXTURE_NAMES
               else "smooth"),
        "txtool": (str(raw.get("txtool") or "")
                   if str(raw.get("txtool") or "") in
                   ("pencil", "pen", "brush") else ""),
        "txangle": max(-180.0, min(180.0, _num(raw.get("txangle"), 45.0))),
        "txspacing": max(0.01, min(0.50, _num(raw.get("txspacing"), 0.08))),
        **{key: _fx01(raw.get(key), default)
           for key, default in _FX_NUM},
    }


def new_layer(name: str = "Layer") -> dict:
    """A fresh, empty layer."""
    return {
        "id": uuid.uuid4().hex[:8],
        "name": str(name),
        "visible": True,
        "locked": False,
        "opacity": 1.0,
        "strokes": [],
    }


def _name_stroke(layer: dict, stroke: dict) -> None:
    """Give a drawing a stable, readable name within its layer."""
    if str(stroke.get("name") or "").strip():
        return
    labels = {
        "free": "Pen stroke",
        "pencil": "Pencil stroke",
        "brush": "Brush stroke",
        "line": "Line",
        "polyline": "Polyline",
        "rect": "Rectangle",
        "ellipse": "Ellipse",
        "circle": "Circle",
        "arc": "Arc",
        "polygon": "Polygon",
        "star": "Star",
        "boolean": "Combined shape",
        "face_contour": "Face contour",
        "face_contour_brush": "Face brush contour",
        "face_contour_pencil": "Face pencil contour",
        "face_fill": "Face fill",
        "face_texture_pencil": "Face pencil texture",
        "face_texture": "Face pen texture",
        "face_texture_brush": "Face brush texture",
        "partial": "Partial stroke",
    }
    kind = str(stroke.get("kind") or "free")
    base = labels.get(kind, kind.replace("_", " ").title() or "Stroke")
    prefix = f"{base} "
    highest = 0
    for existing in layer["strokes"]:
        name = str(existing.get("name") or "")
        if name.startswith(prefix):
            try:
                highest = max(highest, int(name[len(prefix):]))
            except ValueError:
                continue
    stroke["name"] = f"{base} {highest + 1}"


def _clean_layer(raw, index: int) -> dict | None:
    if not isinstance(raw, dict):
        return None
    try:
        opacity = float(raw.get("opacity", 1.0))
    except (TypeError, ValueError):
        opacity = 1.0
    strokes = []
    for st in _series(raw.get("strokes")):
        clean = _clean_stroke(st)
        if clean is not None:
            _name_stroke({"strokes": strokes}, clean)
            strokes.append(clean)
    return {
        "id": str(raw.get("id") or uuid.uuid4().hex[:8]),
        "name": str(raw.get("name") or f"Layer {index + 1}"),
        "visible": bool(raw.get("visible", True)),
        "locked": bool(raw.get("locked", False)),
        "opacity": max(0.0, min(1.0, opacity)),
        "strokes": strokes,
    }


def _clean_plane(raw, index: int) -> dict | None:
    """A named drawing plane with a normalized 3D normal."""
    if not isinstance(raw, dict):
        return None
    origin = _point(raw.get("origin"))
    normal = _point(raw.get("normal"))
    if origin is None or normal is None:
        return None
    length = math.sqrt(sum(value * value for value in normal))
    if length < 1e-9:
        normal = (0.0, 0.0, 1.0)
    else:
        normal = tuple(value / length for value in normal)
    raw_size = raw.get("size")
    try:
        size = None if raw_size is None else max(0.1, float(raw_size))
    except (TypeError, ValueError):
        size = None
    return {"id": str(raw.get("id") or uuid.uuid4().hex[:8]),
            "name": str(raw.get("name") or f"Plane {index + 1}")[:60],
            "origin": origin, "normal": normal, "size": size,
            "visible": bool(raw.get("visible", True))}


def active_drawing_plane(app, scene=None):
    """The activated saved plane for this scene, or None for auto depth."""
    if app is None:
        return None
    scene = scene or getattr(app, "scene", None)
    if scene is None or _DRAWING_PLANE["scene"] != id(scene):
        return None
    ident = _DRAWING_PLANE.get("id")
    if not ident:
        return None
    return next((plane for plane in document(app, scene)["planes"]
                 if plane["id"] == ident), None)


def _clean_doc(raw) -> dict:
    """The document's layers and planes, migrating flat version-1 strokes."""
    layers = []
    planes = []
    if isinstance(raw, dict):
        for i, plane in enumerate(_series(raw.get("planes"))):
            clean = _clean_plane(plane, i)
            if clean is not None:
                planes.append(clean)
        for i, lay in enumerate(_series(raw.get("layers"))):
            layer = _clean_layer(lay, i)
            if layer is not None:
                layers.append(layer)
        if not layers:
            # version 1: one flat list, every stroke on a single layer.
            old = [st for st in (_clean_stroke(s)
                                 for s in _series(raw.get("strokes"))) if st]
            if old:
                layer = new_layer("Annotations")
                for stroke in old:
                    _name_stroke(layer, stroke)
                    layer["strokes"].append(stroke)
                layers.append(layer)
    if not layers:
        layers = [new_layer("Annotations")]
    return {"layers": layers, "planes": planes}


def document(app, scene=None) -> dict:
    """The parsed document (memoised on the scene's version)."""
    if app is None:
        return _clean_doc(None)
    if scene is None:
        scene = getattr(app, "scene", None)
    if scene is None:
        return _clean_doc(None)
    key = (id(scene), getattr(scene, "version", 0))
    if _CACHE["key"] == key and _CACHE["doc"] is not None:
        return _CACHE["doc"]
    doc = _clean_doc(_raw(app, scene))
    _CACHE["key"] = key
    _CACHE["doc"] = doc
    return doc


def _dump(doc) -> dict:
    """The document as plain, JSON-friendly data for ``set_document_data``."""
    layers = []
    for lay in doc.get("layers", []):
        layers.append({
            "id": lay["id"],
            "name": lay["name"],
            "visible": bool(lay["visible"]),
            "locked": bool(lay["locked"]),
            "opacity": round(float(lay["opacity"]), 3),
            "strokes": [{
                "id": s["id"],
                "name": s["name"],
                "visible": bool(s.get("visible", True)),
                "c": s["c"],
                "fc": str(s.get("fc") or ""),
                "fc2": str(s.get("fc2") or ""),
                "fg": str(s.get("fg") or "solid"),
                "fp": _migrated_fill_pattern(
                    s.get("fp"),
                    s.get("fa") if "fa" in s else None)[0],
                "fa": round(_migrated_fill_pattern(
                    s.get("fp"),
                    s.get("fa") if "fa" in s else None)[1], 3),
                "ft": round(max(0.05, min(
                    0.95, _num(s.get("ft"), 0.5))), 3),
                "fty": (None if s.get("fty") is None else
                        round(max(0.05, min(
                            0.95, _num(s.get("fty"), 0.5))), 3)),
                "fs": round(max(0.25, min(
                    3.0, _num(s.get("fs"), 1.0))), 3),
                "normal": (None if s.get("normal") is None
                           else [round(value, 6)
                                 for value in s["normal"]]),
                "contours": [[[round(x, 4), round(y, 4), round(z, 4)]
                               for x, y, z in contour]
                              for contour in (s.get("contours") or [])],
                "c2": str(s.get("c2") or ""),
                "bg": str(s.get("bg") or "off"),
                "w": round(float(s["w"]), 2),
                "ws": (None if not s.get("ws")
                       else float(f"{float(s['ws']):.6g}")),
                "kind": s["kind"],
                "fill": round(float(s["fill"]), 3),
                "closed": bool(s["closed"]),
                "smooth": int(s["smooth"]),
                "soft": round(float(s.get("soft") or 0.0), 3),
                "a": round(float(s.get("a") or 1.0), 3),
                "pf": str(s.get("pf") or "even"),
                "jt": round(float(s.get("jt") or 0.0), 3),
                "ls": str(s.get("ls") or "solid"),
                "cap": str(s.get("cap") or "round"),
                "join": str(s.get("join") or "round"),
                "tip": str(s.get("tip") or "round"),
                "tx": str(s.get("tx") or "smooth"),
                "txtool": str(s.get("txtool") or ""),
                "txangle": round(float(s.get("txangle") or 0.0), 3),
                "txspacing": round(float(s.get("txspacing") or 0.08), 4),
                **{key: round(_fx01(s.get(key), default), 3)
                   for key, default in _FX_NUM},
                "p": [[round(x, 4), round(y, 4), round(z, 4)]
                      for x, y, z in s["p"]],
            } for s in lay["strokes"]],
        })
    planes = [{"id": plane["id"], "name": plane["name"],
               "origin": [round(value, 4) for value in plane["origin"]],
               "normal": [round(value, 6) for value in plane["normal"]],
               "size": (None if plane.get("size") is None
                        else round(float(plane["size"]), 3)),
               "visible": bool(plane["visible"])}
              for plane in doc.get("planes", [])]
    return {"version": DOC_VERSION, "layers": layers, "planes": planes}


def _store(app, doc) -> None:
    """Replace the document -- ONE undo step (set_document_data)."""
    if app is None:
        return
    app.set_document_data(_dump(doc))
    _CACHE["key"] = None            # the version may not have moved yet


def active_layer(doc) -> dict:
    """The layer new strokes land on, resolved against the document."""
    layers = doc.setdefault("layers", [])
    if not layers:
        layer = new_layer("Annotations")
        layers.append(layer)
        _ACTIVE["id"] = layer["id"]
        return layer
    for lay in layers:
        if lay["id"] == _ACTIVE["id"]:
            return lay
    _ACTIVE["id"] = layers[-1]["id"]
    return layers[-1]


def writable_layer(app, scene) -> dict | None:
    """The active layer, or ``None`` when it is hidden or locked."""
    layer = active_layer(document(app, scene))
    if layer["locked"] or not layer["visible"]:
        return None
    return layer


def all_strokes(app, scene=None) -> list:
    """Every visible stroke, bottom to top (for snapping)."""
    out = []
    for lay in document(app, scene)["layers"]:
        if lay["visible"]:
            out.extend(_visible_strokes(lay))
    return out


def _visible_strokes(layer: dict) -> list:
    """The drawings enabled individually within a layer."""
    return [stroke for stroke in layer["strokes"]
            if stroke.get("visible", True)]


def strokes_of(app, scene=None) -> list:
    """Compatibility helper: every visible stroke of the document."""
    return all_strokes(app, scene)


def total_strokes(app, scene=None) -> int:
    return sum(len(lay["strokes"]) for lay in document(app, scene)["layers"])


def _trace_spacing_px() -> float:
    speed = max(0.0, min(100.0, float(_TRACE["speed"]))) / 100.0
    return MIN_STEP_PX + (MAX_TRACE_SPACING_PX - MIN_STEP_PX) * speed


def _append_stroke(app, scene, stroke) -> bool:
    """Add ``stroke`` to the active layer and commit it, or say why not."""
    _stamp_width_scale(getattr(app, "viewport", None), stroke)
    doc = document(app, scene)
    layer = active_layer(doc)
    if layer["locked"] or not layer["visible"]:
        return False
    _name_stroke(layer, stroke)
    layer["strokes"].append(stroke)
    _store(app, doc)
    return True


def _append_strokes(app, scene, strokes) -> bool:
    """Add several strokes to the active layer as ONE undo step."""
    for stroke in strokes:
        _stamp_width_scale(getattr(app, "viewport", None), stroke)
    doc = document(app, scene)
    layer = active_layer(doc)
    if layer["locked"] or not layer["visible"]:
        return False
    for stroke in strokes:
        _name_stroke(layer, stroke)
        layer["strokes"].append(stroke)
    _store(app, doc)
    return True


# ---------------------------------------------------------------------------
# Face to painting: a model face becomes a croquis drawing
# ---------------------------------------------------------------------------

def _vertex_tuple(vertex):
    """``(x, y, z)`` from a vertex, a QVector3D or a plain sequence."""
    if vertex is None:
        return None
    try:
        values = []
        for axis in ("x", "y", "z"):
            value = getattr(vertex, axis)
            values.append(float(value() if callable(value) else value))
        return tuple(values)
    except (AttributeError, TypeError, ValueError):
        pass
    return _point(vertex)


def _loop_tuples(raw):
    """One face loop as point tuples, without a repeated closing point."""
    try:
        points = [_vertex_tuple(vertex) for vertex in list(raw or [])]
    except TypeError:
        return []
    points = [point for point in points if point is not None]
    out = []
    for point in points:
        if not out or math.dist(point, out[-1]) > 1e-9:
            out.append(point)
    while len(out) > 1 and math.dist(out[0], out[-1]) <= 1e-9:
        out.pop()
    return out if len(out) >= 3 else []


def _face_loops(face):
    """``(outer, holes)`` point loops of a face, in its own coordinates."""
    raw = getattr(face, "vertices", None)
    if raw is None:
        raw = getattr(face, "loop", None)
    if raw is None:
        try:
            raw = list(face)
        except TypeError:
            return None
    outer = _loop_tuples(raw)
    if not outer:
        return None
    raw_holes = getattr(face, "holes", None)
    if raw_holes is None:
        raw_holes = getattr(face, "hole_loops", None)
    holes = []
    try:
        hole_items = list(raw_holes or [])
    except TypeError:
        hole_items = []
    for raw_loop in hole_items:
        loop = _loop_tuples(raw_loop)
        if loop:
            holes.append(loop)
    return outer, holes


def _is_face_like(item) -> bool:
    """True when a selected item is a face, not a group or an edge."""
    if item is None or getattr(item, "mesh", None) is not None:
        return False
    if getattr(item, "vertices", None) is not None:
        return True
    return (getattr(item, "loop", None) is not None
            and getattr(item, "attrs", None) is not None)


def _mesh_faces(mesh):
    try:
        return list(getattr(mesh, "faces", None) or [])
    except TypeError:
        return []


def _placements(group):
    """``(placement, matrix)`` pairs for a group and what it contains."""
    try:
        from core.group import iter_placements
    except Exception:  # noqa: BLE001 - older build: walk it directly
        iter_placements = None
    if iter_placements is not None:
        try:
            result = [(placement, matrix)
                      for placement, matrix in iter_placements(group)]
            if result:
                return result
        except Exception:  # noqa: BLE001 - fall through to the walk
            pass
    result = []
    stack = [group]
    seen = set()
    while stack:
        item = stack.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        result.append((item, getattr(item, "xform", None)))
        try:
            stack.extend(list(getattr(item, "children", None) or []))
        except TypeError:
            pass
    return result


def _map_point(matrix, point):
    """A point through a placement matrix; unchanged without one."""
    if matrix is None:
        return point
    try:
        mapped = matrix.map(QVector3D(*point))
    except Exception:  # noqa: BLE001 - a matrix spelling we do not know
        return point
    return _vertex_tuple(mapped) or point


def _selected_face_loops(scene):
    """World-space ``(outer, holes)`` for every selected model face.

    A selected face is found in its owning group so an instanced or
    moved group contributes world coordinates, not local ones; a face
    in no group (loose mesh, open group) is already in world space.
    A selected group contributes all of its faces. Edges and other
    selection items are ignored.
    """
    try:
        selected = list(getattr(scene, "selection", None) or [])
    except TypeError:
        selected = []
    if not selected:
        return []
    wanted = {id(item) for item in selected if _is_face_like(item)}
    found = {}
    grouped = []
    try:
        groups = list(getattr(scene, "groups", None) or [])
    except TypeError:
        groups = []
    for group in groups:
        for placement, matrix in _placements(group):
            for face in _mesh_faces(getattr(placement, "mesh", None)):
                if id(face) in wanted and id(face) not in found:
                    loops = _face_loops(face)
                    if loops is not None:
                        found[id(face)] = (
                            [_map_point(matrix, p) for p in loops[0]],
                            [[_map_point(matrix, p) for p in loop]
                             for loop in loops[1]])
            if any(item is placement for item in selected):
                grouped.append((placement, matrix))
    out = [found[id(item)] for item in selected
           if id(item) in found]
    for item in selected:
        if _is_face_like(item) and id(item) not in found:
            loops = _face_loops(item)
            if loops is not None:
                out.append(loops)
    seen_faces = set()
    for placement, matrix in grouped:
        for face in _mesh_faces(getattr(placement, "mesh", None)):
            if id(face) in seen_faces:
                continue
            seen_faces.add(id(face))
            loops = _face_loops(face)
            if loops is not None:
                out.append(([_map_point(matrix, p) for p in loops[0]],
                            [[_map_point(matrix, p) for p in loop]
                             for loop in loops[1]]))
    return out


def _loops_normal(outer):
    """The face plane normal by Newell's method, or None if degenerate."""
    nx = ny = nz = 0.0
    for a, b in zip(outer, outer[1:] + outer[:1]):
        nx += (a[1] - b[1]) * (a[2] + b[2])
        ny += (a[2] - b[2]) * (a[0] + b[0])
        nz += (a[0] - b[0]) * (a[1] + b[1])
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length <= 1e-12:
        return None
    return (nx / length, ny / length, nz / length)


def _texture_segments(outer, holes, angle_degrees: float,
                      spacing_fraction: float):
    """Parallel texture marks clipped to a face, holes left empty.

    The direction is manual: ``angle_degrees`` in the face plane, with
    0 degrees along the face's longest edge. Spacing is a fraction of
    the face diagonal, so the same setting reads alike on small and
    large faces. Returns world-space ``(a, b)`` segments; every segment
    lies inside the outer loop and outside every hole (even-odd pairing
    of the line crossings with all loops).
    """
    normal = _loops_normal(outer)
    if normal is None or len(outer) < 3:
        return []
    # Local axes: u along the longest outer edge, v in the plane.
    longest = None
    for a, b in zip(outer, outer[1:] + outer[:1]):
        edge = tuple(b[i] - a[i] for i in range(3))
        length = math.sqrt(sum(v * v for v in edge))
        if length > 1e-12 and (longest is None or length > longest[0]):
            longest = (length, tuple(v / length for v in edge))
    if longest is None:
        return []
    u = longest[1]
    v = (normal[1] * u[2] - normal[2] * u[1],
         normal[2] * u[0] - normal[0] * u[2],
         normal[0] * u[1] - normal[1] * u[0])
    origin = outer[0]

    def local(point):
        rel = tuple(point[i] - origin[i] for i in range(3))
        return (sum(rel[i] * u[i] for i in range(3)),
                sum(rel[i] * v[i] for i in range(3)))

    loops = [[local(point) for point in loop]
             for loop in [outer] + list(holes or []) if len(loop) >= 3]
    if not loops:
        return []
    xs = [point[0] for point in loops[0]]
    ys = [point[1] for point in loops[0]]
    diagonal = math.hypot(max(xs) - min(xs), max(ys) - min(ys))
    if diagonal <= 1e-12:
        return []
    spacing = max(0.01, min(0.50, float(spacing_fraction))) * diagonal
    angle = math.radians(max(-180.0, min(180.0, float(angle_degrees))))
    direction = (math.cos(angle), math.sin(angle))
    across = (-direction[1], direction[0])
    offsets = [point[0] * across[0] + point[1] * across[1]
               for point in loops[0]]
    low, high = min(offsets), max(offsets)
    # Keep the mark count bounded on very dense settings.
    spacing = max(spacing, (high - low) / 399.0) if high > low else spacing
    segments = []
    # Half a spacing in from the edge, so marks do not ride the contour.
    offset = low + spacing * 0.5
    while offset < high - 1e-9 and len(segments) < 400:
        crossings = []
        for loop in loops:
            for a, b in zip(loop, loop[1:] + loop[:1]):
                da = a[0] * across[0] + a[1] * across[1] - offset
                db = b[0] * across[0] + b[1] * across[1] - offset
                if (da < 0.0) == (db < 0.0) or abs(db - da) <= 1e-12:
                    continue
                t = da / (da - db)
                x = a[0] + (b[0] - a[0]) * t
                y = a[1] + (b[1] - a[1]) * t
                crossings.append(x * direction[0] + y * direction[1])
        crossings.sort()
        deduped = []
        for value in crossings:
            if not deduped or value - deduped[-1] > 1e-7:
                deduped.append(value)
        for start, stop in zip(deduped[0::2], deduped[1::2]):
            if stop - start <= 1e-7:
                continue
            points = []
            for along in (start, stop):
                x = across[0] * offset + direction[0] * along
                y = across[1] * offset + direction[1] * along
                points.append(tuple(origin[i] + u[i] * x + v[i] * y
                                    for i in range(3)))
            segments.append((points[0], points[1]))
        offset += spacing
    return segments



def _face_painting_stroke(outer, holes, mode: str,
                          contour_tool: str = "pen") -> dict:
    """One face as a contour painting or a fill painting.

    Contour assumes the pencil (graphite and powder), the pen (colour,
    width and turbulence) or the brush (colour, size, softness, opacity, profile, jitter and
    outward gradient); the outer loop and every hole are drawn closed,
    with no fill. Fill: the face area painted with the fill colour,
    opacity, gradient and pattern, holes left empty by the even-odd
    compound path, and no outline.
    """
    pen_color = str(_PEN["color"] or "")
    if pen_color.strip().lower() == "none":
        pen_color = str(_PEN["fill_color"] or PALETTE[0][1])
    stroke = {
        "id": uuid.uuid4().hex[:12],
        "c": pen_color,
        "fc": "",
        "fc2": "",
        "fg": "solid",
        "fp": "solid",
        "fa": _fill_pattern_angle(_PEN.get("fill_pattern_angle"), 45.0),
        "ft": 0.5,
        "fty": 0.5,
        "fs": 1.0,
        "w": float(_PEN["width"]),
        "p": list(outer),
        "contours": [list(outer)] + [list(loop) for loop in holes],
        "kind": "face_contour",
        "fill": 0.0,
        "closed": True,
        "smooth": 0,
        "soft": 0.0,
        "a": 1.0,
        "jt": max(0.0, min(1.0, float(_PEN["turbulence"]))),
        **_pen_fx(),
    }
    normal = _loops_normal(outer)
    if normal is not None:
        stroke["normal"] = normal
    if mode == "contour" and contour_tool == "pencil":
        stroke.update({
            "c": str(_PENCIL["color"] or pen_color),
            "w": float(_PENCIL["width"]),
            "kind": "face_contour_pencil",
            "jt": max(0.0, min(1.0, float(_PENCIL["wobble"]))),
            **_pencil_fx(),
        })
    if mode == "contour" and contour_tool == "brush":
        stroke.update({
            "c": str(_BRUSH["color"] or pen_color),
            "c2": str(_BRUSH["color2"] or ""),
            "bg": str(_BRUSH["grad"] or "off"),
            "w": float(_BRUSH["width"]),
            "kind": "face_contour_brush",
            "soft": max(0.0, min(1.0, float(_BRUSH["soft"]))),
            "a": max(0.05, min(1.0, float(_BRUSH["alpha"]))),
            "pf": str(_BRUSH["profile"] or "even"),
            "jt": max(0.0, min(1.0, float(_BRUSH["jitter"]))),
            **_brush_fx(),
        })
    if mode == "texture":
        # Directional texture: parallel marks of the chosen instrument,
        # clipped to the face. One drawing per face; the segments ride
        # in contours so move, pick, PNG and SVG treat it as one mark.
        tool = contour_tool if contour_tool in ("pencil", "pen", "brush") \
            else "pen"
        if tool == "pencil":
            stroke.update({
                "c": str(_PENCIL["color"] or pen_color),
                "w": float(_PENCIL["width"]),
                "kind": "face_texture_pencil",
                "jt": max(0.0, min(1.0, float(_PENCIL["wobble"]))),
                **_pencil_fx(),
            })
        elif tool == "brush":
            stroke.update({
                "c": str(_BRUSH["color"] or pen_color),
                "c2": str(_BRUSH["color2"] or ""),
                "bg": str(_BRUSH["grad"] or "off"),
                "w": float(_BRUSH["width"]),
                "kind": "face_texture_brush",
                "soft": max(0.0, min(1.0, float(_BRUSH["soft"]))),
                "a": max(0.05, min(1.0, float(_BRUSH["alpha"]))),
                "pf": str(_BRUSH["profile"] or "even"),
                "jt": max(0.0, min(1.0, float(_BRUSH["jitter"]))),
                **_brush_fx(),
            })
        else:
            stroke["kind"] = "face_texture"
        segments = _texture_segments(outer, holes, _TEXTURE["angle"],
                                     _TEXTURE["spacing"])
        if not segments:
            return None
        stroke["p"] = list(segments[0])
        stroke["contours"] = [list(segment) for segment in segments]
        stroke["closed"] = False
        stroke["fill"] = 0.0
        stroke["txtool"] = tool
        stroke["txangle"] = float(_TEXTURE["angle"])
        stroke["txspacing"] = float(_TEXTURE["spacing"])
        return stroke
    if mode == "fill":
        stroke.update({
            "c": "none",
            # The same snapshot a filled shape takes (see _fill_snapshot):
            # Shape fill and Convert face Fill run in parallel.
            **_fill_snapshot(pen_color),
            "kind": "face_fill",
            "fill": float(_PEN["fill_alpha"]),
        })
    return stroke


def convert_selected_faces(app, scene, mode: str,
                           contour_tool: str | None = None,
                           fill_contour_tool: str | None = None):
    """Paint every selected face on the active layer.

    Returns ``(count, error)``; the model faces are only read.
    """
    if mode not in ("contour", "fill", "texture"):
        return 0, "Unknown face painting mode."
    default_tool = (_TEXTURE["tool"] if mode == "texture"
                    else _FACE_CONTOUR["tool"])
    tool = str(contour_tool or default_tool or "pen").lower()
    if tool not in ("pencil", "pen", "brush"):
        return 0, "Unknown face contour tool."
    fill_tool = str(fill_contour_tool if fill_contour_tool is not None
                    else _FACE_CONTOUR.get("fill_tool", "none")).lower()
    if fill_tool not in ("none", "pencil", "pen", "brush"):
        return 0, "Unknown face fill contour tool."
    faces = _selected_face_loops(scene)
    if not faces:
        return 0, ("Select one or more model faces first, then choose "
                   "Contour, Fill or Texture.")
    strokes = []
    for outer, holes in faces:
        stroke = _face_painting_stroke(outer, holes, mode, tool)
        if stroke is None:
            continue
        strokes.append(stroke)
        if mode == "fill" and fill_tool != "none":
            # The contour rides on top of its fill, as its own drawing
            # of the chosen instrument, in the same undo step. With
            # Fill contour None (the default) the fill stands alone,
            # exactly as before this option existed.
            contour = _face_painting_stroke(outer, holes, "contour",
                                            fill_tool)
            if contour is not None:
                strokes.append(contour)
    if not strokes:
        return 0, "No texture marks fit inside the selected face(s)."
    if not _append_strokes(app, scene, strokes):
        return 0, "The active Croquis layer is hidden or locked."
    if mode == "texture":
        return len(strokes), ""
    return len(faces), ""


# ---------------------------------------------------------------------------
# Presets: the pen's settings, kept between sessions
# ---------------------------------------------------------------------------

#: Loaded once, then shared by the panel and the pen.
_PRESETS: dict = {"items": [], "loaded": False}


def _preset_path() -> str:
    """Where the presets live: the user's config folder, not the project.

    A preset is a way of working, not part of a drawing, so it follows the
    user from document to document instead of travelling in the ``.igz``.
    """
    try:
        from PySide6.QtCore import QStandardPaths

        folder = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppConfigLocation)
    except Exception:  # noqa: BLE001 -- no such enum in this PySide6
        folder = ""
    if not folder:
        folder = os.path.join(os.path.expanduser("~"), ".config", "ingetrazo")
    return os.path.join(folder, "scribble-presets.json")


def _clean_preset(raw) -> dict | None:
    """One preset, or ``None`` when it has nothing usable in it."""
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "").strip()
    if not name:
        return None
    try:
        width = float(raw.get("width", _PEN["width"]))
    except (TypeError, ValueError):
        width = float(_PEN["width"])
    try:
        alpha = float(raw.get("fill_alpha", FILL_ALPHA))
    except (TypeError, ValueError):
        alpha = FILL_ALPHA
    try:
        turbulence = float(raw.get("turbulence", 0.0))
    except (TypeError, ValueError):
        turbulence = 0.0
    fill_pattern, fill_angle = _migrated_fill_pattern(
        raw.get("fill_pattern"),
        raw.get("fill_pattern_angle")
        if "fill_pattern_angle" in raw else None)
    return {
        "name": name[:60],
        "color": str(raw.get("color") or _PEN["color"]),
        "width": max(1.0, min(40.0, width)),
        "fill": bool(raw.get("fill", False)),
        "fill_color": str(raw.get("fill_color") or ""),
        "fill2": str(raw.get("fill2") or ""),
        "fill_grad": (str(raw.get("fill_grad") or "solid")
                      if str(raw.get("fill_grad") or "solid")
                      in FILL_GRADIENT_NAMES else "solid"),
        "fill_pattern": fill_pattern,
        "fill_pattern_angle": fill_angle,
        "fill_tone": max(0.05, min(0.95, _num(raw.get("fill_tone"), 0.5))),
        # An old preset had one scale: its midpoint lay on the diagonal.
        "fill_tone_y": max(0.05, min(0.95, _num(
            raw.get("fill_tone_y"), _num(raw.get("fill_tone"), 0.5)))),
        "fill_pattern_scale": _migrated_pattern_scale(
            raw.get("fill_pattern"),
            raw.get("fill_pattern_angle")
            if "fill_pattern_angle" in raw else None,
            raw.get("fill_pattern_scale")),
        "fill_alpha": max(0.05, min(1.0, alpha)),
        "turbulence": max(0.0, min(1.0, turbulence)),
        "style": (str(raw.get("style") or "solid")
                  if str(raw.get("style") or "solid") in PEN_STYLE_NAMES
                  else "solid"),
        "cap": (str(raw.get("cap") or "round")
                if str(raw.get("cap") or "round")
                in ("round", "square", "flat") else "round"),
        "join": (str(raw.get("join") or "round")
                 if str(raw.get("join") or "round")
                 in ("round", "bevel", "miter") else "round"),
        "opacity": max(0.05, min(1.0, _fx01(raw.get("opacity"), 1.0)
                                  or 1.0)),
        "taper": _fx01(raw.get("taper")),
        "grain": _fx01(raw.get("grain")),
        "variation": _fx01(raw.get("variation")),
        "glow": _fx01(raw.get("glow")),
    }


def load_presets() -> list:
    """The presets on disk, or an empty list -- a bad file never raises."""
    try:
        with open(_preset_path(), "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError):
        return []
    entries = raw.get("presets") if isinstance(raw, dict) else raw
    out = []
    for item in _series(entries):
        preset = _clean_preset(item)
        if preset is not None:
            out.append(preset)
    return out


def save_presets(items) -> str:
    """Write the presets; ``""`` on success, or why it could not."""
    path = _preset_path()
    try:
        folder = os.path.dirname(path)
        if folder and not os.path.isdir(folder):
            os.makedirs(folder, exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"version": 1, "presets": list(items)}, handle,
                      indent=2)
    except OSError as exc:
        return f"{type(exc).__name__}: {exc}"
    _PRESETS["items"] = list(items)
    _PRESETS["loaded"] = True
    return ""


def presets() -> list:
    """Every preset, read from disk on first use."""
    if not _PRESETS["loaded"]:
        _PRESETS["items"] = load_presets()
        _PRESETS["loaded"] = True
    return _PRESETS["items"]


def current_preset(name: str) -> dict:
    """The pen's settings right now, as a preset called ``name``."""
    return {
        "name": str(name)[:60],
        "color": _PEN["color"],
        "width": float(_PEN["width"]),
        "fill": bool(_PEN["fill"]),
        "fill_color": str(_PEN["fill_color"] or ""),
        "fill2": str(_PEN["fill2"] or ""),
        "fill_grad": str(_PEN["fill_grad"] or "solid"),
        "fill_pattern": str(_PEN["fill_pattern"] or "solid"),
        "fill_tone": float(_PEN["fill_tone"]),
        "fill_tone_y": float(_PEN["fill_tone_y"]),
        "fill_pattern_scale": float(_PEN["fill_pattern_scale"]),
        "fill_pattern_angle": float(_PEN["fill_pattern_angle"]),
        "fill_alpha": float(_PEN["fill_alpha"]),
        "turbulence": float(_PEN["turbulence"]),
        **{key: _PEN[key] for key in
           ("style", "cap", "join", "opacity", "taper", "grain",
            "variation", "glow")},
    }


def apply_preset(preset) -> None:
    """Put a preset in the hand."""
    _PEN["color"] = str(preset.get("color") or _PEN["color"])
    try:
        _PEN["width"] = max(1.0, min(40.0, float(preset.get("width", 3))))
    except (TypeError, ValueError):
        pass
    _PEN["fill"] = bool(preset.get("fill", False))
    _PEN["fill_color"] = str(preset.get("fill_color") or "")
    _PEN["fill2"] = str(preset.get("fill2") or "")
    _PEN["fill_grad"] = (str(preset.get("fill_grad") or "solid")
                          if str(preset.get("fill_grad") or "solid")
                          in FILL_GRADIENT_NAMES else "solid")
    (_PEN["fill_pattern"],
     _PEN["fill_pattern_angle"]) = _migrated_fill_pattern(
         preset.get("fill_pattern"),
         preset.get("fill_pattern_angle")
         if "fill_pattern_angle" in preset else None)
    _PEN["fill_tone"] = max(0.05, min(
        0.95, _num(preset.get("fill_tone"), 0.5)))
    _PEN["fill_tone_y"] = max(0.05, min(0.95, _num(
        preset.get("fill_tone_y"), _PEN["fill_tone"])))
    _PEN["fill_pattern_scale"] = max(0.25, min(
        3.0, _num(preset.get("fill_pattern_scale"), 1.0)))
    try:
        _PEN["turbulence"] = max(0.0, min(1.0,
                                         float(preset.get("turbulence", 0.0))))
    except (TypeError, ValueError):
        pass
    try:
        _PEN["fill_alpha"] = max(0.05, min(1.0,
                                           float(preset.get("fill_alpha",
                                                           FILL_ALPHA))))
    except (TypeError, ValueError):
        pass
    _PEN["style"] = (str(preset.get("style") or "solid")
                     if str(preset.get("style") or "solid")
                     in PEN_STYLE_NAMES else "solid")
    _PEN["cap"] = (str(preset.get("cap") or "round")
                   if str(preset.get("cap") or "round")
                   in ("round", "square", "flat") else "round")
    _PEN["join"] = (str(preset.get("join") or "round")
                    if str(preset.get("join") or "round")
                    in ("round", "bevel", "miter") else "round")
    _PEN["opacity"] = max(0.05, min(1.0, _fx01(
        preset.get("opacity"), 1.0) or 1.0))
    for key in ("taper", "grain", "variation", "glow"):
        _PEN[key] = _fx01(preset.get(key))



# ---------------------------------------------------------------------------
# Instrument patterns: export / import the settings of Pencil, Pen, Brush
# and Shapes as JSON pattern files, so a way of working can be kept,
# shared and brought back. A pattern carries only that instrument's
# settings; importing one never touches the other instruments or the
# drawings already made.
# ---------------------------------------------------------------------------

PATTERN_KINDS = ("pencil", "pen", "brush", "shape")
PATTERN_LABELS = {"pencil": "Pencil", "pen": "Pen", "brush": "Brush",
                  "shape": "Shapes"}


def _pattern_color(value, allow_empty=False, allow_none=False):
    text = str(value or "").strip().lower()
    if allow_empty and not text:
        return ""
    if allow_none and text == "none":
        return "none"
    if len(text) == 7 and text[0] == "#" and all(
            ch in "0123456789abcdef" for ch in text[1:]):
        return text
    return None


def _clean_pattern_settings(kind: str, raw):
    """Sanitised settings for one instrument, or None when unusable."""
    if kind not in PATTERN_KINDS or not isinstance(raw, dict):
        return None
    out = {}
    if kind == "pencil":
        color = _pattern_color(raw.get("color"))
        if color is None:
            return None
        out["color"] = color
        out["width"] = max(1.0, min(40.0, _num(raw.get("width"), 2.0)))
        for key in ("powder", "spread", "powder_size",
                    "pressure", "smudge", "wobble", "taper"):
            out[key] = _fx01(raw.get(key), _PENCIL[key])
        out["hardness"] = _nearest_pencil_grade(
            _fx01(raw.get("hardness"), _PENCIL["hardness"]))
        out["opacity"] = max(0.05, min(1.0, _num(raw.get("opacity"), 0.9)))
    elif kind == "pen":
        color = _pattern_color(raw.get("color"), allow_none=True)
        fill_color = _pattern_color(raw.get("fill_color"), allow_empty=True)
        fill2 = _pattern_color(raw.get("fill2"), allow_empty=True)
        if color is None or fill_color is None or fill2 is None:
            return None
        fill_pattern, fill_angle = _migrated_fill_pattern(
            raw.get("fill_pattern"),
            raw.get("fill_pattern_angle")
            if "fill_pattern_angle" in raw else None)
        out.update({
            "color": color, "fill_color": fill_color, "fill2": fill2,
            "width": max(1.0, min(40.0, _num(raw.get("width"), 3.0))),
            "fill": bool(raw.get("fill", False)),
            "fill_grad": (str(raw.get("fill_grad") or "solid")
                          if str(raw.get("fill_grad") or "solid")
                          in FILL_GRADIENT_NAMES else "solid"),
            "fill_pattern": fill_pattern,
            "fill_pattern_angle": fill_angle,
            "fill_tone": max(0.05, min(
                0.95, _num(raw.get("fill_tone"), 0.5))),
            "fill_tone_y": max(0.05, min(0.95, _num(
                raw.get("fill_tone_y"), _num(raw.get("fill_tone"), 0.5)))),
            "fill_pattern_scale": _migrated_pattern_scale(
                raw.get("fill_pattern"),
                raw.get("fill_pattern_angle")
                if "fill_pattern_angle" in raw else None,
                raw.get("fill_pattern_scale")),
            "fill_alpha": max(0.05, min(1.0, _num(
                raw.get("fill_alpha"), FILL_ALPHA))),
            "turbulence": _fx01(raw.get("turbulence")),
            "style": (str(raw.get("style") or "solid")
                      if str(raw.get("style") or "solid") in PEN_STYLE_NAMES
                      else "solid"),
            "cap": (str(raw.get("cap") or "round")
                    if str(raw.get("cap") or "round")
                    in ("round", "square", "flat") else "round"),
            "join": (str(raw.get("join") or "round")
                     if str(raw.get("join") or "round")
                     in ("round", "bevel", "miter") else "round"),
            "opacity": max(0.05, min(1.0, _num(raw.get("opacity"), 1.0))),
            "taper": _fx01(raw.get("taper")), "grain": _fx01(raw.get("grain")),
            "variation": _fx01(raw.get("variation")),
            "glow": _fx01(raw.get("glow")),
        })
    elif kind == "brush":
        color = _pattern_color(raw.get("color"))
        color2 = _pattern_color(raw.get("color2"), allow_empty=True)
        if color is None or color2 is None:
            return None
        out.update({
            "color": color, "color2": color2,
            "width": max(2.0, min(200.0, _num(raw.get("width"), 34.0))),
            "soft": _fx01(raw.get("soft"), 0.75),
            "alpha": max(0.05, min(1.0, _num(raw.get("alpha"), 0.55))),
            "profile": (str(raw.get("profile") or "even")
                        if str(raw.get("profile") or "even") in PROFILE_NAMES
                        else "even"),
            "jitter": _fx01(raw.get("jitter")),
            "grad": (str(raw.get("grad") or "off")
                     if str(raw.get("grad") or "off") in BRUSH_GRADIENT_NAMES
                     else "off"),
            "tip": (str(raw.get("tip") or "round")
                    if str(raw.get("tip") or "round") in BRUSH_TIP_NAMES
                    else "round"),
            "texture": (str(raw.get("texture") or "smooth")
                        if str(raw.get("texture") or "smooth")
                        in BRUSH_TEXTURE_NAMES else "smooth"),
            "scatter": _fx01(raw.get("scatter")),
            "grain": _fx01(raw.get("grain")),
            "bristle": _fx01(raw.get("bristle")),
            "edge": _fx01(raw.get("edge")), "taper": _fx01(raw.get("taper")),
        })
    else:  # shape
        fill_color = _pattern_color(raw.get("fill_color"), allow_empty=True)
        fill2 = _pattern_color(raw.get("fill2"), allow_empty=True)
        if fill_color is None or fill2 is None:
            return None
        kinds = frozenset(value for value, _label in SHAPES)
        fill_pattern, fill_angle = _migrated_fill_pattern(
            raw.get("fill_pattern"),
            raw.get("fill_pattern_angle")
            if "fill_pattern_angle" in raw else None)
        contour = (str(raw.get("contour") or "pen")
                   if str(raw.get("contour") or "pen") in ("pen", "none")
                   else "pen")
        out.update({
            "kind": (str(raw.get("kind") or "line")
                     if str(raw.get("kind") or "line") in kinds else "line"),
            "sides": max(3, min(20, int(_num(raw.get("sides"), 6)))),
            "contour": contour,
            # No contour only reads as a filled colour zone.
            "fill": bool(raw.get("fill", False)) or contour == "none",
            "fill_color": fill_color, "fill2": fill2,
            "fill_grad": (str(raw.get("fill_grad") or "solid")
                          if str(raw.get("fill_grad") or "solid")
                          in FILL_GRADIENT_NAMES else "solid"),
            "fill_pattern": fill_pattern,
            "fill_pattern_angle": fill_angle,
            "fill_tone": max(0.05, min(
                0.95, _num(raw.get("fill_tone"), 0.5))),
            "fill_tone_y": max(0.05, min(0.95, _num(
                raw.get("fill_tone_y"), _num(raw.get("fill_tone"), 0.5)))),
            "fill_pattern_scale": _migrated_pattern_scale(
                raw.get("fill_pattern"),
                raw.get("fill_pattern_angle")
                if "fill_pattern_angle" in raw else None,
                raw.get("fill_pattern_scale")),
            "fill_alpha": max(0.05, min(1.0, _num(
                raw.get("fill_alpha"), FILL_ALPHA))),
        })
    return out


def pattern_data(kind: str) -> dict:
    """The current settings of one instrument, as a pattern document."""
    if kind == "pencil":
        settings = dict(_PENCIL)
    elif kind == "pen":
        settings = dict(_PEN)
    elif kind == "brush":
        settings = dict(_BRUSH)
    elif kind == "shape":
        settings = {"kind": _SHAPE["kind"], "sides": _SHAPE["sides"],
                    "contour": str(_SHAPE.get("contour") or "pen"),
                    "fill": bool(_PEN["fill"]),
                    "fill_color": _PEN["fill_color"], "fill2": _PEN["fill2"],
                    "fill_grad": _PEN["fill_grad"],
                    "fill_pattern": _PEN["fill_pattern"],
                    "fill_tone": _PEN["fill_tone"],
                    "fill_tone_y": _PEN["fill_tone_y"],
                    "fill_pattern_scale": _PEN["fill_pattern_scale"],
                    "fill_pattern_angle": _PEN["fill_pattern_angle"],
                    "fill_alpha": _PEN["fill_alpha"]}
    else:
        raise ValueError(f"Unknown pattern kind: {kind}")
    return {"format": "croquis-on-model-pattern", "version": 1,
            "kind": kind, "settings": settings}


def apply_pattern(kind: str, settings) -> bool:
    """Put imported pattern settings in the hand; False when unusable."""
    clean = _clean_pattern_settings(kind, settings)
    if clean is None:
        return False
    if kind == "pencil":
        _PENCIL.update(clean)
    elif kind == "pen":
        _PEN.update(clean)
    elif kind == "brush":
        _BRUSH.update(clean)
    else:
        _SHAPE["kind"] = clean.pop("kind")
        _SHAPE["sides"] = clean.pop("sides")
        _SHAPE["contour"] = clean.pop("contour", "pen")
        _PEN.update(clean)
    return True


def export_pattern(kind: str, path: str) -> str:
    """Write one instrument pattern to ``path``; '' or why it could not."""
    try:
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(pattern_data(kind), handle, indent=2)
            handle.write("\n")
    except (OSError, ValueError) as exc:
        return f"{type(exc).__name__}: {exc}"
    return ""


def import_pattern(path: str, expected_kind: str | None = None):
    """Read and apply a pattern file; returns ``(kind, error)``."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError) as exc:
        return "", f"{type(exc).__name__}: {exc}"
    if not isinstance(raw, dict) or raw.get("format") != \
            "croquis-on-model-pattern":
        return "", "That file is not a Croquis on model pattern."
    kind = str(raw.get("kind") or "")
    if kind not in PATTERN_KINDS:
        return "", "That pattern names an unknown instrument."
    if expected_kind is not None and kind != expected_kind:
        return "", (f"That is a {PATTERN_LABELS[kind]} pattern, not "
                    f"{PATTERN_LABELS.get(expected_kind, expected_kind)}.")
    if not apply_pattern(kind, raw.get("settings")):
        return "", "That pattern has no usable settings."
    return kind, ""


# ---------------------------------------------------------------------------
# Projection and painting
# ---------------------------------------------------------------------------

def _project(viewport, points):
    """``[(px, py, in_front), ...]`` for world points, in widget pixels."""
    try:
        import numpy as np

        arr = np.asarray(points, dtype=float).reshape(-1, 3)
        px, py, front = viewport.world_to_pixels(arr)
        return [(float(x), float(y), bool(f)) for x, y, f in zip(px, py, front)]
    except Exception:  # noqa: BLE001 -- the single-point path never dies
        out = []
        for p in points:
            got = viewport._world_to_pixel(QVector3D(*p))
            if got is None:
                out.append((0.0, 0.0, False))
            else:
                out.append((float(got[0]), float(got[1]), True))
        return out


def _pixels_per_metre(viewport, point):
    """Screen pixels per world metre at ``point``, or ``None``.

    Measured by projecting the point and three neighbours a small step
    along each world axis and taking the largest singular value of
    that Jacobian: the scale in the least foreshortened direction.
    Zooming multiplies it exactly, orbiting leaves it alone, and a
    stroke farther from the camera measures smaller, as a part of the
    model should. Only ``world_to_pixels`` is trusted, the same
    projection the painting itself uses.
    """
    if viewport is None or point is None:
        return None
    try:
        distance = float(getattr(getattr(viewport, "camera", None),
                                 "distance", 0.0) or 0.0)
    except (TypeError, ValueError):
        distance = 0.0
    step = max(1e-4, min(1.0, distance * 0.002)) if distance > 0 else 0.01
    probes = [point]
    for axis in range(3):
        for sign in (1.0, -1.0):
            probe = list(point)
            probe[axis] += sign * step
            probes.append(tuple(probe))
    try:
        projected = _project(viewport, probes)
    except Exception:  # noqa: BLE001 -- no projection, no scale
        return None
    if len(projected) != 7 or not all(got[2] for got in projected):
        return None
    # Central differences: perspective curvature cancels, so the
    # scale is the true local one, not a chord of it.
    columns = [((projected[1 + axis * 2][0]
                 - projected[2 + axis * 2][0]) / (2.0 * step),
                (projected[1 + axis * 2][1]
                 - projected[2 + axis * 2][1]) / (2.0 * step))
               for axis in range(3)]
    a = sum(col[0] * col[0] for col in columns)
    b = sum(col[0] * col[1] for col in columns)
    d = sum(col[1] * col[1] for col in columns)
    spread = math.sqrt(max(0.0, ((a - d) / 2.0) ** 2 + b * b))
    scale = math.sqrt(max(0.0, (a + d) / 2.0 + spread))
    return scale if 1e-6 < scale < 1e9 else None


def _stroke_anchor_point(stroke):
    """A representative world point of the stroke, for its depth."""
    points = stroke.get("p") or []
    if not points:
        contours = stroke.get("contours") or []
        points = contours[0] if contours else []
    if not points:
        return None
    picks = [points[0], points[len(points) // 2], points[-1]]
    return tuple(sum(point[axis] for point in picks) / len(picks)
                 for axis in range(3))


def _stamp_width_scale(viewport, stroke) -> None:
    """Anchor a new stroke's pixel width to the current zoom.

    The panel width stays what it was chosen as, in pixels at the
    moment of drawing; ``ws`` remembers how many pixels a metre was
    worth then, so later zooms scale the width with the model.
    """
    if stroke.get("ws"):
        return
    scale = _pixels_per_metre(viewport, _stroke_anchor_point(stroke))
    if scale:
        stroke["ws"] = scale


def _zoom_factor(viewport, stroke, anchor: bool = False) -> float:
    """How much wider than drawn the stroke paints at this zoom.

    One at the zoom it was drawn at, two when zoomed in twice as
    close, half when zoomed out. A stroke from before widths
    belonged to the model has no reference: with ``anchor`` it takes
    the scale it is first seen at, keeping its old look at that zoom
    and scaling from then on; without, it paints as drawn.
    """
    scale = _pixels_per_metre(viewport, _stroke_anchor_point(stroke))
    if not scale:
        return 1.0
    reference = stroke.get("ws")
    try:
        reference = float(reference)
    except (TypeError, ValueError):
        reference = 0.0
    if not 1e-6 < reference < 1e9:
        if anchor:
            stroke["ws"] = scale
        return 1.0
    return scale / reference


def _runs(pts):
    """Split projected points into runs that are all in front of the camera."""
    runs, run = [], []
    for p in pts:
        if p[2]:
            run.append(p)
        else:
            if run:
                runs.append(run)
            run = []
    if run:
        runs.append(run)
    return runs


def _chaikin(pts, closed=False):
    """One Chaikin step: the cheap way to take the corners out."""
    if len(pts) < 3:
        return list(pts)
    out = []
    count = len(pts) if closed else len(pts) - 1
    if not closed:
        out.append(pts[0])
    for i in range(count):
        p = pts[i]
        q = pts[(i + 1) % len(pts)]
        out.append((p[0] * 0.75 + q[0] * 0.25, p[1] * 0.75 + q[1] * 0.25, p[2]))
        out.append((p[0] * 0.25 + q[0] * 0.75, p[1] * 0.25 + q[1] * 0.75, p[2]))
    if not closed:
        out.append(pts[-1])
    return out


def _decimate(pts, spacing: float):
    """Drop the samples a smoother brush does not need.

    Keeping the first and the last point exactly: the stroke has to start
    and end where the hand did, however much is thinned in between.
    """
    if spacing <= 0 or len(pts) < 3:
        return list(pts)
    out = [pts[0]]
    for p in pts[1:-1]:
        last = out[-1]
        if math.hypot(p[0] - last[0], p[1] - last[1]) >= spacing:
            out.append(p)
    last = out[-1]
    if math.hypot(pts[-1][0] - last[0], pts[-1][1] - last[1]) > 1e-6:
        out.append(pts[-1])
    return out


def _smooth_path(pts, closed: bool, smooth: int) -> QPainterPath:
    """A single continuous path through ``pts``.

    Everything Croquis on model paints goes through here, which is what makes the
    brush seamless: one path per run, round caps and joins, antialiased --
    no per-segment lines and no clip pattern to tile.
    """
    path = QPainterPath()
    if not pts:
        return path
    if smooth > 0 and len(pts) >= 3:
        pts = _decimate(pts, SMOOTH_SPACING.get(smooth, 0.0))
        for _ in range(SMOOTH_CHAIKIN.get(smooth, 0)):
            pts = _chaikin(pts, closed)
    n = len(pts)
    if smooth <= 0 or n < 3:
        path.moveTo(float(pts[0][0]), float(pts[0][1]))
        for p in pts[1:]:
            path.lineTo(float(p[0]), float(p[1]))
        if closed and n > 2:
            path.closeSubpath()
        return path
    k = SMOOTH_TENSION.get(smooth, 1.0 / 6.0)
    path.moveTo(float(pts[0][0]), float(pts[0][1]))
    last = n if closed else n - 1
    for i in range(last):
        p0 = pts[(i - 1) % n] if closed else pts[max(i - 1, 0)]
        p1 = pts[i % n]
        p2 = pts[(i + 1) % n]
        p3 = pts[(i + 2) % n] if closed else pts[min(i + 2, n - 1)]
        c1x = p1[0] + (p2[0] - p0[0]) * k
        c1y = p1[1] + (p2[1] - p0[1]) * k
        c2x = p2[0] - (p3[0] - p1[0]) * k
        c2y = p2[1] - (p3[1] - p1[1]) * k
        path.cubicTo(float(c1x), float(c1y), float(c2x), float(c2y),
                     float(p2[0]), float(p2[1]))
    if closed:
        path.closeSubpath()
    return path


def _has_stroke_color(stroke) -> bool:
    """Whether this annotation should draw its outline."""
    return str(stroke.get("c") or _PEN["color"]).strip().lower() != "none"


def _stroke_color(stroke) -> QColor:
    color = QColor(str(stroke.get("c") or _PEN["color"]))
    if not color.isValid():
        color = QColor(_PEN["color"])
    if not color.isValid():
        color = QColor(PALETTE[0][1])
    return color


def _mix_colors(first: QColor, second: QColor, t: float) -> QColor:
    """A colour ``t`` of the way from ``first`` to ``second``."""
    t = max(0.0, min(1.0, t))
    return QColor(int(round(first.red() * (1 - t) + second.red() * t)),
                  int(round(first.green() * (1 - t) + second.green() * t)),
                  int(round(first.blue() * (1 - t) + second.blue() * t)))


def _shell_color(stroke, base, shell: int, total: int) -> QColor:
    """A shell's colour: the brush colour, or a blend towards the second."""
    first = QColor(base)
    second = str(stroke.get("c2") or "")
    if str(stroke.get("bg") or "off") != "out" or not second or total < 2:
        return first
    other = QColor(second)
    if not other.isValid():
        return first
    return _mix_colors(first, other, shell / (total - 1.0))


def _gradient_geometry(stroke, x0, x1, y0, y1):
    """Gradient endpoints/centre and midpoint stop for a fill.

    ``ft`` and ``fty`` are the draggable midpoint position across and
    down the filled area.  For a linear gradient the axis keeps the
    old diagonal direction, shifted so the midpoint blend sits at
    that X/Y point: dragging up moves the blend up (Fill 2 takes over
    below sooner), dragging down holds the fill colour longer, just
    as left/right do horizontally.  For a radial gradient the point
    is the centre.  Drawings from before the vertical scale have no
    ``fty`` and keep their exact old geometry.
    """
    tone_x = max(0.05, min(0.95, _num(stroke.get("ft"), 0.5)))
    raw_y = stroke.get("fty")
    if raw_y is None:
        return {"start": (x0, y0), "end": (x1, y1),
                "centre": ((x0 + x1) / 2.0, (y0 + y1) / 2.0),
                "radius": max(1.0, math.hypot(x1 - x0, y1 - y0) / 2.0),
                "stop": tone_x}
    tone_y = max(0.05, min(0.95, _num(raw_y, 0.5)))
    width, height = x1 - x0, y1 - y0
    mid_x, mid_y = x0 + tone_x * width, y0 + tone_y * height
    return {"start": (mid_x - tone_x * width, mid_y - tone_x * height),
            "end": (mid_x + (1.0 - tone_x) * width,
                    mid_y + (1.0 - tone_x) * height),
            "centre": (mid_x, mid_y),
            "radius": max(1.0, math.hypot(width, height) / 2.0),
            "stop": tone_x if str(stroke.get("fg") or "") != "radial"
            else 0.5}


def _fill_brush(stroke, pts, alpha: float, color) -> QBrush:
    """The fill: one colour, or the gradient the stroke asks for."""
    first = QColor(color)
    first.setAlphaF(max(0.0, min(1.0, alpha)))
    second = str(stroke.get("fc2") or "")
    mode = str(stroke.get("fg") or "solid")
    if mode not in FILL_GRADIENT_NAMES or mode == "solid" or not second \
            or len(pts) < 3:
        return QBrush(first, Qt.SolidPattern)
    other = QColor(second)
    if not other.isValid():
        return QBrush(first, Qt.SolidPattern)
    other.setAlphaF(max(0.0, min(1.0, alpha)))
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    geometry = _gradient_geometry(stroke, x0, x1, y0, y1)
    if mode == "radial":
        gradient = QRadialGradient(QPointF(*geometry["centre"]),
                                   geometry["radius"])
    else:
        gradient = QLinearGradient(QPointF(*geometry["start"]),
                                   QPointF(*geometry["end"]))
    tone = geometry["stop"]
    middle = _mix_colors(first, other, 0.5)
    middle.setAlphaF(max(0.0, min(1.0, alpha)))
    gradient.setColorAt(0.0, first)
    gradient.setColorAt(tone, middle)
    gradient.setColorAt(1.0, other)
    return QBrush(gradient)


def _stroke_alpha(stroke, alpha: float = 1.0) -> float:
    """The stroke's own opacity times the layer's."""
    try:
        value = float(stroke.get("a", 0.95))
    except (TypeError, ValueError):
        value = 0.95
    return max(0.0, min(1.0, value * alpha))


def _soft_shells(width: float, soft: float, alpha: float,
                 profile: str = "even"):
    """``[(width_px, alpha), ...]`` from the dense middle out to the haze.

    A halo is the same path drawn a few times: the innermost shell is the
    narrowest and densest, each one outwards is wider and fainter. The
    profile settles the falloff -- 'tight' keeps a bright middle and dies
    quickly, 'soft' spreads the whole width thin.

    Shared by the viewport and the SVG export so the two agree.
    """
    name = profile if profile in PROFILE_NAMES else "even"
    steps = PROFILE_STEPS[name]
    soft = max(0.0, min(1.0, soft))
    core = width * (1.0 - PROFILE_CORE_DROP[name] * soft)
    decay = PROFILE_DECAY[name]
    fractions = [i / (steps - 1.0) for i in range(steps)]
    alphas = _normalise_centre([alpha * (decay ** i) for i in range(steps)],
                               alpha)
    return [(core + (width - core) * t, a)
            for t, a in zip(fractions, alphas)]


def _normalise_centre(alphas, target: float):
    """Scale the shells so the middle of the mark keeps ``target`` density.

    Without this a profile with more shells would also be a denser brush,
    and choosing 'diffuse' would darken the mark instead of only spreading
    it. The middle is where every shell overlaps, so it is the one place
    the accumulated density can be solved for.
    """
    if not alphas or target <= 0.004:
        return alphas
    low, high = 0.05, 4.0
    for _ in range(18):
        middle = (low + high) / 2.0
        kept = 1.0
        for value in alphas:
            kept *= 1.0 - min(1.0, value * middle)
        if 1.0 - kept < target:
            low = middle
        else:
            high = middle
    scale = (low + high) / 2.0
    return [min(1.0, value * scale) for value in alphas]


#: Specks, memoised per seed: a stroke's dust must not shimmer every frame.
_GRAIN: dict = {"key": None, "dots": []}
#: The wobble of each shell, memoised: a stroke keeps the same grain.
_JITTER: dict = {}


def _hash_text(text) -> int:
    """A stable 32-bit number for a string."""
    state = 0
    for char in str(text):
        state = (state * 131 + ord(char)) & 0x7FFFFFFF
    return state


def _noise(seed: int, a: int, b: int) -> float:
    """A stable number in -1..1 for the triplet ``(seed, a, b)``."""
    value = (seed * 73856093) ^ (a * 19349663) ^ (b * 83492791)
    value &= 0x7FFFFFFF
    value ^= value >> 13
    value = (value * 1274126177) & 0x7FFFFFFF
    value ^= value >> 11
    return ((value % 20001) / 10000.0) - 1.0


def _jitter_amount(stroke, width: float) -> float:
    """How far, in pixels, a shell may wander from the path."""
    try:
        amount = float(stroke.get("jt") or 0.0)
    except (TypeError, ValueError):
        amount = 0.0
    return max(0.0, min(1.0, amount)) * width * 0.22


#: Samples between two anchors of the wobble. A per-sample random offset
#: tears the edge into spikes; a value every few samples, interpolated,
#: gives the slow wander an airbrush has.
JITTER_SPAN = 8


def _jitter_noise(seed: int, shell: int, count: int):
    """``[(nx, ny), ...]`` in -1..1 for one shell, cached.

    The offsets are anchored every ``JITTER_SPAN`` samples and blended in
    between, so the shell wanders instead of crackling.
    """
    key = (seed, shell, count)
    got = _JITTER.get(key)
    if got is not None:
        return got
    if len(_JITTER) > 96:            # a handful of strokes' worth is plenty
        _JITTER.clear()
    span = JITTER_SPAN
    anchors = [(i, _noise(seed, shell, i),
                _noise(seed, shell, i + 104729))
               for i in range(0, count + span, span)]
    got = []
    for index in range(count):
        slot = index // span
        t = (index - slot * span) / float(span)
        _i0, x0, y0 = anchors[slot]
        _i1, x1, y1 = anchors[min(slot + 1, len(anchors) - 1)]
        got.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
    _JITTER[key] = got
    return got


def _jitter(pts, amount: float, seed: int, shell: int):
    """One shell's points, nudged: the airbrush wobble of the mark.

    The offsets come from the stroke's own seed, so they are the same on
    every frame -- the grain belongs to the stroke, not to the moment.
    """
    if amount <= 0.05 or not pts:
        return pts
    noise = _jitter_noise(seed, shell, len(pts))
    return [(x + nx * amount, y + ny * amount, front)
            for (x, y, front), (nx, ny) in zip(pts, noise)]


def _pen_wobble_amount(stroke, width: float, zoom: float = 1.0) -> float:
    """Maximum amplitude for the freehand pen's slack line, at this zoom."""
    try:
        level = max(0.0, min(1.0, float(stroke.get("jt") or 0.0)))
    except (TypeError, ValueError):
        level = 0.0
    return level * min(10.0 * zoom, max(0.8, width * 1.25))


def _pen_wobble(pts, amount: float, seed: int):
    """Add slow, deterministic, tangent-normal waves without sharp jitter."""
    if amount <= 0.05 or len(pts) < 3:
        return pts
    distances = [0.0]
    for first, second in zip(pts, pts[1:]):
        distances.append(distances[-1] + math.hypot(second[0] - first[0],
                                                   second[1] - first[1]))
    total = distances[-1]
    if total <= 1e-6:
        return pts
    phase_a = (seed % 65521) / 65521.0 * TAU
    phase_b = ((seed * 7919) % 65519) / 65519.0 * TAU
    out = []
    for index, (x, y, front) in enumerate(pts):
        prev = pts[max(0, index - 1)]
        nxt = pts[min(len(pts) - 1, index + 1)]
        dx, dy = nxt[0] - prev[0], nxt[1] - prev[1]
        length = math.hypot(dx, dy)
        if length <= 1e-8:
            out.append((x, y, front))
            continue
        nx, ny = -dy / length, dx / length
        distance = distances[index]
        envelope = min(1.0, distance / 20.0, (total - distance) / 20.0)
        wave = (0.72 * math.sin(distance * TAU / 86.0 + phase_a)
                + 0.28 * math.sin(distance * TAU / 47.0 + phase_b))
        offset = amount * max(0.0, envelope) * wave
        out.append((x + nx * offset, y + ny * offset, front))
    return out


def _grain_dots(seed: str, count: int):
    """Stable ``[(dx, dy, faint), ...]`` specks for a stroke."""
    key = (seed, count)
    if _GRAIN["key"] == key:
        return _GRAIN["dots"]
    state = _hash_text(seed)
    dots = []
    for _ in range(count):
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        radius = 0.35 + (state % 1000) / 1000.0 * 0.65
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        angle = (state % 62832) / 10000.0
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        faint = 0.25 + (state % 1000) / 1000.0 * 0.55
        dots.append((math.cos(angle) * radius, math.sin(angle) * radius,
                     faint))
    _GRAIN["key"], _GRAIN["dots"] = key, dots
    return dots


def _paint_grain(painter, pts, color, width: float, alpha: float,
                 seed: str) -> None:
    """A few faint specks around the halo -- the 'dust' of the brush."""
    if width < 8.0 or alpha <= 0.02 or len(pts) < 2:
        return
    dots = _grain_dots(seed, 24)
    if not dots:
        return
    radius = max(0.7, width * 0.022)
    painter.setPen(Qt.NoPen)
    for index in range(0, len(pts), 4):
        x, y, front = pts[index]
        if not front:
            continue
        dx, dy, faint = dots[(index // 4) % len(dots)]
        shade = QColor(color)
        shade.setAlphaF(max(0.0, min(1.0, alpha * 0.22 * faint)))
        painter.setBrush(QBrush(shade, Qt.SolidPattern))
        painter.drawEllipse(QPointF(x + dx * width * 0.42,
                                    y + dy * width * 0.42), radius, radius)
    painter.setBrush(Qt.NoBrush)


def _cap_style(stroke):
    return {"square": Qt.SquareCap, "flat": Qt.FlatCap}.get(
        str(stroke.get("cap") or "round"), Qt.RoundCap)


def _join_style(stroke):
    return {"bevel": Qt.BevelJoin, "miter": Qt.MiterJoin}.get(
        str(stroke.get("join") or "round"), Qt.RoundJoin)


def _dash_units(style):
    """Dash pattern in pen-width units, or None for a solid line."""
    return {"dashed": [3.2, 2.0], "dotted": [0.01, 1.8],
            "dashdot": [3.2, 1.6, 0.01, 1.6]}.get(style)


def _offset_run(run, distance, closed=False):
    """A run shifted sideways by ``distance`` px along its normals."""
    if abs(distance) < 0.01 or len(run) < 2:
        return list(run)
    out = []
    n = len(run)
    for i, (x, y, front) in enumerate(run):
        prev = run[(i - 1) % n] if closed else run[max(0, i - 1)]
        nxt = run[(i + 1) % n] if closed else run[min(n - 1, i + 1)]
        dx, dy = nxt[0] - prev[0], nxt[1] - prev[1]
        length = math.hypot(dx, dy) or 1.0
        out.append((x - dy / length * distance,
                    y + dx / length * distance, front))
    return out


def _samples(run, closed=False, step=6.0):
    """``[(x, y, tx, ty, t, dist), ...]`` resampled along a run."""
    pts = [(float(x), float(y)) for x, y, _f in run]
    if closed and len(pts) > 2:
        pts = pts + [pts[0]]
    if len(pts) < 2:
        return [(pts[0][0], pts[0][1], 1.0, 0.0, 0.0, 0.0)] if pts else []
    lengths = [math.hypot(b[0] - a[0], b[1] - a[1])
               for a, b in zip(pts, pts[1:])]
    total = sum(lengths) or 1.0
    out, dist = [], 0.0
    for (a, b), seg in zip(zip(pts, pts[1:]), lengths):
        if seg <= 1e-9:
            continue
        tx, ty = (b[0] - a[0]) / seg, (b[1] - a[1]) / seg
        count = max(1, int(seg / max(1.0, step)))
        for i in range(count):
            f = i / count
            d = dist + seg * f
            out.append((a[0] + (b[0] - a[0]) * f,
                        a[1] + (b[1] - a[1]) * f, tx, ty, d / total, d))
        dist += seg
    a, b = pts[-2], pts[-1]
    seg = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
    out.append((b[0], b[1], (b[0] - a[0]) / seg, (b[1] - a[1]) / seg,
                1.0, total))
    return out


def _taper_factor(t, taper, closed=False):
    """Width factor along a stroke: ends pinch as taper grows."""
    if closed or taper <= 0.01:
        return 1.0
    edge = min(t, 1.0 - t)
    span = 0.08 + 0.42 * taper
    f = min(1.0, edge / span)
    return max(0.04, 1.0 - taper * (1.0 - f * f * (3.0 - 2.0 * f)))


def _speck_points(contours, width, seed, amount, scatter, closed=False):
    """Deterministic ``[(x, y, radius, faint), ...]`` grain/splatter."""
    if amount <= 0.01:
        return []
    out = []
    reach = width * (0.55 + 1.5 * scatter)
    for ci, contour in enumerate(contours):
        for run in _runs(contour):
            samples = _samples(run, closed and len(run) == len(contour),
                               step=max(5.0, width * 0.45))
            for i, (x, y, tx, ty, _t, _d) in enumerate(samples):
                density = 1 + int(amount * 3)
                for k in range(density):
                    if _noise(seed + ci * 131, i, k + 17) < 1.0 - amount * 1.6:
                        continue
                    side = _noise(seed, i * 3 + k, 41)
                    along = _noise(seed, i * 5 + k, 97)
                    r = max(0.5, width * (0.025 + 0.05 * amount
                                          + 0.05 * scatter)
                            * (0.6 + 0.4 * abs(side)))
                    out.append((x - ty * side * reach + tx * along * width * 0.3,
                                y + tx * side * reach + ty * along * width * 0.3,
                                r, 0.35 + 0.65 * abs(along)))
    return out[:900]


def _paint_specks(painter, contours, color, width, alpha, seed,
                  amount, scatter, closed=False):
    painter.setPen(Qt.NoPen)
    for x, y, r, faint in _speck_points(contours, width, seed, amount,
                                        scatter, closed):
        shade = QColor(color)
        shade.setAlphaF(max(0.0, min(1.0, alpha * amount * faint)))
        painter.setBrush(QBrush(shade, Qt.SolidPattern))
        painter.drawEllipse(QPointF(x, y), r, r)
    painter.setBrush(Qt.NoBrush)



def _paint_soft(painter, pts, stroke, color, width: float,
                alpha: float, closed: bool = False,
                extra_contours=None) -> None:
    """A halo instead of a line: no edge, no core, only a fade.

    Every contour is painted, so a brush face contour follows the
    outer loop and each hole, closing each loop that is fully visible.
    """
    contours = [pts] + list(extra_contours or [])
    if not any(_runs(contour) for contour in contours):
        return
    soft = max(0.0, min(1.0, float(stroke.get("soft") or 0.0)))
    base = _stroke_alpha(stroke, alpha)
    # A stored smooth of 0 is deliberate (an exact face contour); only a
    # missing value falls back to the freehand brush smoothing.
    smooth = int(stroke["smooth"]) if stroke.get("smooth") is not None else 2
    profile = str(stroke.get("pf") or "even")
    seed = _hash_text(stroke.get("id") or "draft")
    amount = _jitter_amount(stroke, width)
    shells = _soft_shells(width, soft, base, profile)
    for shell, (shell_width, shell_alpha) in enumerate(shells):
        if shell_alpha <= 0.004:
            continue
        shade = _shell_color(stroke, color, shell, len(shells))
        shade.setAlphaF(max(0.0, min(1.0, shell_alpha)))
        pen = QPen(shade, max(0.5, shell_width))
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        pen.setStyle(Qt.SolidLine)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        radius = max(0.5, shell_width / 2.0)
        for index, contour in enumerate(contours):
            wobble = _jitter(contour, amount, seed + index * 7919, shell)
            for run in _runs(wobble):
                if len(run) == 1:
                    painter.drawEllipse(QPointF(run[0][0], run[0][1]),
                                        radius, radius)
                    continue
                taper = _fx01(stroke.get("tp"))
                if taper > 0.01 and not closed:
                    samples = _samples(run, False,
                                       step=max(4.0, width * 0.22))
                    for a, b in zip(samples, samples[1:]):
                        factor = _taper_factor((a[4] + b[4]) / 2.0,
                                               taper)
                        seg_pen = QPen(shade, max(
                            0.5, shell_width * factor))
                        seg_pen.setCapStyle(Qt.RoundCap)
                        painter.setPen(seg_pen)
                        painter.drawLine(QPointF(a[0], a[1]),
                                         QPointF(b[0], b[1]))
                    painter.setPen(pen)
                    continue
                painter.drawPath(_smooth_path(
                    run, closed and len(run) == len(contour), smooth))
    texture = str(stroke.get("tx") or "smooth")
    grain = max(_fx01(stroke.get("gr")),
                0.55 if texture == "grain" else 0.0,
                0.45 if soft >= 0.6 else 0.0)
    scatter = max(_fx01(stroke.get("sc")),
                  0.65 if texture == "splatter" else 0.0)
    if texture == "splatter":
        grain = max(grain, 0.8)
    if grain > 0.01:
        _paint_specks(painter, contours, color, width, base, seed,
                      grain, scatter, closed)
    bristle = max(_fx01(stroke.get("br")),
                  0.75 if texture == "dry" else 0.0)
    if bristle > 0.01:
        strands = 5 + int(round(bristle * 8))
        shade = QColor(color)
        shade.setAlphaF(max(0.0, min(1.0, base * (0.15 + 0.4 * bristle))))
        pen = QPen(shade, max(0.7, width * 0.035))
        pen.setCapStyle(Qt.RoundCap)
        if texture == "dry":
            pen.setDashPattern([2.2, 0.7, 0.8, 1.1])
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        for contour in contours:
            for run in _runs(contour):
                if len(run) < 2:
                    continue
                for i in range(strands):
                    frac = (i / max(1, strands - 1) - 0.5) * 0.82
                    strand = _offset_run(
                        run, frac * width,
                        closed and len(run) == len(contour))
                    painter.drawPath(_smooth_path(
                        strand, closed and len(run) == len(contour),
                        smooth))
    edge = max(_fx01(stroke.get("ed")),
               0.75 if texture == "watercolor" else 0.0)
    if edge > 0.01:
        dark = _mix_colors(QColor(color), QColor("#000000"), 0.35)
        dark.setAlphaF(max(0.0, min(1.0, base * edge * 0.85)))
        pen = QPen(dark, max(0.8, width * 0.055))
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        for contour in contours:
            for run in _runs(contour):
                if len(run) < 2:
                    continue
                for side in (-0.46, 0.46):
                    rim = _offset_run(run, side * width,
                                      closed and len(run) == len(contour))
                    painter.drawPath(_smooth_path(
                        rim, closed and len(run) == len(contour), smooth))
    tip = str(stroke.get("tip") or "round")
    if tip in ("flat", "chisel"):
        shade = QColor(color)
        shade.setAlphaF(max(0.0, min(1.0, base * 0.4)))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(shade, Qt.SolidPattern))
        ry = width * (0.16 if tip == "flat" else 0.07)
        for contour in contours:
            for run in _runs(contour):
                for x, y, tx, ty, t, _d in _samples(
                        run, closed and len(run) == len(contour),
                        step=max(4.0, width * 0.28)):
                    factor = _taper_factor(t, _fx01(stroke.get("tp")),
                                           closed)
                    painter.save()
                    painter.translate(x, y)
                    angle = math.degrees(math.atan2(ty, tx))
                    if tip == "chisel":
                        angle += 35.0
                    painter.rotate(angle)
                    painter.drawEllipse(QPointF(0.0, 0.0),
                                        width * 0.5 * factor,
                                        max(0.6, ry * factor))
                    painter.restore()
        painter.setBrush(Qt.NoBrush)


def _stroke_world_contours(stroke):
    """Every world-space contour, including the holes of a boolean result."""
    contours = stroke.get("contours") or []
    return contours if contours else [stroke.get("p", [])]


def _compound_path(projected_contours, smooth: int = 0) -> QPainterPath:
    """Closed path for all visible contours, using even-odd holes."""
    path = QPainterPath()
    for contour in projected_contours:
        if len(contour) >= 3 and all(point[2] for point in contour):
            path.addPath(_smooth_path(contour, True, smooth))
    path.setFillRule(Qt.FillRule.OddEvenFill)
    return path


def _paint_hatch(painter, path, color, alpha: float, pattern: str,
                 scale: float = 1.0, seed: int = 0,
                 angle: float | None = None, zoom: float = 1.0) -> None:
    """Paint a transparent fill-pattern texture clipped to a closed path.

    One painter for every texture the Fill pattern offers -- lines,
    crossed lines, dots, stipple, checker, waves, zigzag, brick and
    scales -- so a filled shape and a Convert face Fill painting read
    exactly alike. ``scale`` is the pattern scale (1 = an 8 px tile)
    and ``angle`` rotates the whole texture in degrees: Lines at 0 is
    horizontal, at 90 vertical and at 45/-45 diagonal; Crossed lines
    at 0 is a grid and at 45 a crosshatch. Stipple is seeded per
    stroke so it never shimmers while orbiting.
    """
    pattern, angle = _migrated_fill_pattern(pattern, angle)
    if pattern == "solid" or path.isEmpty():
        return
    shade = QColor(color)
    shade.setAlphaF(max(0.0, min(1.0, alpha)))
    area = path.boundingRect()
    tile = 8.0 * max(0.25, min(3.0, _num(scale, 1.0))) * zoom
    # Zoomed far out the tile would shrink past reading and the rows
    # would multiply without limit; the texture stops at a fine grain.
    tile = max(tile, math.hypot(area.width(), area.height()) / 600.0)
    line_w = max(0.7, tile / 8.0)
    left, right = area.left(), area.right()
    top, bottom = area.top(), area.bottom()
    painter.save()
    if angle:
        # Rotate the texture about the area centre. The clip is the
        # inverse-rotated path, so on screen it stays exactly the
        # filled area; the drawing bounds grow to the circumscribed
        # square so the rotated texture still covers every corner.
        centre = area.center()
        cx, cy = centre.x(), centre.y()
        radius = math.hypot(area.width(), area.height()) / 2.0
        left, right = cx - radius, cx + radius
        top, bottom = cy - radius, cy + radius
        painter.translate(cx, cy)
        painter.rotate(angle)
        painter.translate(-cx, -cy)
        rad = math.radians(angle)
        cos_a, sin_a = math.cos(rad), math.sin(rad)
        inverse = QTransform(
            cos_a, -sin_a, sin_a, cos_a,
            cx - (cos_a * cx + sin_a * cy),
            cy - (-sin_a * cx + cos_a * cy))
        painter.setClipPath(path.transformed(inverse),
                            Qt.ClipOperation.IntersectClip)
    else:
        painter.setClipPath(path, Qt.ClipOperation.IntersectClip)
    painter.setPen(QPen(shade, line_w))
    painter.setBrush(Qt.NoBrush)
    x0 = math.floor(left / tile) * tile
    y0 = math.floor(top / tile) * tile

    def rows(step=tile):
        y = y0
        while y <= bottom + step:
            yield y
            y += step

    def cols(step=tile):
        x = x0
        while x <= right + step:
            yield x
            x += step

    if pattern in ("lines", "crossed"):
        # One family along the angle; Crossed lines adds the family
        # across it. Angle 0: horizontal / grid. Angle 90: vertical.
        # Angle 45 or -45: diagonal hatch / crosshatch.
        for y in rows():
            painter.drawLine(QPointF(left, y), QPointF(right, y))
        if pattern == "crossed":
            for x in cols():
                painter.drawLine(QPointF(x, top), QPointF(x, bottom))
    elif pattern in ("dots", "stipple", "checker"):
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(shade, Qt.SolidPattern))
        for j, y in enumerate(rows()):
            for i, x in enumerate(cols()):
                if pattern == "checker":
                    if (i + j) % 2 == 0:
                        painter.drawRect(QRectF(x, y, tile, tile))
                elif pattern == "dots":
                    offset = tile * 0.5 if j % 2 else 0.0
                    painter.drawEllipse(
                        QPointF(x + tile * 0.5 + offset, y + tile * 0.5),
                        max(0.7, tile * 0.16), max(0.7, tile * 0.16))
                else:  # stipple: seeded specks, denser in patches
                    for k in range(3):
                        if _noise(seed, i * 3 + k, j) < -0.15:
                            continue
                        dx = (_noise(seed, i, j * 3 + k) * 0.5 + 0.5) * tile
                        dy = (_noise(seed, j, i * 3 + k) * 0.5 + 0.5) * tile
                        r = max(0.5, tile * 0.09
                                * (0.6 + 0.4 * abs(_noise(seed, i + k, j))))
                        painter.drawEllipse(QPointF(x + dx, y + dy), r, r)
        painter.setBrush(Qt.NoBrush)
    elif pattern in ("waves", "zigzag"):
        for y in rows():
            wave = QPainterPath()
            wave.moveTo(left, y + tile * 0.5)
            x = left
            up = True
            while x < right:
                nxt = min(right, x + tile)
                if pattern == "waves":
                    wave.cubicTo(x + tile * 0.33,
                                 y + (0.05 if up else 0.95) * tile,
                                 x + tile * 0.67,
                                 y + (0.05 if up else 0.95) * tile,
                                 nxt, y + tile * 0.5)
                else:
                    wave.lineTo(x + tile * 0.5,
                                y + (0.08 if up else 0.92) * tile)
                    wave.lineTo(nxt, y + tile * 0.5)
                x = nxt
                up = not up
            painter.drawPath(wave)
    elif pattern == "brick":
        for j, y in enumerate(rows(tile * 0.5)):
            painter.drawLine(QPointF(left, y), QPointF(right, y))
            offset = tile if j % 2 else 0.0
            x = x0 - tile + offset
            while x <= right + tile:
                painter.drawLine(QPointF(x, y),
                                 QPointF(x, y + tile * 0.5))
                x += tile * 2.0
    elif pattern == "scales":
        for j, y in enumerate(rows(tile * 0.5)):
            offset = tile * 0.5 if j % 2 else 0.0
            x = x0 - tile + offset
            while x <= right + tile:
                painter.drawArc(QRectF(x, y - tile * 0.5, tile, tile),
                                180 * 16, 180 * 16)
                x += tile
    painter.restore()


def _pencil_segments(run, stroke, width, closed=False):
    """Graphite core segments: ``(a, b, width_factor, alpha_factor)``.

    Hard grades lay a thinner, paler, more broken core; soft grades a
    wider, darker, continuous one. Pressure variation breathes along
    the mark and taper pinches open ends, all from the stroke seed so
    the mark never shimmers between frames.
    """
    seed = _hash_text(stroke.get("id") or "draft")
    hardness = _fx01(stroke.get("hd"), 0.5)
    pressure = _fx01(stroke.get("vr"))
    taper = _fx01(stroke.get("tp"))
    samples = _samples(run, closed, step=max(2.0, width * 0.7))
    out = []
    for i, (a, b) in enumerate(zip(samples, samples[1:])):
        tooth = _noise(seed, i, 23)          # -1..1, paper tooth
        if tooth < -(1.15 - hardness * 0.75):
            continue                          # a gap in the graphite
        factor = _taper_factor((a[4] + b[4]) / 2.0, taper, closed)
        factor *= (1.18 - hardness * 0.45)
        factor *= 1.0 + pressure * 0.5 * _noise(seed, int(a[5] / 16.0), 7)
        alpha = (1.08 - hardness * 0.55) * (0.72 + 0.28 * abs(tooth))
        alpha *= 1.0 + pressure * 0.45 * _noise(seed, int(a[5] / 16.0), 11)
        out.append((a, b, max(0.25, factor), max(0.08, min(1.0, alpha))))
    return out


def _paint_pencil(painter, projected, stroke, color, width, alpha,
                  zoom: float = 1.0):
    """A graphite mark shedding powder: smudge, broken core, loose dust."""
    closed = bool(stroke.get("closed"))
    base = _stroke_alpha(stroke, alpha)
    seed = _hash_text(stroke.get("id") or "draft")
    smudge = _fx01(stroke.get("sm"))
    if smudge > 0.01:
        shade = QColor(color)
        shade.setAlphaF(max(0.0, min(1.0, base * smudge * 0.13)))
        pen = QPen(shade, max(1.0, width * (1.6 + 2.2 * smudge)))
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        for contour in projected:
            for run in _runs(contour):
                if len(run) >= 2:
                    shifted = _offset_run(
                        run, width * 0.45 * smudge,
                        closed and len(run) == len(contour))
                    painter.drawPath(_smooth_path(
                        shifted, closed and len(run) == len(contour),
                        int(stroke.get("smooth") or 0)))
    # Core: two or three graphite strands inside the width.
    strands = 3 if width >= 3.0 else 2
    for strand in range(strands):
        frac = (strand / max(1, strands - 1) - 0.5) * 0.55
        share = 0.85 if strand == strands // 2 else 0.45
        for contour in projected:
            for run in _runs(contour):
                if len(run) < 2:
                    continue
                is_closed = closed and len(run) == len(contour)
                shifted = _offset_run(run, frac * width, is_closed)
                for a, b, factor, alpha_factor in _pencil_segments(
                        shifted, stroke, width, is_closed):
                    shade = QColor(color)
                    shade.setAlphaF(max(0.0, min(
                        1.0, base * share * alpha_factor)))
                    pen = QPen(shade, max(0.4, width * 0.62 * factor))
                    pen.setCapStyle(Qt.RoundCap)
                    painter.setPen(pen)
                    painter.setBrush(Qt.NoBrush)
                    painter.drawLine(QPointF(a[0], a[1]),
                                     QPointF(b[0], b[1]))
    powder = _fx01(stroke.get("pw"))
    if powder > 0.01:
        size = 0.45 + 1.15 * _fx01(stroke.get("pz"))
        painter.setPen(Qt.NoPen)
        for x, y, r, faint in _speck_points(
                projected, max(width * 2.0, 6.0 * zoom), seed, powder,
                _fx01(stroke.get("ps")), closed):
            shade = QColor(color)
            shade.setAlphaF(max(0.0, min(
                1.0, base * powder * faint * 0.75)))
            painter.setBrush(QBrush(shade, Qt.SolidPattern))
            painter.drawEllipse(QPointF(x, y), r * size, r * size)
        painter.setBrush(Qt.NoBrush)


def _paint_stroke(painter, pts, stroke, scale: float = 1.0,
                  alpha: float = 1.0, extra_contours=None) -> None:
    """Draw one stroke, optionally with multiple boolean-result contours.

    ``scale`` is the zoom factor against the zoom the stroke was drawn
    at: the width, the fill-pattern tile, the grain and the wobble all
    grow and shrink with the model, not with the screen.
    """
    if not pts:
        return
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    projected = [pts] + list(extra_contours or [])
    color = _stroke_color(stroke)
    width = max(0.5, float(stroke.get("w") or 3.0) * scale)
    smooth = int(stroke.get("smooth") or 0)

    if float(stroke.get("soft") or 0.0) > 0.01:
        _paint_soft(painter, pts, stroke, color, width, alpha,
                    closed=bool(stroke.get("closed")),
                    extra_contours=extra_contours)
        return

    if str(stroke.get("kind") or "") in (
            "free", "face_contour", "pencil", "face_texture",
            "face_contour_pencil", "face_texture_pencil"):
        amount = _pen_wobble_amount(stroke, width, scale)
        if amount > 0.05:
            seed = _hash_text(stroke.get("id") or "draft")
            projected = [_pen_wobble(contour, amount, seed + index * 7919)
                         for index, contour in enumerate(projected)]
            pts = projected[0]

    if str(stroke.get("kind") or "") in ("pencil", "face_contour_pencil", "face_texture_pencil"):
        _paint_pencil(painter, projected, stroke, color, width, alpha,
                      zoom=scale)
        return

    fill = float(stroke.get("fill") or 0.0)
    wanted = str(stroke.get("fc") or "")
    explicit_fill = QColor(wanted).isValid() if wanted else False
    flat = [point for contour in projected for point in contour]
    if fill > 0.01 and len(flat) >= 3 and             (_has_stroke_color(stroke) or explicit_fill):
        path = _compound_path(projected, smooth)
        if not path.isEmpty():
            fill_color = QColor(color)
            if explicit_fill:
                fill_color = QColor(wanted)
            painter.setPen(Qt.NoPen)
            pattern, pattern_angle = _migrated_fill_pattern(
                stroke.get("fp"),
                stroke.get("fa") if "fa" in stroke else None)
            if pattern != "solid":
                # Texture over the gradient when one is asked for, so
                # the dragged tone still shows under the pattern; with
                # a solid gradient the texture alone is the fill.
                if str(stroke.get("fg") or "solid") in ("linear", "radial") \
                        and str(stroke.get("fc2") or ""):
                    painter.setBrush(_fill_brush(
                        stroke, flat, fill * alpha, fill_color))
                    painter.drawPath(path)
                _paint_hatch(painter, path, fill_color, fill * alpha,
                             pattern, _num(stroke.get("fs"), 1.0),
                             _hash_text(stroke.get("id") or "draft"),
                             pattern_angle, zoom=scale)
            else:
                painter.setBrush(_fill_brush(stroke, flat, fill * alpha,
                                             fill_color))
                painter.drawPath(path)

    if not _has_stroke_color(stroke):
        return
    closed = bool(stroke.get("closed"))
    base_alpha = _stroke_alpha(stroke, alpha)
    style = str(stroke.get("ls") or "solid")
    seed = _hash_text(stroke.get("id") or "draft")

    def make_pen(alpha_value, pen_width):
        shade = QColor(color)
        shade.setAlphaF(max(0.0, min(1.0, alpha_value)))
        pen = QPen(shade, max(0.4, pen_width))
        pen.setCapStyle(_cap_style(stroke))
        pen.setJoinStyle(_join_style(stroke))
        dash = _dash_units(style)
        if dash:
            pen.setDashPattern(dash)
        return pen, shade

    # Glow first: wide, faint shells under the line itself.
    glow = _fx01(stroke.get("gl"))
    if glow > 0.01:
        for factor, share in ((4.5, 0.10), (2.8, 0.16), (1.8, 0.22)):
            pen, _shade = make_pen(base_alpha * glow * share,
                                   width * (1.0 + factor * glow))
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            for contour in projected:
                for run in _runs(contour):
                    if len(run) >= 2:
                        painter.drawPath(_smooth_path(
                            run, closed and len(run) == len(contour),
                            smooth))

    # Passes: one line, a double rule, or sketchy overlapping strokes.
    if style == "double":
        passes = [(-max(1.6 * scale, width * 0.72),
                   max(0.7, width * 0.45), 1.0),
                  (max(1.6 * scale, width * 0.72),
                   max(0.7, width * 0.45), 1.0)]
    elif style == "sketchy":
        passes = [(-width * 0.45, width * 0.8, 0.45),
                  (0.0, width, 0.65),
                  (width * 0.45, width * 0.8, 0.45)]
    else:
        passes = [(0.0, width, 1.0)]
    taper = _fx01(stroke.get("tp"))
    variation = _fx01(stroke.get("vr"))
    for pass_index, (offset, pass_width, share) in enumerate(passes):
        pen, shade = make_pen(base_alpha * share, pass_width)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        for contour in projected:
            for run in _runs(contour):
                is_closed = closed and len(run) == len(contour)
                shifted = _offset_run(run, offset, is_closed)
                if style == "sketchy":
                    shifted = _jitter(shifted, width * 0.22,
                                      seed + pass_index * 104729, 3)
                if len(shifted) == 1:
                    radius = pass_width / 2.0
                    painter.setBrush(QBrush(shade, Qt.SolidPattern))
                    if str(stroke.get("cap") or "round") == "round":
                        painter.drawEllipse(
                            QPointF(shifted[0][0], shifted[0][1]),
                            radius, radius)
                    else:
                        painter.drawRect(QRectF(
                            shifted[0][0] - radius, shifted[0][1] - radius,
                            pass_width, pass_width))
                    painter.setBrush(Qt.NoBrush)
                    continue
                if taper > 0.01 or variation > 0.01:
                    samples = _samples(shifted, is_closed,
                                       step=max(3.0, width * 0.8))
                    dash = _dash_units(style)
                    for a, b in zip(samples, samples[1:]):
                        if dash:
                            cycle = sum(dash) * width
                            phase = a[5] % cycle if cycle else 0.0
                            on = dash[0] * width
                            if len(dash) > 2:
                                on = (phase < dash[0] * width or
                                      dash[0] * width + dash[1] * width
                                      <= phase <
                                      (dash[0] + dash[1] + dash[2]) * width)
                            elif phase >= on:
                                continue
                            if len(dash) > 2 and not on:
                                continue
                        factor = _taper_factor((a[4] + b[4]) / 2.0,
                                               taper, is_closed)
                        if variation > 0.01:
                            wave = _noise(seed, int(a[5] / 14.0), 7)
                            factor *= 1.0 + variation * 0.55 * wave
                        seg_pen, _s = make_pen(
                            base_alpha * share,
                            max(0.4, pass_width * factor))
                        seg_pen.setDashPattern([])
                        painter.setPen(seg_pen)
                        painter.drawLine(QPointF(a[0], a[1]),
                                         QPointF(b[0], b[1]))
                    painter.setPen(pen)
                    continue
                painter.drawPath(_smooth_path(shifted, is_closed, smooth))
    grain = _fx01(stroke.get("gr"))
    if grain > 0.01:
        _paint_specks(painter, projected, color, max(width, 6.0 * scale),
                      base_alpha, seed, grain, 0.25, closed)


def _paint_layers(painter, viewport, doc, scale: float = 1.0) -> None:
    """Every visible layer, bottom to top, at its own opacity."""
    for lay in doc["layers"]:
        if not lay["visible"] or not lay["strokes"]:
            continue
        painter.setOpacity(max(0.0, min(1.0, float(lay["opacity"]))))
        for st in _visible_strokes(lay):
            contours = _stroke_world_contours(st)
            projected = [_project(viewport, contour) for contour in contours]
            _paint_stroke(painter, projected[0], st,
                          scale * _zoom_factor(viewport, st, anchor=True),
                          extra_contours=projected[1:])
        painter.setOpacity(1.0)


def _path_data(path) -> str:
    """A QPainterPath as an SVG ``d`` attribute."""
    if path.isEmpty():
        return ""
    parts = []
    i = 0
    count = path.elementCount()
    while i < count:
        el = path.elementAt(i)
        kind = _element_type(el)
        if kind == 0:                       # MoveTo
            parts.append(f"M {el.x:.2f} {el.y:.2f}")
        elif kind == 1:                     # LineTo
            parts.append(f"L {el.x:.2f} {el.y:.2f}")
        elif kind == 2 and i + 2 < count:   # CurveTo (+ 2 control data)
            c2 = path.elementAt(i + 1)
            end = path.elementAt(i + 2)
            parts.append(f"C {el.x:.2f} {el.y:.2f} {c2.x:.2f} {c2.y:.2f} "
                         f"{end.x:.2f} {end.y:.2f}")
            i += 2
        i += 1
    return " ".join(parts)


def _element_type(element) -> int:
    """The QPainterPath element type as an int, however it is exposed."""
    got = getattr(element, "type", None)
    if callable(got):
        try:
            got = got()
        except Exception:  # noqa: BLE001
            return 0
    got = getattr(got, "value", got)
    try:
        return int(got)
    except (TypeError, ValueError):
        return 0


def _segment_distance(px, py, x0, y0, x1, y1) -> float:
    """Distance from a pixel to a screen segment."""
    dx, dy = x1 - x0, y1 - y0
    span = dx * dx + dy * dy
    if span <= 1e-9:
        return math.hypot(px - x0, py - y0)
    t = ((px - x0) * dx + (py - y0) * dy) / span
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (x0 + t * dx), py - (y0 + t * dy))


def _pick(viewport, strokes, sx, sy, skip=()):
    """The id of the stroke nearest to the pixel, within its reach, or None.

    A solid stroke is picked within ``PICK_PX`` of its line; a soft one can
    be picked anywhere inside its halo, because that is the part you see.
    """
    best, best_score = None, 1.0
    for st in strokes:
        if not st.get("visible", True) or st["id"] in skip:
            continue
        reach = PICK_PX
        if float(st.get("soft") or 0.0) > 0.01:
            reach = max(PICK_PX, float(st.get("w") or 0.0)
                        * _zoom_factor(viewport, st) * 0.5)
        for contour in _stroke_world_contours(st):
            pts = _project(viewport, contour)
            for (x0, y0, f0), (x1, y1, f1) in zip(pts, pts[1:]):
                if not (f0 and f1):
                    continue
                score = _segment_distance(sx, sy, x0, y0, x1, y1) / reach
                if score <= best_score:
                    best, best_score = st["id"], score
    return best


# ---------------------------------------------------------------------------
# Snapping
# ---------------------------------------------------------------------------

def _modifiers():
    try:
        return QApplication.keyboardModifiers()
    except Exception:  # noqa: BLE001 -- no app, no modifiers
        return Qt.KeyboardModifier.NoModifier


def _snap_candidates(strokes):
    """World points worth snapping to, with the label of what they are."""
    out = []
    for st in strokes:
        contours = _stroke_world_contours(st)
        pts = [point for contour in contours for point in contour]
        if not pts:
            continue
        for contour in contours:
            if contour:
                out.append((QVector3D(*contour[0]), "end"))
                out.append((QVector3D(*contour[-1]), "end"))
        if st["kind"] in ("rect", "circle", "ellipse", "polygon", "star", "boolean"):
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            cz = sum(p[2] for p in pts) / len(pts)
            out.append((QVector3D(cx, cy, cz), "center"))
        # Midpoints of the shape's own corners: the cheap, useful ones.
        if st["kind"] in ("line", "rect", "polyline") and len(pts) > 1:
            for a, b in zip(pts, pts[1:]):
                out.append((QVector3D((a[0] + b[0]) / 2.0,
                                      (a[1] + b[1]) / 2.0,
                                      (a[2] + b[2]) / 2.0), "mid"))
    return out


def _snap_point(viewport, strokes, world):
    """``(world, label)`` -- the snapped point and what it snapped to.

    Alt turns snapping off; the grid is tried when no vertex is close
    enough. Nothing here raises: a snap is a convenience, never a reason
    for the tool to stop working.
    """
    try:
        if _modifiers() & Qt.KeyboardModifier.AltModifier:
            return world, ""
    except Exception:  # noqa: BLE001
        pass
    try:
        here = _project(viewport, [(world.x(), world.y(), world.z())])[0]
    except Exception:  # noqa: BLE001
        here = None
    if here is not None and here[2] and strokes:
        try:
            cands = _snap_candidates(strokes)
            pts = _project(viewport, [(c.x(), c.y(), c.z()) for c, _ in cands])
        except Exception:  # noqa: BLE001
            cands, pts = [], []
        best, best_d, label = None, SNAP_PX, ""
        for (p, (cand, lab)) in zip(pts, cands):
            if not p[2]:
                continue
            d = math.hypot(p[0] - here[0], p[1] - here[1])
            if d <= best_d:
                best, best_d, label = cand, d, lab
        if best is not None:
            return QVector3D(best), label
    grid = float(_SNAP.get("grid") or 0.0)
    if grid > 0:
        return (QVector3D(round(world.x() / grid) * grid,
                          round(world.y() / grid) * grid,
                          round(world.z() / grid) * grid), "grid")
    return world, ""


def _paint_snap(painter, viewport, world, label: str) -> None:
    """A small marker, and the name of what the point landed on."""
    try:
        got = _project(viewport, [(world.x(), world.y(), world.z())])[0]
    except Exception:  # noqa: BLE001
        return
    if not got[2]:
        return
    x, y = got[0], got[1]
    color = QColor("#3f7fd1")
    pen = QPen(color, 1.4)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    if label == "center":
        painter.drawEllipse(QPointF(x, y), 6.0, 6.0)
    elif label == "mid":
        painter.drawPolygon(QPolygonF([QPointF(x, y - 5.0),
                                       QPointF(x + 5.0, y),
                                       QPointF(x, y + 5.0),
                                       QPointF(x - 5.0, y)]))
    elif label == "grid":
        painter.drawLine(QPointF(x - 6, y), QPointF(x + 6, y))
        painter.drawLine(QPointF(x, y - 6), QPointF(x, y + 6))
    else:
        painter.drawRect(QRectF(x - 5.0, y - 5.0, 10.0, 10.0))
    if label:
        painter.setPen(QPen(color, 1.0))
        painter.drawText(QPointF(x + 10.0, y - 8.0), label)


# ---------------------------------------------------------------------------
# Geometry: the shapes, on the plane the stroke began on
# ---------------------------------------------------------------------------

def _plane_basis(normal):
    """Two unit vectors spanning the plane whose normal is ``normal``."""
    n = QVector3D(normal)
    if n.length() < 1e-9:
        n = QVector3D(0.0, 0.0, 1.0)
    n = n.normalized()
    ref = QVector3D(0.0, 0.0, 1.0) if abs(n.z()) < 0.95 else QVector3D(1.0, 0.0, 0.0)
    u = QVector3D.crossProduct(ref, n)
    if u.length() < 1e-9:
        u = QVector3D.crossProduct(QVector3D(0.0, 1.0, 0.0), n)
    u = u.normalized()
    v = QVector3D.crossProduct(n, u).normalized()
    return u, v


def _plane_xy(origin, u, v, point):
    """The 2D coordinates of ``point`` in the plane's own frame."""
    d = QVector3D(point) - origin
    return QVector3D.dotProduct(d, u), QVector3D.dotProduct(d, v)


def _from_xy(origin, u, v, x, y):
    return origin + u * x + v * y


def _circumcenter(a, b, c):
    """The centre of the circle through three 2D points, or ``None``."""
    d = 2.0 * (a[0] * (b[1] - c[1]) + b[0] * (c[1] - a[1])
               + c[0] * (a[1] - b[1]))
    if abs(d) < 1e-12:
        return None
    a2 = a[0] * a[0] + a[1] * a[1]
    b2 = b[0] * b[0] + b[1] * b[1]
    c2 = c[0] * c[0] + c[1] * c[1]
    ux = (a2 * (b[1] - c[1]) + b2 * (c[1] - a[1]) + c2 * (a[1] - b[1])) / d
    uy = (a2 * (c[0] - b[0]) + b2 * (a[0] - c[0]) + c2 * (b[0] - a[0])) / d
    return (ux, uy)


def _ring(cx, cy, rx, ry, count):
    return [(cx + rx * math.cos(TAU * i / count),
             cy + ry * math.sin(TAU * i / count)) for i in range(count)]


def shape_points(kind, pts, normal, sides: int = 6):
    """``(world points, closed)`` for a shape from the points given.

    ``pts`` is what the user has laid down: the first point anchors the
    shape, the last one sizes it (and, for the arc, the middle one bulges
    it). Everything is built in the plane's own frame, so the shape is
    flat and stays on the plane it was started on.
    """
    if len(pts) < 2:
        return list(pts), False
    if kind == "line":
        return [QVector3D(pts[0]), QVector3D(pts[-1])], False
    if kind == "polyline":
        return [QVector3D(p) for p in pts], False

    origin = QVector3D(pts[0])
    u, v = _plane_basis(normal)
    ax, ay = 0.0, 0.0
    bx, by = _plane_xy(origin, u, v, pts[-1])

    def w(x, y):
        return _from_xy(origin, u, v, x, y)

    if kind == "rect":
        return [w(ax, ay), w(bx, ay), w(bx, by), w(ax, by)], True

    if kind == "ellipse":
        cx, cy = (ax + bx) / 2.0, (ay + by) / 2.0
        rx, ry = abs(bx - ax) / 2.0, abs(by - ay) / 2.0
        if rx < 1e-6 or ry < 1e-6:
            return [QVector3D(pts[0]), QVector3D(pts[-1])], False
        return [w(x, y) for x, y in _ring(cx, cy, rx, ry, 96)], True

    if kind == "circle":
        radius = math.hypot(bx - ax, by - ay)
        if radius < 1e-6:
            return [QVector3D(pts[0]), QVector3D(pts[-1])], False
        return [w(x, y) for x, y in _ring(ax, ay, radius, radius, 96)], True

    if kind in ("polygon", "star"):
        radius = math.hypot(bx - ax, by - ay)
        if radius < 1e-6:
            return [QVector3D(pts[0]), QVector3D(pts[-1])], False
        start = math.atan2(by - ay, bx - ax)
        count = max(3, int(sides))
        if kind == "polygon":
            return [w(ax + radius * math.cos(start + TAU * i / count),
                      ay + radius * math.sin(start + TAU * i / count))
                    for i in range(count)], True
        inner = radius * 0.45
        out = []
        for i in range(count * 2):
            r = radius if i % 2 == 0 else inner
            ang = start + math.pi * i / count
            out.append(w(ax + r * math.cos(ang), ay + r * math.sin(ang)))
        return out, True

    if kind == "arc":
        if len(pts) < 3:
            return [QVector3D(pts[0]), QVector3D(pts[-1])], False
        q0 = _plane_xy(origin, u, v, pts[0])
        q1 = _plane_xy(origin, u, v, pts[1])
        q2 = _plane_xy(origin, u, v, pts[-1])
        center = _circumcenter(q0, q1, q2)
        if center is None:
            return [QVector3D(pts[0]), QVector3D(pts[-1])], False
        cx, cy = center
        radius = math.hypot(q0[0] - cx, q0[1] - cy)
        if radius < 1e-6:
            return [QVector3D(pts[0]), QVector3D(pts[-1])], False
        a0 = math.atan2(q0[1] - cy, q0[0] - cx)
        a1 = math.atan2(q1[1] - cy, q1[0] - cx)
        a2 = math.atan2(q2[1] - cy, q2[0] - cx)
        sweep = (a2 - a0) % TAU
        if (a1 - a0) % TAU > sweep:      # the middle point is the other way
            sweep -= TAU
        steps = max(8, min(200, int(abs(sweep) / math.pi * 64)))
        return [w(cx + radius * math.cos(a0 + sweep * i / steps),
                  cy + radius * math.sin(a0 + sweep * i / steps))
                for i in range(steps + 1)], False

    return [QVector3D(pts[0]), QVector3D(pts[-1])], False


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

def _hint(viewport, text: str, msec: int = 1500) -> None:
    """Say something in the status bar, never risking the commit that came
    before it: a viewport without a window or a status bar is not a reason
    to lose a stroke."""
    try:
        viewport.flash_status(text, msec)
    except Exception:  # noqa: BLE001
        pass


def _fail(viewport, exc: BaseException) -> None:
    """An unexpected error, said out loud instead of swallowed."""
    _hint(viewport, f"Croquis on model: {type(exc).__name__}: {exc}", 6000)


def _view_normal(viewport):
    """The camera's view direction, or ``None`` -- this never raises."""
    camera = getattr(viewport, "camera", None)
    if camera is None:
        return None
    try:
        return QVector3D(camera.forward())
    except Exception:  # noqa: BLE001 -- older or newer camera API
        pass
    try:  # the orbital camera: eye = target + distance-(cp-cy, cp-sy, sp)
        cp = math.cos(camera.pitch)
        return QVector3D(-cp * math.cos(camera.yaw),
                         -cp * math.sin(camera.yaw),
                         -math.sin(camera.pitch))
    except Exception:  # noqa: BLE001
        return None


def _make_sticky(viewport, tool) -> None:
    """Put a plugin tool in the hand, and keep it there.

    A tool picked from the Extensions menu is one-shot: ``on_activate`` runs
    and the viewport's tool is left alone. A pen has to stay active to
    receive press/drag/release, so it hands itself to the viewport -- and
    ``set_active_tool`` calls ``on_activate`` again, hence the flag.
    """
    if getattr(viewport, "active_tool", None) is tool:
        return
    if getattr(tool, "_entering", False):
        return
    tool._entering = True
    try:
        viewport.set_active_tool(tool)
    finally:
        tool._entering = False
    if getattr(viewport, "active_tool", None) is not tool:
        _hint(viewport, "Croquis on model: the viewport did not take the tool", 6000)


def _take_tool(app, tool_class, announce: bool = True) -> None:
    """Hand a Croquis on model tool to the viewport (menu actions use this)."""
    viewport = getattr(app, "viewport", None)
    if viewport is None:
        return
    try:
        viewport.set_active_tool(tool_class())
        viewport.setFocus()
    except Exception as exc:  # noqa: BLE001
        _hint(viewport, f"Croquis on model: {type(exc).__name__}: {exc}", 6000)
        return
    if announce:
        _hint(viewport, f"Croquis on model: {tool_class.name}")


class _StickyTool(Tool):
    """A plugin tool that keeps the hand: press, drag, release reach it."""

    shortcut = None
    uses_snap = False

    def draw_overlay(self, viewport, painter: QPainter) -> None:
        """Preview is painted last by the extension overlay."""

    def __init__(self) -> None:
        self._entering = False

    # ---- Lifecycle ---------------------------------------------------------
    def on_activate(self, viewport) -> None:
        self._forget()
        _make_sticky(viewport, self)

    def on_deactivate(self, viewport) -> None:
        self._forget()

    def on_cancel(self, viewport) -> None:
        self._forget()
        viewport.update()

    def _forget(self) -> None:  # pragma: no cover -- overridden
        pass


def _stroke_dict(points, kind: str, closed: bool, smooth: int,
                 turbulence: float = 0.0, normal=None,
                 outline: bool = True) -> dict:
    """A stroke as the document keeps it.

    With ``outline`` off (Shapes Contour: None) the stroke colour is
    "none", so no outline is drawn in the viewport, PNG or SVG, and
    the fill is forced on: the shape is only its colour zone. An
    empty fill colour then falls back to the pen colour, as a face
    fill does, instead of vanishing with the outline.
    """
    pen_color = str(_PEN["color"] or "")
    no_outline = (not outline) or pen_color.strip().lower() == "none"
    fallback = (str(_PEN["fill_color"] or PALETTE[0][1])
                if pen_color.strip().lower() == "none" else pen_color)
    stroke = {
        "id": uuid.uuid4().hex[:12],
        "c": "none" if not outline else pen_color,
        **_fill_snapshot(fallback if no_outline else ""),
        "w": float(_PEN["width"]),
        "p": [(float(p.x()), float(p.y()), float(p.z())) for p in points],
        "kind": kind,
        "fill": (float(_PEN["fill_alpha"])
                 if _PEN["fill"] or not outline else 0.0),
        "closed": bool(closed),
        "smooth": int(smooth),
        "soft": 0.0,
        "a": 1.0,
        "jt": max(0.0, min(1.0, float(turbulence))),
        **_pen_fx(),
    }
    if normal is not None and normal.length() > 1e-9:
        unit = normal.normalized()
        stroke["normal"] = (float(unit.x()), float(unit.y()),
                           float(unit.z()))
    return stroke


class ScribbleTool(_StickyTool):
    """Free-hand brush: press, drag, release -- one stroke, one undo step."""

    name = "Croquis on model pen"
    description = (
        "Draw free-hand over the model; every stroke is one undo step.")
    uses_snap = False
    #: A pen with no icon of its own still says so on the pointer.
    qt_cursor = Qt.CursorShape.CrossCursor

    def __init__(self) -> None:
        super().__init__()
        self._points: list = []
        self._plane = None
        self._normal = None
        self._last_px = None
        self._pending_point = None
        self._stroke_id = None

    # ---- Input -------------------------------------------------------------
    def drag_plane(self, viewport):
        """Use the active saved plane, or the plane this stroke began on."""
        if self._points and self._plane is not None and self._normal is not None:
            return (self._plane, self._normal)
        plane = active_drawing_plane(_APP, viewport.scene)
        if plane is not None:
            return (QVector3D(*plane["origin"]),
                    QVector3D(*plane["normal"]))
        return None

    def on_click(self, ctx: ToolContext) -> None:
        if not self._points:
            self._stroke_id = uuid.uuid4().hex[:12]
            plane = active_drawing_plane(_APP, ctx.viewport.scene)
            self._plane = QVector3D(ctx.world)
            self._last_px = None
            self._normal = (QVector3D(*plane["normal"]) if plane is not None
                            else _view_normal(ctx.viewport))
        try:
            self._add(ctx)
        except Exception as exc:  # noqa: BLE001 -- said in the status bar
            _fail(ctx.viewport, exc)
        ctx.viewport.update()

    def on_hover(self, ctx: ToolContext) -> None:
        if not self._points:
            return
        try:
            self._add(ctx)
        except Exception as exc:  # noqa: BLE001
            _fail(ctx.viewport, exc)
        ctx.viewport.update()

    def on_release(self, viewport) -> None:
        points = list(self._points)
        if (self._pending_point is not None and len(points) < MAX_POINTS
                and (not points
                     or (points[-1] - self._pending_point).lengthSquared()
                     >= 1e-8)):
            points.append(self._pending_point)
        self._points = []
        stroke_id, self._stroke_id = self._stroke_id, None
        normal, self._normal = self._normal, None
        self._plane = None
        self._last_px = None
        self._pending_point = None
        if len(points) < 2 or _APP is None:
            viewport.update()
            return
        try:
            stroke = self._new_stroke(points, normal=normal)
            if stroke_id:
                stroke["id"] = stroke_id
            if not _append_stroke(_APP, viewport.scene, stroke):
                _hint(viewport, "Croquis on model: this layer is hidden or locked",
                      6000)
                viewport.update()
                return
        except Exception as exc:  # noqa: BLE001 -- said, not swallowed
            _fail(viewport, exc)
            viewport.update()
            return
        _hint(viewport, f"Croquis on model: {total_strokes(_APP, viewport.scene)} "
                        f"strokes")
        viewport.update()

    # ---- Drawing -----------------------------------------------------------
    def draw_preview(self, viewport, painter: QPainter) -> None:
        """The stroke being drawn, over the committed ones."""
        points = self._preview_points()
        if len(points) < 2:
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        _paint_stroke(painter, _project(
            viewport, [(p.x(), p.y(), p.z()) for p in points]),
            self._overlay_stroke())

    # ---- What this tool lays down ------------------------------------------
    def _new_stroke(self, points, normal=None) -> dict:
        """The stroke a drag becomes; the brush overrides this."""
        return _stroke_dict(points, "free", bool(_PEN["fill"]), PEN_SMOOTH,
                            turbulence=float(_PEN["turbulence"]),
                            normal=normal)

    def _overlay_stroke(self) -> dict:
        """The stroke being drawn, as the overlay paints it."""
        return {"c": _PEN["color"], **_fill_snapshot(),
                "w": float(_PEN["width"]),
                "fill": float(_PEN["fill_alpha"]) if _PEN["fill"] else 0.0,
                "closed": bool(_PEN["fill"]),
                "smooth": PEN_SMOOTH,
                "soft": 0.0, "a": 1.0,
                "kind": "free", "jt": float(_PEN["turbulence"]),
                **_pen_fx(),
                "id": self._stroke_id or "draft"}

    # ---- Internals ---------------------------------------------------------
    def _add(self, ctx: ToolContext) -> None:
        sx, sy = ctx.screen.x(), ctx.screen.y()
        spacing = _trace_spacing_px()
        point = QVector3D(ctx.world)
        if self._points and (self._points[-1] - point).lengthSquared() < 1e-8:
            self._pending_point = None
            return
        if self._last_px is not None and \
                abs(sx - self._last_px[0]) + abs(sy - self._last_px[1]) \
                < spacing:
            self._pending_point = point
            return
        if len(self._points) >= MAX_POINTS:
            return
        self._last_px = (sx, sy)
        self._pending_point = None
        self._points.append(point)

    def _preview_points(self):
        points = list(self._points)
        if (self._pending_point is not None and len(points) < MAX_POINTS
                and (not points
                     or (points[-1] - self._pending_point).lengthSquared()
                     >= 1e-8)):
            points.append(self._pending_point)
        return points

    def _forget(self) -> None:
        self._points = []
        self._plane = None
        self._normal = None
        self._last_px = None
        self._pending_point = None
        self._stroke_id = None


class ScribblePencilTool(ScribbleTool):
    """A graphite pencil: a broken core that sheds a little powder."""

    name = "Croquis on model pencil"
    description = ("Draw free-hand with a graphite pencil that sheds "
                   "powder along the mark.")
    uses_snap = False
    qt_cursor = Qt.CursorShape.CrossCursor

    def _new_stroke(self, points, normal=None) -> dict:
        stroke = {
            "id": uuid.uuid4().hex[:12],
            "c": str(_PENCIL["color"]),
            "fc": "",
            "w": float(_PENCIL["width"]),
            "p": [(float(p.x()), float(p.y()), float(p.z()))
                  for p in points],
            "kind": "pencil",
            "fill": 0.0,
            "closed": False,
            "smooth": PEN_SMOOTH,
            "soft": 0.0,
            "jt": max(0.0, min(1.0, float(_PENCIL["wobble"]))),
            **_pencil_fx(),
        }
        if normal is not None and normal.length() > 1e-9:
            unit = normal.normalized()
            stroke["normal"] = (float(unit.x()), float(unit.y()),
                                float(unit.z()))
        return stroke

    def _overlay_stroke(self) -> dict:
        return {"c": _PENCIL["color"], "fc": "",
                "w": float(_PENCIL["width"]),
                "fill": 0.0, "closed": False, "smooth": PEN_SMOOTH,
                "soft": 0.0, "kind": "pencil",
                "jt": float(_PENCIL["wobble"]),
                "id": self._stroke_id or "draft",
                **_pencil_fx()}


class ScribbleBrushTool(ScribbleTool):
    """A soft brush: a halo that fades out, like a breath or dust.

    Deliberately not a pen with a different width. The stroke is laid down
    as shells -- narrow and dense in the middle, wider and fainter outwards
    -- so the mark has no edge and no core line, and the sample capture,
    smoothing and undo behaviour of the pen are reused as they are.
    """

    name = "Croquis on model brush"
    description = ("A soft brush: a halo that fades to nothing, like a breath "
                   "or a cloud of dust.")
    uses_snap = False
    qt_cursor = Qt.CursorShape.CrossCursor

    def draw_preview(self, viewport, painter: QPainter) -> None:
        points = self._preview_points()
        if len(points) < 2:
            return
        stroke = self._overlay_stroke()
        stroke["p"] = [(point.x(), point.y(), point.z())
                       for point in points]
        stroke = _clean_stroke(stroke)
        if stroke is None:
            return
        layer = active_layer(document(_APP, viewport.scene)) if _APP else None
        painter.save()
        painter.setOpacity(float(layer["opacity"]) if layer else 1.0)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        _paint_stroke(painter, _project(viewport, stroke["p"]), stroke)
        painter.restore()

    def _new_stroke(self, points, normal=None) -> dict:
        stroke = {
            "id": uuid.uuid4().hex[:12],
            "c": str(_BRUSH["color"]),
            "fc": "",
            "w": float(_BRUSH["width"]),
            "p": [(float(p.x()), float(p.y()), float(p.z()))
                  for p in points],
            "kind": "brush",
            "fill": 0.0,
            "closed": False,
            "smooth": 2,
            "soft": max(0.0, min(1.0, float(_BRUSH["soft"]))),
            "a": max(0.05, min(1.0, float(_BRUSH["alpha"]))),
            "pf": str(_BRUSH["profile"] or "even"),
            "jt": max(0.0, min(1.0, float(_BRUSH["jitter"]))),
            "c2": str(_BRUSH["color2"] or ""),
            "bg": str(_BRUSH["grad"] or "off"),
            **_brush_fx(),
        }
        if normal is not None and normal.length() > 1e-9:
            unit = normal.normalized()
            stroke["normal"] = (float(unit.x()), float(unit.y()),
                                float(unit.z()))
        return stroke

    def _overlay_stroke(self) -> dict:
        return {"c": _BRUSH["color"], "fc": "",
                "w": float(_BRUSH["width"]),
                "fill": 0.0, "closed": False, "smooth": 2,
                "soft": float(_BRUSH["soft"]),
                "a": float(_BRUSH["alpha"]),
                "kind": "brush",
                "pf": str(_BRUSH["profile"] or "even"),
                "jt": float(_BRUSH["jitter"]),
                "id": self._stroke_id or "draft",
                "c2": str(_BRUSH["color2"] or ""),
                "bg": str(_BRUSH["grad"] or "off"),
                **_brush_fx()}


class ScribbleShapeTool(_StickyTool):
    """Straight lines, arcs, rectangles, circles, polygons -- with snaps."""

    name = "Croquis on model shapes"
    description = (
        "Draw planar shapes with snapping: line, polyline, rectangle, "
        "ellipse, circle, arc, polygon, star.")
    uses_snap = True
    qt_cursor = Qt.CursorShape.CrossCursor

    #: How many points the current shape needs before it commits.
    def __init__(self) -> None:
        super().__init__()
        self._pts: list = []
        self._hover = None
        self._hover_px = None
        self._plane = None
        self._normal = None
        self._press_px = None
        self._click_px = None
        self._click_t = 0.0
        self._snap = None

    # ---- Input -------------------------------------------------------------
    def drag_plane(self, viewport):
        if self._plane is not None and self._normal is not None:
            return (self._plane, self._normal)
        plane = active_drawing_plane(_APP, viewport.scene)
        if plane is not None:
            return (QVector3D(*plane["origin"]),
                    QVector3D(*plane["normal"]))
        return None

    def on_click(self, ctx: ToolContext) -> None:
        try:
            world, _label = self._resolve(ctx)
        except Exception as exc:  # noqa: BLE001
            _fail(ctx.viewport, exc)
            return
        kind = str(_SHAPE["kind"])
        now = time.monotonic()
        px = (ctx.screen.x(), ctx.screen.y())
        double = (self._click_px is not None
                  and now - self._click_t < 0.45
                  and math.hypot(px[0] - self._click_px[0],
                                 px[1] - self._click_px[1]) < 6.0)
        self._click_t, self._click_px = now, px
        self._press_px = px
        if self._plane is None:
            plane = active_drawing_plane(_APP, ctx.viewport.scene)
            self._plane = QVector3D(world)
            self._normal = (QVector3D(*plane["normal"]) if plane is not None
                            else (_view_normal(ctx.viewport)
                                  or QVector3D(0.0, 0.0, 1.0)))
        if kind == "polyline":
            if double and len(self._pts) >= 2:
                self._finish(ctx.viewport)
                return
            if not self._pts or \
                    (QVector3D(world) - self._pts[-1]).lengthSquared() > 1e-10:
                self._pts.append(QVector3D(world))
            ctx.viewport.update()
            return
        need = 3 if kind == "arc" else 2
        self._pts.append(QVector3D(world))
        if len(self._pts) >= need:
            self._finish(ctx.viewport)
        else:
            ctx.viewport.update()

    def on_hover(self, ctx: ToolContext) -> None:
        try:
            world, _label = self._resolve(ctx)
        except Exception as exc:  # noqa: BLE001
            _fail(ctx.viewport, exc)
            return
        self._hover = QVector3D(world)
        self._hover_px = (ctx.screen.x(), ctx.screen.y())
        ctx.viewport.update()

    def on_release(self, viewport) -> None:
        press, self._press_px = self._press_px, None
        if press is None or not self._pts or self._hover is None:
            return
        if _SHAPE["kind"] == "arc":
            return                      # the arc needs its third point
        moved = math.hypot(self._hover_px[0] - press[0],
                           self._hover_px[1] - press[1]) if self._hover_px else 0
        if moved < 6.0:
            return                      # a click, not a drag: click-click mode
        if (QVector3D(self._hover) - self._pts[-1]).lengthSquared() < 1e-12:
            return
        self._pts.append(QVector3D(self._hover))
        self._finish(viewport)

    # ---- Drawing -----------------------------------------------------------
    def draw_preview(self, viewport, painter: QPainter) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pts = list(self._pts)
        if self._hover is not None and pts:
            pts.append(QVector3D(self._hover))
        if len(pts) >= 2:
            try:
                poly, closed = shape_points(
                    str(_SHAPE["kind"]), pts,
                    self._normal or QVector3D(0.0, 0.0, 1.0),
                    int(_SHAPE["sides"]))
                stroke = _stroke_dict(
                    poly, str(_SHAPE["kind"]), closed, 0,
                    outline=str(_SHAPE.get("contour") or "pen") != "none")
                stroke["id"] = "draft"  # stable seed: no preview flicker
                _paint_stroke(painter, _project(viewport, stroke["p"]), stroke)
            except Exception:  # noqa: BLE001 -- a preview is not worth a raise
                pass
        if self._snap is not None:
            _paint_snap(painter, viewport, self._snap[0], self._snap[1])

    # ---- Internals ---------------------------------------------------------
    def _resolve(self, ctx: ToolContext):
        """The point under the cursor, snapped and (with Shift) constrained."""
        world = QVector3D(ctx.world)
        strokes = all_strokes(_APP, ctx.viewport.scene) if _APP else []
        world, label = _snap_point(ctx.viewport, strokes, world)
        if not label and self._pts:
            try:
                if _modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    world = _constrain(self._pts[0], world,
                                       self._normal or QVector3D(0.0, 0.0, 1.0))
            except Exception:  # noqa: BLE001
                pass
        self._snap = (world, label) if label else None
        return world, label

    def _finish(self, viewport) -> None:
        pts = list(self._pts)
        normal = self._normal or QVector3D(0.0, 0.0, 1.0)
        self._forget()
        if len(pts) < 2 or _APP is None:
            viewport.update()
            return
        kind = str(_SHAPE["kind"])
        try:
            poly, closed = shape_points(kind, pts, normal, int(_SHAPE["sides"]))
            stroke = _stroke_dict(
                poly, kind, closed, 0, normal=normal,
                outline=str(_SHAPE.get("contour") or "pen") != "none")
            if not _append_stroke(_APP, viewport.scene, stroke):
                _hint(viewport, "Croquis on model: this layer is hidden or locked",
                      6000)
                viewport.update()
                return
        except Exception as exc:  # noqa: BLE001
            _fail(viewport, exc)
            viewport.update()
            return
        _hint(viewport, f"Croquis on model: {kind} - "
                        f"{total_strokes(_APP, viewport.scene)} strokes")
        viewport.update()

    def _forget(self) -> None:
        self._pts = []
        self._hover = None
        self._hover_px = None
        self._press_px = None
        self._plane = None
        self._normal = None
        self._snap = None


def _constrain(anchor, world, normal):
    """Take ``world`` to the nearest 45 deg from ``anchor``, in the stroke plane."""
    u, v = _plane_basis(normal)
    ax, ay = _plane_xy(anchor, u, v, anchor)
    x, y = _plane_xy(anchor, u, v, world)
    dx, dy = x - ax, y - ay
    span = math.hypot(dx, dy)
    if span < 1e-9:
        return world
    step = math.pi / 4.0
    angle = round(math.atan2(dy, dx) / step) * step
    return _from_xy(anchor, u, v, ax + span * math.cos(angle),
                    ay + span * math.sin(angle))


def _distance_to_erase_path(x, y, path):
    if not path:
        return float("inf")
    if len(path) == 1:
        return math.hypot(x - path[0][0], y - path[0][1])
    return min(_segment_distance(x, y, a[0], a[1], b[0], b[1])
               for a, b in zip(path, path[1:]))


def _partial_cut_contour(viewport, contour, erase_path, radius: float,
                         closed: bool):
    """Split a world contour wherever the screen-space eraser passes."""
    if len(contour) < 2 or not erase_path:
        return [list(contour)], False
    projected = _project(viewport, contour)
    count = len(contour) if closed else len(contour) - 1
    fragments, current = [], []
    changed = False

    def flush():
        nonlocal current
        if len(current) >= 2:
            fragments.append(current)
        current = []

    for index in range(count):
        next_index = (index + 1) % len(contour)
        a, b = contour[index], contour[next_index]
        pa, pb = projected[index], projected[next_index]
        if not (pa[2] and pb[2]):
            samples = ((a, True), (b, True))
        else:
            span = math.hypot(pb[0] - pa[0], pb[1] - pa[1])
            steps = max(1, min(512, int(math.ceil(span / 2.0))))
            samples = []
            for step in range(steps + 1):
                t = step / float(steps)
                world = (a[0] + (b[0] - a[0]) * t,
                         a[1] + (b[1] - a[1]) * t,
                         a[2] + (b[2] - a[2]) * t)
                sx = pa[0] + (pb[0] - pa[0]) * t
                sy = pa[1] + (pb[1] - pa[1]) * t
                samples.append((world, _distance_to_erase_path(
                    sx, sy, erase_path) > radius))
        for world, keep in samples:
            if keep:
                if not current or sum((current[-1][axis] - world[axis]) ** 2
                                      for axis in range(3)) > 1e-12:
                    current.append(world)
            else:
                changed = True
                flush()
    flush()
    if not changed:
        return [list(contour)], False
    if closed and len(fragments) > 1:
        first, last = fragments[0][0], fragments[-1][-1]
        if sum((first[i] - last[i]) ** 2 for i in range(3)) < 1e-8:
            fragments[0] = fragments[-1] + fragments[0][1:]
            fragments.pop()
    return fragments, True


def _partial_erase_stroke(stroke, viewport, erase_path):
    """Return replacement line fragments and whether anything was cut."""
    pieces = []
    changed = False
    contour_results = []
    for contour in _stroke_world_contours(stroke):
        fragments, did_cut = _partial_cut_contour(
            viewport, contour, erase_path, PICK_PX, bool(stroke.get("closed")))
        contour_results.append((fragments, did_cut))
        changed = changed or did_cut
    if not changed:
        return [], False
    for fragments, did_cut in contour_results:
        for fragment in fragments:
            if len(fragment) < 2:
                continue
            replacement = dict(stroke)
            if str(replacement.get("c") or "").strip().lower() == "none":
                # The fragment is a line now; give it the fill colour
                # it came from, or it would be invisible.
                replacement["c"] = (str(replacement.get("fc") or "")
                                    or _PEN["color"])
                if str(replacement["c"]).strip().lower() == "none":
                    replacement["c"] = PALETTE[0][1]
            replacement.update(
                id=uuid.uuid4().hex[:12], p=list(fragment), contours=[],
                kind=("free" if stroke.get("kind") == "free" else "partial"),
                fill=0.0, closed=bool(stroke.get("closed")) and not did_cut)
            pieces.append(replacement)
    return pieces, True


class ScribbleEraserTool(_StickyTool):
    """Erases the strokes a drag sweeps over -- one undo step per gesture."""

    name = "Croquis on model eraser"
    description = (
        "Drag over annotations to erase them; they go on release.")
    uses_snap = False
    qt_cursor = Qt.CursorShape.PointingHandCursor

    def __init__(self) -> None:
        super().__init__()
        self._doomed: set = set()
        self._stroke = False
        self._path = []
        self._partial = False

    # ---- Input -------------------------------------------------------------
    def drag_plane(self, viewport):
        """Any plane the ray always hits: the eraser reads pixels, not metres."""
        try:
            normal = _view_normal(viewport)
            if normal is None:
                return None
            return (QVector3D(viewport.camera.target), normal)
        except Exception:  # noqa: BLE001 -- no camera, no plane
            return None

    def on_click(self, ctx: ToolContext) -> None:
        self._stroke = True
        self._partial = bool(_ERASER_MODE["partial"])
        self._path = [(ctx.screen.x(), ctx.screen.y())]
        try:
            self._mark(ctx)
        except Exception as exc:  # noqa: BLE001
            _fail(ctx.viewport, exc)
        ctx.viewport.update()

    def on_hover(self, ctx: ToolContext) -> None:
        if not self._stroke:
            return
        point = (ctx.screen.x(), ctx.screen.y())
        if not self._path or math.hypot(point[0] - self._path[-1][0],
                                        point[1] - self._path[-1][1]) >= 1.5:
            self._path.append(point)
        try:
            self._mark(ctx)
        except Exception as exc:  # noqa: BLE001
            _fail(ctx.viewport, exc)
        ctx.viewport.update()

    def on_release(self, viewport) -> None:
        doomed, self._doomed = self._doomed, set()
        erase_path, self._path = self._path, []
        partial, self._partial = self._partial, False
        self._stroke = False
        if not doomed or _APP is None:
            viewport.update()
            return
        try:
            doc = document(_APP, viewport.scene)
            layer = active_layer(doc)
            if layer["locked"]:
                _hint(viewport, "Croquis on model: this layer is locked", 6000)
                viewport.update()
                return
            if partial:
                revised = []
                changed = 0
                for stroke in layer["strokes"]:
                    if (stroke["id"] not in doomed
                            or not stroke.get("visible", True)):
                        revised.append(stroke)
                        continue
                    pieces, cut = _partial_erase_stroke(stroke, viewport,
                                                        erase_path)
                    if cut:
                        for piece in pieces:
                            piece.pop("name", None)
                            _name_stroke({"strokes": revised}, piece)
                            revised.append(piece)
                        changed += 1
                    else:
                        revised.append(stroke)
                if not changed:
                    viewport.update()
                    return
                layer["strokes"] = revised
            else:
                before = len(layer["strokes"])
                layer["strokes"] = [st for st in layer["strokes"]
                                    if st["id"] not in doomed
                                    or not st.get("visible", True)]
                if len(layer["strokes"]) == before:
                    viewport.update()
                    return
            _store(_APP, doc)
        except Exception as exc:  # noqa: BLE001
            _fail(viewport, exc)
            viewport.update()
            return
        left = total_strokes(_APP, viewport.scene)
        _hint(viewport, f"Croquis on model: {left} strokes" if left
              else "Croquis on model: no strokes left")
        viewport.update()

    # ---- Drawing -----------------------------------------------------------
    def draw_preview(self, viewport, painter: QPainter) -> None:
        """Preview either removed marks or the swept partial-erase capsule."""
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._stroke and self._partial and self._path:
            painter.save()
            red = QColor("#d1433a")
            red.setAlphaF(0.25)
            pen = QPen(red, PICK_PX * 2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if len(self._path) == 1:
                painter.drawEllipse(QPointF(*self._path[0]), PICK_PX, PICK_PX)
            else:
                painter.drawPolyline(QPolygonF([QPointF(x, y)
                                                for x, y in self._path]))
            painter.restore()
            return
        if not self._doomed or _APP is None:
            return
        for st in document(_APP, viewport.scene)["layers"]:
            for stroke in st["strokes"]:
                if stroke.get("visible", True) and stroke["id"] in self._doomed:
                    contours = [_project(viewport, contour)
                                for contour in _stroke_world_contours(stroke)]
                    _paint_stroke(painter, contours[0],
                                  {"c": "#d1433a", "w": stroke["w"] + 1.0,
                                   "p": stroke["p"], "fill": 0.0,
                                   "closed": stroke["closed"],
                                   "smooth": stroke["smooth"]},
                                  _zoom_factor(viewport, stroke),
                                  extra_contours=contours[1:])

    # ---- Internals ---------------------------------------------------------
    def _mark(self, ctx: ToolContext) -> None:
        if _APP is None:
            return
        layer = active_layer(document(_APP, ctx.viewport.scene))
        found = _pick(ctx.viewport, layer["strokes"],
                      ctx.screen.x(), ctx.screen.y(), skip=self._doomed)
        if found is not None:
            self._doomed.add(found)

    def _forget(self) -> None:
        self._doomed = set()
        self._stroke = False
        self._path = []
        self._partial = False


#: The colour of the selection fence and of the marks it keeps.
_MOVE_ACCENT = "#3b82f6"
#: Selection survives switching between Select, Move, and drawing tools.
_SELECTION = {"scene": None, "ids": set()}
#: Selected vertices survive tool re-activation, but belong to one stroke.
_POINT_SELECTION = {"scene": None, "stroke": None, "indices": set()}
#: Whole-stroke erasing remains the default; the checkbox enables partial cuts.
_ERASER_MODE = {"partial": False}


def _inside_box(x, y, left, top, right, bottom):
    """True when the pixel sits inside the selection rectangle."""
    return left <= x <= right and top <= y <= bottom


def _segment_meets_box(x0, y0, x1, y1, left, top, right, bottom):
    """True when the segment touches the rectangle, even crossing it.

    Liang-Barsky: the rectangle is the selection fence, and a mark counts
    when any part of it falls inside -- the way a rubber band should feel.
    """
    dx, dy = x1 - x0, y1 - y0
    low, high = 0.0, 1.0
    for span, slack in ((-dx, x0 - left), (dx, right - x0),
                        (-dy, y0 - top), (dy, bottom - y0)):
        if abs(span) < 1e-12:
            if slack < 0.0:
                return False
            continue
        edge = slack / span
        if span < 0.0:
            if edge > high:
                return False
            if edge > low:
                low = edge
        else:
            if edge < low:
                return False
            if edge < high:
                high = edge
    return low <= high


def _normal_from_points(points):
    """Find a usable plane normal from a closed 3D contour."""
    if len(points) < 3:
        return None
    origin = QVector3D(*points[0])
    for i in range(1, len(points) - 1):
        a = QVector3D(*points[i]) - origin
        b = QVector3D(*points[i + 1]) - origin
        normal = QVector3D.crossProduct(a, b)
        if normal.length() > 1e-8:
            return normal.normalized()
    return None


def _boolean_combine(strokes, operation):
    """Return one filled compound stroke, or an error message.

    The contours are converted with Qt's robust painter-path boolean ops;
    every selected shape must be closed and coplanar with the first.
    """
    if len(strokes) < 2:
        return None, "Select at least two closed shapes with Move's fence."
    if any(not st.get("closed") or float(st.get("soft") or 0.0) > 0.01
           for st in strokes):
        return None, "Boolean operations need closed, non-brush shapes."
    first_contours = _stroke_world_contours(strokes[0])
    if not first_contours or len(first_contours[0]) < 3:
        return None, "The selected shape has no closed contour."
    origin = QVector3D(*first_contours[0][0])
    normal = _normal_from_points(first_contours[0])
    if normal is None:
        return None, "Could not find the selected shapes' plane."
    u, v = _plane_basis(normal)
    paths = []
    for stroke in strokes:
        contours = _stroke_world_contours(stroke)
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.OddEvenFill)
        for contour in contours:
            if len(contour) < 3:
                continue
            for xyz in contour:
                point = QVector3D(*xyz)
                if abs(QVector3D.dotProduct(point - origin, normal)) > 1e-4:
                    return None, "Selected shapes must lie on the same plane."
            x0, y0 = _plane_xy(origin, u, v, QVector3D(*contour[0]))
            path.moveTo(x0, y0)
            for xyz in contour[1:]:
                x, y = _plane_xy(origin, u, v, QVector3D(*xyz))
                path.lineTo(x, y)
            path.closeSubpath()
        if path.isEmpty():
            return None, "A selected shape has no usable contour."
        paths.append(path)
    result = paths[0]
    if operation == "union":
        for path in paths[1:]:
            result = result.united(path)
    elif operation == "difference":
        for path in paths[1:]:
            result = result.subtracted(path)
    elif operation == "intersection":
        for path in paths[1:]:
            result = result.intersected(path)
    else:
        return None, "Unknown boolean operation."
    if result.isEmpty():
        return None, "The boolean result is empty."
    contours = []
    for polygon in result.toSubpathPolygons():
        pts = [(float(polygon[i].x()), float(polygon[i].y()))
               for i in range(polygon.size())]
        if len(pts) > 1 and math.hypot(pts[0][0] - pts[-1][0],
                                       pts[0][1] - pts[-1][1]) < 1e-8:
            pts.pop()
        if len(pts) >= 3:
            world_contour = []
            for x, y in pts:
                world = _from_xy(origin, u, v, x, y)
                world_contour.append((float(world.x()), float(world.y()),
                                      float(world.z())))
            contours.append(world_contour)
    if not contours:
        return None, "The boolean result has no drawable contour."
    combined = dict(strokes[0])
    combined.update(id=uuid.uuid4().hex[:12], kind="boolean",
                    p=contours[0], contours=contours, closed=True,
                    smooth=0, soft=0.0)
    return combined, ""


class ScribbleMoveTool(_StickyTool):
    """Drag a mark -- or, with Shift, its whole layer -- where it belongs.

    Nothing is written until the release: the drag only previews the new
    position, so moving a sketch is one undo step and Esc puts it back.
    """

    name = "Croquis on model move"
    description = ("Drag a mark to move it, or drag on empty space to fence "
                   "several and move them together.")
    uses_snap = False
    qt_cursor = Qt.CursorShape.SizeAllCursor

    def __init__(self) -> None:
        super().__init__()
        self._ids: set = set()
        self._start = None
        self._last = None
        self._plane = None
        self._normal = None
        self._band_from = None      # screen corner of the fence being drawn
        self._band_to = None

    @property
    def _sel(self):
        scene = getattr(getattr(_APP, "viewport", None), "scene", None)
        if scene is None or _SELECTION["scene"] != id(scene):
            return set()
        return set(_SELECTION["ids"])

    @_sel.setter
    def _sel(self, ids):
        scene = getattr(getattr(_APP, "viewport", None), "scene", None)
        _SELECTION.update(scene=id(scene) if scene is not None else None,
                          ids=set(ids))

    # ---- Input -------------------------------------------------------------
    def drag_plane(self, viewport):
        """The plane through the grab point: the mark follows the cursor."""
        if self._plane is None or self._normal is None:
            return None
        return (self._plane, self._normal)

    def on_click(self, ctx: ToolContext) -> None:
        if _APP is None:
            return
        doc = document(_APP, ctx.viewport.scene)
        layer = active_layer(doc)
        found = _pick(ctx.viewport, layer["strokes"],
                      ctx.screen.x(), ctx.screen.y())
        if found is None:
            # empty space: this drag draws a selection fence instead
            self._forget()
            self._band_from = (ctx.screen.x(), ctx.screen.y())
            self._band_to = self._band_from
            return
        if layer["locked"]:
            _hint(ctx.viewport, "Croquis on model: this layer is locked", 6000)
            return
        whole = bool(_modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if whole:
            self._ids = {st["id"] for st in _visible_strokes(layer)}
            self._sel = set(self._ids)
        elif found in self._sel:
            self._ids = set(self._sel)      # the whole fence travels
        else:
            self._ids = {found}
            self._sel = {found}
        self._start = QVector3D(ctx.world)
        self._plane = QVector3D(ctx.world)
        self._normal = _view_normal(ctx.viewport) or QVector3D(0.0, 0.0, 1.0)
        self._last = QVector3D(ctx.world)

    def on_hover(self, ctx: ToolContext) -> None:
        if self._band_from is not None:
            self._band_to = (ctx.screen.x(), ctx.screen.y())
            ctx.viewport.update()
            return
        if not self._ids or self._start is None:
            return
        self._last = QVector3D(ctx.world)
        ctx.viewport.update()

    def on_release(self, viewport) -> None:
        if self._band_from is not None:
            self._close_band(viewport)
            return
        ids, delta = self._ids, self._delta()
        self._forget()
        if not ids or delta is None or delta.lengthSquared() < 1e-12 \
                or _APP is None:
            viewport.update()
            return
        try:
            doc = document(_APP, viewport.scene)
            layer = active_layer(doc)
            if layer["locked"] or not layer["visible"]:
                _hint(viewport, "Croquis on model: this layer is locked",
                      6000)
                viewport.update()
                return
            moved = 0
            for stroke in layer["strokes"]:
                if stroke.get("visible", True) and stroke["id"] in ids:
                    shift = lambda contour: [(x + delta.x(), y + delta.y(),
                                              z + delta.z())
                                             for x, y, z in contour]
                    stroke["p"] = shift(stroke["p"])
                    if stroke.get("contours"):
                        stroke["contours"] = [shift(contour)
                                              for contour in stroke["contours"]]
                    moved += 1
            if not moved:
                viewport.update()
                return
            _store(_APP, doc)
        except Exception as exc:  # noqa: BLE001
            _fail(viewport, exc)
            viewport.update()
            return
        _hint(viewport, f"Croquis on model: moved {moved} stroke"
                        f"{'s' if moved != 1 else ''}")
        viewport.update()

    def on_cancel(self, viewport) -> None:
        self._forget()
        if self._band_from is not None:
            self._band_from = None
            self._band_to = None
        self._sel = set()
        viewport.update()

    def transform_selection(self, mode: str, value: float = 1.0):
        """Transform the fenced selection around its centre in its local plane."""
        if _APP is None:
            return 0, "No document is open."
        viewport = getattr(_APP, "viewport", None)
        if viewport is None:
            return 0, "The viewport is unavailable."
        doc = document(_APP, viewport.scene)
        layer = active_layer(doc)
        if layer["locked"] or not layer["visible"]:
            return 0, "The active layer is hidden or locked."
        selected = [st for st in _visible_strokes(layer)
                    if st["id"] in self._sel]
        if not selected:
            return 0, "Select marks first with Move's selection fence."
        points = [point for st in selected
                  for contour in _stroke_world_contours(st)
                  for point in contour]
        if not points:
            return 0, "The selection has no points."
        centre = QVector3D(sum(p[0] for p in points) / len(points),
                           sum(p[1] for p in points) / len(points),
                           sum(p[2] for p in points) / len(points))
        normal = _normal_from_points(_stroke_world_contours(selected[0])[0])
        if normal is None:
            normal = QVector3D(0.0, 0.0, 1.0)
        u, v = _plane_basis(normal)
        angle = math.radians(float(value)) if mode == "rotate" else 0.0
        cosine, sine = math.cos(angle), math.sin(angle)
        factor = float(value) if mode == "scale" else 1.0
        if mode == "scale" and factor <= 0:
            return 0, "Scale must be greater than zero."

        def moved(raw):
            point = QVector3D(*raw)
            delta = point - centre
            x = QVector3D.dotProduct(delta, u)
            y = QVector3D.dotProduct(delta, v)
            z = QVector3D.dotProduct(delta, normal)
            if mode == "rotate":
                x, y = x * cosine - y * sine, x * sine + y * cosine
            elif mode == "scale":
                x, y = x * factor, y * factor
            elif mode == "mirror_h":
                x = -x
            elif mode == "mirror_v":
                y = -y
            else:
                raise ValueError(f"Unknown transform: {mode}")
            result = centre + u * x + v * y + normal * z
            return (float(result.x()), float(result.y()), float(result.z()))

        for stroke in selected:
            if mode == "scale" and stroke.get("ws"):
                # The width is part of the drawing: scaling the
                # geometry scales the mark with it.
                stroke["ws"] = float(stroke["ws"]) / factor
            stroke["p"] = [moved(point) for point in stroke["p"]]
            if stroke.get("contours"):
                stroke["contours"] = [[moved(point) for point in contour]
                                      for contour in stroke["contours"]]
        _store(_APP, doc)
        viewport.update()
        return len(selected), ""

    # ---- Drawing -----------------------------------------------------------
    def draw_preview(self, viewport, painter: QPainter) -> None:
        """Draw a clear selection outline, handles, and the drag preview."""
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._band_from is not None:
            left, top, right, bottom = self._band_box()
            painter.setPen(QPen(QColor(_MOVE_ACCENT), 1.0,
                                Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(left, top, right - left, bottom - top))
            return
        if _APP is None:
            return
        delta = self._delta()
        moving = delta is not None and delta.lengthSquared() > 1e-12 \
            and bool(self._ids)
        if not moving and not self._sel:
            return
        layer = active_layer(document(_APP, viewport.scene))
        accent = QColor(_MOVE_ACCENT)
        selection_points = []
        painter.save()
        for stroke in layer["strokes"]:
            if not stroke.get("visible", True):
                continue
            selected = stroke["id"] in self._sel
            dragged = moving and stroke["id"] in self._ids
            if not selected and not dragged:
                continue
            world_contours = _stroke_world_contours(stroke)
            if dragged:
                world_contours = [[(x + delta.x(), y + delta.y(), z + delta.z())
                                   for x, y, z in contour]
                                  for contour in world_contours]
            projected = [_project(viewport, contour)
                         for contour in world_contours]
            if dragged:
                _paint_stroke(painter, projected[0], stroke,
                              _zoom_factor(viewport, stroke),
                              extra_contours=projected[1:])
            if not selected:
                continue
            highlight = QColor(accent)
            highlight.setAlphaF(0.72)
            width = max(2.0, min(6.0, float(stroke.get("w") or 3.0) * 0.35 + 1.5))
            painter.setPen(QPen(highlight, width, Qt.PenStyle.SolidLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for contour in projected:
                for run in _runs(contour):
                    if len(run) >= 2:
                        path = _smooth_path(
                            run, bool(stroke.get("closed"))
                            and len(run) == len(contour),
                            int(stroke.get("smooth") or 0))
                        painter.drawPath(path)
                    elif len(run) == 1:
                        painter.drawEllipse(QPointF(run[0][0], run[0][1]),
                                            3.0, 3.0)
                    selection_points.extend((x, y) for x, y, front in run if front)
        painter.restore()
        if selection_points:
            xs = [point[0] for point in selection_points]
            ys = [point[1] for point in selection_points]
            box = QRectF(min(xs) - 6.0, min(ys) - 6.0,
                         max(1.0, max(xs) - min(xs) + 12.0),
                         max(1.0, max(ys) - min(ys) + 12.0))
            painter.setPen(QPen(accent, 1.2, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(box)
            painter.setPen(QPen(QColor("#ffffff"), 1.0))
            painter.setBrush(QBrush(accent))
            for x, y in ((box.left(), box.top()), (box.right(), box.top()),
                         (box.right(), box.bottom()), (box.left(), box.bottom())):
                painter.drawRect(QRectF(x - 3.0, y - 3.0, 6.0, 6.0))

    # ---- Internals ---------------------------------------------------------
    def _delta(self):
        """How far the grab point has travelled, on the grid when it is on."""
        if self._start is None or self._last is None:
            return None
        delta = QVector3D(self._last - self._start)
        grid = float(_SNAP.get("grid") or 0.0)
        if grid > 0:
            delta = QVector3D(round(delta.x() / grid) * grid,
                              round(delta.y() / grid) * grid,
                              round(delta.z() / grid) * grid)
        return delta

    def _band_box(self):
        """The fence as (left, top, right, bottom) pixels, whatever the drag."""
        x0, y0 = self._band_from or (0.0, 0.0)
        x1, y1 = self._band_to or (x0, y0)
        return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))

    def _close_band(self, viewport) -> None:
        """Take every mark the fence touched; Shift adds to what was picked."""
        left, top, right, bottom = self._band_box()
        additive = bool(_modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self._band_from = None
        self._band_to = None
        if right - left < 2.0 and bottom - top < 2.0:
            if not additive:
                self._sel = set()          # a plain click empties the fence
            viewport.update()
            return
        if _APP is None:
            return
        layer = active_layer(document(_APP, viewport.scene))
        picked = set()
        for stroke in layer["strokes"]:
            if not stroke.get("visible", True):
                continue
            hit = False
            for contour in _stroke_world_contours(stroke):
                pts = _project(viewport, contour)
                if len(pts) == 1 and pts[0][2] and _inside_box(
                        pts[0][0], pts[0][1], left, top, right, bottom):
                    hit = True
                    break
                for (x0, y0, f0), (x1, y1, f1) in zip(pts, pts[1:]):
                    if f0 and f1 and _segment_meets_box(
                            x0, y0, x1, y1, left, top, right, bottom):
                        hit = True
                        break
                if hit:
                    break
            if hit:
                picked.add(stroke["id"])
        self._sel = (self._sel | picked) if additive else picked
        viewport.update()
        if self._sel:
            count = len(self._sel)
            _hint(viewport, f"Croquis on model: {count} stroke"
                            f"{'s' if count != 1 else ''} selected")
        else:
            _hint(viewport, "Croquis on model: nothing inside the rectangle")

    def _forget(self) -> None:
        self._ids = set()
        self._start = None
        self._last = None
        self._plane = None
        self._normal = None


class ScribbleSelectTool(ScribbleMoveTool):
    """Select marks by click or a fence, without starting a drag move."""

    name = "Croquis on model selection"
    description = "Click a mark or drag a fence to select it before editing."

    def on_click(self, ctx: ToolContext) -> None:
        if _APP is None:
            return
        layer = active_layer(document(_APP, ctx.viewport.scene))
        found = _pick(ctx.viewport, layer["strokes"],
                      ctx.screen.x(), ctx.screen.y())
        additive = bool(_modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if found is not None:
            self._forget()
            self._sel = (self._sel | {found}) if additive else {found}
            _hint(ctx.viewport, f"Croquis on model: {len(self._sel)} selected")
            ctx.viewport.update()
            return
        self._forget()
        self._band_from = (ctx.screen.x(), ctx.screen.y())
        self._band_to = self._band_from

    def on_hover(self, ctx: ToolContext) -> None:
        if self._band_from is not None:
            self._band_to = (ctx.screen.x(), ctx.screen.y())
            ctx.viewport.update()

    def on_release(self, viewport) -> None:
        if self._band_from is not None:
            self._close_band(viewport)


def _selected_stroke(doc, stroke_id):
    for layer in doc["layers"]:
        for stroke in layer["strokes"]:
            if stroke["id"] == stroke_id:
                return layer, stroke
    return None, None


def _point_plane(stroke, viewport):
    points = _stroke_world_contours(stroke)
    if not points or not points[0]:
        return None
    origin = QVector3D(*points[0][0])
    normal = stroke.get("normal")
    normal = QVector3D(*normal) if normal else _normal_from_points(points[0])
    if normal is None or normal.length() < 1e-9:
        normal = _view_normal(viewport)
    if normal is None or normal.length() < 1e-9:
        return None
    return origin, normal.normalized()


def _move_stroke_points(stroke, indices, delta):
    """Return a copy with selected contour vertices translated."""
    moved = dict(stroke)
    contours = stroke.get("contours") or []
    if contours:
        moved["contours"] = [list(contour) for contour in contours]
        for contour_index, point_index in indices:
            if (0 <= contour_index < len(moved["contours"])
                    and 0 <= point_index < len(moved["contours"][contour_index])):
                x, y, z = moved["contours"][contour_index][point_index]
                moved["contours"][contour_index][point_index] = (
                    x + delta.x(), y + delta.y(), z + delta.z())
        moved["p"] = list(moved["contours"][0])
    else:
        moved["p"] = list(stroke["p"])
        for contour_index, point_index in indices:
            if contour_index == 0 and 0 <= point_index < len(moved["p"]):
                x, y, z = moved["p"][point_index]
                moved["p"][point_index] = (
                    x + delta.x(), y + delta.y(), z + delta.z())
    return moved


class ScribblePointEditTool(_StickyTool):
    """Select stroke vertices with a window, then drag to move those vertices."""

    name = "Croquis on model point editing"
    description = ("Drag a window to select points; drag again to move them "
                   "in the drawing plane. Shift adds points.")
    uses_snap = False
    qt_cursor = Qt.CursorShape.CrossCursor

    def __init__(self) -> None:
        super().__init__()
        self._stroke_id = None
        self._band_from = None
        self._band_to = None
        self._additive = False
        self._move_start = None
        self._move_last = None
        self._move_indices = set()

    def _selected_id(self, scene):
        if (_SELECTION["scene"] != id(scene)
                or len(_SELECTION["ids"]) != 1):
            return None
        return next(iter(_SELECTION["ids"]))

    def _get_stroke(self, scene):
        if _APP is None:
            return None, None
        return _selected_stroke(document(_APP, scene),
                                self._selected_id(scene))

    def drag_plane(self, viewport):
        stroke = self._get_stroke(viewport.scene)[1]
        if stroke is None:
            return None
        plane = _point_plane(stroke, viewport)
        return plane

    def on_click(self, ctx: ToolContext) -> None:
        if _APP is None:
            return
        selected_id = self._selected_id(ctx.viewport.scene)
        if selected_id is None:
            _hint(ctx.viewport, "Select one drawing in Layers before editing points.")
            return
        layer, stroke = _selected_stroke(document(_APP, ctx.viewport.scene),
                                         selected_id)
        if stroke is None or not stroke.get("visible", True) or not layer["visible"]:
            _hint(ctx.viewport, "The selected drawing is hidden.")
            return
        if layer["locked"]:
            _hint(ctx.viewport, "The selected layer is locked.", 4000)
            return
        if not any(_stroke_world_contours(stroke)):
            _hint(ctx.viewport, "The selected drawing has no editable points.")
            return

        same_selection = (
            _POINT_SELECTION["scene"] == id(ctx.viewport.scene)
            and _POINT_SELECTION["stroke"] == selected_id
            and bool(_POINT_SELECTION["indices"]))
        additive = bool(_modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self._stroke_id = selected_id
        if same_selection and not additive:
            self._move_indices = set(_POINT_SELECTION["indices"])
            self._move_start = QVector3D(ctx.world)
            self._move_last = QVector3D(ctx.world)
        else:
            self._band_from = (ctx.screen.x(), ctx.screen.y())
            self._band_to = self._band_from
            self._additive = additive
        ctx.viewport.update()

    def on_hover(self, ctx: ToolContext) -> None:
        if self._band_from is not None:
            self._band_to = (ctx.screen.x(), ctx.screen.y())
            ctx.viewport.update()
        elif self._move_start is not None:
            self._move_last = QVector3D(ctx.world)
            ctx.viewport.update()

    def on_release(self, viewport) -> None:
        if self._band_from is not None:
            self._select_points(viewport)
        elif self._move_start is not None:
            self._commit_move(viewport)

    def on_cancel(self, viewport) -> None:
        self._forget()
        _POINT_SELECTION.update(scene=None, stroke=None, indices=set())
        viewport.update()

    def draw_preview(self, viewport, painter: QPainter) -> None:
        if _APP is None:
            return
        scene_id = id(viewport.scene)
        stroke_id = self._stroke_id
        if (stroke_id is None and _POINT_SELECTION["scene"] == scene_id
                and _SELECTION["scene"] == scene_id
                and _POINT_SELECTION["stroke"] in _SELECTION["ids"]):
            stroke_id = _POINT_SELECTION["stroke"]
        if stroke_id is None:
            return
        stroke = _selected_stroke(document(_APP, viewport.scene), stroke_id)[1]
        if stroke is None:
            return
        indices = (_POINT_SELECTION["indices"]
                   if _POINT_SELECTION["scene"] == scene_id
                   and _POINT_SELECTION["stroke"] == stroke_id else set())
        delta = (self._move_last - self._move_start
                 if self._move_start is not None and self._move_last is not None
                 else QVector3D())
        preview = (_move_stroke_points(stroke, indices, delta)
                   if indices and delta.lengthSquared() > 1e-12 else stroke)
        contours = [_project(viewport, contour)
                    for contour in _stroke_world_contours(preview)]
        moving = bool(indices) and delta.lengthSquared() > 1e-12
        if contours and moving:
            _paint_stroke(painter, contours[0], preview,
                          _zoom_factor(viewport, preview),
                          extra_contours=contours[1:])
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor("#ffffff"), 1.0))
        painter.setBrush(QBrush(QColor(_MOVE_ACCENT)))
        for contour_index, contour in enumerate(_stroke_world_contours(preview)):
            projected = _project(viewport, contour)
            for point_index, (x, y, front) in enumerate(projected):
                if front and (contour_index, point_index) in indices:
                    painter.drawEllipse(QPointF(x, y), 4.0, 4.0)
        painter.restore()
        if self._band_from is not None:
            x0, y0 = self._band_from
            x1, y1 = self._band_to or self._band_from
            left, right = min(x0, x1), max(x0, x1)
            top, bottom = min(y0, y1), max(y0, y1)
            painter.setPen(QPen(QColor(_MOVE_ACCENT), 1.0,
                                Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(left, top, right - left, bottom - top))

    def _select_points(self, viewport) -> None:
        start, end = self._band_from, self._band_to or self._band_from
        stroke_id = self._stroke_id
        additive = self._additive
        self._forget()
        if start is None or end is None or _APP is None:
            return
        left, right = min(start[0], end[0]), max(start[0], end[0])
        top, bottom = min(start[1], end[1]), max(start[1], end[1])
        if right - left < 2.0 and bottom - top < 2.0:
            if not additive:
                _POINT_SELECTION.update(scene=None, stroke=None, indices=set())
            viewport.update()
            return
        stroke = _selected_stroke(document(_APP, viewport.scene), stroke_id)[1]
        if stroke is None:
            viewport.update()
            return
        selected = set()
        for contour_index, contour in enumerate(_stroke_world_contours(stroke)):
            for point_index, (x, y, front) in enumerate(_project(viewport, contour)):
                if front and _inside_box(x, y, left, top, right, bottom):
                    selected.add((contour_index, point_index))
        if additive and _POINT_SELECTION["scene"] == id(viewport.scene) \
                and _POINT_SELECTION["stroke"] == stroke_id:
            selected |= set(_POINT_SELECTION["indices"])
        _POINT_SELECTION.update(scene=id(viewport.scene), stroke=stroke_id,
                                indices=selected)
        _hint(viewport, f"Croquis on model: {len(selected)} point(s) selected"
              if selected else "Croquis on model: no points inside the window")
        viewport.update()

    def _commit_move(self, viewport) -> None:
        stroke_id = self._stroke_id
        indices = set(self._move_indices)
        delta = (self._move_last - self._move_start
                 if self._move_last is not None and self._move_start is not None
                 else None)
        self._forget()
        if not indices or delta is None or delta.lengthSquared() < 1e-12 \
                or _APP is None:
            viewport.update()
            return
        try:
            doc = document(_APP, viewport.scene)
            layer, stroke = _selected_stroke(doc, stroke_id)
            if stroke is None:
                _hint(viewport, "The selected drawing no longer exists.", 4000)
                return
            if layer["locked"] or not layer["visible"] \
                    or not stroke.get("visible", True):
                _hint(viewport, "The selected drawing is hidden or locked.", 4000)
                return
            moved = _move_stroke_points(stroke, indices, delta)
            layer["strokes"] = [
                moved if item["id"] == stroke_id else item
                for item in layer["strokes"]]
            _store(_APP, doc)
        except Exception as exc:  # noqa: BLE001
            _fail(viewport, exc)
            viewport.update()
            return
        _hint(viewport, f"Croquis on model: moved {len(indices)} point(s)")
        viewport.update()

    def _forget(self) -> None:
        self._stroke_id = None
        self._band_from = None
        self._band_to = None
        self._additive = False
        self._move_start = None
        self._move_last = None
        self._move_indices = set()


def _zoom_window(viewport, bounds) -> None:
    """Frame a screen-space rectangle, respecting the camera's current view."""
    camera = getattr(viewport, "camera", None)
    if camera is None:
        raise RuntimeError("The viewport camera is unavailable.")
    x0, y0, x1, y1 = bounds
    width, height = float(viewport.width()), float(viewport.height())
    rect_width, rect_height = x1 - x0, y1 - y0
    if rect_width < 4.0 or rect_height < 4.0:
        _hint(viewport, "Drag a larger window to zoom.")
        return
    if width <= 0.0 or height <= 0.0:
        raise RuntimeError("The viewport has no usable size.")

    forward = _view_normal(viewport)
    if forward is None:
        raise RuntimeError("The camera direction is unavailable.")
    up_hint = getattr(camera, "up", QVector3D(0.0, 0.0, 1.0))
    if callable(up_hint):
        up_hint = up_hint()
    up_hint = QVector3D(up_hint)
    right = QVector3D.crossProduct(forward, up_hint)
    if right.length() < 1e-8:
        right = QVector3D.crossProduct(
            forward, QVector3D(0.0, 1.0, 0.0))
    if right.length() < 1e-8:
        raise RuntimeError("Could not determine the camera screen axes.")
    right.normalize()
    up = QVector3D.crossProduct(right, forward).normalized()

    target = QVector3D(camera.target)
    target_xyz = (target.x(), target.y(), target.z())
    projected = _project(viewport, [
        target_xyz,
        (target.x() + right.x(), target.y() + right.y(), target.z() + right.z()),
        (target.x() + up.x(), target.y() + up.y(), target.z() + up.z()),
    ])
    if not all(point[2] for point in projected):
        raise RuntimeError("Could not project the zoom window onto the camera.")
    p0, pr, pu = projected
    a, b = pr[0] - p0[0], pu[0] - p0[0]
    c, d = pr[1] - p0[1], pu[1] - p0[1]
    determinant = a * d - b * c
    if abs(determinant) < 1e-10:
        raise RuntimeError("The camera projection cannot frame this window.")
    dx_screen = (x0 + x1) * 0.5 - p0[0]
    dy_screen = (y0 + y1) * 0.5 - p0[1]
    right_amount = (dx_screen * d - b * dy_screen) / determinant
    up_amount = (a * dy_screen - dx_screen * c) / determinant
    shift = right * right_amount + up * up_amount

    distance = float(camera.distance)
    fov = float(getattr(camera, "fov_deg", 45.0))
    if distance <= 0.0 or not 0.0 < fov < 180.0:
        raise RuntimeError("The camera zoom settings are invalid.")
    factor = max(rect_width / width, rect_height / height) * 1.08
    new_target = target + shift
    try:
        floor = float(camera.min_distance(new_target))
    except Exception:  # noqa: BLE001 -- older camera API
        floor = 0.01
    camera.target = new_target
    if hasattr(camera, "oblique_pivot"):
        camera.oblique_pivot = QVector3D(camera.oblique_pivot) + shift
    camera.distance = max(0.01, min(10000.0, distance * factor))
    camera.distance = max(camera.distance, floor)
    viewport.update()


def _fit_camera_points(viewport, points) -> bool:
    points = [point for point in points
              if all(math.isfinite(value) for value in point)]
    if not points:
        return False
    camera = getattr(viewport, "camera", None)
    fit_to = getattr(camera, "fit_to", None)
    if not callable(fit_to):
        raise RuntimeError("The camera does not support framing drawings.")
    minimum = [min(point[axis] for point in points) for axis in range(3)]
    maximum = [max(point[axis] for point in points) for axis in range(3)]
    for axis in range(3):
        if maximum[axis] - minimum[axis] < 0.01:
            centre = (minimum[axis] + maximum[axis]) * 0.5
            minimum[axis], maximum[axis] = centre - 0.005, centre + 0.005
    fit_to(QVector3D(*minimum), QVector3D(*maximum), 1.3)
    viewport.update()
    return True


def _zoom_extents(app, viewport) -> None:
    """Fit the camera to all individually and layer-visible annotations."""
    if not _SHOW["visible"]:
        _hint(viewport, "Show annotations before using Zoom Extents.")
        return
    points = [
        point
        for stroke in all_strokes(app, viewport.scene)
        for contour in _stroke_world_contours(stroke)
        for point in contour
    ]
    if not _fit_camera_points(viewport, points):
        _hint(viewport, "No visible Croquis annotations to frame.")


def _zoom_object(app, viewport) -> None:
    scene = getattr(viewport, "scene", None)
    if scene is None or _SELECTION["scene"] != id(scene) \
            or not _SELECTION["ids"]:
        _hint(viewport, "Select a drawing in Layers before using Zoom Object.")
        return
    selected = [
        stroke
        for layer in document(app, scene)["layers"]
        for stroke in layer["strokes"]
        if stroke["id"] in _SELECTION["ids"]
    ]
    points = [
        point
        for stroke in selected
        for contour in _stroke_world_contours(stroke)
        for point in contour
    ]
    if not _fit_camera_points(viewport, points):
        _hint(viewport, "The selected drawing has no points to frame.")


def _zoom_extents_action(app) -> None:
    viewport = getattr(app, "viewport", None)
    if viewport is None:
        return
    try:
        _zoom_extents(app, viewport)
    except Exception as exc:  # noqa: BLE001 -- surfaced in the viewport
        _fail(viewport, exc)


def _zoom_object_action(app) -> None:
    viewport = getattr(app, "viewport", None)
    if viewport is None:
        return
    try:
        _zoom_object(app, viewport)
    except Exception as exc:  # noqa: BLE001 -- surfaced in the viewport
        _fail(viewport, exc)


class ScribbleZoomWindowTool(_StickyTool):
    """Zoom to a viewport rectangle."""

    name = "Croquis on model zoom window"
    description = "Drag a rectangle to zoom the viewport into that area."
    uses_snap = False
    qt_cursor = Qt.CursorShape.CrossCursor

    def __init__(self) -> None:
        super().__init__()
        self._start = None
        self._end = None

    def on_click(self, ctx: ToolContext) -> None:
        self._start = (ctx.screen.x(), ctx.screen.y())
        self._end = self._start
        ctx.viewport.update()

    def on_hover(self, ctx: ToolContext) -> None:
        if self._start is not None:
            self._end = (ctx.screen.x(), ctx.screen.y())
            ctx.viewport.update()

    def on_release(self, viewport) -> None:
        if self._start is None or self._end is None:
            return
        x0, x1 = sorted((self._start[0], self._end[0]))
        y0, y1 = sorted((self._start[1], self._end[1]))
        self._forget()
        try:
            _zoom_window(viewport, (x0, y0, x1, y1))
        except Exception as exc:  # noqa: BLE001 -- surfaced in the viewport
            _fail(viewport, exc)
        viewport.update()

    def on_cancel(self, viewport) -> None:
        self._forget()
        viewport.update()

    def draw_preview(self, viewport, painter: QPainter) -> None:
        if self._start is None or self._end is None:
            return
        x0, x1 = sorted((self._start[0], self._end[0]))
        y0, y1 = sorted((self._start[1], self._end[1]))
        painter.setPen(QPen(QColor(_MOVE_ACCENT), 1.2,
                            Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(x0, y0, x1 - x0, y1 - y0))

    def _forget(self) -> None:
        self._start = None
        self._end = None


# ---------------------------------------------------------------------------
# Export: PNG, SVG, the clipboard, the sheet composer
# ---------------------------------------------------------------------------

def _viewport_size(viewport):
    try:
        w, h = int(viewport.width()), int(viewport.height())
        if w > 8 and h > 8:
            return w, h
    except Exception:  # noqa: BLE001
        pass
    return 1280, 800


#: The names a viewport (and the app) might hand a rendered frame over
#: under; the first one that answers with a picture that has pixels wins.
FRAME_GETTERS = (
    "render_to_image", "render_frame", "frame_image", "current_image",
    "grab_framebuffer", "snapshot", "capture", "screenshot",
    "to_image", "to_pixmap", "grab",
)
APP_FRAME_GETTERS = (
    "render_viewport_image", "viewport_image", "grab_viewport",
    "render_current_view",
)


def _as_image(got):
    """Anything Qt-shaped, as a QImage worth using, or ``None``."""
    if isinstance(got, QImage) and not got.isNull():
        return got
    if isinstance(got, QPixmap) and not got.isNull():
        return got.toImage()
    return None


def _frame_ok(image) -> bool:
    """Whether a grabbed frame actually holds a picture.

    A widget grab on an OpenGL viewport often comes back fully transparent:
    it looks like a frame and is an empty one. Sampling a grid of pixels
    tells the two apart, so the export can say what happened instead of
    writing a blank strip of sky.
    """
    if image is None or image.isNull():
        return False
    try:
        width, height = image.width(), image.height()
        if width < 4 or height < 4:
            return False
        for i in range(5):
            for j in range(5):
                x = int(width * (i + 0.5) / 5.0)
                y = int(height * (j + 0.5) / 5.0)
                if image.pixelColor(x, y).alpha() > 0:
                    return True
        return False
    except Exception:  # noqa: BLE001 -- cannot tell: trust the picture
        return True


def _grab_view(viewport, app=None):
    """The viewport's own frame, if it can hand one over."""
    owners = [viewport]
    if app is not None:
        owners.append(app)
    for owner in owners:
        names = FRAME_GETTERS if owner is viewport else APP_FRAME_GETTERS
        for name in names:
            func = getattr(owner, name, None)
            if not callable(func):
                continue
            try:
                got = _as_image(func())
            except Exception:  # noqa: BLE001 -- try the next name
                continue
            if got is not None and _frame_ok(got):
                return got
    return None


def render_image(app=None, viewport=None, scene=None, size=None,
                 scale=None, background=None) -> QImage:
    """The annotations as an image, ready for a file or the sheet composer."""
    app = _APP if app is None else app
    viewport = viewport if viewport is not None else getattr(app, "viewport",
                                                             None)
    if scene is None:
        scene = getattr(viewport, "scene", None) or getattr(app, "scene", None)
    width, height = size if size else _viewport_size(viewport)
    factor = max(0.25, float(scale if scale is not None
                              else _EXPORT["scale"]))
    mode = background if background is not None else _EXPORT["background"]

    image = QImage(max(1, int(width * factor)), max(1, int(height * factor)),
                   QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    _LAST["frame"] = False
    if not scene or viewport is None:
        return image

    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if mode == "white":
            painter.fillRect(image.rect(), QColor("#ffffff"))
        elif mode == "black":
            painter.fillRect(image.rect(), QColor("#20232a"))
        elif mode == "view":
            shot = _grab_view(viewport, app)
            _LAST["frame"] = shot is not None
            if shot is not None:
                painter.drawImage(image.rect(), shot)
        painter.scale(factor, factor)
        _paint_layers(painter, viewport, document(app, scene))
    finally:
        painter.end()
    return image


def _sanitize(name: str) -> str:
    keep = "".join(c if (c.isalnum() or c in "-_.") else "-" for c in name)
    return keep.strip("-") or "layer"


def _svg_gradient(stroke, pts, ident: str, color_name: str):
    """``(fill value, defs)`` -- a gradient when the stroke asks for one."""
    alpha = float(stroke.get("fill") or 0.0)
    second = str(stroke.get("fc2") or "")
    mode = str(stroke.get("fg") or "solid")
    if mode == "solid" or mode not in FILL_GRADIENT_NAMES or not second \
            or len(pts) < 3:
        return "", ""
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    geometry = _gradient_geometry(stroke, x0, x1, y0, y1)
    if mode == "radial":
        centre = geometry["centre"]
        head = (f'<radialGradient id="{ident}" gradientUnits="userSpaceOnUse"'
                f' cx="{centre[0]:.2f}" cy="{centre[1]:.2f}"'
                f' r="{geometry["radius"]:.2f}">')
        tail = "</radialGradient>"
    else:
        start, end = geometry["start"], geometry["end"]
        head = (f'<linearGradient id="{ident}" gradientUnits="userSpaceOnUse"'
                f' x1="{start[0]:.2f}" y1="{start[1]:.2f}"'
                f' x2="{end[0]:.2f}" y2="{end[1]:.2f}">')
        tail = "</linearGradient>"
    tone = geometry["stop"]
    middle = _mix_colors(QColor(color_name), QColor(second), 0.5).name()
    stops = (f'<stop offset="0" stop-color="{color_name}"'
             f' stop-opacity="{alpha:.3f}"/>'
             f'<stop offset="{tone:.3f}" stop-color="{middle}"'
             f' stop-opacity="{alpha:.3f}"/>'
             f'<stop offset="1" stop-color="{second}"'
             f' stop-opacity="{alpha:.3f}"/>')
    return f"url(#{ident})", head + stops + tail


def _svg_hatch_def(ident: str, color: str, pattern: str,
                   scale: float = 1.0,
                   angle: float | None = None,
                   zoom: float = 1.0) -> str:
    """A small user-space SVG tile for every fill-pattern texture.

    The tile is drawn unrotated and turned by ``patternTransform``,
    so Lines and Crossed lines cover the old diagonal, horizontal,
    vertical, grid and crosshatch types through the angle alone.
    """
    pattern, angle = _migrated_fill_pattern(pattern, angle)
    t = 8.0 * max(0.25, min(3.0, _num(scale, 1.0))) * zoom
    h, q = t / 2.0, t / 4.0
    w = max(0.7, t / 8.0)
    stroke = (f'fill="none" stroke="{color}" stroke-width="{w:.2f}"')
    if pattern == "lines":
        body = f'<path d="M0 {h:.2f} L{t:.2f} {h:.2f}" {stroke}/>'
    elif pattern == "crossed":
        body = (f'<path d="M0 {h:.2f} L{t:.2f} {h:.2f} '
                f'M{h:.2f} 0 L{h:.2f} {t:.2f}" {stroke}/>')
    elif pattern == "dots":
        body = (f'<circle cx="{q:.2f}" cy="{q:.2f}" r="{max(0.7, t*0.16):.2f}" fill="{color}"/>'
                f'<circle cx="{3*q:.2f}" cy="{3*q:.2f}" r="{max(0.7, t*0.16):.2f}" fill="{color}"/>')
    elif pattern == "stipple":
        spots = ((0.18, 0.30, 0.09), (0.55, 0.12, 0.07), (0.82, 0.42, 0.10),
                 (0.35, 0.68, 0.08), (0.70, 0.85, 0.09), (0.08, 0.88, 0.06))
        body = "".join(
            f'<circle cx="{x*t:.2f}" cy="{y*t:.2f}" r="{max(0.5, r*t):.2f}" '
            f'fill="{color}"/>' for x, y, r in spots)
    elif pattern == "checker":
        body = (f'<rect x="0" y="0" width="{h:.2f}" height="{h:.2f}" fill="{color}"/>'
                f'<rect x="{h:.2f}" y="{h:.2f}" width="{h:.2f}" '
                f'height="{h:.2f}" fill="{color}"/>')
    elif pattern == "waves":
        body = (f'<path d="M0 {h:.2f} C {q:.2f} 0, {q:.2f} 0, {h:.2f} {h:.2f} '
                f'C {3*q:.2f} {t:.2f}, {3*q:.2f} {t:.2f}, {t:.2f} {h:.2f}" {stroke}/>')
    elif pattern == "zigzag":
        body = (f'<path d="M0 {h:.2f} L{q:.2f} {t*0.08:.2f} L{h:.2f} {h:.2f} '
                f'L{3*q:.2f} {t*0.92:.2f} L{t:.2f} {h:.2f}" {stroke}/>')
    elif pattern == "brick":
        body = (f'<path d="M0 0 L{t:.2f} 0 M0 {h:.2f} L{t:.2f} {h:.2f} '
                f'M{h:.2f} 0 L{h:.2f} {h:.2f} M0 {h:.2f} L0 {t:.2f} '
                f'M{t:.2f} {h:.2f} L{t:.2f} {t:.2f}" {stroke}/>')
    elif pattern == "scales":
        body = (f'<path d="M0 {h:.2f} A {h:.2f} {h:.2f} 0 0 1 {t:.2f} {h:.2f} '
                f'M{-h:.2f} {t:.2f} A {h:.2f} {h:.2f} 0 0 1 {h:.2f} {t:.2f} '
                f'M{h:.2f} {t:.2f} A {h:.2f} {h:.2f} 0 0 1 {t+h:.2f} {t:.2f}" {stroke}/>')
    else:
        body = ""
    transform = (f' patternTransform="rotate({angle:.2f})"'
                 if angle else "")
    return (f'<pattern id="{ident}" patternUnits="userSpaceOnUse" '
            f'width="{t:.2f}" height="{t:.2f}"{transform}>'
            f'{body}</pattern>')



def _svg_specks(out, stroke, projected, color, width, alpha, amount,
                scatter):
    seed = _hash_text(stroke.get("id") or "draft")
    for x, y, r, faint in _speck_points(
            projected, width, seed, amount, scatter,
            bool(stroke.get("closed"))):
        out.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r:.2f}" '
                   f'fill="{color}" '
                   f'fill-opacity="{alpha * amount * faint:.3f}"/>')


def _svg_offset_paths(out, stroke, projected, color, width, alpha,
                      offsets, smooth, dash=""):
    closed = bool(stroke.get("closed"))
    for contour in projected:
        for run in _runs(contour):
            if len(run) < 2:
                continue
            is_closed = closed and len(run) == len(contour)
            for offset in offsets:
                shifted = _offset_run(run, offset, is_closed)
                data = _path_data(_smooth_path(shifted, is_closed, smooth))
                if data:
                    extra = f' stroke-dasharray="{dash}"' if dash else ""
                    out.append(
                        f'<path d="{data}" fill="none" stroke="{color}" '
                        f'stroke-opacity="{alpha:.3f}" '
                        f'stroke-width="{width:.2f}" '
                        f'stroke-linecap="round" '
                        f'stroke-linejoin="round"{extra}/>')



def svg_text(app=None, viewport=None, scene=None, size=None,
             scale=None, background=None) -> str:
    """The annotations as SVG -- the shapes stay sharp at any zoom."""
    app = _APP if app is None else app
    viewport = viewport if viewport is not None else getattr(app, "viewport",
                                                             None)
    if scene is None:
        scene = getattr(viewport, "scene", None) or getattr(app, "scene", None)
    width, height = size if size else _viewport_size(viewport)
    factor = max(0.25, float(scale if scale is not None else 1.0))
    mode = background if background is not None else _EXPORT["background"]

    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<svg xmlns="http://www.w3.org/2000/svg" '
           f'width="{int(width * factor)}" height="{int(height * factor)}" '
           f'viewBox="0 0 {int(width * factor)} {int(height * factor)}">']
    if mode == "white":
        out.append('<rect width="100%" height="100%" fill="#ffffff"/>')
    elif mode == "black":
        out.append('<rect width="100%" height="100%" fill="#20232a"/>')
    if scene and viewport is not None:
        out.append(f'<g transform="scale({factor})">')
        for layer in document(app, scene)["layers"]:
            if not layer["visible"] or not layer["strokes"]:
                continue
            out.append(f'<g id="{_sanitize(layer["name"])}" '
                       f'opacity="{float(layer["opacity"]):.3f}">')
            for stroke in layer["strokes"]:
                if not stroke.get("visible", True):
                    continue
                projected = [_project(viewport, contour)
                             for contour in _stroke_world_contours(stroke)]
                if not projected or not projected[0]:
                    continue
                pts = projected[0]
                color = _stroke_color(stroke).name()
                zoom = _zoom_factor(viewport, stroke, anchor=True)
                width_px = max(0.5, float(stroke["w"]) * zoom)
                if str(stroke.get("kind") or "") in (
                        "free", "face_contour", "pencil", "face_texture",
                        "face_contour_pencil", "face_texture_pencil"):
                    amount = _pen_wobble_amount(stroke, width_px, zoom)
                    if amount > 0.05:
                        seed = _hash_text(stroke.get("id") or "draft")
                        projected = [
                            _pen_wobble(contour, amount, seed + index * 7919)
                            for index, contour in enumerate(projected)]
                        pts = projected[0]
                flat = [point for contour in projected for point in contour]
                fill = float(stroke["fill"] or 0.0)
                softness = float(stroke.get("soft") or 0.0)
                if softness > 0.01:
                    base = _stroke_alpha(stroke)
                    smoothness = (int(stroke["smooth"])
                                  if stroke.get("smooth") is not None else 2)
                    seed = _hash_text(stroke.get("id") or "draft")
                    amount = _jitter_amount(stroke, width_px)
                    shells = _soft_shells(width_px, softness, base,
                                          str(stroke.get("pf") or "even"))
                    for shell, (shell_w, shell_a) in enumerate(shells):
                        if shell_a <= 0.004:
                            continue
                        shell_color = _shell_color(stroke, color, shell,
                                                   len(shells)).name()
                        for index, contour in enumerate(projected):
                            wobble = _jitter(contour, amount,
                                             seed + index * 7919, shell)
                            for run in _runs(wobble):
                                if len(run) < 2:
                                    continue
                                if _fx01(stroke.get("tp")) > 0.01 and \
                                        not stroke.get("closed"):
                                    samples = _samples(
                                        run, False,
                                        step=max(8.0, width_px * 0.5))
                                    for a, b in zip(samples, samples[1:]):
                                        factor = _taper_factor(
                                            (a[4] + b[4]) / 2.0,
                                            _fx01(stroke.get("tp")))
                                        out.append(
                                            f'<line x1="{a[0]:.2f}" '
                                            f'y1="{a[1]:.2f}" '
                                            f'x2="{b[0]:.2f}" '
                                            f'y2="{b[1]:.2f}" '
                                            f'stroke="{shell_color}" '
                                            f'stroke-opacity="{shell_a:.3f}" '
                                            f'stroke-width="'
                                            f'{shell_w * factor:.2f}" '
                                            f'stroke-linecap="round"/>')
                                    continue
                                data = _path_data(_smooth_path(
                                    run,
                                    bool(stroke.get("closed"))
                                    and len(run) == len(contour),
                                    smoothness))
                                if data:
                                    out.append(
                                        f'<path d="{data}" fill="none" '
                                        f'stroke="{shell_color}" '
                                        f'stroke-opacity="{shell_a:.3f}" '
                                        f'stroke-width="{shell_w:.2f}" '
                                        f'stroke-linecap="round" '
                                        f'stroke-linejoin="round"/>')
                    texture = str(stroke.get("tx") or "smooth")
                    grain = max(_fx01(stroke.get("gr")),
                                0.55 if texture == "grain" else 0.0,
                                0.8 if texture == "splatter" else 0.0)
                    scatter = max(_fx01(stroke.get("sc")),
                                  0.65 if texture == "splatter" else 0.0)
                    if grain > 0.01:
                        _svg_specks(out, stroke, projected, color,
                                    width_px, base, grain, scatter)
                    bristle = max(_fx01(stroke.get("br")),
                                  0.75 if texture == "dry" else 0.0)
                    if bristle > 0.01:
                        strands = 5 + int(round(bristle * 8))
                        offsets = [((i / max(1, strands - 1) - 0.5)
                                    * 0.82 * width_px)
                                   for i in range(strands)]
                        _svg_offset_paths(
                            out, stroke, projected, color,
                            max(0.7, width_px * 0.035),
                            base * (0.15 + 0.4 * bristle), offsets,
                            smoothness,
                            dash="8 3 3 4" if texture == "dry" else "")
                    edge = max(_fx01(stroke.get("ed")),
                               0.75 if texture == "watercolor" else 0.0)
                    if edge > 0.01:
                        dark = _mix_colors(QColor(color),
                                           QColor("#000000"), 0.35).name()
                        _svg_offset_paths(
                            out, stroke, projected, dark,
                            max(0.8, width_px * 0.055),
                            base * edge * 0.85,
                            [-0.46 * width_px, 0.46 * width_px],
                            smoothness)
                    tip = str(stroke.get("tip") or "round")
                    if tip in ("flat", "chisel"):
                        ry = width_px * (0.16 if tip == "flat" else 0.07)
                        for contour in projected:
                            for run in _runs(contour):
                                for x, y, tx, ty, t, _d in _samples(
                                        run, bool(stroke.get("closed")),
                                        step=max(4.0, width_px * 0.28)):
                                    angle = math.degrees(
                                        math.atan2(ty, tx))
                                    if tip == "chisel":
                                        angle += 35.0
                                    factor = _taper_factor(
                                        t, _fx01(stroke.get("tp")),
                                        bool(stroke.get("closed")))
                                    out.append(
                                        f'<ellipse cx="{x:.2f}" '
                                        f'cy="{y:.2f}" '
                                        f'rx="{width_px * 0.5 * factor:.2f}" '
                                        f'ry="{max(0.6, ry * factor):.2f}" '
                                        f'fill="{color}" '
                                        f'fill-opacity="{base * 0.4:.3f}" '
                                        f'transform="rotate({angle:.1f} '
                                        f'{x:.2f} {y:.2f})"/>')
                    continue
                if str(stroke.get("kind") or "") in (
                        "pencil", "face_contour_pencil",
                        "face_texture_pencil"):
                    base = _stroke_alpha(stroke)
                    smudge = _fx01(stroke.get("sm"))
                    if smudge > 0.01:
                        _svg_offset_paths(
                            out, stroke, projected, color,
                            max(1.0, width_px * (1.6 + 2.2 * smudge)),
                            base * smudge * 0.13,
                            [width_px * 0.45 * smudge],
                            int(stroke.get("smooth") or 0))
                    strands = 3 if width_px >= 3.0 else 2
                    for strand in range(strands):
                        frac = (strand / max(1, strands - 1) - 0.5) * 0.55
                        share = 0.85 if strand == strands // 2 else 0.45
                        for contour in projected:
                            for run in _runs(contour):
                                if len(run) < 2:
                                    continue
                                is_closed = (
                                    bool(stroke.get("closed"))
                                    and len(run) == len(contour))
                                shifted = _offset_run(
                                    run, frac * width_px, is_closed)
                                for a, b, factor, alpha_factor in \
                                        _pencil_segments(
                                            shifted, stroke, width_px,
                                            is_closed):
                                    out.append(
                                        f'<line x1="{a[0]:.2f}" '
                                        f'y1="{a[1]:.2f}" x2="{b[0]:.2f}" '
                                        f'y2="{b[1]:.2f}" stroke="{color}" '
                                        f'stroke-opacity="'
                                        f'{base * share * alpha_factor:.3f}" '
                                        f'stroke-width="'
                                        f'{max(0.4, width_px * 0.62 * factor):.2f}" '
                                        f'stroke-linecap="round"/>')
                    powder = _fx01(stroke.get("pw"))
                    if powder > 0.01:
                        seed = _hash_text(stroke.get("id") or "draft")
                        size = 0.45 + 1.15 * _fx01(stroke.get("pz"))
                        for x, y, r, faint in _speck_points(
                                projected, max(width_px * 2.0, 6.0 * zoom),
                                seed,
                                powder, _fx01(stroke.get("ps")),
                                bool(stroke.get("closed"))):
                            out.append(
                                f'<circle cx="{x:.2f}" cy="{y:.2f}" '
                                f'r="{r * size:.2f}" fill="{color}" '
                                f'fill-opacity="'
                                f'{base * powder * faint * 0.75:.3f}"/>')
                    continue
                wanted = str(stroke.get("fc") or "")
                explicit_fill = QColor(wanted).isValid() if wanted else False
                all_front = all(point[2] for point in flat)
                if fill > 0.01 and len(flat) >= 3 and all_front and \
                        (_has_stroke_color(stroke) or explicit_fill):
                    compound = _compound_path(projected,
                                              int(stroke.get("smooth") or 0))
                    data = _path_data(compound)
                    if data:
                        fill_color = QColor(wanted).name() if explicit_fill else color
                        pattern, pattern_angle = \
                            _migrated_fill_pattern(
                                stroke.get("fp"),
                                stroke.get("fa")
                                if "fa" in stroke else None)
                        ident = "fill-" + _sanitize(str(stroke.get("id") or "x"))
                        if pattern != "solid":
                            # Gradient base under the texture, as in
                            # the viewport, when one is asked for.
                            value, defs = _svg_gradient(
                                stroke, flat, ident + "-grad", fill_color)
                            if defs:
                                out.append(defs)
                                out.append(
                                    f'<path d="{data}" fill="{value}" '
                                    f'fill-rule="evenodd"/>')
                            out.append(_svg_hatch_def(
                                ident, fill_color, pattern,
                                _num(stroke.get("fs"), 1.0),
                                pattern_angle, zoom=zoom))
                            out.append(
                                f'<path d="{data}" fill="url(#{ident})" '
                                f'fill-opacity="{fill:.3f}" '
                                f'fill-rule="evenodd"/>')
                        else:
                            value, defs = _svg_gradient(stroke, flat, ident,
                                                        fill_color)
                            if defs:
                                out.append(defs)
                                out.append(
                                    f'<path d="{data}" fill="{value}" '
                                    f'fill-rule="evenodd"/>')
                            else:
                                out.append(
                                    f'<path d="{data}" fill="{fill_color}" '
                                    f'fill-opacity="{fill:.3f}" '
                                    f'fill-rule="evenodd"/>')
                if not _has_stroke_color(stroke):
                    continue
                style = str(stroke.get("ls") or "solid")
                base = _stroke_alpha(stroke)
                cap = {"square": "square", "flat": "butt"}.get(
                    str(stroke.get("cap") or "round"), "round")
                join = {"bevel": "bevel", "miter": "miter"}.get(
                    str(stroke.get("join") or "round"), "round")
                dash = _dash_units(style)
                dash_attr = ""
                if dash:
                    dash_attr = (' stroke-dasharray="'
                                 + " ".join(f"{d * width_px:.2f}"
                                            for d in dash) + '"')
                glow = _fx01(stroke.get("gl"))
                if glow > 0.01:
                    for factor, share in ((4.5, 0.10), (2.8, 0.16),
                                          (1.8, 0.22)):
                        _svg_offset_paths(
                            out, stroke, projected, color,
                            width_px * (1.0 + factor * glow),
                            base * glow * share, [0.0],
                            int(stroke["smooth"]))
                if style == "double":
                    passes = [(-max(1.6 * zoom, width_px * 0.72),
                               max(0.7, width_px * 0.45), 1.0),
                              (max(1.6 * zoom, width_px * 0.72),
                               max(0.7, width_px * 0.45), 1.0)]
                elif style == "sketchy":
                    passes = [(-width_px * 0.45, width_px * 0.8, 0.45),
                              (0.0, width_px, 0.65),
                              (width_px * 0.45, width_px * 0.8, 0.45)]
                else:
                    passes = [(0.0, width_px, 1.0)]
                taper = _fx01(stroke.get("tp"))
                variation = _fx01(stroke.get("vr"))
                seed = _hash_text(stroke.get("id") or "draft")
                for offset, pass_w, share in passes:
                    for contour in projected:
                        for run in _runs(contour):
                            if len(run) < 2:
                                continue
                            is_closed = (bool(stroke["closed"])
                                         and len(run) == len(contour))
                            shifted = _offset_run(run, offset, is_closed)
                            if taper > 0.01 or variation > 0.01:
                                samples = _samples(
                                    shifted, is_closed,
                                    step=max(6.0, width_px * 1.2))
                                for a, b in zip(samples, samples[1:]):
                                    factor = _taper_factor(
                                        (a[4] + b[4]) / 2.0, taper,
                                        is_closed)
                                    if variation > 0.01:
                                        factor *= 1.0 + variation * 0.55 \
                                            * _noise(seed,
                                                     int(a[5] / 14.0), 7)
                                    out.append(
                                        f'<line x1="{a[0]:.2f}" '
                                        f'y1="{a[1]:.2f}" x2="{b[0]:.2f}" '
                                        f'y2="{b[1]:.2f}" stroke="{color}" '
                                        f'stroke-opacity="{base * share:.3f}" '
                                        f'stroke-width="'
                                        f'{max(0.4, pass_w * factor):.2f}" '
                                        f'stroke-linecap="{cap}" '
                                        f'stroke-linejoin="{join}"{dash_attr}/>')
                                continue
                            data = _path_data(_smooth_path(
                                shifted, is_closed,
                                int(stroke["smooth"])))
                            if data:
                                out.append(
                                    f'<path d="{data}" fill="none" '
                                    f'stroke="{color}" '
                                    f'stroke-opacity="{base * share:.3f}" '
                                    f'stroke-width="{pass_w:.2f}" '
                                    f'stroke-linecap="{cap}" '
                                    f'stroke-linejoin="{join}"{dash_attr}/>')
                if _fx01(stroke.get("gr")) > 0.01:
                    _svg_specks(out, stroke, projected, color,
                                max(width_px, 6.0 * zoom), base,
                                _fx01(stroke.get("gr")), 0.25)
            out.append("</g>")
        out.append("</g>")
    out.append("</svg>")
    return "\n".join(out)


def _suggest_path(app, extension: str) -> str:
    base = ""
    for name in ("document_path", "file_path", "path"):
        got = getattr(app, name, None)
        if isinstance(got, str) and got:
            base = got
            break
    if base:
        return os.path.splitext(base)[0] + "-scribble." + extension
    folder = os.path.expanduser("~")
    return os.path.join(folder, "scribble." + extension)


def export_png(app=None, parent=None) -> str:
    """Ask for a file and write the annotations into it as PNG."""
    app = _APP if app is None else app
    path, _f = QFileDialog.getSaveFileName(
        parent, "Export Croquis on model as PNG", _suggest_path(app, "png"),
        "PNG image (*.png);;All files (*)")
    if not path:
        return ""
    if not path.lower().endswith(".png"):
        path += ".png"
    image = render_image(app)
    if image.isNull() or not image.save(path, "PNG"):
        QMessageBox.warning(parent, "Croquis on model",
                            f"Could not write {path}.")
        return ""
    if _EXPORT["background"] == "view" and not _LAST["frame"]:
        QMessageBox.information(
            parent, "Croquis on model",
            "The viewport did not hand over its frame, so the image holds "
            "only the annotations. If the model is missing, export on a "
            "transparent background and put the two together outside "
            "IngeTrazo.")
    return path


def export_svg(app=None, parent=None) -> str:
    app = _APP if app is None else app
    path, _f = QFileDialog.getSaveFileName(
        parent, "Export Croquis on model as SVG", _suggest_path(app, "svg"),
        "SVG drawing (*.svg);;All files (*)")
    if not path:
        return ""
    if not path.lower().endswith(".svg"):
        path += ".svg"
    try:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(svg_text(app))
    except OSError as exc:
        QMessageBox.warning(parent, "Croquis on model",
                            f"Could not write {path}: {exc}")
        return ""
    return path


def copy_to_clipboard(app=None) -> bool:
    """Put the annotations on the clipboard, ready to paste elsewhere."""
    app = _APP if app is None else app
    image = render_image(app)
    if image.isNull():
        return False
    QApplication.clipboard().setImage(image)
    return True


def describe_sheet_api(app) -> str:
    """The sheet- and image-shaped names the host actually offers.

    The panel shows this when no hook is found, so the bridge can be
    pointed at the right method without reading the API's source.
    """
    if app is None:
        return ""
    owners = (
        ("app", app),
        ("sheet_composer", getattr(app, "sheet_composer", None)),
        ("sheet", getattr(app, "sheet", None)),
        ("composer", getattr(app, "composer", None)),
        ("sheets", getattr(app, "sheets", None)),
    )
    seen = set()
    found = []
    for prefix, owner in owners:
        if owner is None or id(owner) in seen:
            continue
        seen.add(id(owner))
        try:
            names = dir(owner)
        except Exception:  # noqa: BLE001
            continue
        picking = []
        for name in names:
            if name.startswith("_"):
                continue
            low = name.lower()
            if not ("sheet" in low or "image" in low or "picture" in low
                    or "pixmap" in low):
                continue
            try:
                value = getattr(owner, name)
            except Exception:  # noqa: BLE001
                continue
            picking.append(name + ("()" if callable(value) else ""))
        if picking:
            found.append(f"{prefix}: " + ", ".join(sorted(picking)))
    return " | ".join(found)


def _register_sheet(app) -> str:
    """Best-effort registration of the drawing as a sheet image provider.

    IngeTrazo builds may not expose an image-provider hook to extensions.
    When no compatible hook is available, users can export a PNG and add it
    through the Sheet Composer's Image tool.
    """
    if _SHEET["hooked"]:
        return _SHEET["method"]
    if app is None:
        return ""
    provider = lambda *_a, **_k: render_image(app)  # noqa: E731
    names = ("register_sheet_provider", "add_sheet_provider",
             "register_sheet_renderer", "add_sheet_renderer",
             "add_sheet_source")
    for name in names:
        func = getattr(app, name, None)
        if not callable(func):
            continue
        for args in (("Croquis on model", provider), (provider,)):
            try:
                func(*args)
            except TypeError:
                continue
            except Exception as exc:  # noqa: BLE001
                _SHEET["error"] = f"{type(exc).__name__}: {exc}"
                continue
            _SHEET.update(hooked=True, method=name)
            return name
    _SHEET["api"] = describe_sheet_api(app)
    return ""


# ---------------------------------------------------------------------------
# The side-tray tab
# ---------------------------------------------------------------------------

def _swatch(color: str) -> QIcon:
    """A flat colour square, or a slash for 'None'."""
    pix = QPixmap(18, 18)
    if str(color or "").strip().lower() == "none":
        pix.fill(QColor("#ffffff"))
        painter = QPainter(pix)
        painter.setPen(QPen(QColor("#6b7280"), 2))
        painter.drawLine(3, 15, 15, 3)
        painter.end()
        return QIcon(pix)
    got = QColor(color) if color else QColor(_PEN["color"])
    if not got.isValid():
        got = QColor(PALETTE[0][1])
    pix.fill(got)
    return QIcon(pix)


class DrawingPlaneDialog(QDialog):
    """Choose a plane origin and its normal using yaw/pitch angles."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("New drawing plane")
        form = QFormLayout(self)
        self.coordinates = []
        for label in ("Origin X (m):", "Origin Y (m):", "Origin Z (m):"):
            field = QDoubleSpinBox()
            field.setRange(-1000000.0, 1000000.0)
            field.setDecimals(4)
            field.setValue(0.0)
            self.coordinates.append(field)
            form.addRow(label, field)
        self.yaw = QDoubleSpinBox()
        self.yaw.setRange(-180.0, 180.0)
        self.yaw.setDecimals(1)
        self.yaw.setSuffix(" deg")
        form.addRow("Normal yaw:", self.yaw)
        self.pitch = QDoubleSpinBox()
        self.pitch.setRange(-90.0, 90.0)
        self.pitch.setDecimals(1)
        self.pitch.setSuffix(" deg")
        form.addRow("Normal pitch:", self.pitch)
        self.infinite = QCheckBox("Infinite plane (guide fills the view)")
        self.infinite.setChecked(True)
        self.infinite.toggled.connect(lambda checked: self.size.setEnabled(not checked))
        form.addRow(self.infinite)
        self.size = QDoubleSpinBox()
        self.size.setRange(0.1, 1000000.0)
        self.size.setDecimals(2)
        self.size.setSuffix(" m")
        self.size.setValue(10.0)
        self.size.setEnabled(False)
        form.addRow("Square side length:", self.size)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def plane_values(self):
        origin = tuple(field.value() for field in self.coordinates)
        yaw, pitch = math.radians(self.yaw.value()), math.radians(self.pitch.value())
        normal = (math.cos(pitch) * math.cos(yaw),
                  math.cos(pitch) * math.sin(yaw), math.sin(pitch))
        size = None if self.infinite.isChecked() else self.size.value()
        return origin, normal, size


class _StrokeOrderTree(QTreeWidget):
    orderChanged = Signal()

    def _internal_drag(self, event) -> bool:
        return event.source() is self and len(self.selectedItems()) == 1

    def dragEnterEvent(self, event) -> None:
        if self._internal_drag(event):
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if self._internal_drag(event):
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        else:
            super().dragMoveEvent(event)

    def _move_item(self, item, target, lower_half: bool,
                   on_item: bool) -> bool:
        if item is None or target is None or item is target:
            return False
        kind = item.data(0, Qt.ItemDataRole.UserRole)
        target_kind = target.data(0, Qt.ItemDataRole.UserRole)

        if kind == "layer":
            if target_kind != "layer":
                return False
            self.takeTopLevelItem(self.indexOfTopLevelItem(item))
            index = self.indexOfTopLevelItem(target)
            if index < 0:
                self.addTopLevelItem(item)
            else:
                if lower_half and not on_item:
                    index += 1
                self.insertTopLevelItem(index, item)
        elif kind == "stroke":
            parent = item.parent()
            if parent is None:
                return False
            if target_kind == "stroke":
                dest = target.parent()
                if dest is None:
                    return False
                parent.takeChild(parent.indexOfChild(item))
                index = dest.indexOfChild(target)
                if lower_half:
                    index += 1
                dest.insertChild(index, item)
            elif target_kind == "layer":
                dest = target
                parent.takeChild(parent.indexOfChild(item))
                if on_item:
                    dest.addChild(item)
                elif lower_half:
                    dest.insertChild(dest.childCount(), item)
                else:
                    dest.insertChild(0, item)
                dest.setExpanded(True)
            else:
                return False
            holder = item.parent()
            item.setData(0, Qt.ItemDataRole.UserRole + 2,
                         None if holder is None
                         else holder.data(0, Qt.ItemDataRole.UserRole + 1))
        else:
            return False
        return True

    def dropEvent(self, event) -> None:
        if not self._internal_drag(event):
            event.ignore()
            return

        item = self.selectedItems()[0]
        position = event.position().toPoint()
        target = self.itemAt(position)
        if target is None:
            event.ignore()
            return

        rect = self.visualItemRect(target)
        lower_half = position.y() > rect.center().y()
        on_item = (position.y() >= rect.top() + rect.height() // 4
                   and position.y() < rect.top()
                   + (rect.height() * 3) // 4)

        if not self._move_item(item, target, lower_half, on_item):
            event.ignore()
            return

        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self.setCurrentItem(item)
        QTimer.singleShot(0, self.orderChanged.emit)


class _GradientTonePad(QWidget):
    """The fill gradient as a pad with a draggable X/Y tone handle.

    The handle is where the midpoint blend between Fill colour and
    Fill 2 sits, across and down the filled area: drag it left or up
    and the second tone takes over sooner; drag it right or down and
    the first tone holds longer.  In a radial gradient the handle is
    the centre.  The same X/Y tone applies to a filled shape and to
    a Convert face Fill painting.
    """

    valueChanged = Signal(float, float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._tone_x = 0.5
        self._tone_y = 0.5
        self._first = QColor(PALETTE[0][1])
        self._second = QColor(PALETTE[0][1])
        self.setMinimumHeight(64)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.setToolTip(
            "Drag the handle in any direction to move where the fill "
            "gradient midpoint sits: left or up lets Fill 2 take over "
            "sooner, right or down holds the fill colour longer. In a "
            "radial gradient the handle is the centre. Applies to "
            "filled shapes and to Convert face Fill alike")

    def tone(self) -> tuple:
        return self._tone_x, self._tone_y

    def set_tone(self, value_x, value_y=None, emit: bool = False) -> None:
        tone_x = max(0.05, min(0.95, _num(value_x, 0.5)))
        tone_y = self._tone_y if value_y is None else max(
            0.05, min(0.95, _num(value_y, 0.5)))
        if abs(tone_x - self._tone_x) > 1e-9 or \
                abs(tone_y - self._tone_y) > 1e-9:
            self._tone_x, self._tone_y = tone_x, tone_y
            self.update()
            if emit:
                self.valueChanged.emit(tone_x, tone_y)

    def set_colors(self, first, second) -> None:
        one, two = QColor(str(first or "")), QColor(str(second or ""))
        if one.isValid():
            self._first = one
        if two.isValid():
            self._second = two
        self.update()

    def _drag_to(self, x: float, y: float) -> None:
        width = max(1.0, float(self.width()))
        height = max(1.0, float(self.height()))
        self.set_tone(x / width, y / height, emit=True)

    def mousePressEvent(self, event) -> None:
        self._drag_to(float(event.position().x()),
                      float(event.position().y()))
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._drag_to(float(event.position().x()),
                          float(event.position().y()))
            event.accept()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.5, 0.5, max(1.0, self.width() - 1.0),
                      max(1.0, self.height() - 1.0))
        # The same shifted diagonal the fill itself uses, so the pad
        # previews where the midpoint blend will sit in the area.
        mid_x = rect.left() + self._tone_x * rect.width()
        mid_y = rect.top() + self._tone_y * rect.height()
        gradient = QLinearGradient(
            QPointF(mid_x - self._tone_x * rect.width(),
                    mid_y - self._tone_x * rect.height()),
            QPointF(mid_x + (1.0 - self._tone_x) * rect.width(),
                    mid_y + (1.0 - self._tone_x) * rect.height()))
        gradient.setColorAt(0.0, self._first)
        gradient.setColorAt(self._tone_x,
                            _mix_colors(self._first, self._second, 0.5))
        gradient.setColorAt(1.0, self._second)
        painter.setPen(QPen(QColor("#6b7280"), 1.0))
        painter.setBrush(QBrush(gradient))
        painter.drawRoundedRect(rect, 3.0, 3.0)
        # Crosshair through the handle: the horizontal and vertical
        # scales the handle is dragged along.
        for pen in (QPen(QColor("#ffffff"), 3.0),
                    QPen(QColor("#20232a"), 1.0)):
            painter.setPen(pen)
            painter.drawLine(QPointF(mid_x, rect.top()),
                             QPointF(mid_x, rect.bottom()))
            painter.drawLine(QPointF(rect.left(), mid_y),
                             QPointF(rect.right(), mid_y))
        painter.setPen(QPen(QColor("#20232a"), 1.0))
        painter.setBrush(QBrush(QColor("#ffffff"), Qt.SolidPattern))
        painter.drawEllipse(QPointF(mid_x, mid_y), 5.0, 5.0)
        painter.end()


#: Backwards-compatible name for the two-axis tone pad.
_GradientToneBar = _GradientTonePad


class ScribblePanel(QWidget):
    """The pen's settings, the layers, and what the document holds."""

    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self._loading = False
        self._refresh_pending = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)
        # Controls are created first and assembled below in a grid of
        # at most three columns, labels above their fields.

        # ---- Presets -------------------------------------------------------
        self.presets = QComboBox()
        self.preset_save = QPushButton("Save...")
        self.preset_save.setToolTip(
            "Store the current pen settings as a preset"
            f" (saved in {_preset_path()})")
        self.preset_save.clicked.connect(
            lambda _c=False: self._save_preset())
        self.preset_delete = QPushButton("-")
        self.preset_delete.setToolTip("Delete the selected preset")
        self.preset_delete.setEnabled(False)
        self.preset_delete.clicked.connect(
            lambda _c=False: self._delete_preset())
        self.presets.currentIndexChanged.connect(self._on_preset)

        self.pencil_btn = QPushButton("Pencil")
        self.draw_btn = QPushButton("Pen")
        self.brush_btn = QPushButton("Brush")
        self.shape_btn = QPushButton("Shapes")
        self.erase_btn = QPushButton("Erase")
        for button, tool in ((self.pencil_btn, ScribblePencilTool),
                             (self.draw_btn, ScribbleTool),
                             (self.brush_btn, ScribbleBrushTool),
                             (self.shape_btn, ScribbleShapeTool),
                             (self.erase_btn, ScribbleEraserTool)):
            button.clicked.connect(lambda _c=False, t=tool: self._take(t))
        self.partial_erase = QCheckBox("Partial erase")
        self.partial_erase.setToolTip(
            "When enabled, the eraser cuts only the swept section of a stroke")
        self.partial_erase.setChecked(bool(_ERASER_MODE["partial"]))
        self.partial_erase.toggled.connect(
            lambda on: _ERASER_MODE.update(partial=bool(on)))

        self.face_contour_tool = QComboBox()
        self.face_contour_tool.addItem("Pencil", "pencil")
        self.face_contour_tool.addItem("Pen", "pen")
        self.face_contour_tool.addItem("Brush", "brush")
        self._select_data(self.face_contour_tool, _FACE_CONTOUR["tool"])
        self.face_contour_tool.setToolTip(
            "Instrument the face contour assumes: Pencil uses the "
            "graphite colour, width, grade and powder; Pen uses the pen "
            "colour, width, turbulence and pen effects; Brush uses the "
            "brush colour, size, softness, opacity, profile, jitter, "
            "gradient and brush effects")
        self.face_contour_tool.currentIndexChanged.connect(
            self._on_face_contour_tool)
        self.face_contour_btn = QPushButton("Contour")
        self._sync_face_contour_tip()
        self.face_contour_btn.clicked.connect(
            lambda _c=False: self._face_to_painting("contour"))
        self.face_fill_btn = QPushButton("Fill")
        self.face_fill_btn.setToolTip(
            "Select model faces first: paint each face area on the "
            "active layer, holes left empty, in the fill colour, "
            "opacity, gradient and pattern. Fill contour beside it "
            "decides the outline: None for no contour")
        self.face_fill_btn.clicked.connect(
            lambda _c=False: self._face_to_painting("fill"))
        self.face_fill_contour = QComboBox()
        self.face_fill_contour.addItem("None", "none")
        self.face_fill_contour.addItem("Pencil", "pencil")
        self.face_fill_contour.addItem("Pen", "pen")
        self.face_fill_contour.addItem("Brush", "brush")
        self._select_data(self.face_fill_contour,
                          _FACE_CONTOUR.get("fill_tool", "none"))
        self.face_fill_contour.setToolTip(
            "Contour around a Convert face Fill painting: None leaves "
            "only the filled colour zone, with no outline; Pencil, "
            "Pen or Brush draws the face contour, holes included, "
            "over the fill with that instrument's settings")
        self.face_fill_contour.currentIndexChanged.connect(
            self._on_face_fill_contour)
        self.texture_tool = QComboBox()
        self.texture_tool.addItem("Pencil", "pencil")
        self.texture_tool.addItem("Pen", "pen")
        self.texture_tool.addItem("Brush", "brush")
        self._select_data(self.texture_tool, _TEXTURE["tool"])
        self.texture_tool.setToolTip(
            "Instrument whose pattern the directional texture assumes: "
            "pencil graphite and powder, pen line and effects, or brush "
            "halo and texture")
        self.texture_tool.currentIndexChanged.connect(
            self._on_texture_tool)
        self.texture_angle = QSpinBox()
        self.texture_angle.setRange(-180, 180)
        self.texture_angle.setSuffix(" deg")
        self.texture_angle.setValue(int(round(float(_TEXTURE["angle"]))))
        self.texture_angle.setToolTip(
            "Manual texture direction in the face plane; 0 degrees runs "
            "along the face's longest edge")
        self.texture_angle.valueChanged.connect(self._on_texture_angle)
        self.texture_spacing = QSpinBox()
        self.texture_spacing.setRange(1, 50)
        self.texture_spacing.setSuffix(" %")
        self.texture_spacing.setValue(
            int(round(float(_TEXTURE["spacing"]) * 100)))
        self.texture_spacing.setToolTip(
            "Distance between texture marks, as a percentage of the "
            "face diagonal")
        self.texture_spacing.valueChanged.connect(
            self._on_texture_spacing)
        self.face_texture_btn = QPushButton("Texture")
        self.face_texture_btn.setToolTip(
            "Select model faces first: paint parallel texture marks of "
            "the chosen instrument inside each face, holes left empty, "
            "at the manual direction and spacing")
        self.face_texture_btn.clicked.connect(
            lambda _c=False: self._face_to_painting("texture"))

        # Export / import one JSON pattern per instrument.
        self.pattern_buttons = {}
        for kind in PATTERN_KINDS:
            label = PATTERN_LABELS[kind]
            export_btn = QPushButton("Export pattern...")
            export_btn.setToolTip(
                f"Save the current {label} settings as a JSON pattern "
                "file")
            export_btn.clicked.connect(
                lambda _c=False, k=kind: self._export_pattern(k))
            import_btn = QPushButton("Import pattern...")
            import_btn.setToolTip(
                f"Load {label} settings from a JSON pattern file; only "
                f"the {label} settings change")
            import_btn.clicked.connect(
                lambda _c=False, k=kind: self._import_pattern(k))
            self.pattern_buttons[kind] = (export_btn, import_btn)

        self.trace_speed = QSpinBox()
        self.trace_speed.setRange(0, 100)
        self.trace_speed.setSuffix(" %")
        self.trace_speed.setValue(int(_TRACE["speed"]))
        self.trace_speed.setToolTip(
            "Higher values filter small hand movements for straighter "
            "Pencil, Pen and Brush strokes")
        self.trace_speed.valueChanged.connect(self._on_trace_speed)

        # ---- Pencil --------------------------------------------------------
        # Graphite first, before the pen: grade, powder and smudge are its
        # own controls, apart from pen and brush.
        def pencil_spin(value, handler, tip, low=0):
            spin = QSpinBox()
            spin.setRange(low, 100)
            spin.setSuffix(" %")
            spin.setValue(int(round(float(value) * 100)))
            spin.setToolTip(tip)
            spin.valueChanged.connect(handler)
            return spin

        self.pencil_colors = QComboBox()
        self._build_colors(self.pencil_colors, _PENCIL["color"], same=False)
        self.pencil_colors.currentIndexChanged.connect(self._on_pencil_color)
        self.pencil_pick = QPushButton()
        self.pencil_pick.setFixedWidth(30)
        self.pencil_pick.setToolTip("Pick any pencil colour...")
        self.pencil_pick.clicked.connect(
            lambda _c=False: self._pick_color("pencil"))
        self.pencil_width = QSpinBox()
        self.pencil_width.setRange(1, 40)
        self.pencil_width.setSuffix(" px")
        self.pencil_width.setValue(int(round(float(_PENCIL["width"]))))
        self.pencil_width.valueChanged.connect(
            lambda v: _PENCIL.update(width=float(v)))
        self.pencil_width.setToolTip(
            "Width in pixels at the zoom you draw at; afterwards it "
            "scales with the zoom, as part of the model")
        self.pencil_grade = QComboBox()
        for label, hardness in PENCIL_GRADES:
            self.pencil_grade.addItem(label, hardness)
        self._select_data(self.pencil_grade, float(_PENCIL["hardness"]))
        self.pencil_grade.setToolTip(
            "Graphite grade: hard (9H) is thin, pale and broken; "
            "soft (9B) is wide, dark and continuous")
        self.pencil_grade.currentIndexChanged.connect(self._on_pencil_grade)
        self.pencil_powder = pencil_spin(
            _PENCIL["powder"],
            lambda v: self._on_pencil_num("powder", v),
            "Loose graphite powder shed around the mark")
        self.pencil_spread = pencil_spin(
            _PENCIL["spread"],
            lambda v: self._on_pencil_num("spread", v),
            "How far the powder settles from the line")
        self.pencil_powder_size = pencil_spin(
            _PENCIL["powder_size"],
            lambda v: self._on_pencil_num("powder_size", v),
            "Size of the powder specks")
        self.pencil_opacity = pencil_spin(
            _PENCIL["opacity"],
            lambda v: self._on_pencil_num("opacity", v),
            "Pencil opacity", low=5)
        self.pencil_pressure = pencil_spin(
            _PENCIL["pressure"],
            lambda v: self._on_pencil_num("pressure", v),
            "Hand-pressure breathing of width and darkness")
        self.pencil_smudge = pencil_spin(
            _PENCIL["smudge"],
            lambda v: self._on_pencil_num("smudge", v),
            "Faint dragged smudge beside the line, like a finger pass")
        self.pencil_wobble = pencil_spin(
            _PENCIL["wobble"],
            lambda v: self._on_pencil_num("wobble", v),
            "Slow slack-cord waves in the pencil line")
        self.pencil_taper = pencil_spin(
            _PENCIL["taper"],
            lambda v: self._on_pencil_num("taper", v),
            "Pinch open pencil ends to a point")

        # ---- Pen -----------------------------------------------------------
        self.colors = QComboBox()
        self._build_colors(self.colors, _PEN["color"], same=False,
                           allow_none=True)
        self.colors.currentIndexChanged.connect(self._on_color)
        self.color_btn = QPushButton()
        self.color_btn.setFixedWidth(30)
        self.color_btn.setToolTip("Pick any colour...")
        self.color_btn.clicked.connect(
            lambda _c=False: self._pick_color("pen"))

        self.width = QSpinBox()
        self.width.setRange(1, 40)
        self.width.setSuffix(" px")
        self.width.setValue(int(_PEN["width"]))
        self.width.valueChanged.connect(self._on_width)
        self.width.setToolTip(
            "Width in pixels at the zoom you draw at; afterwards it "
            "scales with the zoom, as part of the model")

        self.turbulence = QSpinBox()
        self.turbulence.setRange(0, 100)
        self.turbulence.setSuffix(" %")
        self.turbulence.setValue(int(round(_PEN["turbulence"] * 100)))
        self.turbulence.valueChanged.connect(self._on_turbulence)
        self.turbulence.setToolTip(
            "Slow, smooth slack-cord waves; 0 keeps the line taut")


        # ---- Brush ---------------------------------------------------------
        # The brush is its own tool: a halo, not a pen with a big width.
        self.brush_colors = QComboBox()
        self._build_colors(self.brush_colors, _BRUSH["color"], same=False)
        self.brush_colors.currentIndexChanged.connect(self._on_brush_color)
        self.brush_pick = QPushButton()
        self.brush_pick.setFixedWidth(30)
        self.brush_pick.setToolTip("Pick any brush colour...")
        self.brush_pick.clicked.connect(
            lambda _c=False: self._pick_color("brush"))

        self.brush2_colors = QComboBox()
        self._build_colors(self.brush2_colors, _BRUSH["color2"], same=True,
                           label="Same as brush")
        self.brush2_colors.currentIndexChanged.connect(self._on_brush2)
        self.brush2_btn = QPushButton()
        self.brush2_btn.setFixedWidth(30)
        self.brush2_btn.setToolTip("The colour the halo fades into")
        self.brush2_btn.clicked.connect(
            lambda _c=False: self._pick_color("brush2"))

        self.brush_grad = QComboBox()
        for label, value in BRUSH_GRADIENTS:
            self.brush_grad.addItem(label, value)
        self._select_data(self.brush_grad, _BRUSH["grad"])
        self.brush_grad.currentIndexChanged.connect(self._on_brush_grad)
        self.brush_grad.setToolTip(
            "Outward takes the halo from the brush colour to 'Brush 2'")

        self.brush_width = QSpinBox()
        self.brush_width.setRange(2, 200)
        self.brush_width.setSuffix(" px")
        self.brush_width.setValue(int(_BRUSH["width"]))
        self.brush_width.valueChanged.connect(self._on_brush_width)
        self.brush_width.setToolTip(
            "Width in pixels at the zoom you draw at; afterwards it "
            "scales with the zoom, as part of the model")

        self.brush_soft = QSpinBox()
        self.brush_soft.setRange(0, 100)
        self.brush_soft.setSuffix(" %")
        self.brush_soft.setValue(int(round(float(_BRUSH["soft"]) * 100)))
        self.brush_soft.valueChanged.connect(self._on_brush_soft)

        self.brush_profile = QComboBox()
        for label, value in PROFILES:
            self.brush_profile.addItem(label, value)
        self._select_data(self.brush_profile, _BRUSH["profile"])
        self.brush_profile.currentIndexChanged.connect(
            self._on_brush_profile)
        self.brush_profile.setToolTip(
            "How the halo falls away: a bright middle that dies quickly, or "
            "the whole width spread thin")

        self.brush_jitter = QSpinBox()
        self.brush_jitter.setRange(0, 100)
        self.brush_jitter.setSuffix(" %")
        self.brush_jitter.setValue(int(round(float(_BRUSH["jitter"]) * 100)))
        self.brush_jitter.valueChanged.connect(self._on_brush_jitter)
        self.brush_jitter.setToolTip(
            "Wander of each layer: airbrush instead of a uniform band")

        self.brush_alpha = QSpinBox()
        self.brush_alpha.setRange(5, 100)
        self.brush_alpha.setSuffix(" %")
        self.brush_alpha.setValue(int(round(float(_BRUSH["alpha"]) * 100)))
        self.brush_alpha.valueChanged.connect(self._on_brush_alpha)


        # ---- Pen and brush effects --------------------------------------
        def fx_combo(options, value, handler, tip):
            combo = QComboBox()
            for label, data in options:
                combo.addItem(label, data)
            self._select_data(combo, value)
            combo.setToolTip(tip)
            combo.currentIndexChanged.connect(handler)
            return combo

        def fx_spin(value, handler, tip, low=0):
            spin = QSpinBox()
            spin.setRange(low, 100)
            spin.setSuffix(" %")
            spin.setValue(int(round(float(value) * 100)))
            spin.setToolTip(tip)
            spin.valueChanged.connect(handler)
            return spin

        self.pen_style = fx_combo(
            PEN_STYLES, _PEN["style"],
            lambda _i: self._on_pen_fx("style", self.pen_style),
            "Line style: solid, dashed, dotted, dash-dot, double rule "
            "or sketchy overlapping strokes")
        self.pen_cap = fx_combo(
            PEN_CAPS, _PEN["cap"],
            lambda _i: self._on_pen_fx("cap", self.pen_cap),
            "How open pen ends finish")
        self.pen_join = fx_combo(
            PEN_JOINS, _PEN["join"],
            lambda _i: self._on_pen_fx("join", self.pen_join),
            "How pen corners join")
        self.pen_opacity = fx_spin(
            _PEN["opacity"],
            lambda v: self._on_pen_fx_num("opacity", v),
            "Pen opacity", low=5)
        self.pen_taper = fx_spin(
            _PEN["taper"], lambda v: self._on_pen_fx_num("taper", v),
            "Pinch open pen ends to a point")
        self.pen_grain = fx_spin(
            _PEN["grain"], lambda v: self._on_pen_fx_num("grain", v),
            "Dry specks around the pen line, like pencil grain")
        self.pen_variation = fx_spin(
            _PEN["variation"],
            lambda v: self._on_pen_fx_num("variation", v),
            "Width breathing along the stroke, like hand pressure")
        self.pen_glow = fx_spin(
            _PEN["glow"], lambda v: self._on_pen_fx_num("glow", v),
            "Soft halo under the pen line, like neon or marker bleed")
        self.brush_tip = fx_combo(
            BRUSH_TIPS, _BRUSH["tip"],
            lambda _i: self._on_brush_fx("tip", self.brush_tip),
            "Brush tip: round halo, flat band or angled chisel")
        self.brush_texture = fx_combo(
            BRUSH_TEXTURES, _BRUSH["texture"],
            lambda _i: self._on_brush_fx("texture", self.brush_texture),
            "Brush texture: smooth, grain, splatter, dry bristle or "
            "watercolor with a darkened edge")
        self.brush_scatter = fx_spin(
            _BRUSH["scatter"],
            lambda v: self._on_brush_fx_num("scatter", v),
            "How far grain and splatter spread from the brush path")
        self.brush_grain = fx_spin(
            _BRUSH["grain"], lambda v: self._on_brush_fx_num("grain", v),
            "Specks in and around the brush mark")
        self.brush_bristle = fx_spin(
            _BRUSH["bristle"],
            lambda v: self._on_brush_fx_num("bristle", v),
            "Parallel strands inside the brush mark, like dry brush")
        self.brush_edge = fx_spin(
            _BRUSH["edge"], lambda v: self._on_brush_fx_num("edge", v),
            "Darkened rims at both sides, like watercolor pooling")
        self.brush_taper = fx_spin(
            _BRUSH["taper"], lambda v: self._on_brush_fx_num("taper", v),
            "Pinch open brush ends to a point")

        # ---- Shapes --------------------------------------------------------
        self.shape = QComboBox()
        for value, label in SHAPES:
            self.shape.addItem(label, value)
        self._select_data(self.shape, _SHAPE["kind"])
        self.shape.currentIndexChanged.connect(self._on_shape)
        self.shape.setToolTip(
            "Shape outline uses the Pen colour, width and effects "
            "unless Contour is None; fill uses the controls below")

        self.sides = QSpinBox()
        self.sides.setRange(3, 20)
        self.sides.setValue(int(_SHAPE["sides"]))
        self.sides.valueChanged.connect(self._on_sides)
        self.sides.setToolTip(
            "Polygon sides: 3 triangle, 4 square, 5 pentagon, "
            "6 hexagon; only for the polygon shape")

        self.shape_contour = QComboBox()
        self.shape_contour.addItem("Pen", "pen")
        self.shape_contour.addItem("None", "none")
        self._select_data(self.shape_contour,
                          _SHAPE.get("contour", "pen"))
        self.shape_contour.setToolTip(
            "Contour of a new shape: Pen draws the outline in the "
            "pen colour, width and effects; None draws no outline "
            "at all, only the filled colour zone (Filled is turned "
            "on, since a shape with neither would be invisible)")
        self.shape_contour.currentIndexChanged.connect(
            self._on_shape_contour)

        self.filled = QCheckBox("Filled")
        self.filled.setToolTip(
            "Filled (lines may stay open). With Contour None the "
            "fill is the whole shape, so it stays on")
        self.filled.setChecked(bool(_PEN["fill"]))
        self.filled.toggled.connect(self._on_fill)

        self.fill_colors = QComboBox()
        self._build_colors(self.fill_colors, _PEN["fill_color"], same=True)
        self.fill_colors.currentIndexChanged.connect(self._on_fill_color)
        self.fill_btn = QPushButton()
        self.fill_btn.setFixedWidth(30)
        self.fill_btn.setToolTip("Pick any fill colour...")
        self.fill_btn.clicked.connect(
            lambda _c=False: self._pick_color("fill"))

        self.fill2_colors = QComboBox()
        self._build_colors(self.fill2_colors, _PEN["fill2"], same=True,
                           label="Same as fill")
        self.fill2_colors.currentIndexChanged.connect(self._on_fill2)
        self.fill2_btn = QPushButton()
        self.fill2_btn.setFixedWidth(30)
        self.fill2_btn.setToolTip("The far end of the fill gradient")
        self.fill2_btn.clicked.connect(
            lambda _c=False: self._pick_color("fill2"))

        self.fill_alpha = QSpinBox()
        self.fill_alpha.setRange(5, 100)
        self.fill_alpha.setSuffix(" %")
        self.fill_alpha.setValue(int(round(float(_PEN["fill_alpha"]) * 100)))
        self.fill_alpha.valueChanged.connect(self._on_fill_alpha)

        self.fill_grad = QComboBox()
        for label, value in FILL_GRADIENTS:
            self.fill_grad.addItem(label, value)
        self._select_data(self.fill_grad, _PEN["fill_grad"])
        self.fill_grad.currentIndexChanged.connect(self._on_fill_grad)
        self.fill_grad.setToolTip(
            "Solid uses one colour; Linear and Radial blend into 'Fill 2'")

        self.fill_pattern = QComboBox()
        for label, value in FILL_PATTERNS:
            self.fill_pattern.addItem(label, value)
        self._select_data(self.fill_pattern, _PEN["fill_pattern"])
        self.fill_pattern.currentIndexChanged.connect(self._on_fill_pattern)
        self.fill_pattern.setToolTip(
            "Fill texture for filled shapes and Convert face Fill "
            "alike: lines, crossed lines, dots, stipple, checker, "
            "waves, zigzag, brick or scales over the fill colour "
            "and gradient. Pattern angle turns the texture, so "
            "Lines alone is horizontal, vertical or diagonal and "
            "Crossed lines alone is a grid or a crosshatch")
        self.fill_tone_bar = _GradientTonePad()
        self.fill_tone_bar.set_tone(_PEN["fill_tone"],
                                    _PEN["fill_tone_y"])
        self.fill_tone_bar.valueChanged.connect(self._on_fill_tone)
        self.fill_tone_x = QSpinBox()
        self.fill_tone_x.setRange(5, 95)
        self.fill_tone_x.setSuffix(" %")
        self.fill_tone_x.setValue(int(round(float(_PEN["fill_tone"]) * 100)))
        self.fill_tone_x.setToolTip(
            "Gradient midpoint across the filled area (horizontal scale)")
        self.fill_tone_x.valueChanged.connect(self._on_fill_tone_x)
        self.fill_tone_y = QSpinBox()
        self.fill_tone_y.setRange(5, 95)
        self.fill_tone_y.setSuffix(" %")
        self.fill_tone_y.setValue(
            int(round(float(_PEN["fill_tone_y"]) * 100)))
        self.fill_tone_y.setToolTip(
            "Gradient midpoint down the filled area (vertical scale): "
            "smaller moves the blend up, larger holds the fill colour "
            "longer downwards")
        self.fill_tone_y.valueChanged.connect(self._on_fill_tone_y)
        self.fill_pattern_scale = QSpinBox()
        self.fill_pattern_scale.setRange(25, 300)
        self.fill_pattern_scale.setSuffix(" %")
        self.fill_pattern_scale.setValue(
            int(round(float(_PEN["fill_pattern_scale"]) * 100)))
        self.fill_pattern_scale.setToolTip(
            "Fill pattern texture tile size, for filled shapes and "
            "Convert face Fill alike")
        self.fill_pattern_scale.valueChanged.connect(
            self._on_fill_pattern_scale)
        self.fill_pattern_angle = QSpinBox()
        self.fill_pattern_angle.setRange(-180, 180)
        self.fill_pattern_angle.setSuffix(" deg")
        self.fill_pattern_angle.setValue(
            int(round(float(_PEN["fill_pattern_angle"]))))
        self.fill_pattern_angle.setToolTip(
            "Direction of the fill texture, for filled shapes and "
            "Convert face Fill alike. Lines: 0 horizontal, 90 "
            "vertical, 45 or -45 diagonal. Crossed lines: 0 grid, "
            "45 crosshatch. Every other texture turns with it too")
        self.fill_pattern_angle.valueChanged.connect(
            self._on_fill_pattern_angle)

        # ---- Snapping ------------------------------------------------------
        self.grid = QComboBox()
        for label, value in GRID_CHOICES:
            self.grid.addItem(label, value)
        self._select_data(self.grid, float(_SNAP["grid"]))
        self.grid.currentIndexChanged.connect(self._on_grid)

        self.show_marks = QCheckBox("Show annotations")
        self.show_marks.setChecked(_SHOW["visible"])
        self.show_marks.toggled.connect(self._on_show)

        self.plane_combo = QComboBox()
        self.plane_combo.currentIndexChanged.connect(self._on_plane_changed)
        self.add_plane_btn = QPushButton("New...")
        self.add_plane_btn.clicked.connect(lambda _c=False: self._add_plane())
        self.remove_plane_btn = QPushButton("Delete")
        self.remove_plane_btn.clicked.connect(lambda _c=False: self._remove_plane())
        self.plane_visible = QCheckBox("Show active plane")
        self.plane_visible.toggled.connect(self._on_plane_visible)

        # ---- Selection operations ----------------------------------------
        self.boolean_buttons = []
        for text, operation in (("Union", "union"),
                                ("Subtract", "difference"),
                                ("Intersect", "intersection")):
            button = QPushButton(text)
            tip = ("Subtract higher selected shapes from the lowest one"
                   if operation == "difference"
                   else "Apply to closed shapes selected with Move")
            button.setToolTip(tip)
            button.clicked.connect(
                lambda _c=False, op=operation: self._boolean(op))
            self.boolean_buttons.append(button)

        self.transform_buttons = []
        self.select_btn = QPushButton("Selection")
        self.select_btn.setToolTip(
            "Click a drawing in the tree or fence drawings to select")
        self.select_btn.clicked.connect(
            lambda _c=False: self._take(ScribbleSelectTool))
        self.point_edit_btn = QPushButton("Edit Points")
        self.point_edit_btn.setToolTip(
            "Select one drawing in Layers, window its points, then drag to move them")
        self.point_edit_btn.clicked.connect(
            lambda _c=False: self._take(ScribblePointEditTool))
        self.move_btn = QPushButton("Move")
        self.move_btn.setToolTip("Drag a mark or fence several marks to select them")
        self.move_btn.clicked.connect(lambda _c=False: self._take(ScribbleMoveTool))
        for text, mode in (("Rotate...", "rotate"), ("Scale...", "scale"),
                           ("Mirror H", "mirror_h"), ("Mirror V", "mirror_v")):
            button = QPushButton(text)
            button.setToolTip("Transform the selection in its drawing plane")
            button.clicked.connect(
                lambda _c=False, action=mode: self._transform_selection(action))
            self.transform_buttons.append(button)

        self.zoom_extents_btn = QPushButton("Zoom Extents")
        self.zoom_extents_btn.setToolTip(
            "Frame all visible Croquis annotations")
        self.zoom_extents_btn.clicked.connect(
            lambda _c=False: self._zoom_extents())
        self.zoom_object_btn = QPushButton("Zoom Object")
        self.zoom_object_btn.setToolTip(
            "Frame the selected drawing(s) from Layers")
        self.zoom_object_btn.clicked.connect(
            lambda _c=False: self._zoom_object())
        self.zoom_window_btn = QPushButton("Zoom Window")
        self.zoom_window_btn.setToolTip(
            "Drag a rectangle in the viewport to zoom into it")
        self.zoom_window_btn.clicked.connect(
            lambda _c=False: self._take(ScribbleZoomWindowTool))

        self.state = QLabel()
        self.state.setWordWrap(True)

        # ---- Layers --------------------------------------------------------
        self.layers = _StrokeOrderTree()
        self.layers.setToolTip(
            "Drawings are listed top to bottom. Drag a drawing above or below "
            "another in the same or another layer to change stacking order or "
            "move it between layers. Use Shift "
            "for a selection range, Ctrl to toggle drawings, or press Delete "
            "to remove selected drawings.")
        self.layers.setHeaderHidden(True)
        self.layers.setMinimumHeight(140)
        self.layers.setDragEnabled(True)
        self.layers.setAcceptDrops(True)
        self.layers.setDropIndicatorShown(True)
        self.layers.setDragDropMode(
            QAbstractItemView.DragDropMode.DragDrop)
        self.layers.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.layers.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        self.layers.currentItemChanged.connect(self._on_tree_item)
        self.layers.itemSelectionChanged.connect(
            self._on_tree_selection_changed)
        self.layers.orderChanged.connect(self._on_tree_order_changed)
        self.layers.itemChanged.connect(self._on_layer_item)
        self.delete_strokes_shortcut = QShortcut(
            QKeySequence(Qt.Key.Key_Delete), self.layers)
        self.delete_strokes_shortcut.setContext(
            Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.delete_strokes_shortcut.activated.connect(
            self._delete_selected_strokes)

        self.layer_buttons = []
        for text, slot, tip in (
            ("+", self._add_layer, "New layer above the active one"),
            ("-", self._remove_layer, "Delete the active layer"),
            ("Rename", self._rename_layer, "Rename the active layer"),
            ("Lock", self._lock_layer, "Lock or unlock the active layer"),
        ):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.clicked.connect(lambda _c=False, s=slot: s())
            self.layer_buttons.append(button)
        self.recolor_btn = QPushButton("Recolor...")
        self.recolor_btn.setToolTip(
            "Change the outline and fill colours of selected drawings")
        self.recolor_btn.clicked.connect(
            lambda _c=False: self._recolor_selected())

        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(5, 100)
        self.opacity.setValue(100)
        self.opacity.valueChanged.connect(self._on_opacity)

        # ---- Export --------------------------------------------------------
        self.export_buttons = []
        for text, slot in (("PNG...", self._export_png),
                           ("SVG...", self._export_svg),
                           ("Copy", self._copy)):
            button = QPushButton(text)
            button.clicked.connect(lambda _c=False, s=slot: s())
            self.export_buttons.append(button)

        self.backdrop = QComboBox()
        for label, value in (("Transparent", "transparent"),
                             ("White", "white"),
                             ("Dark", "black"),
                             ("Model + annotations", "view")):
            self.backdrop.addItem(label, value)
        self._select_data(self.backdrop, _EXPORT["background"])
        self.backdrop.currentIndexChanged.connect(self._on_backdrop)

        self.export_scale = QSpinBox()
        self.export_scale.setRange(1, 4)
        self.export_scale.setSuffix("x")
        self.export_scale.setValue(int(round(float(_EXPORT["scale"]))))
        self.export_scale.valueChanged.connect(self._on_export_scale)

        self.erase_all = QPushButton("Erase this layer")
        self.erase_all.clicked.connect(self._erase_all)

        self.count = QLabel()
        self.count.setWordWrap(True)

        self.sheet_note = QLabel()
        self.sheet_note.setWordWrap(True)

        # ---- Compact three-column assembly ---------------------------------
        # Pencil, Pen, Brush, Shapes and Convert face to painting (after
        # Shapes) are separate headed sections. Rows are packed three across with no
        # empty cells:
        # a control that would leave a void spans the remaining columns
        # instead. Labels sit above fields; bare buttons fill their cell
        # height so mixed rows do not leave a gap above the button.
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(3)
        for column in range(3):
            grid.setColumnStretch(column, 1)

        def field(label, *widgets):
            cell = QWidget()
            box = QVBoxLayout(cell)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(1)
            caption = QLabel(label)
            caption.setWordWrap(True)
            box.addWidget(caption)
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(3)
            for widget in widgets:
                widget.setMinimumWidth(0)
                widget.setSizePolicy(QSizePolicy.Policy.Expanding,
                                     QSizePolicy.Policy.Fixed)
                if isinstance(widget, QComboBox):
                    widget.setSizeAdjustPolicy(
                        QComboBox.SizeAdjustPolicy
                        .AdjustToMinimumContentsLengthWithIcon)
                    widget.setMinimumContentsLength(4)
                row.addWidget(widget, 0 if widget.maximumWidth() <= 30 else 1)
            box.addLayout(row)
            return cell

        def bare(widget):
            widget.setMinimumWidth(0)
            widget.setSizePolicy(QSizePolicy.Policy.Expanding,
                                 QSizePolicy.Policy.Expanding)
            return widget

        row = 0

        def place(item, column, span=1):
            grid.addWidget(item, row, column, 1, span)

        def next_row():
            nonlocal row
            row += 1

        def heading(text):
            label = QLabel(text)
            label.setStyleSheet(
                "font-weight: 700; padding: 3px 0 2px 0; "
                "border-bottom: 1px solid palette(mid);")
            place(label, 0, 3)
            next_row()

        def trio(first, second, third):
            place(first, 0)
            place(second, 1)
            place(third, 2)
            next_row()

        # Tools first: pencil before pen, then brush and shapes.
        trio(field("Preset:", self.presets), bare(self.preset_save),
             bare(self.preset_delete))
        trio(bare(self.pencil_btn), bare(self.draw_btn),
             bare(self.brush_btn))
        trio(bare(self.shape_btn), bare(self.erase_btn),
             bare(self.partial_erase))

        place(field("Trace speed:", self.trace_speed), 0)
        place(field("State:", self.state), 1, 2)
        self.state.setSizePolicy(QSizePolicy.Policy.Expanding,
                                 QSizePolicy.Policy.Minimum)
        next_row()

        heading("Pencil")
        place(field("Pencil colour:", self.pencil_colors,
                    self.pencil_pick), 0, 2)
        place(field("Width:", self.pencil_width), 2)
        next_row()
        trio(field("Grade:", self.pencil_grade),
             field("Powder:", self.pencil_powder),
             field("Powder spread:", self.pencil_spread))
        trio(field("Powder size:", self.pencil_powder_size),
             field("Opacity:", self.pencil_opacity),
             field("Pressure:", self.pencil_pressure))
        trio(field("Smudge:", self.pencil_smudge),
             field("Wobble:", self.pencil_wobble),
             field("Taper:", self.pencil_taper))
        place(bare(self.pattern_buttons["pencil"][0]), 0, 2)
        place(bare(self.pattern_buttons["pencil"][1]), 2)
        next_row()

        heading("Pen")
        place(field("Pen colour:", self.colors, self.color_btn), 0, 2)
        place(field("Width:", self.width), 2)
        next_row()
        trio(field("Turbulence:", self.turbulence),
             field("Style:", self.pen_style),
             field("Cap:", self.pen_cap))
        trio(field("Join:", self.pen_join),
             field("Opacity:", self.pen_opacity),
             field("Taper:", self.pen_taper))
        trio(field("Grain:", self.pen_grain),
             field("Variation:", self.pen_variation),
             field("Glow:", self.pen_glow))
        place(bare(self.pattern_buttons["pen"][0]), 0, 2)
        place(bare(self.pattern_buttons["pen"][1]), 2)
        next_row()

        heading("Brush")
        place(field("Brush colour:", self.brush_colors,
                    self.brush_pick), 0, 2)
        place(field("Size:", self.brush_width), 2)
        next_row()
        place(field("Brush 2:", self.brush2_colors, self.brush2_btn), 0, 2)
        place(field("Gradient:", self.brush_grad), 2)
        next_row()
        trio(field("Softness:", self.brush_soft),
             field("Profile:", self.brush_profile),
             field("Jitter:", self.brush_jitter))
        trio(field("Opacity:", self.brush_alpha),
             field("Tip:", self.brush_tip),
             field("Texture:", self.brush_texture))
        trio(field("Scatter:", self.brush_scatter),
             field("Grain:", self.brush_grain),
             field("Bristles:", self.brush_bristle))
        place(field("Edge darkening:", self.brush_edge), 0, 2)
        place(field("Taper:", self.brush_taper), 2)
        next_row()
        place(bare(self.pattern_buttons["brush"][0]), 0, 2)
        place(bare(self.pattern_buttons["brush"][1]), 2)
        next_row()

        heading("Shapes")
        trio(field("Shape:", self.shape),
             field("Polygon sides:", self.sides),
             field("Contour:", self.shape_contour))
        place(bare(self.filled), 0)
        place(field("Fill colour:", self.fill_colors, self.fill_btn), 1, 2)
        next_row()
        place(field("Fill opacity:", self.fill_alpha), 0)
        place(field("Fill gradient:", self.fill_grad), 1, 2)
        next_row()
        place(field("Fill 2:", self.fill2_colors, self.fill2_btn), 0, 3)
        next_row()
        trio(field("Fill pattern:", self.fill_pattern),
             field("Pattern angle:", self.fill_pattern_angle),
             field("Pattern scale:", self.fill_pattern_scale))
        place(field("Gradient tone X/Y (drag):", self.fill_tone_bar), 0, 2)
        tone_side = QWidget()
        tone_side_box = QVBoxLayout(tone_side)
        tone_side_box.setContentsMargins(0, 0, 0, 0)
        tone_side_box.setSpacing(3)
        tone_side_box.addWidget(
            field("Tone X / Y:", self.fill_tone_x, self.fill_tone_y))
        tone_side_box.addWidget(field("Snap:", self.grid))
        place(tone_side, 2)
        next_row()
        place(bare(self.show_marks), 0, 3)
        next_row()
        place(field("Drawing plane:", self.plane_combo,
                    self.add_plane_btn, self.remove_plane_btn), 0, 2)
        place(bare(self.plane_visible), 2)
        next_row()
        place(bare(self.pattern_buttons["shape"][0]), 0, 2)
        place(bare(self.pattern_buttons["shape"][1]), 2)
        next_row()

        # After Shapes, because Fill takes its colour, opacity, gradient
        # and pattern from the Shapes section above.
        heading("Convert face to painting")
        trio(field("Contour with:", self.face_contour_tool),
             bare(self.face_contour_btn),
             field("Fill contour:", self.face_fill_contour))
        trio(field("Texture with:", self.texture_tool),
             field("Direction:", self.texture_angle),
             field("Spacing:", self.texture_spacing))
        place(bare(self.face_fill_btn), 0)
        place(bare(self.face_texture_btn), 1, 2)
        next_row()

        heading("Combine, transform and view")
        trio(bare(self.boolean_buttons[0]), bare(self.boolean_buttons[1]),
             bare(self.boolean_buttons[2]))
        trio(bare(self.select_btn), bare(self.point_edit_btn),
             bare(self.move_btn))
        trio(bare(self.transform_buttons[0]),
             bare(self.transform_buttons[1]),
             bare(self.transform_buttons[2]))
        trio(bare(self.transform_buttons[3]), bare(self.zoom_extents_btn),
             bare(self.zoom_object_btn))
        place(bare(self.zoom_window_btn), 0)
        place(field("Layer opacity:", self.opacity), 1, 2)
        next_row()

        heading("Layers (bottom to top):")
        place(self.layers, 0, 3)
        next_row()
        trio(bare(self.layer_buttons[0]), bare(self.layer_buttons[1]),
             bare(self.layer_buttons[2]))
        trio(bare(self.layer_buttons[3]), bare(self.recolor_btn),
             bare(self.erase_all))

        heading("Export")
        trio(bare(self.export_buttons[0]), bare(self.export_buttons[1]),
             bare(self.export_buttons[2]))
        place(field("Export over:", self.backdrop), 0, 2)
        place(field("PNG scale:", self.export_scale), 2)
        next_row()
        place(self.count, 0, 3)
        self.count.setSizePolicy(QSizePolicy.Policy.Expanding,
                                 QSizePolicy.Policy.Minimum)
        next_row()
        place(self.sheet_note, 0, 3)
        next_row()
        layout.addLayout(grid)
        layout.addStretch(1)

        try:
            self.app.viewport.measurementChanged.connect(
                lambda *_: self._sync_state())
        except Exception:  # noqa: BLE001 -- an older viewport: the timer does
            pass
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._sync_state)
        self._timer.start(600)

        self._rebuild_presets()
        self._sync_swatches()
        self.refresh()

    # ---- Actions -----------------------------------------------------------
    def _take(self, tool_class) -> None:
        """Hand the pen (or the eraser) to the viewport."""
        viewport = self.app.viewport
        try:
            viewport.set_active_tool(tool_class())
            viewport.setFocus()
        except Exception as exc:  # noqa: BLE001 -- said in the panel
            self.state.setText(f"Croquis on model could not take the viewport: "
                               f"{type(exc).__name__}: {exc}")
            return
        self._sync_state()

    def _sync_state(self) -> None:
        """Say which Croquis on model tool is active, as the document actually is."""
        try:
            tool = getattr(self.app.viewport, "active_tool", None)
        except Exception:  # noqa: BLE001 -- a tab closing, a window gone
            return
        kind = type(tool).__name__ if tool is not None else ""
        if kind == "ScribbleSelectTool":
            text = "Selection ready -- click a mark or drag a fence first."
        elif kind == "ScribblePencilTool":
            text = ("Pencil ready - press, drag and release; the graphite "
                    "sheds a little powder along the mark.")
        elif kind == "ScribbleTool":
            text = "Pen ready -- press, drag and release over the model."
        elif kind == "ScribbleBrushTool":
            text = (f"Brush ready -- a soft halo, {int(_BRUSH['width'])} px, "
                    f"{int(round(float(_BRUSH['soft']) * 100))}% soft.")
        elif kind == "ScribbleShapeTool":
            text = f"Shapes ready -- {_SHAPE['kind']}."
        elif kind == "ScribbleEraserTool":
            text = ("Partial eraser ready -- drag to cut a segment."
                    if _ERASER_MODE["partial"]
                    else "Eraser ready -- drag over annotations to remove strokes.")
        elif kind == "ScribbleMoveTool":
            text = ("Move ready -- drag a mark or fence a selection; use the "
                    "Transform and Combine controls for selected marks.")
        elif kind == "ScribblePointEditTool":
            text = ("Edit Points ready -- select one drawing in Layers, drag a "
                    "window over its points, then drag again to move them. "
                    "Shift-drag adds points.")
        elif kind == "ScribbleZoomWindowTool":
            text = "Zoom Window ready -- drag a rectangle in the viewport."
        else:
            text = ("No Croquis on model tool in the hand: press Selection, "
                    "Pencil, Pen, Brush, Shapes, Erase, Move or Zoom Window.")
        if self.state.text() != text:
            self.state.setText(text)
            self.select_btn.setDefault(kind == "ScribbleSelectTool")
            self.pencil_btn.setDefault(kind == "ScribblePencilTool")
            self.draw_btn.setDefault(kind == "ScribbleTool")
            self.brush_btn.setDefault(kind == "ScribbleBrushTool")
            self.shape_btn.setDefault(kind == "ScribbleShapeTool")
            self.erase_btn.setDefault(kind == "ScribbleEraserTool")
            self.move_btn.setDefault(kind == "ScribbleMoveTool")
            self.point_edit_btn.setDefault(kind == "ScribblePointEditTool")
            self.zoom_window_btn.setDefault(kind == "ScribbleZoomWindowTool")

    def _sync_face_contour_tip(self) -> None:
        tool = str(_FACE_CONTOUR["tool"] or "pen")
        self.face_contour_btn.setToolTip(
            "Select model faces first: draw each face contour, holes "
            f"included, as a painting on the active layer, with the {tool} "
            "settings chosen beside it")

    def _on_face_contour_tool(self, _index: int) -> None:
        tool = str(self.face_contour_tool.currentData() or "pen")
        _FACE_CONTOUR["tool"] = (tool if tool in ("pencil", "pen", "brush")
                                 else "pen")
        self._sync_face_contour_tip()

    def _on_face_fill_contour(self, _index: int) -> None:
        tool = str(self.face_fill_contour.currentData() or "none")
        _FACE_CONTOUR["fill_tool"] = (
            tool if tool in ("none", "pencil", "pen", "brush") else "none")

    def _on_texture_tool(self, _index: int) -> None:
        tool = str(self.texture_tool.currentData() or "pen")
        _TEXTURE["tool"] = (tool if tool in ("pencil", "pen", "brush")
                            else "pen")

    def _on_texture_angle(self, value: int) -> None:
        _TEXTURE["angle"] = max(-180.0, min(180.0, float(value)))

    def _on_texture_spacing(self, value: int) -> None:
        _TEXTURE["spacing"] = max(0.01, min(0.50, value / 100.0))

    def _face_to_painting(self, mode: str) -> None:
        viewport = self.app.viewport
        scene = getattr(viewport, "scene", None) or getattr(
            self.app, "scene", None)
        try:
            tool = (_TEXTURE["tool"] if mode == "texture"
                    else _FACE_CONTOUR["tool"])
            count, error = convert_selected_faces(
                self.app, scene, mode, tool,
                fill_contour_tool=_FACE_CONTOUR.get("fill_tool", "none"))
        except Exception as exc:  # noqa: BLE001 - said in the panel
            self.sheet_note.setText(
                f"Could not paint the selected faces: "
                f"{type(exc).__name__}: {exc}")
            return
        if error:
            self.sheet_note.setText(error)
            return
        viewport.update()
        self.refresh()
        if mode == "contour":
            what = f"a contour with the {_FACE_CONTOUR['tool']}"
        elif mode == "texture":
            what = f"a texture with the {_TEXTURE['tool']}"
        elif _FACE_CONTOUR.get("fill_tool", "none") == "none":
            what = "a fill with no contour"
        else:
            what = (f"a fill with a {_FACE_CONTOUR['fill_tool']} "
                    "contour")
        self.sheet_note.setText(
            f"Painted {count} face{'s' if count != 1 else ''} as "
            f"{what} on the active layer.")

    def _zoom_extents(self) -> None:
        try:
            _zoom_extents(self.app, self.app.viewport)
        except Exception as exc:  # noqa: BLE001 -- surfaced in the viewport
            _fail(self.app.viewport, exc)

    def _zoom_object(self) -> None:
        _zoom_object_action(self.app)

    def _recolor_selected(self) -> None:
        viewport = self.app.viewport
        scene = getattr(viewport, "scene", None)
        if (scene is None or _SELECTION["scene"] != id(scene)
                or not _SELECTION["ids"]):
            self.sheet_note.setText("Select one or more drawings to recolor.")
            return
        doc = document(self.app, scene)
        selected = []
        for layer in doc["layers"]:
            for stroke in layer["strokes"]:
                if stroke["id"] in _SELECTION["ids"]:
                    selected.append((layer, stroke))
        if not selected:
            self.sheet_note.setText("The selected drawings no longer exist.")
            return
        if any(layer["locked"] for layer, _stroke in selected):
            self.sheet_note.setText("Unlock the selected layer(s) before recoloring.")
            return
        color = QColorDialog.getColor(
            QColor(_PEN["color"]), self, "Croquis on model -- recolor")
        if not color.isValid():
            return
        replacement = color.name()
        for _layer, stroke in selected:
            if str(stroke.get("c") or "").strip().lower() != "none":
                stroke["c"] = replacement
            stroke["fc"] = replacement
            stroke["fc2"] = replacement
            if stroke.get("c2"):
                stroke["c2"] = replacement
        try:
            _store(self.app, doc)
        except Exception as exc:  # noqa: BLE001 -- reported in the panel
            self.sheet_note.setText(
                f"Could not recolor the selected drawings: "
                f"{type(exc).__name__}: {exc}")
            return
        viewport.update()
        self.sheet_note.setText(
            f"Recolored {len(selected)} drawing"
            f"{'s' if len(selected) != 1 else ''}.")

    def _erase_all(self) -> None:
        doc = document(self.app)
        layer = active_layer(doc)
        if not layer["strokes"]:
            return
        answer = QMessageBox.question(
            self, "Croquis on model",
            f"Erase every annotation of '{layer['name']}'?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        layer["strokes"] = []
        _store(self.app, doc)
        self.refresh()

    def _active_move_tool(self):
        tool = getattr(self.app.viewport, "active_tool", None)
        return tool if isinstance(tool, ScribbleMoveTool) else None

    def _boolean(self, operation: str) -> None:
        tool = self._active_move_tool()
        if tool is None:
            self.sheet_note.setText("Select shapes with Move before combining them.")
            return
        doc = document(self.app)
        layer = active_layer(doc)
        if layer["locked"] or not layer["visible"]:
            self.sheet_note.setText("The active layer is hidden or locked.")
            return
        selected = [st for st in _visible_strokes(layer)
                    if st["id"] in tool._sel]
        result, error = _boolean_combine(selected, operation)
        if error:
            self.sheet_note.setText(error)
            return
        ids = {st["id"] for st in selected}
        layer["strokes"] = [st for st in layer["strokes"]
                            if st["id"] not in ids]
        result.pop("name", None)
        _name_stroke(layer, result)
        layer["strokes"].append(result)
        tool._sel = {result["id"]}
        _store(self.app, doc)
        self.app.viewport.update()
        self.refresh()
        self.sheet_note.setText(
            f"{operation.title()} created one compound shape.")

    def _transform_selection(self, mode: str) -> None:
        tool = self._active_move_tool()
        if tool is None:
            self.sheet_note.setText("Choose Move and select marks first.")
            return
        value = 1.0
        if mode == "rotate":
            value, ok = QInputDialog.getDouble(
                self, "Croquis on model", "Rotation angle (degrees):",
                45.0, -3600.0, 3600.0, 1)
            if not ok:
                return
        elif mode == "scale":
            value, ok = QInputDialog.getDouble(
                self, "Croquis on model", "Scale factor:",
                1.5, 0.01, 100.0, 2)
            if not ok:
                return
        moved, error = tool.transform_selection(mode, value)
        if error:
            self.sheet_note.setText(error)
            return
        self.refresh()
        self.sheet_note.setText(f"Transformed {moved} selected mark(s).")

    def _rebuild_planes(self) -> None:
        doc = self._doc()
        active_id = (_DRAWING_PLANE.get("id")
                     if _DRAWING_PLANE.get("scene") == id(self.app.scene)
                     else None)
        self._loading = True
        try:
            self.plane_combo.blockSignals(True)
            self.plane_combo.clear()
            self.plane_combo.addItem("Automatic (camera-facing)", "")
            for plane in doc["planes"]:
                self.plane_combo.addItem(plane["name"], plane["id"])
            index = self.plane_combo.findData(active_id or "")
            self.plane_combo.setCurrentIndex(max(0, index))
            active = next((plane for plane in doc["planes"]
                           if plane["id"] == active_id), None)
            self.plane_visible.setChecked(bool(active and active["visible"]))
            self.plane_visible.setEnabled(active is not None)
            self.remove_plane_btn.setEnabled(active is not None)
        finally:
            self.plane_combo.blockSignals(False)
            self._loading = False

    def _on_plane_changed(self, _index: int) -> None:
        if self._loading:
            return
        plane_id = str(self.plane_combo.currentData() or "")
        _DRAWING_PLANE.update(scene=id(self.app.scene), id=plane_id or None)
        plane = next((item for item in document(self.app)["planes"]
                      if item["id"] == plane_id), None)
        self._loading = True
        try:
            self.plane_visible.setEnabled(plane is not None)
            self.plane_visible.setChecked(bool(plane and plane["visible"]))
            self.remove_plane_btn.setEnabled(plane is not None)
        finally:
            self._loading = False
        self.app.viewport.update()

    def _on_plane_visible(self, visible: bool) -> None:
        if self._loading:
            return
        plane = active_drawing_plane(self.app, self.app.scene)
        if plane is None:
            return
        plane["visible"] = bool(visible)
        _store(self.app, document(self.app))
        self.app.viewport.update()

    def _add_plane(self) -> None:
        dialog = DrawingPlaneDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        origin, normal, size = dialog.plane_values()
        doc = self._doc()
        plane = {"id": uuid.uuid4().hex[:8],
                 "name": f"Plane {len(doc['planes']) + 1}",
                 "origin": origin, "normal": normal, "size": size,
                 "visible": True}
        doc["planes"].append(plane)
        _DRAWING_PLANE.update(scene=id(self.app.scene), id=plane["id"])
        _store(self.app, doc)
        self.refresh()

    def _remove_plane(self) -> None:
        plane = active_drawing_plane(self.app, self.app.scene)
        if plane is None:
            return
        doc = self._doc()
        doc["planes"] = [item for item in doc["planes"]
                         if item["id"] != plane["id"]]
        _DRAWING_PLANE.update(scene=id(self.app.scene), id=None)
        _store(self.app, doc)
        self.refresh()

    # ---- Layer actions -----------------------------------------------------
    def _doc(self):
        return document(self.app)

    def _add_layer(self) -> None:
        doc = self._doc()
        layer = new_layer(f"Layer {len(doc['layers']) + 1}")
        try:
            index = [l["id"] for l in doc["layers"]].index(_ACTIVE["id"])
        except ValueError:
            index = len(doc["layers"]) - 1
        doc["layers"].insert(index + 1, layer)
        _ACTIVE["id"] = layer["id"]
        _store(self.app, doc)
        self.refresh()

    def _remove_layer(self) -> None:
        doc = self._doc()
        layer = active_layer(doc)
        if len(doc["layers"]) <= 1:
            QMessageBox.information(self, "Croquis on model",
                                    "A drawing always keeps one layer.")
            return
        answer = QMessageBox.question(
            self, "Croquis on model",
            f"Delete '{layer['name']}' and its "
            f"{len(layer['strokes'])} strokes?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        doc["layers"] = [l for l in doc["layers"] if l["id"] != layer["id"]]
        _ACTIVE["id"] = doc["layers"][0]["id"]
        _store(self.app, doc)
        self.refresh()

    def _move_layer(self, step: int) -> None:
        doc = self._doc()
        ids = [l["id"] for l in doc["layers"]]
        try:
            index = ids.index(_ACTIVE["id"])
        except ValueError:
            return
        target = index + step
        if not (0 <= target < len(doc["layers"])):
            return
        doc["layers"][index], doc["layers"][target] = (
            doc["layers"][target], doc["layers"][index])
        _store(self.app, doc)
        self.refresh()

    def _rename_layer(self) -> None:
        doc = self._doc()
        layer = active_layer(doc)
        name, ok = QInputDialog.getText(self, "Croquis on model", "Layer name:",
                                        text=layer["name"])
        if not ok or not name.strip():
            return
        layer["name"] = name.strip()[:60]
        _store(self.app, doc)
        self.refresh()

    def _lock_layer(self) -> None:
        doc = self._doc()
        layer = active_layer(doc)
        layer["locked"] = not layer["locked"]
        _store(self.app, doc)
        self.refresh()

    def _on_tree_item(self, item, _previous) -> None:
        if self._loading or item is None:
            return
        item_type = item.data(0, Qt.ItemDataRole.UserRole)
        if item_type == "layer":
            _POINT_SELECTION.update(scene=None, stroke=None, indices=set())
            _ACTIVE["id"] = item.data(0, Qt.ItemDataRole.UserRole + 1)
            self._sync_opacity()
        elif item_type == "stroke":
            layer_id = item.data(0, Qt.ItemDataRole.UserRole + 2)
            _ACTIVE["id"] = layer_id
            self._sync_opacity()
            if not isinstance(getattr(self.app.viewport, "active_tool", None),
                              ScribbleMoveTool):
                self._take(ScribbleSelectTool)
        else:
            return
        self.app.viewport.update()

    def _on_tree_selection_changed(self) -> None:
        if self._loading:
            return
        selected_ids = {
            item.data(0, Qt.ItemDataRole.UserRole + 1)
            for item in self.layers.selectedItems()
            if item.data(0, Qt.ItemDataRole.UserRole) == "stroke"
        }
        current = self.layers.currentItem()
        current_is_stroke = (
            current is not None
            and current.data(0, Qt.ItemDataRole.UserRole) == "stroke")
        if not selected_ids and not current_is_stroke:
            return
        scene = getattr(self.app, "scene", None)
        _SELECTION.update(scene=id(scene) if scene is not None else None,
                          ids=selected_ids)
        _POINT_SELECTION.update(scene=None, stroke=None, indices=set())
        if selected_ids and not isinstance(
                getattr(self.app.viewport, "active_tool", None),
                ScribbleMoveTool):
            self._take(ScribbleSelectTool)
        self.app.viewport.update()

    def _on_tree_order_changed(self) -> None:
        doc = self._doc()
        layer_by_id = {layer["id"]: layer for layer in doc["layers"]}
        strokes_by_id = {stroke["id"]: stroke
                         for layer in doc["layers"]
                         for stroke in layer["strokes"]}

        tree_layers = {}
        for index in range(self.layers.topLevelItemCount()):
            item = self.layers.topLevelItem(index)
            if (item is None
                    or item.data(0, Qt.ItemDataRole.UserRole) != "layer"):
                return
            layer_id = item.data(0, Qt.ItemDataRole.UserRole + 1)
            if layer_id not in layer_by_id:
                return
            tree_layers[layer_id] = [
                item.child(i).data(0, Qt.ItemDataRole.UserRole + 1)
                for i in range(item.childCount())
                if (item.child(i) is not None
                    and item.child(i).data(0, Qt.ItemDataRole.UserRole)
                    == "stroke")
            ]

        if set(tree_layers.keys()) != set(layer_by_id.keys()):
            return
        all_tree_ids = set()
        for ids in tree_layers.values():
            all_tree_ids.update(ids)
        if all_tree_ids != set(strokes_by_id):
            return

        changed = False
        new_layer_order = [layer_by_id[lid] for lid in tree_layers]
        if ([layer["id"] for layer in new_layer_order]
                != [layer["id"] for layer in doc["layers"]]):
            doc["layers"] = new_layer_order
            changed = True

        for layer in doc["layers"]:
            lid = layer["id"]
            new_strokes = [strokes_by_id[sid] for sid in
                           reversed(tree_layers[lid])
                           if sid in strokes_by_id]
            if [s["id"] for s in new_strokes] != [s["id"]
                                                  for s in layer["strokes"]]:
                layer["strokes"] = new_strokes
                changed = True
        if changed:
            _store(self.app, doc)
            self.app.viewport.update()

    def _on_layer_item(self, item) -> None:
        if self._loading:
            return
        item_type = item.data(0, Qt.ItemDataRole.UserRole)
        if item_type == "layer":
            layer_id = item.data(0, Qt.ItemDataRole.UserRole + 1)
        elif item_type == "stroke":
            layer_id = item.data(0, Qt.ItemDataRole.UserRole + 2)
        else:
            return
        doc = self._doc()
        for lay in doc["layers"]:
            if lay["id"] == layer_id:
                visible = (item.checkState(0)
                           == Qt.CheckState.Checked)
                if item_type == "layer":
                    if lay["visible"] == visible:
                        break
                    lay["visible"] = visible
                else:
                    stroke_id = item.data(0, Qt.ItemDataRole.UserRole + 1)
                    stroke = next((st for st in lay["strokes"]
                                   if st["id"] == stroke_id), None)
                    if stroke is None or stroke.get("visible", True) == visible:
                        break
                    stroke["visible"] = visible
                _store(self.app, doc)
                self.app.viewport.update()
                break

    def _delete_selected_strokes(self) -> None:
        targets = {}
        for item in self.layers.selectedItems():
            if item.data(0, Qt.ItemDataRole.UserRole) != "stroke":
                continue
            layer_id = item.data(0, Qt.ItemDataRole.UserRole + 2)
            stroke_id = item.data(0, Qt.ItemDataRole.UserRole + 1)
            targets.setdefault(layer_id, set()).add(stroke_id)
        if not targets:
            return

        doc = self._doc()
        deleted = set()
        removed = 0
        for layer in doc["layers"]:
            stroke_ids = targets.get(layer["id"])
            if not stroke_ids:
                continue
            original = len(layer["strokes"])
            layer["strokes"] = [stroke for stroke in layer["strokes"]
                                if stroke["id"] not in stroke_ids]
            removed += original - len(layer["strokes"])
            deleted.update(stroke_ids)
        if not removed:
            return

        scene = getattr(self.app, "scene", None)
        if scene is not None and _SELECTION["scene"] == id(scene):
            _SELECTION["ids"].difference_update(deleted)
        if _POINT_SELECTION["stroke"] in deleted:
            _POINT_SELECTION.update(scene=None, stroke=None, indices=set())
        _store(self.app, doc)
        self.app.viewport.update()
        self.sheet_note.setText(
            f"Deleted {removed} drawing{'s' if removed != 1 else ''}. "
            "Press Ctrl+Z to undo.")

    def _on_opacity(self, value: int) -> None:
        if self._loading:
            return
        doc = self._doc()
        active_layer(doc)["opacity"] = max(0.05, value / 100.0)
        _store(self.app, doc)
        self.app.viewport.update()

    def _sync_opacity(self) -> None:
        layer = active_layer(self._doc())
        self._loading = True
        try:
            self.opacity.setValue(int(round(float(layer["opacity"]) * 100)))
        finally:
            self._loading = False

    # ---- Export ------------------------------------------------------------
    def _export_png(self) -> None:
        path = export_png(self.app, self)
        if path:
            self.sheet_note.setText(f"Saved {path}")

    def _export_svg(self) -> None:
        path = export_svg(self.app, self)
        if path:
            self.sheet_note.setText(f"Saved {path}")

    def _copy(self) -> None:
        self.sheet_note.setText("Copied to the clipboard."
                                if copy_to_clipboard(self.app)
                                else "Nothing to copy.")

    # ---- Instrument patterns ----------------------------------------------
    def _export_pattern(self, kind: str) -> None:
        label = PATTERN_LABELS.get(kind, kind)
        path, _f = QFileDialog.getSaveFileName(
            self, f"Export {label} pattern",
            os.path.join(os.path.expanduser("~"),
                         f"croquis-{kind}-pattern.json"),
            "Croquis pattern (*.json);;All files (*)")
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        error = export_pattern(kind, path)
        self.sheet_note.setText(
            f"Could not export the {label} pattern: {error}" if error
            else f"Saved the {label} pattern to {path}")

    def _import_pattern(self, kind: str) -> None:
        label = PATTERN_LABELS.get(kind, kind)
        path, _f = QFileDialog.getOpenFileName(
            self, f"Import {label} pattern",
            os.path.expanduser("~"),
            "Croquis pattern (*.json);;All files (*)")
        if not path:
            return
        got, error = import_pattern(path, expected_kind=kind)
        if error:
            self.sheet_note.setText(
                f"Could not import the {label} pattern: {error}")
            return
        self._sync_controls()
        self.sheet_note.setText(
            f"Imported the {PATTERN_LABELS.get(got, got)} pattern from "
            f"{path}; it applies to new marks.")

    # ---- Settings ----------------------------------------------------------
    @staticmethod
    def _select_data(combo, value) -> None:
        index = combo.findData(value)
        combo.setCurrentIndex(index if index >= 0 else 0)

    def _build_colors(self, combo, value: str, same: bool,
                      label: str = "Same as stroke",
                      allow_none: bool = False) -> None:
        """Fill a colour list from the palette, plus optional None/Custom."""
        combo.blockSignals(True)
        try:
            combo.clear()
            if same:
                combo.addItem(label, "")
            if allow_none:
                combo.addItem("None", "none")
            for label, hex_value in PALETTE:
                combo.addItem(label, hex_value)
                combo.setItemData(combo.count() - 1, QColor(hex_value),
                                  Qt.ItemDataRole.DecorationRole)
            index = combo.findData(value)
            if index < 0:
                combo.addItem("Custom", value)
                combo.setItemData(combo.count() - 1, QColor(value),
                                  Qt.ItemDataRole.DecorationRole)
                index = combo.count() - 1
            combo.setCurrentIndex(index)
        finally:
            combo.blockSignals(False)

    def _set_combo_color(self, combo, value: str) -> None:
        """Show ``value`` in ``combo``, adding it as 'Custom' when new."""
        combo.blockSignals(True)
        try:
            index = combo.findData(value)
            if index < 0:
                combo.addItem("Custom", value)
                combo.setItemData(combo.count() - 1, QColor(value),
                                  Qt.ItemDataRole.DecorationRole)
                index = combo.count() - 1
            combo.setCurrentIndex(index)
        finally:
            combo.blockSignals(False)

    def _sync_swatches(self) -> None:
        self.pencil_pick.setIcon(_swatch(_PENCIL["color"]))
        self.color_btn.setIcon(_swatch(_PEN["color"]))
        self.fill_btn.setIcon(_swatch(_PEN["fill_color"] or _PEN["color"]))
        self.fill2_btn.setIcon(_swatch(_PEN["fill2"] or _PEN["fill_color"]
                                       or _PEN["color"]))
        self.brush_pick.setIcon(_swatch(_BRUSH["color"]))
        self.brush2_btn.setIcon(_swatch(_BRUSH["color2"] or _BRUSH["color"]))
        self.fill_tone_bar.set_colors(
            _PEN["fill_color"] or _PEN["color"],
            _PEN["fill2"] or _PEN["fill_color"] or _PEN["color"])

    def _pick_color(self, which: str) -> None:
        """The full colour dialog, for the colours the palette lacks."""
        if which == "pencil":
            current, combo = QColor(_PENCIL["color"]), self.pencil_colors
        elif which == "pen":
            current, combo = QColor(_PEN["color"]), self.colors
        elif which == "fill":
            current = QColor(_PEN["fill_color"] or _PEN["color"])
            combo = self.fill_colors
        elif which == "fill2":
            current = QColor(_PEN["fill2"] or _PEN["fill_color"]
                             or _PEN["color"])
            combo = self.fill2_colors
        elif which == "brush":
            current, combo = QColor(_BRUSH["color"]), self.brush_colors
        else:
            current = QColor(_BRUSH["color2"] or _BRUSH["color"])
            combo = self.brush2_colors
        if not current.isValid():
            current = QColor(PALETTE[0][1])
        got = QColorDialog.getColor(current, self, "Croquis on model -- colour")
        if not got.isValid():
            return
        if which == "pencil":
            _PENCIL["color"] = got.name()
        elif which == "pen":
            _PEN["color"] = got.name()
        elif which == "fill":
            _PEN["fill_color"] = got.name()
        elif which == "fill2":
            _PEN["fill2"] = got.name()
        elif which == "brush":
            _BRUSH["color"] = got.name()
        else:
            _BRUSH["color2"] = got.name()
        self._set_combo_color(combo, got.name())
        self._sync_swatches()

    def _on_fill2(self, _index: int) -> None:
        _PEN["fill2"] = str(self.fill2_colors.currentData() or "")
        self._sync_swatches()

    def _on_fill_grad(self, _index: int) -> None:
        value = str(self.fill_grad.currentData() or "solid")
        _PEN["fill_grad"] = (value if value in FILL_GRADIENT_NAMES
                             else "solid")

    def _on_fill_pattern(self, _index: int) -> None:
        value = str(self.fill_pattern.currentData() or "solid")
        _PEN["fill_pattern"] = (value if value in FILL_PATTERN_NAMES
                                else "solid")

    def _on_fill_tone(self, value_x: float, value_y: float) -> None:
        _PEN["fill_tone"] = max(0.05, min(0.95, float(value_x)))
        _PEN["fill_tone_y"] = max(0.05, min(0.95, float(value_y)))
        for spin, value in ((self.fill_tone_x, _PEN["fill_tone"]),
                            (self.fill_tone_y, _PEN["fill_tone_y"])):
            spin.blockSignals(True)
            spin.setValue(int(round(value * 100)))
            spin.blockSignals(False)

    def _on_fill_tone_x(self, value: int) -> None:
        _PEN["fill_tone"] = max(0.05, min(0.95, value / 100.0))
        self.fill_tone_bar.set_tone(_PEN["fill_tone"],
                                    _PEN["fill_tone_y"])

    def _on_fill_tone_y(self, value: int) -> None:
        _PEN["fill_tone_y"] = max(0.05, min(0.95, value / 100.0))
        self.fill_tone_bar.set_tone(_PEN["fill_tone"],
                                    _PEN["fill_tone_y"])

    def _on_fill_pattern_scale(self, value: int) -> None:
        _PEN["fill_pattern_scale"] = max(0.25, min(3.0, value / 100.0))

    def _on_fill_pattern_angle(self, value: int) -> None:
        _PEN["fill_pattern_angle"] = _fill_pattern_angle(value)

    def _on_brush2(self, _index: int) -> None:
        _BRUSH["color2"] = str(self.brush2_colors.currentData() or "")
        self._sync_swatches()

    def _on_brush_grad(self, _index: int) -> None:
        value = str(self.brush_grad.currentData() or "off")
        _BRUSH["grad"] = value if value in BRUSH_GRADIENT_NAMES else "off"

    def _on_brush_color(self, _index: int) -> None:
        _BRUSH["color"] = str(self.brush_colors.currentData()
                               or _BRUSH["color"])
        self._sync_swatches()

    def _on_brush_width(self, value: int) -> None:
        _BRUSH["width"] = float(value)

    def _on_brush_soft(self, value: int) -> None:
        _BRUSH["soft"] = max(0.0, min(1.0, value / 100.0))

    def _on_brush_alpha(self, value: int) -> None:
        _BRUSH["alpha"] = max(0.05, min(1.0, value / 100.0))

    def _on_brush_profile(self, _index: int) -> None:
        value = str(self.brush_profile.currentData() or "even")
        _BRUSH["profile"] = value if value in PROFILE_NAMES else "even"

    def _on_brush_jitter(self, value: int) -> None:
        _BRUSH["jitter"] = max(0.0, min(1.0, value / 100.0))

    def _on_pencil_color(self, _index: int) -> None:
        _PENCIL["color"] = str(self.pencil_colors.currentData()
                               or _PENCIL["color"])
        self._sync_swatches()

    def _on_pencil_grade(self, _index: int) -> None:
        try:
            _PENCIL["hardness"] = max(
                0.0, min(1.0, float(self.pencil_grade.currentData())))
        except (TypeError, ValueError):
            pass

    def _on_pencil_num(self, key, value: int) -> None:
        low = 0.05 if key == "opacity" else 0.0
        _PENCIL[key] = max(low, min(1.0, value / 100.0))

    def _on_pen_fx(self, key, combo) -> None:
        _PEN[key] = str(combo.currentData() or _PEN[key])

    def _on_pen_fx_num(self, key, value: int) -> None:
        low = 0.05 if key == "opacity" else 0.0
        _PEN[key] = max(low, min(1.0, value / 100.0))

    def _on_brush_fx(self, key, combo) -> None:
        _BRUSH[key] = str(combo.currentData() or _BRUSH[key])

    def _on_brush_fx_num(self, key, value: int) -> None:
        _BRUSH[key] = max(0.0, min(1.0, value / 100.0))

    def _on_color(self, _index: int) -> None:
        _PEN["color"] = str(self.colors.currentData() or _PEN["color"])
        self._sync_swatches()

    def _on_fill_color(self, _index: int) -> None:
        _PEN["fill_color"] = str(self.fill_colors.currentData() or "")
        self._sync_swatches()

    def _on_fill_alpha(self, value: int) -> None:
        _PEN["fill_alpha"] = max(0.05, min(1.0, value / 100.0))

    # ---- Presets -----------------------------------------------------------
    def _rebuild_presets(self) -> None:
        self.presets.blockSignals(True)
        try:
            self.presets.clear()
            self.presets.addItem("-- no preset --", "")
            for preset in presets():
                self.presets.addItem(preset["name"], preset["name"])
                self.presets.setItemData(self.presets.count() - 1,
                                         QColor(preset["color"]),
                                         Qt.ItemDataRole.DecorationRole)
            self.presets.setCurrentIndex(0)
        finally:
            self.presets.blockSignals(False)
        self.preset_delete.setEnabled(False)

    def _on_preset(self, _index: int) -> None:
        name = str(self.presets.currentData() or "")
        found = next((p for p in presets() if p["name"] == name), None)
        self.preset_delete.setEnabled(found is not None)
        if found is None:
            return
        apply_preset(found)
        self._sync_controls()

    def _save_preset(self) -> None:
        name, ok = QInputDialog.getText(self, "Croquis on model", "Preset name:")
        if not ok or not str(name).strip():
            return
        name = str(name).strip()[:60]
        items = list(presets())
        new = current_preset(name)
        for index, preset in enumerate(items):
            if preset["name"] == name:
                items[index] = new       # saving over a name replaces it
                break
        else:
            items.append(new)
        error = save_presets(items)
        if error:
            self.sheet_note.setText(f"Presets: could not save -- {error}")
            return
        self._rebuild_presets()
        self._select_data(self.presets, name)
        self.preset_delete.setEnabled(True)

    def _delete_preset(self) -> None:
        name = str(self.presets.currentData() or "")
        if not name:
            return
        items = [p for p in presets() if p["name"] != name]
        error = save_presets(items)
        if error:
            self.sheet_note.setText(f"Presets: could not save -- {error}")
        self._rebuild_presets()

    def _sync_controls(self) -> None:
        """Show every instrument's settings (preset or pattern import)."""
        self._set_combo_color(self.colors, _PEN["color"])
        self._set_combo_color(self.fill_colors, _PEN["fill_color"])
        self._set_combo_color(self.fill2_colors, _PEN["fill2"])
        self._select_data(self.fill_grad, _PEN["fill_grad"])
        self._select_data(self.fill_pattern, _PEN["fill_pattern"])
        self.fill_tone_bar.set_tone(_PEN["fill_tone"],
                                    _PEN["fill_tone_y"])
        self.fill_tone_x.setValue(int(round(float(_PEN["fill_tone"]) * 100)))
        self.fill_tone_y.setValue(
            int(round(float(_PEN["fill_tone_y"]) * 100)))
        self.fill_pattern_scale.setValue(
            int(round(float(_PEN["fill_pattern_scale"]) * 100)))
        self.fill_pattern_angle.setValue(
            int(round(float(_PEN["fill_pattern_angle"]))))
        self.width.setValue(int(round(float(_PEN["width"]))))
        self.turbulence.setValue(int(round(float(_PEN["turbulence"]) * 100)))
        if str(_SHAPE.get("contour") or "pen") == "none":
            _PEN["fill"] = True
        self.filled.setChecked(bool(_PEN["fill"]))
        self.fill_alpha.setValue(int(round(float(_PEN["fill_alpha"]) * 100)))
        self._select_data(self.pen_style, _PEN["style"])
        self._select_data(self.pen_cap, _PEN["cap"])
        self._select_data(self.pen_join, _PEN["join"])
        self.pen_opacity.setValue(int(round(float(_PEN["opacity"]) * 100)))
        self.pen_taper.setValue(int(round(float(_PEN["taper"]) * 100)))
        self.pen_grain.setValue(int(round(float(_PEN["grain"]) * 100)))
        self.pen_variation.setValue(
            int(round(float(_PEN["variation"]) * 100)))
        self.pen_glow.setValue(int(round(float(_PEN["glow"]) * 100)))
        # Pencil, Brush and Shapes too, so an imported pattern shows.
        self._set_combo_color(self.pencil_colors, _PENCIL["color"])
        self.pencil_width.setValue(int(round(float(_PENCIL["width"]))))
        _PENCIL["hardness"] = _nearest_pencil_grade(_PENCIL["hardness"])
        self._select_data(self.pencil_grade, float(_PENCIL["hardness"]))
        for spin, key in ((self.pencil_powder, "powder"),
                          (self.pencil_spread, "spread"),
                          (self.pencil_powder_size, "powder_size"),
                          (self.pencil_opacity, "opacity"),
                          (self.pencil_pressure, "pressure"),
                          (self.pencil_smudge, "smudge"),
                          (self.pencil_wobble, "wobble"),
                          (self.pencil_taper, "taper")):
            spin.setValue(int(round(float(_PENCIL[key]) * 100)))
        self._set_combo_color(self.brush_colors, _BRUSH["color"])
        self._set_combo_color(self.brush2_colors, _BRUSH["color2"])
        self._select_data(self.brush_grad, _BRUSH["grad"])
        self.brush_width.setValue(int(round(float(_BRUSH["width"]))))
        self.brush_soft.setValue(int(round(float(_BRUSH["soft"]) * 100)))
        self._select_data(self.brush_profile, _BRUSH["profile"])
        self.brush_jitter.setValue(
            int(round(float(_BRUSH["jitter"]) * 100)))
        self.brush_alpha.setValue(int(round(float(_BRUSH["alpha"]) * 100)))
        self._select_data(self.brush_tip, _BRUSH["tip"])
        self._select_data(self.brush_texture, _BRUSH["texture"])
        for spin, key in ((self.brush_scatter, "scatter"),
                          (self.brush_grain, "grain"),
                          (self.brush_bristle, "bristle"),
                          (self.brush_edge, "edge"),
                          (self.brush_taper, "taper")):
            spin.setValue(int(round(float(_BRUSH[key]) * 100)))
        self._select_data(self.shape, _SHAPE["kind"])
        self.sides.setValue(int(_SHAPE["sides"]))
        self._select_data(self.shape_contour,
                          _SHAPE.get("contour", "pen"))
        self._sync_swatches()

    def _on_width(self, value: int) -> None:
        _PEN["width"] = float(value)

    def _on_turbulence(self, value: int) -> None:
        _PEN["turbulence"] = max(0.0, min(1.0, value / 100.0))

    def _on_trace_speed(self, value: int) -> None:
        _TRACE["speed"] = max(0, min(100, int(value)))

    def _on_shape(self, _index: int) -> None:
        _SHAPE["kind"] = str(self.shape.currentData() or "line")
        self._sync_state()

    def _on_sides(self, value: int) -> None:
        _SHAPE["sides"] = int(value)

    def _on_shape_contour(self, _index: int) -> None:
        value = str(self.shape_contour.currentData() or "pen")
        _SHAPE["contour"] = value if value in ("pen", "none") else "pen"
        if _SHAPE["contour"] == "none" and not _PEN["fill"]:
            # No outline and no fill would be an invisible shape.
            _PEN["fill"] = True
            self.filled.setChecked(True)

    def _on_fill(self, on: bool) -> None:
        if not on and str(_SHAPE.get("contour") or "pen") == "none":
            # Turning the fill off brings the pen contour back, so
            # the next shape is never invisible.
            _SHAPE["contour"] = "pen"
            self._select_data(self.shape_contour, "pen")
        _PEN["fill"] = bool(on)

    def _on_grid(self, _index: int) -> None:
        _SNAP["grid"] = float(self.grid.currentData() or 0.0)

    def _on_backdrop(self, _index: int) -> None:
        _EXPORT["background"] = str(self.backdrop.currentData()
                                    or "transparent")

    def _on_export_scale(self, value: int) -> None:
        _EXPORT["scale"] = float(value)

    def _on_show(self, on: bool) -> None:
        _SHOW["visible"] = bool(on)
        self.app.viewport.update()

    def schedule_refresh(self) -> None:
        if self._refresh_pending:
            return
        self._refresh_pending = True
        QTimer.singleShot(0, self._finish_scheduled_refresh)

    def _finish_scheduled_refresh(self) -> None:
        self._refresh_pending = False
        self.refresh()

    # ---- Refresh -----------------------------------------------------------
    def _rebuild_layers(self) -> None:
        doc = self._doc()
        layer = active_layer(doc)
        scene = getattr(self.app, "scene", None)
        selected_ids = (_SELECTION["ids"]
                        if scene is not None and _SELECTION["scene"] == id(scene)
                        else set())
        selected_item = None
        self._loading = True
        try:
            self.layers.clear()
            for lay in doc["layers"]:
                name = lay["name"]
                if lay["locked"]:
                    name += "  (locked)"
                item = QTreeWidgetItem([name])
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable
                              | Qt.ItemFlag.ItemIsDropEnabled
                              | Qt.ItemFlag.ItemIsDragEnabled)
                item.setData(0, Qt.ItemDataRole.UserRole, "layer")
                item.setData(0, Qt.ItemDataRole.UserRole + 1, lay["id"])
                item.setCheckState(0, Qt.CheckState.Checked if lay["visible"]
                                   else Qt.CheckState.Unchecked)
                self.layers.addTopLevelItem(item)
                for stroke in reversed(lay["strokes"]):
                    child = QTreeWidgetItem([stroke["name"]])
                    child.setFlags(
                        child.flags() | Qt.ItemFlag.ItemIsUserCheckable
                        | Qt.ItemFlag.ItemIsDropEnabled
                        | Qt.ItemFlag.ItemIsDragEnabled)
                    child.setData(0, Qt.ItemDataRole.UserRole, "stroke")
                    child.setData(0, Qt.ItemDataRole.UserRole + 1,
                                  stroke["id"])
                    child.setData(0, Qt.ItemDataRole.UserRole + 2, lay["id"])
                    child.setCheckState(
                        0, Qt.CheckState.Checked
                        if stroke.get("visible", True)
                        else Qt.CheckState.Unchecked)
                    item.addChild(child)
                    if stroke["id"] in selected_ids:
                        child.setSelected(True)
                        if lay["id"] == layer["id"]:
                            selected_item = child
                if lay["id"] == layer["id"] and selected_item is None:
                    selected_item = item
                item.setExpanded(True)
            if selected_item is not None:
                self.layers.setCurrentItem(
                    selected_item, 0,
                    QItemSelectionModel.SelectionFlag.NoUpdate)
        finally:
            self._loading = False
        self._sync_opacity()

    def refresh(self) -> None:
        total = total_strokes(self.app)
        layers = len(document(self.app)["layers"])
        self.count.setText(
            f"{total} strokes on {layers} layer{'s' if layers != 1 else ''}"
            if total else "No strokes yet")
        self.erase_all.setEnabled(bool(total))
        self._rebuild_layers()
        self._rebuild_planes()
        self._sync_state()

    def note_sheet(self, method: str) -> None:
        """Say whether the sheet composer took the image provider."""
        if method:
            self.sheet_note.setText(
                f"Sheet composer: connected through {method}.")
        else:
            self.sheet_note.setText(
                "Sheet Composer image insertion may be unavailable. Export "
                "a PNG and add it with the Composer's Image tool.")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _overlay(app, viewport, painter: QPainter) -> None:
    """Paint annotations, then the active tool preview above them."""
    if _SHOW["visible"]:
        doc = document(app, viewport.scene)
        if any(lay["visible"] and _visible_strokes(lay)
               for lay in doc["layers"]):
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            _paint_layers(painter, viewport, doc)
    tool = getattr(viewport, "active_tool", None)
    if isinstance(tool, _StickyTool):
        tool.draw_preview(viewport, painter)


def _drawing_plane_overlay(app, viewport, painter: QPainter) -> None:
    """Draw the active plane's light grid when its visibility is enabled."""
    plane = active_drawing_plane(app, viewport.scene)
    if plane is None or not plane["visible"]:
        return
    origin = QVector3D(*plane["origin"])
    normal = QVector3D(*plane["normal"])
    u, v = _plane_basis(normal)
    camera = getattr(viewport, "camera", None)
    distance = float(getattr(camera, "distance", 4.0) or 4.0)
    finite_size = plane.get("size")
    half = (max(10.0, min(10000.0, distance * 2.0))
            if finite_size is None else max(0.05, float(finite_size) / 2.0))
    spacing = half / 4.0
    color = QColor("#2aa7cf")
    color.setAlphaF(0.58)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(QPen(color, 1.0))

    def line(a, b):
        projected = _project(viewport,
                             [(a.x(), a.y(), a.z()), (b.x(), b.y(), b.z())])
        if projected[0][2] and projected[1][2]:
            painter.drawLine(QPointF(projected[0][0], projected[0][1]),
                             QPointF(projected[1][0], projected[1][1]))

    for index in range(-4, 5):
        offset = spacing * index
        line(origin + u * -half + v * offset,
             origin + u * half + v * offset)
        line(origin + v * -half + u * offset,
             origin + v * half + u * offset)
    if finite_size is not None:
        corners = [origin + u * -half + v * -half,
                   origin + u * half + v * -half,
                   origin + u * half + v * half,
                   origin + u * -half + v * half]
        for first, second in zip(corners, corners[1:] + corners[:1]):
            line(first, second)
    painter.restore()


def _face_painting_action(app, mode: str,
                          contour_tool: str | None = None) -> None:
    viewport = app.viewport
    scene = getattr(viewport, "scene", None) or getattr(app, "scene", None)
    try:
        count, error = convert_selected_faces(app, scene, mode,
                                              contour_tool)
    except Exception as exc:  # noqa: BLE001 - said in the status bar
        _fail(viewport, exc)
        return
    if error:
        _hint(viewport, f"Croquis on model: {error}", 6000)
        return
    viewport.update()
    _hint(viewport, f"Croquis on model: painted {count} "
                    f"face{'s' if count != 1 else ''}")


def setup(app) -> None:
    """The tab, the overlay, the sheet bridge and the menu entries."""
    global _APP
    _APP = app
    panel = ScribblePanel(app)
    dock = app.add_panel(TITLE, panel)
    app.on_document_changed(panel.schedule_refresh)
    app.add_overlay(lambda vp, painter: _drawing_plane_overlay(app, vp, painter))
    app.add_overlay(lambda vp, painter: _overlay(app, vp, painter))

    method = _register_sheet(app)
    try:
        panel.note_sheet(method)
    except Exception:  # noqa: BLE001
        pass

    if hasattr(app, "add_menu_action"):
        app.add_menu_action(
            "Croquis on model", lambda: app.show_panel(dock),
            tip="Free-hand and geometric annotation over the model, with "
                "layers and image export.")
        app.add_menu_action(
            "Croquis on model -- Pencil",
            lambda: _take_tool(app, ScribblePencilTool),
            tip="Graphite free-hand line that sheds a little powder.")
        app.add_menu_action(
            "Croquis on model -- Pen", lambda: _take_tool(app, ScribbleTool),
            tip="Free-hand line over the model.")
        app.add_menu_action(
            "Croquis on model -- Brush", lambda: _take_tool(app, ScribbleBrushTool),
            tip="A soft halo that fades out, like a breath or dust.")
        app.add_menu_action(
            "Croquis on model -- Shapes", lambda: _take_tool(app, ScribbleShapeTool),
            tip="Lines, arcs, rectangles, circles and polygons, with snaps.")
        app.add_menu_action(
            "Croquis on model -- Eraser", lambda: _take_tool(app, ScribbleEraserTool),
            tip="Erase the annotations you sweep over.")
        app.add_menu_action(
            "Croquis on model -- Move",
            lambda: _take_tool(app, ScribbleMoveTool),
            tip="Drag a mark, or fence several, and move them together.")
        app.add_menu_action(
            "Croquis on model -- Face contour painting (pencil)",
            lambda: _face_painting_action(app, "contour", "pencil"),
            tip="Paint the contour of the selected model faces with the pencil.")
        app.add_menu_action(
            "Croquis on model -- Face contour painting (pen)",
            lambda: _face_painting_action(app, "contour", "pen"),
            tip="Paint the contour of the selected model faces with the pen.")
        app.add_menu_action(
            "Croquis on model -- Face contour painting (brush)",
            lambda: _face_painting_action(app, "contour", "brush"),
            tip="Paint the contour of the selected model faces with the brush.")
        app.add_menu_action(
            "Croquis on model -- Face fill painting",
            lambda: _face_painting_action(app, "fill"),
            tip="Paint the area of the selected model faces, with the "
                "panel Fill contour (None for no outline).")
        for tool in ("pencil", "pen", "brush"):
            app.add_menu_action(
                f"Croquis on model -- Face texture painting ({tool})",
                lambda _t=tool: _face_painting_action(app, "texture", _t),
                tip="Paint directional texture marks inside the selected "
                    "model faces, at the panel angle and spacing.")
        app.add_menu_action(
            "Croquis on model -- Edit Points",
            lambda: _take_tool(app, ScribblePointEditTool),
            tip="Window-select points on one drawing and drag to move them.")
        app.add_menu_action(
            "Croquis on model -- Zoom Extents",
            lambda: _zoom_extents_action(app),
            tip="Frame all visible Croquis annotations.")
        app.add_menu_action(
            "Croquis on model -- Zoom Object",
            lambda: _zoom_object_action(app),
            tip="Frame the selected Croquis drawing(s).")
        app.add_menu_action(
            "Croquis on model -- Zoom Window",
            lambda: _take_tool(app, ScribbleZoomWindowTool),
            tip="Drag a viewport rectangle to zoom into it.")
        app.add_menu_action(
            "Croquis on model -- Export PNG...", lambda: export_png(app),
            tip="Write the annotations to a PNG image.")
        app.add_menu_action(
            "Croquis on model -- Export SVG...", lambda: export_svg(app),
            tip="Write the annotations to an SVG drawing.")
