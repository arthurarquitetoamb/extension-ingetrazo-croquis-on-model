# Croquis on model

**Croquis on model** is a single-file IngeTrazo extension for drawing and
annotating directly over a 3D model.

Strokes are stored in the project in world coordinates. Each stroke is drawn
on the plane facing the camera at the point where it began, so the marks stay
with the model as you orbit the view.

<img width="1904" height="1120" alt="Croquis" src="https://github.com/user-attachments/assets/34f335c9-4b62-49f1-95c9-4b9dcccba140" />


## Why freehand drawing in a modeling environment?

Precise geometry is essential for building a model, but it is not always the
best medium for exploring an idea. A loose line, wash or quick annotation can
communicate movement, scale, emphasis and atmosphere before those impressions
are resolved into exact geometry.

Croquis on model brings that freer graphic language into the 3D workspace.
Because marks belong to the model rather than the screen, they remain in
context as the view changes. Use them to sketch alternatives, point out
relationships, suggest people or landscape, and communicate design intent
without interrupting the modeling process or pretending that an early idea
is already precise.

The plugin is a complement to modeling, not a replacement for it: keep exact
geometry for what must be measured, and use pencil, pen and brush when a more
expressive, exploratory mark says it better.

## Features

- **Pencil** for a graphite mark that sheds a little powder as it goes, with
  colour, width, grade from hard to soft, powder amount, spread and size,
  opacity, pressure variation, smudge, wobble and taper. The core breaks up
  like graphite on paper tooth, and loose powder settles around the line.
- **Pen** for freehand strokes, with colour, width and turbulence, plus line
  style (solid, dashed, dotted, dash-dot, double or sketchy), cap, join,
  opacity, taper, grain, width variation and glow.
- **Brush** for soft, translucent marks, with colour, a second colour and an
  outward gradient, size, softness, profile, jitter and opacity, plus tip
  shape (round, flat or chisel), texture (smooth, grain, splatter, dry
  bristle or watercolor), scatter, grain, bristles, edge darkening and taper.
- **Shapes** including lines, polylines, rectangles, ellipses, circles,
  three-point arcs, regular polygons and stars. **Polygon sides** sets the
  regular polygon: 3 triangle, 4 square, 5 pentagon, 6 hexagon, and so on.
- **Filled shapes** with fill colour, a second colour, fill opacity, solid,
  linear or radial gradient, and a fill pattern texture. The pattern angle
  rotates every texture, so one **Lines** type is horizontal, diagonal or
  vertical and one **Crossed lines** type is a grid or a crosshatch; dots,
  stipple, checker, waves, zigzag, brick and scales rotate too.
  **Pattern scale** sets the texture module size, and the two-axis
  **Gradient tone X/Y (drag)** pad moves the midpoint blend horizontally and
  vertically, with numeric Tone X / Y fields beside it.
- **Convert face to painting**, after Shapes in the panel: select model faces
  and turn each into a digital painting on the active croquis layer, without
  changing the model face. **Contour** follows the outer loop and holes with
  the pencil, pen or brush settings chosen in **Contour with**. **Fill**
  paints the face area with holes left empty, taking exactly the same fill
  colour, opacity, gradient, dragged tone, pattern, angle and scale as a
  filled shape. **Texture** lays parallel pencil, pen or brush marks clipped
  inside the face, at a manually chosen direction and spacing.
- **Instrument patterns**: each of Pencil, Pen, Brush and Shapes can export
  its current settings as a JSON pattern file and import one back, so a way
  of working can be kept, shared and reused. Importing changes only that
  instrument; marks already drawn keep the settings they were made with.
- **Snapping** to stroke ends, shape centres, a grid and 45-degree angles.
- **Layers** with named drawings, visibility, locking, opacity and
  reordering.
- **Eraser** for whole strokes or partial stroke segments.
- **Selection and transforms** for moving, rotating, scaling and mirroring
  marks, point editing, combining marks, and zoom extents, object and window.
- **Export** to PNG or SVG, or copy the drawing to the clipboard.

The panel is organized in three columns without empty gaps, in the order
Pencil, Pen, Brush, Shapes, then Convert face to painting, so the fill
settings are read before the face conversion that uses them.

## Requirements

- IngeTrazo with the extension API version 2.
- No additional Python packages; the extension uses the Qt modules supplied
  by IngeTrazo.

## Installation

1. In IngeTrazo, choose **Extensions -> Open plugins folder**.
2. Copy `croquis_on_model.py` into the plugins folder.
3. Restart IngeTrazo. **Croquis on model** will be available from the
   Extensions menu and the side tray.

## Use

1. Choose **Pencil**, **Pen**, **Brush** or **Shapes** in the Croquis on
   model panel, and set the instrument in its own section.
2. Draw in the viewport. For shapes, click to set points or drag to size;
   use **Shift** to constrain to 45 degrees.
3. To paint from the model itself, select one or more faces, then use
   **Convert face to painting**: **Contour** for the outline in the chosen
   instrument, **Fill** for the filled area, or **Texture** for directional
   parallel marks inside the face.
4. Use **Export pattern...** and **Import pattern...** in a section to save
   and reload that instrument's settings as JSON.
5. Use the layer list to organize marks. The `.igz` project stores the
   annotations, and the project's undo/redo history includes drawing and
   erasing.
6. Choose **PNG...** or **SVG...** to export, or **Copy** to copy the drawing.

PNG export uses a 4x scale by default; adjust **PNG scale** from 1x to 4x in
the panel. Choose **Export over** to select a transparent, white, dark, or
model-and-annotations background. Viewport capture for the last option
depends on support in the current IngeTrazo build.

## Sheet Composer limitation

Croquis strokes are viewport overlays; they are **not automatically visible
in Sheet Composer layouts**. This plugin does not provide a direct **To
sheet** button, and automatic image insertion is not guaranteed because a
stable, documented image-insertion API is not available in every IngeTrazo
build.

For a reliable workflow, export with **PNG...**, then use the Sheet Composer's
**Image** tool to choose the saved PNG and place it on the sheet. With a
transparent background, the image contains only the Croquis annotations.
Choose **Model + annotations** if you want to include the current viewport
image and the host can capture it.

## License

GPL-3.0-or-later. See the SPDX identifier at the top of
`croquis_on_model.py`.
