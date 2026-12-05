# Ti64 EBSD/BSE analysis app – user manual

The app analyses EBSD maps and SEM (BSE / SE) images of electron-beam-melted Ti-6Al-4V with α and retained β:
orientation and quality maps, cleanup, grains and grain boundaries, reconstruction of the prior-β grains, grain-size
statistics, texture and the Young's modulus that follows from it, and stitching of SEM images. Crack analysis and
4-point-bending stress maps are not available yet.

Notes on how an analysis is computed (the MTEX functions used, with their options) are folded away under each task:
click a line "▶ Implementation: …" to open it.

## 1. What the app is for

Three things hold for everything in the app:

- **Every analysis is a recorded step.** Each Apply adds a step to the project's recipe (`recipe.json`) with its
  parameters, inputs, outputs, the analysis backend and the software versions. Steps can be undone, redone, re-run
  with other parameters and replayed. Exports are not steps; they are kept in a separate export log.
- **Two analysis backends give the same analysis.** *pymtex* (MTEX for Python, the default, needs nothing else) and
  *MATLAB* (MATLAB R2025b with MTEX 7.2, optional). You choose one per project in Settings. A figure always comes
  from the backend that computed its result. The two backends agree within stated tolerances, not bit for bit (see
  [Implementation by backend](#5-implementation-by-backend)).
- **Your files stay where they are.** A project links measurement files by their full path and never copies,
  changes or deletes them. Every change in the app is saved at once; there is no Save button.

### 1.1 Quick start

1. **Start the app**: Start menu or Desktop shortcut **Ti64 EBSD-BSE**. The window opens on the home page.
2. **Create a project**: **New Project**, type a name, choose where the project folder goes, **Create project**.
3. **Add files**: on the **Files** tab press **Add file** and pick one or more `.ang` maps (and SEM images with their
   `.txt` files if you like). Press **Auto-assign** to sort them into samples by their names, check the list and
   confirm.
4. **Fill in what the app cannot know**: select the map and open its **Map sheet**: the input state (raw or
   OIM-cleaned; suggested from the file name) and, when you have it, the build direction. Steps that need the build
   direction tell you when it is missing.
5. **First map**: open the **EBSD** tab. The selected map loads by itself and shows as an IPF map. Use the sections
   on the left (Cleanup, Grains and boundaries, Prior-β reconstruction …); each **Apply** is one step.
6. **First export**: press **Export** under the map, check the file name and folder in **Save as**, press **Export**.

![The home page](docs/img/home.png)

### 1.2 Installing and running

All commands use the Python of the `ti64` conda environment (`…\miniforge3\envs\ti64\python.exe`).

| What | How |
| --- | --- |
| Desktop app | Shortcut **Ti64 EBSD-BSE** or `Scripts\ti64-gui.exe` in the ti64 environment. One-time setup: `python -m pip install -e . --no-deps`, then `powershell -ExecutionPolicy Bypass -File scripts\make_shortcut.ps1`. Needs the Microsoft Edge WebView2 runtime. Log: `%APPDATA%\ti64app\logs\ti64-gui.log` |
| Browser mode | `python -m ti64app.gui --browser [--port 8064] [--project <folder or name>] [--no-show]` |
| Claude (MCP server) | `ti64 mcp` (stdio); register once with `claude mcp add ti64 --scope local -- <ti64 env>\Scripts\ti64.exe mcp` |
| Command line | `ti64 backends`, `ti64 ops`, `ti64 run <recipe.json> [--project P] [--backend B]`, `ti64 replay <project>`, `ti64 stitch <folder or files> …` |
| Paths of this computer | `settings.local.toml` next to the app (template `settings.example.toml`) or `%APPDATA%\ti64app\settings.toml`: `mtex_path` (MTEX for MATLAB), `matlab_root`, `literature_dir`, `data_dir` (measurement data; the environment variable `TI64_DATA_DIR` overrides it), `cache_dir` |
| Tests | `python scripts/run_tests.py [groups or paths] [--heavy]` runs the groups unit, conformance, integration, gui and matlab one after another and saves a summary in `logs/test_runs/` |

MATLAB is optional. Without MATLAB, the MATLAB Engine for Python or MTEX for MATLAB, the matlab backend is shown as
unavailable with the reason; everything else works with pymtex. Setting `TI64_NO_MATLAB=1` makes the app treat MATLAB
as unavailable without trying to start it.

## 2. What the app can do

The top bar has the tabs **Files | View | EBSD | Crack | Stitch**, the project name in the middle (click it for the
project menu: New project…, Open project…, Rename…, Save copy as…, Show project folder, Close project), and on the
right the memory use, the **Help** menu (?), **Claude**, **Feedback** and the **Settings** gear. "Saved" next to the
name means that every change has been written.

### 2.1 Files and samples (Files tab)

![The Files tab of a new project](docs/img/files_empty.png)

- **Add file** links files (maps `.ang`, pattern files `.up2`, SEM images `.bmp` / `.tif` / `.png` / `.jpg` with
  their JEOL `.txt`, OIM text exports). The `.txt` files are hidden in the list; they belong to their image.
- **Remove file** removes a file from the project only; the file on disk is never touched.
- Files are grouped as **Project → Sample → files**. **New sample** adds a sample; **Auto-assign** suggests the sample
  of each unassigned file from its name or folder (for example `JU04` in `9445_MVH1_JU04_SED_1.bmp`) and shows the
  list for you to confirm (**Assign checked files**). Drag a file onto a sample, or right-click it for "Move to
  sample" and "New sample for this file". Click a sample's name to fold its files.
- **Sample sheet** (select a sample): specimen data entered once per sample: material and process, build direction in
  the specimen frame, and the 4-point-bending geometry (outer / inner span, width, thickness in mm, load in N).
- **Map sheet** (select a map): data per file, inherited from its sample unless you override it (inherited values are
  shown grey, "from sample"): input state **raw** or **OIM-cleaned**, build direction in map coordinates (angle from
  +x toward +y, or a vector), position on the specimen, role (tension / middle / compression), display name,
  phases (only when the crystal symmetry is ambiguous) and the PRIAS export that belongs to the map.
- **Indexing label**: when a map looks re-indexed (its name contains "Rescan", or it has the older OIM phase names) the
  app asks once: "Was this map re-indexed with spherical indexing?" The answer (Spherical, Hough or Not sure) is a tag
  on the file, in reports and in export sidecars; change it later in the file details or with a right-click.
- Missing files are shown grey with **Relocate**; **Find missing…** searches a folder (with subfolders) by name and
  size and relinks every missing file it finds. Files changed on disk (other size or date) are flagged.
- **Rename…**, **Display name…** and **Rename file…** change the name shown in the app or the file name on disk
  (the app updates its links).
- Double-click a file (or Enter) to open it in its tab: maps in EBSD, images and `.up2` in View.

Nothing is guessed: the build direction, the specimen and the 4PB geometry always come from you. A map loads and most
steps run without them; the steps that need them say so and offer **Open map sheet**. Changing the input state, the
build direction, the 4PB geometry, the position or the file marks the results that used them as stale; other sheet
fields (names, notes) do not.

### 2.2 View tab: images, mosaics and pattern files

- **Images and mosaics**: zoom and pan, the image's metadata (JEOL `.txt`: detector, kV, WD, magnification, pixel
  size, stage), the microscope info bar on (and the app's scale bar off) for JEOL images, a draggable scale bar for
  images without an info bar, **Export**.
- **Pattern files (`.up2`)**: the header (pattern size, grid, step, number of patterns), the paired `.ang` map (found by
  the scan ID that both files carry), and **Compute overview**: a pattern-quality and a virtual-BSE map made in one
  pass through the file (subsampled, cached, can be cancelled and resumed). Click a point to load only that pattern.
  The app never loads a whole `.up2` file into memory; files of tens of GB work.

<details><summary>Implementation: pattern-file overview</summary>

| Step | How | Notes |
| --- | --- | --- |
| Reading | `.up2` read in chunks of scan rows with `numpy.memmap` / `numpy.fromfile` (unsigned 16-bit patterns) | hexagonal files with the "extra patterns" flag hold one padding pattern per short row, which is skipped; header bytes 42–57 are the scan GUID = `# SCANID` of the matching `.ang` |
| Pattern quality | frequency-inertia image quality of Krieger Lassen (1994), as `kikuchipy.pattern.get_image_quality`: pattern normalised to mean 0 / SD 1, \|FFT\| weighted by the squared frequency, IQ = 1 − inertia / inertia_max | computed after the background correction kikuchipy recommends: static background (mean of ~4000 patterns) subtracted, dynamic background removed with a Gaussian high-pass (σ = pattern width / 8) in the Fourier domain; kikuchipy doi:10.5281/zenodo.3597646 |
| Virtual BSE | mean raw intensity of the whole pattern | the detector as one diode |
| Subsampling | every n-th scan row and point (default 2: half the file read, a quarter of the patterns evaluated) | on a hex grid the kept points form a hex grid again |

Neither MTEX version reads `.up2` files. For indexing, the patterns are handed to PyEBSDIndex (`patsin=`) or kikuchipy
(a lazy array) in file order.
</details>

### 2.3 EBSD tab

The EBSD tab has the edit sections on the left, the map in the middle and the **History** panel on the right
(toggle it with the History button). Above the map: the sample / file selector, the map tabs **Map**, **prior β**
(after a reconstruction), **Results**, **Pole figures**, **Inverse pole figures** and **Elastic**, the map type, the
**Overlays** menu and the drawing tools. Under the map: **Export** and **Compare to original** (hold it with the
mouse, or Space / Enter, to see the map before the last cleanup step).

How sections work:

- Every section has an **Apply** button; one Apply = one recorded step with a progress bar.
- Fields start from the last applied step. Values you change but do not apply are kept as drafts and the section
  shows **● changed, not applied**; other badges are "applied HH:MM" and "stale" (something before it changed).
- Applying the same operation again directly after itself **replaces** that step (useful for tuning); Undo brings
  the old one back.
- Only what exists is offered: boundary overlays after grains, the prior-β tab after a reconstruction, KAM / GND
  after they were computed, a crack overlay after a crack path was drawn.
- A step that only pymtex can do (scratch repair) asked with MATLAB says so and offers **Run with pymtex** for that
  step; the project's backend stays as it is.

![EBSD tab without a map](docs/img/ebsd_no_map.png)

#### Loading and the indexing label

The selected map loads by itself when the tab opens (progress in the map area). **Load again** reloads it (for
example after you changed the input state); **Map sheet** opens the map's sheet on the Files tab. The phases are
identified by crystal symmetry (6/mmm = α, m-3m = β), never by name, so APEX names like "Ti (Titanium, alpha)" work.

#### Cleanup and scratch repair

Section **Cleanup**: each operation has its own Apply and works on the result of the previous step, so you decide the
order. **Add default cleanup** adds the preset for the map's input state (raw: CI threshold 0.1, noise-grain removal,
void fill; OIM-cleaned: noise-grain removal, void fill). The method is described in
[3.1](#31-data-reference-frame-and-cleanup).

| Operation | What it does | Parameters (default) |
| --- | --- | --- |
| CI threshold | points with a confidence index below the threshold become not indexed | CI threshold (0.1) |
| Wild-spike removal | single indexed points misoriented to all neighbours become not indexed | spike angle (5°) |
| Noise-grain removal | tiny indexed "grains" (at most the given number of points) become not indexed and, optionally, take the orientation of the surrounding grain | grain angle (3°), max noise grain (2 points), fill removed points from neighbours (on) |
| Void fill | small not-indexed regions take the orientation of the neighbouring grain that wins a vote | max void size (4 points), grain angle of the neighbour vote (3°) |
| Grain dilation | as OIM Analysis: points in no grain of at least the minimum size grow from the neighbouring grains | grain tolerance angle (5°), minimum grain size (2 points), grain must span multiple rows (off), single iteration (on) |
| Grain CI standardization | as OIM Analysis: every point of a grain gets the grain's mean (or maximum) CI | grain tolerance angle (5°), minimum grain size (2 points) |
| Smoothing | MTEX orientation filter (half-quadratic / L1-TV); does not smooth across misorientations above the threshold | regularisation (0.5), threshold (15°) |

**highlight not-indexed points** draws the remaining not-indexed points magenta. The loaded map is never changed; every
operation makes a new current map.

Section **Scratch repair (experimental)**, pymtex only: draw a line along a polishing scratch, **Preview** shows the
band that will be repaired (a width is suggested from the IQ / CI dip across the line), **Apply** fills the band from
both sides: the prior-β grains are continued along the band normal (a parent boundary that crosses the band is joined
straight across), and α continues along the lath direction of a variant of the filled parent. Repaired points are
marked (legend and optional cyan) and can be left out of texture and elastic results. Needs a reconstruction first.

#### Maps

The map type selector offers IPF, phase, CI, IQ, Fit and PRIAS (when stored in the file or a PRIAS export is
linked), KAM, GROD, GOS and GND (computed on first use with the parameters of section **KAM / GROD / GOS / GND**), and
after a reconstruction the prior-β IPF, reconstruction fit, variant and packet maps.

- Section **Map colours**: IPF colour key and reference direction per phase (X, Y, Z, build direction or a custom
  vector), not-indexed colour, colour ranges. **IPF key** shows the key; **Save as default** makes these the default
  for new maps.
- **Overlays** menu: HAGB, LAGB, α/β interface, Burgers boundary types, prior-β boundaries, crack paths, each with
  colour and line width.
- Legends (scale bar, colour bar or IPF key) are switched on in the map toolbar and dragged / resized on the map;
  exports put them exactly where they are, at the same size in points.
- The viewer draws regular hexagons for hexagonal-grid maps when a measurement is at least 8 screen pixels wide,
  otherwise a fast brick layout. The probe shows row / column, x / y, Euler angles as in OIM and in the app frame, IQ
  and CI, as in the OIM status bar.

#### Grains and boundaries

Section **Grains and boundaries**: grains are bounded by high-angle boundaries (HAGB, default 15°); boundaries between
the LAGB angle (2°) and the HAGB angle inside a grain are low-angle boundaries. On the **prior β** tab the same
section segments the reconstructed parent map. The α/α boundaries are also classified by the nearest Burgers type
(10.53°, 60°, 60.83°, 63.26°, 90°; tolerance 3°). Method: [3.2](#32-grains-boundaries-and-orientation-maps).

#### Prior-β reconstruction

Section **Prior-β reconstruction**: reconstructs the parent β grains from the α laths with the Burgers orientation
relationship. **Apply** runs it and opens the **prior β** tab; **Run sweep** tries several merge settings and shows a
table with thumbnails, so you can choose the merging for each map. Figures (parent grain IPF, fit, variants, packets,
boundary misorientation, histograms) appear on **Results**. The method and the effect of each parameter are in
[3.3](#33-prior-β-reconstruction). A reconstruction computed with MATLAB is drawn by MATLAB; where MATLAB is not
available the map area says so and offers **Reconstruct with pymtex**.

#### Grain size

Section **Grain size** works on the map tab it is started from: on **Map** the α grains, laths and colonies, on
**prior β** the prior-β grains. Results: tables (CSV and one XLSX workbook) and histograms with log-normal fits on
**Results** (bin width and shown range adjustable). **Compare with an OIM grain file…** compares the α ECD with an
OIM Analysis grain-file export using the same rules. Method: [3.4](#34-grain-size).

#### Texture and Young's modulus

- Section **Texture**: orientation distribution function (ODF), pole figures and inverse pole figures of the α or the
  reconstructed prior-β orientations, for the whole map, an ROI or all maps of a sample, per pixel (area weighted) or
  one point per grain; density and / or scatter. Results on **Pole figures** and **Inverse pole figures**;
  **Export ODF…** writes the ODF in the MTEX text format. Method: [3.5](#35-texture-and-odf).
- Section **Elastic properties**: Voigt, Reuss and Hill averages of the single-crystal constants over the texture
  (α plus retained β by area), Young's modulus along the build direction, the beam axis, the width or a custom
  direction with a bootstrap uncertainty, optional porosity, stereographic and 3D plots on **Elastic**, and a table
  per sample. The single-crystal constants are chosen in Settings > **Elastic constants (single crystal, GPa)**.
  Method: [3.6](#36-elastic-constants-and-youngs-modulus).

#### Annotations, ROIs, crop and OIM comparison

- Section **Annotations and ROIs**: text, arrows, lines, polylines, points, crack paths and ROIs (rectangle or
  polygon), drawn on the map, recorded and undoable. ROIs can limit texture, elastic results and exports; **Crop**
  makes a new map from the points inside an ROI (coordinates kept).
- Section **Compare with an OIM image**: **Choose image and compare…** finds the map area in an OIM Analysis image,
  tries the 8 flips / rotations and shows the best match side by side (a check of the reference frame).

#### History

The History panel lists the steps of the selected map and tab. You can:

- **Undo / Redo** (also in the top bar), select a step to see its parameters, inputs and outputs, and
  **Re-run with these parameters** after editing them;
- drag a step onto another to change the order (refused with the reason when the order is not possible; the steps
  are then re-run from the first changed one);
- right-click a step to delete it (dependent steps: **Delete them too** or **Keep them, mark stale**), or use
  **Delete all steps…** / **Delete stale steps…**;
- **Replay** the project (all steps, up to a step, on another backend, with or without stale steps), **Run a recipe
  file…**, and **Restore this version** of an earlier recipe (the last 20 are kept).

**Compare backends** (EBSD tab) runs one step on both backends and shows every number side by side (differences above
1 % flagged) and both figures. It needs MATLAB.

### 2.4 Stitch tab

Stitches overlapping SEM images (JEOL JSM-IT500HR, `.bmp` + `.txt`) into one mosaic per detector.

- Choose the images: **All images of sample …**, a folder, or picked files. The app reads detector, pixel size,
  magnification, stage position and rotation from each `.txt` and groups the images into **stitch sets** (same
  magnification and pixel size, overlapping stage footprints). BSE ("BED-C") and SE ("SED") images are never mixed;
  images of other magnifications are never stitched together.
- The **Arrange** view shows the tiles at their stage positions; drag tiles, **Lock** them, or switch off **Stage
  positions** (placement from image matching only). **Stitch** refines the positions within a search radius around
  the arrangement and renders the mosaic.
- The result opens zoomable with optional tile borders (coloured by match score) and seams; click a tile to nudge or
  exclude it and **Re-stitch**. The **Overlaps** view shows the remaining misalignment per overlap.
- **Info strip**: none, keep the original JEOL data bar (single column of images only), or generate a new one.
  **Export** writes TIFF (BigTIFF with a pyramid when large) or PNG; **Open on the View tab** shows the mosaic there.

The method is described in [3.7](#37-stitching-and-registration).

### 2.5 Crack tab

Not available yet: tracing fatigue cracks on BSE / EBSD maps and relating them to the microstructure and to the
4-point-bending stress. Crack paths can already be drawn as annotations on the EBSD tab and shown with the crack
overlay.

### 2.6 Export and file naming

**Export** (EBSD tab, View tab, Stitch tab, and right-click on a figure in **Results**) opens the Export dialog:

- **Format**: PNG, TIFF, SVG or PDF.
- **Resolution**: native (one pixel per measurement step, square pixels, true aspect), 2× / 4× / 8× (from 4× on,
  hexagonal maps are drawn as regular hexagons), raw grid (one pixel per point, hex rows squashed, for checks), or a
  figure of a given width in mm at a DPI, or an exact width / height in pixels.
- **Region**: whole map, the current view or an ROI; optionally the jagged edges of a hex map cut off.
- **Include**: only what the map shows (overlays, annotations when the map has any, the scale bar); the dialog shows
  the final size in pixels and µm and an estimated file size (measured from compressed samples of the image); after
  the export the notification gives the real size and a **Show** button.
- **Save as** with **Browse…**: the folder of the last export of this map, else the last export folder of the
  project, else your Pictures folder. If that folder does not exist or cannot be written, the dialog says so under
  **Save as** and offers **Use the project's exports folder**; nothing is written until the folder works.
- An existing file is never overwritten without asking (rename to the next free number, or overwrite).
- **Earlier exports** lists the last exports of this map with **Export again** (same settings).

File names are built from what the export contains, with one checkbox per part (**Name parts**):
`<name>[_repaired]_<KIND>[_GB][_ROI-<roi>|_crop][_<range>][_scale|_scale_directions][_legend][_annotations][_<resolution>]`,
for example `JU02_microstructure_IPF_GB_scale_8x_resolution.png`. Every export also writes a JSON sidecar with all
settings into the project and adds a line to the export log (settings, file, date) for re-export.

How the pictures are made:

- **Pixel exports** (native, 2×–8×, exact pixel size): the colour of every measurement comes from the backend (IPF
  key, colour map, not-indexed colour); a pixel belongs to the export when its centre lies inside the map, so there
  is no background row or column at the edges; boundaries are drawn as lines on top.
- **Figures of a given width** (mm at a DPI) are drawn by the backend that computed the map.
- **SVG maps**: every measurement is its hexagon or square in the backend's colour, neighbours of exactly the same
  colour merged into polygons; boundaries are lines; legends are shapes and text.
- **Legends** (scale bar, colour bar, IPF key) are drawn the same way for both backends and sized in points of the
  printed figure, so a 60 mm figure has the same legend at every DPI. The scale-bar length is the one you typed, or
  the largest 1 / 2 / 5 × 10ⁿ µm that fits the box you drew.
- Files are copied through a temporary file and renamed, so a failed copy never leaves half a file.

<details><summary>Implementation: figure rendering</summary>

| Step | MTEX (MATLAB) | pymtex | Notes |
| --- | --- | --- | --- |
| IPF colours | `key = feval(keyName, cs); key.inversePoleFigureDirection = vector3d(v); key.orientation2color(ori)` with `ipfTSLKey`, `ipfHKLKey`, `ipfHSVKey` or `ipfSpotKey` | `getattr(mtex, keyName)(cs, ipfDirection=vector3d(*v))` | for β with `ipfHKLKey`, MATLAB draws the key with the colour angle wrapped so there is no sliver along [001]–[101]; pymtex's HKL key has no sliver; per-pixel colours of the four keys agree to ≤ 4·10⁻⁴ |
| Value maps | colour map with 256 entries (`feval(cmap, 256)`) | `ebsd.plot(values, colormap=…, colorRange=…)` | `parula` exists only in MATLAB; pymtex draws `viridis` instead |
| Map image | the map as one image (`image()`): each hexagonal cell as two half-width columns, odd rows shifted; regular hexagons for exact exports at ≥ 4 pixels per step | `ebsd.plot(rgb, micronbar="off")`; exact exports with `backend="raster"` | MATLAB maps are drawn y down (`set(ax, 'YDir', 'reverse')`) |
| Saving | `exportgraphics(f, out, 'Resolution', dpi, 'BackgroundColor', 'white')`; vector PDF `'ContentType', 'vector'`; SVG `print -dsvg -vector`; exact sizes with `print(…, '-r<dpi>')` | matplotlib `savefig(out, dpi=dpi, bbox_inches="tight")` | the app adds the legends afterwards, identically for both |
| IPF key image | `plot(key)` (corrected β key as above) | `key.plot()` | |
</details>

### 2.7 Settings

The gear in the top bar opens **Settings**; every change is saved at once.

![Settings: analysis backend and IPF colour key (taken on a computer where MATLAB cannot run)](docs/img/settings_backend.png)

- **Analysis backend**: pymtex or MATLAB for this project. An unavailable backend is shown with the reason. Switching
  never hides or invalidates earlier steps: they keep their backend label.
- **IPF colour key per phase (shared by both renderers)**: key (ipfTSLKey = OIM-like colours, default for α;
  ipfHKLKey, default for β; ipfHSVKey = MTEX default; ipfSpotKey), reference direction and whether the key is drawn
  in figures.
- **Figure style**: colour maps, line widths and colours, figure width and DPI, not-indexed colour, how untransformed
  α is shown on prior-β maps.
- **Scale bar (default for every new map, image and export)**.
- **Parent β phase (prior-β reconstruction)**: the β lattice parameter added when a map has no β phase.
- **Elastic constants (single crystal, GPa)**: presets with source and DOI; **Reset to the literature values**.
- **App**: theme (**System (Windows)**, **Light**, **Dark**) and **Update dependent results automatically** (after a
  change of the map, the results that used it are re-run).
- **Claude panel**, **Paths (this machine)** (MTEX folder, MATLAB, literature folder, data folder, cache),
  **Feedback**, and the project's disk use with **Clear cache** (results are rebuilt from the recipe when needed).

![Settings: figure style](docs/img/settings_figure.png)

Your choices are stored in `%APPDATA%\ti64app\preferences.json`; the paths of the computer in the settings TOML file
(see [1.2](#12-installing-and-running)).

### 2.8 The Claude panel and reports

- **Claude** (top bar, with a project open) opens your own Claude Code in a terminal on the right of the window. It
  has only the app's tools: it can read the project, run analysis steps (recorded and tagged "by Claude" in the
  History, undoable), change the view, draw annotations, export, and read this manual (including the folded
  implementation notes). It asks before deleting, changing settings or linking files. The panel shares usage limits
  with your other Claude Code sessions; the rest of the app never needs it.
- **Help > Save report for Claude…** (Ctrl+Shift+R) writes a report (description, what you were doing, the last log
  lines, optionally a screenshot) to the `reports/` folder for Claude Code to read. **Feedback / GitHub issue…**
  prepares a GitHub issue instead. Paths are shortened to file names; no measurement data are included.
- **Help > Open the reports folder / Open the log folder**.

![The Help menu](docs/img/help_menu.png)

Every operation of the app is also an MCP tool (the same steps, recorded the same way), and the recipe of a project is
available as the resource `ti64://projects/{project}/recipe`.

## 3. Methodology

### 3.1 Data, reference frame and cleanup

- `.ang` files (EDAX TSL / OIM exports, often a hexagonal grid) are loaded with EDAX **setting 2** in both backends;
  map frame x right, y down; the plotting convention is east = x, out of screen = −z. The frame was checked against
  OIM Analysis on a probe point (Euler angles, IQ, CI, crystal direction) and on the IPF map.
- Phases are identified by crystal symmetry (Laue class 6/mmm → "Ti (alpha)", m-3m → "Ti (beta)"); other phases keep
  their names. In the APEX exports the Fit column is constant (180) and SEM is 0, so only CI and IQ are usable; PRIAS
  comes from separate OIM text exports (`<map>_prias.txt`) when a map does not contain it.
- The input state (raw or OIM-cleaned) selects the cleanup preset. Raw maps: CI below 0.1 is removed first, then the
  noise cleanup; OIM-cleaned maps: no CI filter (OIM Analysis has already changed the CI), the same noise cleanup.
  The input state is part of every cached result, so changing it re-runs what depends on it.
- **Noise and voids**: the map is segmented with all points, including not-indexed ones, and without letting grains
  grow into not-indexed regions (MTEX `alpha = 0`), so a void stays its own region. Indexed "grains" of at most 2
  points are removed (wild orientations); not-indexed regions of at most 4 points are filled. Retained β is kept by
  this rule, but β grains of 1–2 points are removed with the noise.
- **Filling** a removed point or a small void takes the orientation of the grain that most of its neighbours belong to
  (ties broken in a fixed neighbour order), repeated until the region is filled. **Grain dilation** works as in OIM
  Analysis: points that belong to no grain of the minimum size grow from the neighbouring grains, one shell per
  iteration.
- Each operation is a separate step, so its effect can be checked with **Compare to original**.

<details><summary>Implementation: loading and cleanup</summary>

| Step | MTEX (MATLAB) | pymtex | Notes |
| --- | --- | --- | --- |
| Load | `EBSD.load(file, 'setting', 2)`; `gridify(ebsd)` if the map has no grid; `ebsd.phaseMap = (0:numel(ebsd.CSList)-1)'` | `loadEBSD(file, setting=2)` | MTEX 7.2 numbers the phase of a single-phase `.ang` 0 and pymtex 1; the explicit `phaseMap` makes both 1. Phase names set with `CSList(i).mineral` |
| Grains for cleanup | `calcGrains(ebsd, 'angle', a*degree, 'alpha', 0)` | `calcGrains(ebsd, angle=a*degree, alpha=0)` | with `alpha = 0` large voids get grain id 0, so void sizes come from connected components of the not-indexed points (MATLAB `graph` + `conncomp`, pymtex `scipy.sparse.csgraph.connected_components`) |
| CI threshold | points with `ci < threshold` set to `rotation.nan`, phase not indexed | same | no MTEX function |
| Wild spikes | grains (`alpha = 0`, spike angle) with `numPixel == 1` set to not indexed | same | |
| Noise grains | indexed grains with `numPixel <= 2` set to not indexed, then filled | same | |
| Void fill / filling | majority vote of the neighbours' grains, repeated | same rule, in numpy | MTEX `fill` is not used: it would also fill large voids |
| Grain dilation | iterative growth from grains of ≥ minimum size | same rule (compiled with numba) | single iteration by default |
| Grain CI standardization | grain mean / max of CI (`accumarray`) | `numpy.bincount` / `numpy.maximum.at` | |
| Smoothing | `F = l1TVFilter; F.alpha = 0.5; F.threshold = 15*degree; smooth(ebsd, F)` | `F = halfQuadraticFilter(); F.alpha = 0.5; F.threshold = 15*degree; ebsd.smooth(F, fill=False)` | `l1TVFilter` is MTEX 7.2's name for `halfQuadraticFilter`; MATLAB took 47 s and pymtex 1.2 s on 90 000 points |

Loaded and cleaned maps are cached per backend in the project, keyed by file, input state and parameters.
</details>

### 3.2 Grains, boundaries and orientation maps

- **α grains** are segmented with a high-angle threshold of 15° and a low-angle threshold of 2°; the MTEX default
  `alpha` = 3.1 for gridded maps is passed explicitly, minimum grain size 1 point (larger minimums are applied in the
  grain-size statistics). The measured map is kept: MTEX's segmentation also marks not-indexed points inside a grain
  as indexed, but the app does not use that changed map.
- **Boundaries**: HAGB are the grain boundaries; LAGB are boundaries between 2° and 15° inside a grain; misorientation
  angles only between points of the same phase.
- **Burgers boundary types**: the misorientations between the 12 α variants of one β orientation (Burgers
  relationship, {110}β ∥ (0001)α, ⟨111⟩β ∥ ⟨11-20⟩α) have the angles 10.53°, 60°, 60.83°, 63.26° and 90°. Each α/α
  boundary is labelled with the nearest type and its distance; within 3° counts as that type.
- **KAM** (kernel average misorientation): mean misorientation to the neighbours up to the kernel order (1–3, default
  1), ignoring pairs above 5° (they are grain boundaries). **GROD**: misorientation of each point to its grain's mean
  orientation; **GOS**: the grain mean of GROD.
- **GND** (geometrically necessary dislocation density, α only): the lattice curvature from neighbouring points is
  fitted with the α basal, prismatic ⟨a⟩, pyramidal ⟨a⟩ and pyramidal ⟨c+a⟩ dislocation systems (edge and screw;
  line energy 1 for edge and 1 − ν for screw dislocations, ν = 0.34), minimising the total line energy; the curvature
  is taken from the nearest neighbours ("1hop" stencil, default) or one-sided / full differences.

<details><summary>Implementation: grains and maps</summary>

| Step | MTEX (MATLAB) | pymtex | Notes |
| --- | --- | --- | --- |
| Grains | `calcGrains(ebsd, 'angle', [15 2]*degree, 'alpha', 3.1, 'minPixel', 1)` | `calcGrains(ebsd, angle=[15*degree, 2*degree], alpha=3.1, minPixel=1)` | only the grain id of each point is kept, not the map that `calcGrains` returns |
| HAGB / LAGB | `grains.boundary` / `grains.innerBoundary`; `angle(gb.misorientation)` for same-phase segments | same properties | not-indexed points next to a void can go to a different grain in the two engines: boundary lengths differ by ≤ 0.25 % |
| Burgers types | `p2c = orientation.Burgers(csBeta, csAlpha); oc = variants(p2c, orientation.id(csBeta)); mori = inv(oc(1)) .* oc(2:end)`; nearest type by `angle(mori, type)` | same calls | angles rounded to 0.01° |
| Colonies | neighbouring α grains within 3° of the 10.53° type merged: `merge(grains, pairs, 'calcMeanOrientation')` | `grains.merge(pairs=pairs)` | used by the grain-size statistics |
| KAM | `ebsd.KAM('order', 1, 'threshold', 5*degree)` | `ebsd.KAM(order=1, threshold=5*degree)` | not-indexed points NaN |
| GROD | `calcGROD(ebsd, grains)`, `angle` | `ebsd.calcGROD(grains)` | per phase |
| GOS | grain mean of GROD (`accumarray`) | `numpy.bincount` | not the MTEX `GOS` property |
| GND | `sS = [slipSystem.basal(cs), slipSystem.prismaticA(cs), slipSystem.pyramidalA(cs), slipSystem.pyramidalCA(cs)]; sS = sS.symmetrise('antipodal'); dS = dislocationSystem(sS)`; `dS(dS.isEdge).u = 1; dS(dS.isScrew).u = 1 - 0.34`; `kappa = ebsd.curvature('stencil', '1hop')`; per chunk of 50 000 points `[rho, f] = fitDislocationSystems(kappa, ori*dS)`, GND = `f * sum(abs(rho .* dS.u), 2)` | each family symmetrised (`antipodal=True`) and concatenated (24 edge + 9 screw systems); `ebsd.curvature(stencil="1hop")`; `fitDislocationSystems(curvatureTensor(…), ori*dS)` per chunk of 250 000 points | the formula of `calcGND`, written out. pymtex 1.0.0 takes the known curvature components from the first point, so a first point without curvature gave ρ = 0 everywhere; the app fits only points with complete in-plane curvature. With "1hop" both engines agree per point (relative 2·10⁻⁷); "oneSided" differs (median 26 %) because the engines choose different difference vectors |
</details>

### 3.3 Prior-β reconstruction

At high temperature Ti-6Al-4V is β (body-centred cubic). On cooling, each β grain transforms into α laths (hexagonal)
in up to 12 orientations, the **variants**, given by the Burgers orientation relationship: {110}β ∥ (0001)α and
⟨111⟩β ∥ ⟨11-20⟩α. Because every α lath "remembers" its parent, the parent β grains (the prior-β grains) can be
reconstructed from the α map. The app uses MTEX's `parentGrainReconstructor` with the variant-graph method (Niessen et
al. 2022, doi:10.1107/S1600576721011560; Hielscher et al. 2022, doi:10.1016/j.mtla.2022.101399).

The steps, with their parameters (names as recorded in the recipe) and defaults:

1. **Noise cleanup**: the map is segmented at `cleanAngle` (3°) without growing into voids; indexed grains of at most
   `noiseMaxIndexed` (2) points and not-indexed regions of at most `noiseMaxVoid` (4) points are removed, so they do
   not become parent grains of their own.
2. **α grains**: segmentation at `segAngle` (1.5°), then the grain boundaries are smoothed (`smoothIter` 5 passes). A
   small angle keeps neighbouring variants apart; a larger one merges laths of different variants and makes the
   parents less certain.
3. **Orientation relationship**: start from the ideal Burgers OR. With `orRefine` (on) the OR is fitted to the
   misorientations of the α/α boundaries; `orMode` decides which OR is used: `limit` (default) uses the refined OR
   only if it is at most `orMaxDev` (1°) from ideal Burgers, else Burgers; `burgers` always uses ideal Burgers;
   `refined` always the fitted OR. The deviation is always reported.
4. **Variant graph**: α grains whose misorientation fits a pair of variants of one parent within `vgThreshold` (5°)
   are linked, with `vgTolerance` (1.5°). A larger threshold links more grains (fewer, larger parents, more risk of
   joining two parents); 5–8° are typical for Ti-6Al-4V (Yang et al. 2025, doi:10.1016/j.ijlmm.2025.07.009).
5. **Clustering and voting**: the graph is clustered (`vgNumIter` 3 iterations, `vgInflation` 1.05; a higher
   inflation splits more) and each α grain gets the parent orientation with the most votes (`minProb` 0: every vote
   counts). The older **graph** method (`method` = graph: threshold 2°, tolerance 1.5°, inflation 1.6, then votes
   from the grain boundaries) is available for comparison.
6. **Merging**: parent grains whose orientations differ by less than `mergeThreshold` (3°) are merged. `mergeMode`
   single merges once at that threshold; progressive merges in steps from `mergeStart` (1°) by `mergeStep` (0.5°) up
   to the threshold, which joins fewer unrelated grains. Then parent grains made of at most `inclusionMaxSize` (5) α
   grains are merged into the parent around them. Merging around 3° is typical (Yang et al. 2025).
7. **Second voting round** (`reconsider`, off): α grains still untransformed get another vote from their boundaries
   (threshold 2.5°, tolerance 1°).
8. **Parent map**: every point gets its parent orientation and the **fit**, the misorientation between the measured
   α orientation and the nearest ideal variant of its parent. Points that were removed as noise take the parent grain
   they lie in. Maps without a β phase get one added with lattice parameter `betaLattice` (3.32 Å).

What you see: the **prior β** tab (parent IPF map with the β key), the fit map, the variant map (variants 1–12) and the
packet map (packets 1–6: variants sharing the same {110}β ∥ (0001)α plane), and on **Results** the summary
(OR used and its deviation, number of parent grains of at least `histMinECD` = 5 µm and of all fragments,
reconstructed α area fraction, mean fit and share of points with fit > 3°, area-weighted mean ECD, variant and packet
statistics), the histogram of misorientations between neighbouring α grains' parent orientations before merging, the
boundary-misorientation map (final boundaries grey; boundaries ≥ 1.5° that were merged coloured, so over-merging shows
as coloured lines inside grains) and the grain-size histogram.

**Run sweep** repeats only the merging (single 0.5°, 3°, 6°, 8°; progressive 3°) and reports for each the number of
grains ≥ 5 µm, the area-weighted ECD, the *bridged steps* (share of boundary length above 4° that ends up inside a
final grain: over-merging) and the *split noise* (share of boundary length below 1° that stays a final boundary:
under-merging). Example, a full map of sample JU02 (2.6 million points, MATLAB): single 0.5° → 768 grains ≥ 5 µm,
3° → 46, 6° → 26, 8° → 22, progressive 3° → 126. A higher merge threshold gives fewer, larger grains with a worse fit;
progressive merging fits better with more grains. Choose per map from the sweep.

<details><summary>Implementation: prior-β reconstruction</summary>

| Step | MTEX (MATLAB) | pymtex | Notes |
| --- | --- | --- | --- |
| Noise cleanup | `calcGrains(ebsd, 'angle', 3*degree, 'alpha', 0)`; remove indexed grains `numPixel <= 2`, not-indexed `<= 4` | `calcGrains(ebsd, angle=3*degree, alpha=0)`, same rule | |
| α grains | `calcGrains(ebsd, 'angle', 1.5*degree)`, `smooth(grains, 5)` | `calcGrains(ebsd, angle=1.5*degree)`, `grains.smoothBoundary(5)` | |
| Reconstructor | `job = parentGrainReconstructor(ebsd, grains); job.csParent = csBeta; job.csChild = csAlpha; job.p2c = orientation.Burgers(job.csParent, job.csChild)` | same class and properties | β phase added if missing: `crystalSymmetry('m-3m', [3.32 3.32 3.32], 'mineral', 'Ti (beta)')` / `crystalFrame("m-3m", [3.32]*3, mineral="Ti (beta)")` |
| OR refinement | `job.calcParent2Child`; deviation `angle(job.p2c, p2cBurgers)` | `job.calcParent2Child()` | full JU02 map: refined OR 0.97° from Burgers (MATLAB, MTEX 7.2) and 1.01° (pymtex), so with `limit` / 1° MATLAB keeps its refined OR and pymtex uses Burgers: 46 vs 53 grains ≥ 5 µm. With the same OR both agree within about 1 % (53 vs 52 grains, mean fit 3.566° vs 3.568°) |
| Variant graph | `job.calcVariantGraph('threshold', 5*degree, 'tolerance', 1.5*degree)`; `job.clusterVariantGraph('numIter', 3, 'inflationPower', 1.05)`; `job.calcParentFromVote('minProb', 0)` | same methods; `tol=` instead of `'tolerance'` | |
| Graph method | `job.calcGraph('threshold', 2*degree, 'tolerance', 1.5*degree)`; `job.clusterGraph('inflationPower', 1.6)`; `job.calcParentFromGraph`; `job.calcGBVotes('p2c', 'threshold', 2*degree, 'tolerance', 1.5*degree)`; `job.calcParentFromVote('minProb', 0)` | same; `calcGBVotes(p2c=True, threshold=…, tol=…)` | |
| Merging | `job.mergeSimilar('threshold', t)` once, or for t = 1:0.5:3 (progressive); `job.mergeInclusions('maxSize', 5)` | same methods | the sweep restores the state before merging for each setting |
| Second vote | `job.calcGBVotes('p2c', 'threshold', 2.5*degree, 'tolerance', 1*degree)`; `job.calcParentFromVote`; merge again | same | |
| Parent map, fit | `pe = job.calcParentEBSD`; `pe.fit`; areas `area(job.parentGrains)`, ECD = 2√(A/π); reconstructed fraction from `job.isTransformed` | same; fit from `pe.prop["fit"]` | |
| Variants, packets | — | — | computed in numpy from the child and parent orientations, the same for both backends: MTEX's packet numbering assumes steel |
</details>

### 3.4 Grain size

Rules after ISO 13067 / ASTM E2627: grains with fewer than 5 points and grains touching the map edge are excluded from
the per-grain statistics; the method is written next to every number; warnings when the mean used grain has fewer
than 100 points or fewer than 100 grains are used.

- **α grains**: equivalent circle diameter (ECD = √(4A/π)), number-weighted and area-weighted (each grain counted in
  proportion to its area). The lath partition is the grains step used (default HAGB 15°).
- **Lath thickness**: minor axis of the second-moment ellipse, and the median linear intercept perpendicular to each
  lath's long axis (laths = aspect ratio ≥ 2).
- **Colonies / packets**: α grains merged across Burgers 10.53° boundaries (mean orientations within 3°).
- **Prior-β grains**: ECD, and width / length relative to the build direction from ASTM E112 mean intercepts across /
  along the build direction (edge chords counted half), with chord-length distributions and per-grain calipers.
  Prior-β boundaries are ragged at lath scale, so the intercepts are much smaller than the per-grain calipers.
- **Statistics**: mean, SD, median, p10 / p90 and log-normal fits (maximum likelihood, Kolmogorov–Smirnov test),
  number- and area-weighted; the retained-β fraction of the loaded map, the analysed map and the reconstruction.
- **Compare with an OIM grain file**: the OIM grain definition (tolerance angle, minimum size) must match the grains
  step for a like-for-like comparison.

<details><summary>Implementation: grain size</summary>

| Quantity | MTEX (MATLAB) | pymtex | Notes |
| --- | --- | --- | --- |
| Area, size, edge grains | `area(grains)`, `grains.numPixel`, `grains.isBoundary`, `grains.meanOrientation` | `grains.area`, same properties | ECD = 2√(A/π) |
| Perimeter, calipers | `grains.perimeter`; `caliper(grains, 'longest')`, `caliper(grains, 'shortest')` (length and angle) | same | |
| Colonies | `merge(grains, pairs, 'calcMeanOrientation')` | `grains.merge(pairs=pairs)` | see 3.2 |
| Ellipse, intercepts, fits | — | — | computed in numpy / scipy from each backend's grain geometry, the same for both: second-moment ellipse, linear intercepts on a line grid (spacing = step, sampling step / 4), prior-β calipers along / across the build direction from the point centres, log-normal fits with `scipy.stats` |
</details>

### 3.5 Texture and ODF

Orientations are taken in the specimen frame (map position from the map sheet, build direction from the sample sheet;
without them the map axes are used and the result says so), per point (area weighted) or one per grain. Up to
400 000 points are used (beyond that a random subsample with a fixed seed, reported). The ODF is a kernel density estimate
with the de la Vallée Poussin kernel, halfwidth 5° by default (0.5–30°); reported: maximum MRD (multiples of a random
distribution) and texture index. Pole figures: α {0001}, {10-10}, {11-20}, {10-11}; β {100}, {110}, {111}; inverse
pole figures along the build direction, the beam axis, the width or a custom direction; equal-area projection, upper
hemisphere, antipodal, shared colour range. Fewer than 100 grains of at least 5 µm ECD give a warning: a texture from
one map of large prior-β grains is not representative.

<details><summary>Implementation: texture</summary>

| Step | MTEX (MATLAB) | pymtex | Notes |
| --- | --- | --- | --- |
| ODF | `calcDensity(ori, 'weights', w/sum(w), 'halfwidth', 5*degree)` | `calcDensity(ori, weights=w/w.sum(), halfwidth=5*degree)` | default kernel of `calcDensity` (de la Vallée Poussin) |
| Max MRD, texture index | `max(odf)`; `norm(odf)^2` (`textureindex` is deprecated in MTEX 7.2) | `odf.max()`; `odf.textureIndex()` | |
| Pole-figure values | `(calcPDF(odf, h, v) + calcPDF(odf, h, -v)) / 2` | `odf.radon(h, ±r)` | |
| Inverse pole figures | `calcPDF(odf, Miller(v, cs), ±r)` | `odf.inv().radon(±r, h)` | pymtex 1.0 broadcasts `radon` wrongly the other way round |
| Plots | `plotPDF(odf, h, 'contourf', 'antipodal', 'upper', 'projection', 'eangle', plottingConvention(zvector, xvector))`; scatter `plotPDF(ori, h, …, 'MarkerSize', 2)`; `plotIPDF(odf, r, 'contourf', 'antipodal')`; `setColorRange('equal')`; `mtexColorbar('title', 'MRD')` | matplotlib `contourf` (21 levels) of the `radon` values on an equal-area grid | colour map turbo |
| ODF export | `export(odf, file, 'Bunge')` | `exportODF(odf, file)` | MTEX text format: φ1 Φ φ2 value |
</details>

### 3.6 Elastic constants and Young's modulus

The single-crystal stiffness of α (and of retained β, by area fraction) is rotated into every orientation and averaged:
Voigt (mean stiffness), Reuss (inverse of the mean compliance) and Hill (their mean). Young's modulus along a direction
n is E(n) = 1 / (n n n n : S). It is reported along the build direction, the beam axis, the width or a custom
direction, with a bootstrap standard deviation over grains (200 runs), and as stereographic and 3D plots.

Single-crystal constants (Settings): α default Fisher & Renken 1964 (doi:10.1103/PhysRev.135.A482); alternatives
Rossin et al. 2023 (EBM Ti-6Al-4V by resonant ultrasound spectroscopy, doi:10.1016/j.ndteint.2023.102803) and
Wielewski et al. 2017 (doi:10.1016/j.actamat.2016.12.026); β default Ti15Mo (Olejnak et al. 2023,
doi:10.1016/j.matdes.2023.112474) as a stand-in, because no constants of the V-rich β of Ti-6Al-4V were found.

Optional porosity: homogeneous, randomly placed, near-spherical pores (Mori–Tanaka = Hashin–Shtrikman upper bound;
Mori & Tanaka 1973, doi:10.1016/0001-6160(73)90064-3; Hashin & Shtrikman 1963, doi:10.1016/0022-5096(63)90060-7);
elongated lack-of-fusion pores are not modelled.

<details><summary>Implementation: elastic properties</summary>

| Step | MTEX (MATLAB) | pymtex | Notes |
| --- | --- | --- | --- |
| Tensors | `C = stiffnessTensor(C66, cs); S = inv(C)` | `C = stiffnessTensor(C66, cs); S = C.inv()` | |
| Rotation | `rotate(C, ori)`, `rotate(S, ori)`, weighted sum of `.M`, chunks of 200 000 orientations | `C.rotate(ori).M`, weighted with `numpy.einsum`, same chunks | |
| Averages, E(n) | — | — | Voigt / Reuss / Hill, E(n), phase mixing, porosity and bootstrap in numpy, the same for both; MTEX's `calcYoungsModulus` and tensor `mean` are not used |
</details>

### 3.7 Stitching and registration

Tiles are placed from the stage positions (stage → image axes chosen from the data; measured default +Y → down,
+X → left on the JSM-IT500HR) and refined by image matching: phase correlation and normalised cross-correlation (NCC)
of the overlaps, sub-pixel refinement at full resolution, weak pairs (NCC < 0.3) rejected, then a global least-squares
solution anchored to the stage, dropping the worst pair while the residual is above 3 px. Rendering places tiles with
sub-pixel accuracy and blends only in a 32-px band around each seam (midline or minimum-difference path), so there is
no ghosting. SE images can use the BSE layout (same image numbers), giving aligned mosaics. The data bar height comes
from the `.txt` (64 / 128 / 256 px at 1280 / 2560 / 5120 px width).

Registration of BSE images to EBSD maps (with PRIAS, else IQ, as the reference image) is not available yet.

<details><summary>Implementation: stitching</summary>

| Step | How | Notes |
| --- | --- | --- |
| Coarse match | phase correlation with `scipy.fft.rfft2` / `irfft2` on downsampled overlaps, candidates scored by NCC of the real overlap | no MTEX |
| Sub-pixel shift | `skimage.registration.phase_cross_correlation(a, b, upsample_factor=20, normalization=None)` at full resolution | |
| Global positions | weighted least squares (`numpy.linalg.lstsq`) anchored to the stage positions | worst pair dropped while the residual is > 3 px |
| Rendering | sub-pixel placement with `scipy.ndimage.shift`; blending weights from `scipy.ndimage.distance_transform_edt` in a 32-px band around each seam | |
</details>

## 4. Projects, recipe and replay

- A project folder holds `recipe.json` (the steps), `files.json` (linked files and sheets), `gui_state.json` (what is
  shown), `export_log.json`, `outputs/<sample>_<step>/` (results), `exports/<id>/` (exported files and their JSON
  settings), `cache/` (rebuildable) and `.history/` (undo history and the last 20 recipe versions).
- Every write is atomic (temporary file + rename). If the app was closed during a step, it offers to re-run it.
- Before a step uses a map, the current map sheet is recorded as a step, so the recipe alone replays the project.
- **Replay** re-runs the recipe into a scratch copy and compares the outputs (hashes for files, values for tables).

## 5. Implementation by backend

<details><summary>Implementation: the two backends side by side</summary>

| Analysis | MTEX (MATLAB) | pymtex | Known differences |
| --- | --- | --- | --- |
| Loading | `EBSD.load(f, 'setting', 2)` | `loadEBSD(f, setting=2)` | phase numbering of single-phase maps (0 vs 1), made equal; pymtex 1.0 does not read PRIAS columns, so they are read from the text |
| Cleanup | `calcGrains(…, 'alpha', 0)`, `l1TVFilter` | `calcGrains(…, alpha=0)`, `halfQuadraticFilter` | smoothing about 40× slower in MATLAB; results equal |
| Grains, boundaries | `calcGrains(…, 'angle', [15 2]*degree, 'alpha', 3.1)` | same | boundary lengths ≤ 0.25 % apart |
| KAM, GROD, GND | `KAM`, `calcGROD`, `curvature`, `fitDislocationSystems` | same | GND equal with the "1hop" stencil; pymtex 1.0.0 needs a workaround for points without curvature |
| Prior-β reconstruction | `parentGrainReconstructor`, `calcVariantGraph`, `clusterVariantGraph`, `calcParentFromVote`, `mergeSimilar`, `mergeInclusions` | same | refined OR 0.97° (MATLAB) vs 1.01° (pymtex) from Burgers on the full JU02 map: with the 1° rule the backends use different ORs (46 vs 53 grains ≥ 5 µm); with the same OR within about 1 % |
| Texture | `calcDensity`, `calcPDF`, `plotPDF`, `export` | `calcDensity`, `radon`, `exportODF` | texture index computed as `norm(odf)^2` vs `textureIndex()` |
| Elastic | `stiffnessTensor`, `rotate` | same | averages computed by the app for both |
| Figures | `image()` of the colours, `exportgraphics` / `print` | `ebsd.plot`, matplotlib | β IPF key without sliver in MATLAB; `parula` only in MATLAB (pymtex: viridis); figures may look slightly different |
| Scratch repair | not available | `orientation.variants(orientation.Burgers(csB, csA), parent)` | pymtex only |

- MATLAB runs as its own headless process (`-nodesktop -nosplash`), never your open MATLAB. Large objects stay in
  the MATLAB session; per-pixel arrays move through temporary HDF5 files. If MATLAB stops, it is restarted once and
  the step can simply be run again.
- Each backend computes and draws; shared figure settings (IPF key, colour maps, line widths, scale bar, size, DPI) are
  passed to both renderers.
- The conformance tests run each operation on both backends on the test crops and the full maps and compare the
  numbers (grain counts, ECD, fit statistics, KAM maps) within stated tolerances; they never compare images.
</details>

## 6. Known limitations / open points

- Crack analysis, 4-point-bending stress maps, BSE ↔ EBSD registration and `.up2` re-indexing are not available yet.
- Scratch repair is experimental and pymtex only.
- Elastic constants of the V-rich retained β of Ti-6Al-4V are not available; the β preset is a Ti15Mo stand-in.
- Prior-β boundaries are ragged at lath scale, so ASTM E112 intercepts are much smaller than the per-grain calipers.
- The OIM grain-file format for **Compare with an OIM grain file…** has not been checked on a real export.
- Legends in SVG exports of figures (width mode) are embedded raster images (maps and boundaries stay vector).
- With the default OR rule (refined OR only within 1° of Burgers) the two backends can use different ORs on the same
  map (see 3.3); choose `orMode` burgers or refined when results must match across backends.
