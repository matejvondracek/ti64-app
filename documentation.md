# Ti64 EBSD/BSE analysis app – user manual

This manual describes the app as it is now. The history of how it was built, phase by phase, is in the git log and
in [docs/decisions.md](docs/decisions.md) (decisions D1–D44). Other reference pages:
[docs/beta_reconstruction_method.md](docs/beta_reconstruction_method.md) (prior-β reconstruction method and the JU02
reference results), [docs/data_audit.md](docs/data_audit.md) (facts about the test maps),
[docs/orientation_check.md](docs/orientation_check.md) (reference frame checked against OIM Analysis) and
[docs/performance.md](docs/performance.md) (timings and memory).

Implementation notes for programmers are folded away under each task or method: click a line
"▶ Implementation: …" to open it.

## 1. What the app is for

The app analyses EBSD maps and SEM (BSE / SE) images of electron-beam-melted Ti-6Al-4V with α and retained β:
orientation and quality maps, cleanup, grains and grain boundaries, reconstruction of the prior-β grains, grain-size
statistics, texture and the Young's modulus that follows from it, stitching of SEM images, and (later) the analysis
of fatigue cracks in 4-point-bending specimens.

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

<details><summary>Implementation: starting the app</summary>

| What | Command (ti64 env: `C:\Users\matej\miniforge3\envs\ti64\python.exe`) |
| --- | --- |
| Desktop app | Shortcut **Ti64 EBSD-BSE** or `Scripts\ti64-gui.exe` in the ti64 env. One-time setup: `python -m pip install -e . --no-deps`, then `powershell -ExecutionPolicy Bypass -File scripts\make_shortcut.ps1`. Needs the Microsoft Edge WebView2 runtime. Log: `%APPDATA%\ti64app\logs\ti64-gui.log` |
| Browser mode (development, tests, screenshots) | `python -m ti64app.gui --browser [--port 8064] [--project <root or name>] [--no-show]` |
| MCP server (Claude) | `ti64 mcp` (stdio); register once with `claude mcp add ti64 --scope local -- C:\Users\matej\miniforge3\envs\ti64\Scripts\ti64.exe mcp` |
| CLI | `ti64 backends`, `ti64 ops`, `ti64 run <recipe.json> [--project P] [--backend B]`, `ti64 replay <project>`, `ti64 stitch <folder or files> …` |
| Tests | only `python scripts/run_tests.py [groups or paths] [--heavy]` (groups unit, conformance, integration, gui, matlab, one at a time; summary in `logs/test_runs/`). The matlab group runs only outside the Sandboxie box. |
| Machine paths | `settings.local.toml` (git-ignored; template `settings.example.toml`) or `%APPDATA%\ti64app\settings.toml`: `mtex_path`, `matlab_root`, `literature_dir`, `data_dir` (measurement data; `TI64_DATA_DIR` overrides it), `cache_dir` |

Code: `python/ti64app/gui/desktop.py` (pywebview window, one window per project), `gui/app.py` (pages),
`gui/home.py`, `gui/shell.py` (top bar, Settings), `service.py` (the one service layer used by GUI, MCP and CLI).
</details>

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
  size and relinks every missing file it finds. Files changed on disk are flagged.
- **Rename…**, **Display name…** and **Rename file…** change the name shown in the app or the file name on disk
  (the app updates its links).
- Double-click a file (or Enter) to open it in its tab: maps in EBSD, images and `.up2` in View.

Nothing is guessed: the build direction, the specimen and the 4PB geometry always come from you. A map loads and most
steps run without them; the steps that need them say so and offer **Open map sheet**.

<details><summary>Implementation: files and samples</summary>

`gui/files_tab.py`; `sample.py` (`SampleInfo`, `MapInfo`, `SheetIncomplete`, `suggest_sample_id`,
`suggest_input_state`); `project.py` (`files.json`, linking by absolute path, size + mtime fingerprint,
`find_missing`); `renaming.py`; `io/prias.py` (PRIAS export detection and matching by x / y). Decisions D18, D23, D32,
D37. A sheet change marks results stale only when the input state, build direction, 4PB geometry, position or the file
changes (`sample.stale_on_sheet_change`). Before a step uses a map, the current map sheet is recorded as a
`sample.set` step so that the recipe alone replays the project.
</details>

### 2.2 View tab: images, mosaics and pattern files

- **Images and mosaics**: zoom and pan, the image's metadata (JEOL `.txt`: detector, kV, WD, magnification, pixel
  size, stage), the microscope info bar on (and the app's scale bar off) for JEOL images, a draggable scale bar for
  images without an info bar, **Export**.
- **Pattern files (`.up2`)**: the header (pattern size, grid, step, number of patterns), the paired `.ang` map (found by
  the scan ID), and **Compute overview**: a pattern-quality / virtual-BSE map made once by streaming through the file
  (subsampled, cached, can be cancelled and resumed). Click a point to load only that pattern. The app never loads a
  whole `.up2` file into memory.

<details><summary>Implementation: View tab</summary>

`gui/view_tab.py`, `gui/tiles.py` (image tiles), `io/bse.py` (JEOL metadata), `io/up2.py` (header, streaming in
chunks, hex grids with one padding pattern per short row), `modules/up2_overview.py`, `modules/up2_pair.py`
(scan-ID pairing, correlation of the overview with the map's IQ). Decisions D27, D30, D32.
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

![EBSD tab without a map](docs/img/ebsd_no_map.png)

#### Loading and the indexing label

The selected map loads by itself when the tab opens (progress in the map area). **Load again** reloads it (for
example after you changed the input state); **Map sheet** opens the map's sheet on the Files tab. The phases are
identified by crystal symmetry (6/mmm = α, m-3m = β), never by name, so APEX names like "Ti (Titanium, alpha)" work.

#### Cleanup and scratch repair

Section **Cleanup**: each operation has its own Apply and works on the result of the previous step, so you decide the
order. **Add default cleanup** adds the preset for the map's input state (raw: CI threshold 0.1, noise-grain removal,
void fill; OIM-cleaned: noise-grain removal, void fill).

| Operation | What it does | Parameters (default) |
| --- | --- | --- |
| CI threshold | points with a confidence index below the threshold become not indexed | CI threshold (0.1) |
| Wild-spike removal | single indexed points misoriented to all neighbours become not indexed | spike angle (5°) |
| Noise-grain removal | tiny indexed "grains" are removed (EBSD_part2 rule) | grain angle (3°), max noise grain (2 px), fill removed points from neighbours (on) |
| Void fill | small not-indexed regions take the orientation of the neighbour grain that wins a vote | max void size (4 px), grain angle of the neighbour vote (3°) |
| Grain dilation | as OIM Analysis: points in no grain of at least the minimum size grow from the neighbouring grains | grain tolerance angle (5°), minimum grain size (2 px), grain must span multiple rows (off), single iteration (on) |
| Grain CI standardization | as OIM Analysis: every point of a grain gets the grain's mean (or maximum) CI | grain tolerance angle (5°), minimum grain size (2 px) |
| Smoothing (halfQuadraticFilter) | MTEX orientation filter; does not smooth across misorientations above the threshold | regularisation (0.5), threshold (15°) |

**highlight not-indexed points** draws the remaining not-indexed points magenta. The original map is never changed.

Section **Scratch repair (experimental)**, pymtex only: draw a line along a polishing scratch, **Preview** shows the
band that will be repaired (a width is suggested from the IQ / CI dip across the line), **Apply** fills the band from
both sides using the reconstructed prior-β grains and the α lath directions. Repaired points are marked (legend and
optional cyan) and can be left out of texture and elastic results. Needs a reconstruction first.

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
  exports put them exactly where they are.
- The viewer draws regular hexagons for hexagonal-grid maps when a measurement is at least 8 screen pixels wide,
  otherwise a fast brick layout. The probe shows row / column, x / y, Euler angles as in OIM and in the app frame, IQ
  and CI, as in the OIM status bar.

#### Grains and boundaries

Section **Grains and boundaries**: grains are bounded by high-angle boundaries (HAGB, default 15°); boundaries between
the LAGB angle (2°) and the HAGB angle inside a grain are low-angle boundaries. On the **prior β** tab the same
section segments the reconstructed parent map. The α/α boundaries are also classified by the nearest Burgers type
(10.53°, 60°, 60.83°, 63.26°, 90°; tolerance 3°).

#### Prior-β reconstruction

Section **Prior-β reconstruction**: reconstructs the parent β grains from the α laths with the Burgers orientation
relationship (variant-graph method). **Apply** runs it and opens the **prior β** tab; **Run sweep** tries several
merge settings and shows a table with thumbnails. Figures (parent grain IPF, fit, variants, packets, boundary
misorientation, histograms) appear on **Results**. The main parameters are described in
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
  **Export ODF…** writes the ODF in the MTEX text format.
- Section **Elastic properties**: Voigt, Reuss and Hill averages of the single-crystal constants over the texture
  (α plus retained β by area), Young's modulus along the build direction, the beam axis, the width or a custom
  direction with a bootstrap uncertainty, optional porosity, stereographic and 3D plots on **Elastic**, and a table
  per sample. The single-crystal constants are chosen in Settings > **Elastic constants (single crystal, GPa)**.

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
1 % flagged) and both figures. It needs MATLAB, so it is not available inside the Sandboxie test box.

<details><summary>Implementation: EBSD tab</summary>

`gui/ebsd_tab.py` (sections, `Section` drafts and badges), `gui/history_panel.py`, `gui/viewer.py` + `map_viewer.js`
(Leaflet viewer in µm, y down), `layers.py` (coloured layers, `available`), `raster.py` (shared pixel geometry, D15,
D20), `badges.py`, `reorder.py`, `history.py` (undo history in `.history/undo/`), `ops_ebsd.py` (load, clean,
grains, maps, figures, overlays), `ops_repair.py` (scratch repair, D41, D42), `ops_recon.py`, `ops_grainsize.py`,
`ops_texture.py`, `annotations.py`, `probe.py`, `frame.py` (Euler angles in the file and app frames), `ops_compare.py`
(compare backends). Tuning replaces: `service.apply` / `tuning_target`. Decisions D22, D24, D25, D29, D31, D33, D36,
D39–D43.
</details>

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

<details><summary>Implementation: stitching</summary>

`modules/stitching.py` (`scan`, `stitch_sets`, `register_pair`, `solve_positions`, `render`, seams),
`modules/jeol_strip.py` (info strip), `ops_stitch.py` (`sem.stitch`, `sem.export`), `gui/stitch_page.py`,
`gui/arrange_view.js`, `gui/mosaic_tiles.py`. Python-only (no analysis backend). Decisions D17, D21, D28, D30.
</details>

### 2.5 Crack tab

Placeholder: the crack analysis (tracing fatigue cracks on BSE / EBSD maps, relating them to the microstructure and the
4-point-bending stress) comes in a later phase. Crack paths can already be drawn as annotations on the EBSD tab and
shown with the crack overlay.

### 2.6 Export and file naming

**Export** (EBSD tab, View tab, Stitch tab, and right-click on a figure in **Results**) opens the Export dialog:

- **Format**: PNG, TIFF, SVG or PDF (vector formats drawn by the backend that computed the map).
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

<details><summary>Implementation: export</summary>

`ops_export.py` (`export.map`), `gui/export_dialog.py`, `exportname.py` (names), `exportdefaults.py` (default folder
and name shared with the MCP tools, `folder_problem`, `ExportFolderUnusable`), `exportlog.py`, `legends.py`,
`raster.py` (`hexagon_grid`, `centre_count`: a pixel belongs to the export when its centre lies inside the map, so
there is no background row or column at the edges; `size_estimate`), `service.export` (runs the op unrecorded into
`exports/<id>/`, copies the file through a temporary file + rename, so a failed copy never leaves half a file).
Pixel exports: colours from the backend, pixel layout and lines from shared Python code (D15). Decisions D15, D20,
D31, D41–D43.
</details>

### 2.7 Settings

The gear in the top bar opens **Settings**; every change is saved at once.

![Settings: analysis backend and IPF colour key](docs/img/settings_backend.png)

- **Analysis backend**: pymtex or MATLAB for this project. Unavailable backends are shown with the reason (for
  example "MATLAB is not available inside the Sandboxie box"). Switching never hides or invalidates earlier steps:
  they keep their backend label.
- **IPF colour key per phase (shared by both renderers)**: key (ipfTSLKey = OIM-like colours, default for α;
  ipfHKLKey, default for β; ipfHSVKey = MTEX default; ipfSpotKey), reference direction and whether the key is drawn
  in figures (D43).
- **Figure style**: colour maps, line widths and colours, scale bar, figure width and DPI, theme (**System
  (Windows)**, **Light**, **Dark**).
- **Scale bar (default for every new map, image and export)**.
- **Parent β phase (prior-β reconstruction)**: the β lattice parameter added when a map has no β phase.
- **Elastic constants (single crystal, GPa)**: presets with source and DOI; **Reset to the literature values**.
- **Claude panel**, **Paths (this machine)** (MTEX folder, MATLAB, literature folder, data folder, cache),
  **Feedback**, and the project's disk use with **Clear cache** (results are rebuilt from the recipe when needed).

![Settings: figure style and theme](docs/img/settings_figure.png)

<details><summary>Implementation: settings</summary>

`settings.py` (`Settings`, `Paths`, `load_settings`, `save_preferences`; machine paths from the TOML file, user
choices in `%APPDATA%\ti64app\preferences.json`), `gui/shell.py` (`settings_dialog`), `gui/theme.py` (light / dark
colours, every text / background pair ≥ 4.5:1). The MATLAB backend is reported unavailable without starting MATLAB
when `TI64_NO_MATLAB=1` is set or the app runs inside a Sandboxie box (`matlab_backend.matlab_blocked_reason`).
</details>

### 2.8 The Claude panel and reports

- **Claude** (top bar, with a project open) opens your own Claude Code in a terminal on the right of the window. It
  has only the app's tools: it can read the project, run analysis steps (recorded and tagged "by Claude" in the
  History, undoable), change the view, draw annotations, export, and read this manual (`read_docs`, including the
  folded implementation notes). It asks before deleting, changing settings or linking files. The panel shares usage
  limits with your other Claude Code sessions; the rest of the app never needs it.
- **Help > Save report for Claude…** (Ctrl+Shift+R) writes a report (description, what you were doing, the last log
  lines, optionally a screenshot) to the `reports/` folder for Claude Code to read. **Feedback / GitHub issue…**
  prepares a GitHub issue instead. Paths are shortened to file names; no measurement data are included.
- **Help > Open the reports folder / Open the log folder**.

![The Help menu](docs/img/help_menu.png)

<details><summary>Implementation: Claude panel, MCP tools and reports</summary>

`gui/claude_panel.py`, `claude_chat.py` (launches `claude` with only the ti64 tools), `mcp_server.py` (every service
operation has an MCP tool, plus resources `ti64://projects/{project}/recipe` …), `docs_index.py` (`read_docs`:
pages, sections, search; a `<summary>` line counts as a section), `report.py`, `breadcrumbs.py`, `feedback.py`.
Decisions D16, D38–D40, D43.
</details>

## 3. Methodology

### 3.1 Data, reference frame and cleanup

- `.ang` files (EDAX TSL / OIM exports, often a hexagonal grid) are loaded with EDAX **setting 2** in both backends;
  map frame x right, y down; the plotting convention is east = x, out of screen = −z. The frame was checked against
  OIM Analysis on a probe point (Euler angles, IQ, CI, crystal direction) and on the IPF map
  ([docs/orientation_check.md](docs/orientation_check.md), D1, D33).
- Phases are identified by crystal symmetry and named "Ti (alpha)" / "Ti (beta)" (D32). In the exports used here the
  Fit column is constant and only CI and IQ are usable; PRIAS comes from separate OIM text exports.
- The input state (raw or OIM-cleaned) selects the cleanup preset. Raw APEX maps: CI < 0.1 first, then the noise
  cleanup of EBSD_part2.m; OIM-cleaned maps: no CI filter (OIM already changed the CI), same noise cleanup (D7, D10,
  D33). Each operation is a separate step so its effect can be checked with **Compare to original**.
- Grains for noise detection use MTEX's `alpha = 0`, so not-indexed regions stay separate grains (as in MTEX 6.1, D7).
  Retained β is kept by the noise rule but small β grains can be removed with the noise (D10).

<details><summary>Implementation: loading and cleanup</summary>

pymtex: `PymtexBackend.load_ebsd` (`mtex.loadEBSD(f, setting=2)`), `clean_step`, `backends/hexgrid.py` (neighbour
tables, dilation sweeps in numba). MATLAB: `+ti64/loadEbsd.m` (`EBSD.load(f,'setting',2)`, plotting convention set
through MTEX 7's API), `cleanStep.m`, `dilationFill.m`, `neighbourTable.m`. Loaded maps are cached per backend under
the project (`cache/maps/`), keyed by file, input state and parameters. Conformance:
`tests/conformance/test_fix5.py` (every cleanup operation on JU04 Area 1, both backends).
</details>

### 3.2 Grains, boundaries and orientation maps

- α grains: MTEX `calcGrains` with HAGB 15° and LAGB 2° (`alpha` = 3.1, the MTEX default for gridded maps); minimum
  grain size 1 px for segmentation, larger minimums are applied in the grain-size statistics.
- Burgers α/α boundary types between variants of one β grain: 10.53°, 60°, 60.83°, 63.26°, 90° (computed in each
  backend from `orientation.Burgers(csBeta, csAlpha)`), tolerance 3°.
- KAM: kernel order 1–3, pairs above 5° ignored. GROD / GOS from the grain mean orientation. GND: α basal /
  prismatic / pyramidal ⟨a⟩ and pyramidal ⟨c+a⟩ systems, Poisson ratio 0.34, gradient stencil "1hop" (D8, D9).

<details><summary>Implementation: grains and maps</summary>

`GrainParams`, `MapParams`, `BURGERS_TYPES` in `backends/base.py`; pymtex `backends/pymtex_analysis.py`
(`calc_grains`, `compute_map`, `gnd_map` with a workaround for a pymtex 1.0.0 bug, D9); MATLAB `+ti64/calcGrains.m`,
`computeMap.m`, `exportGrains.m`. Boundary classification: `ops_ebsd.classify_boundaries`. Conformance:
`tests/conformance/test_phase2.py`.
</details>

### 3.3 Prior-β reconstruction

The method follows the Research Assignment ([docs/beta_reconstruction_method.md](docs/beta_reconstruction_method.md),
port of EBSD_part2.m): noise cleanup, α grains at 1.5° with smoothing, the Burgers orientation relationship (parent
to child), optional refinement of the OR, the **variant-graph** method (or the older graph method) to cluster α grains
into parent grains, voting, merging of similar parent grains (single threshold or progressive), merging of
inclusions, and the fit of every α grain to its parent.

| Parameter | Meaning | Default |
| --- | --- | --- |
| segAngle | α grain segmentation angle | 1.5° |
| method | variantGraph or graph | variantGraph |
| vgThreshold / vgTolerance | variant-graph threshold and tolerance | 5° / 1.5° |
| orMode, orMaxDev | OR: `limit` = refined OR only if ≤ orMaxDev from Burgers, else Burgers; `burgers`; `refined` | limit, 1° |
| mergeMode / mergeThreshold | merging similar parent grains | single, 3° |
| inclusionMaxSize | parent grains of at most this many α grains merged into their surrounding | 5 |
| reconsider | second voting round for α grains left untransformed | off |
| betaLattice | β lattice parameter added when the map has no β phase | 3.32 Å |

Background and threshold ranges: MTEX `parentGrainReconstructor`, variant-graph method (Niessen et al. 2022,
doi:10.1107/S1600576721011560; Hielscher et al. 2022, doi:10.1016/j.mtla.2022.101399); reconstruction 5–8°, merging
about 3° (Yang et al. 2025, doi:10.1016/j.ijlmm.2025.07.009). The deviation of the refined OR from Burgers is always
reported. Ti variants (12 Burgers variants) and packets ({110}β ∥ (0001)α) and the variant-selection statistics are
computed in Python from the backend's result, the same for both backends (D12, D13). Maps with α only get the parent
phase added (D36).

<details><summary>Implementation: prior-β reconstruction</summary>

`ReconParams` (`backends/base.py`, names as in EBSD_part2.m `par`); pymtex `backends/pymtex_recon.py`; MATLAB
`+ti64/reconstruct.m`, `exportRecon.m`; Python-only `modules/recon_analysis.py` (variants, packets, grain shape along
/ across the build direction). Known difference (full JU02 map): the refined OR deviates 0.82° from Burgers in MATLAB
and 1.02° in pymtex, so with orMode `limit` MATLAB uses the refined OR and pymtex Burgers; grain counts and fit differ
accordingly (D12). Conformance: `tests/conformance/test_phase3.py` (three 1000 × 1000 crops, same OR),
`test_phase3_full.py` (full JU02 against the reference), `test_fix682.py` (second voting round).
</details>

### 3.4 Grain size

Rules after ISO 13067 / ASTM E2627: grains with fewer than 5 pixels and grains touching the map edge are excluded from
the per-grain statistics; the method is written next to every number; warnings when the mean used grain has fewer
than 100 pixels or fewer than 100 grains are used (D14).

- **α grains**: equivalent circle diameter (ECD = √(4A/π)), number-weighted and area-weighted (each grain counted in
  proportion to its area). The lath partition is the grains step used (default HAGB 15°).
- **Lath thickness**: minor axis of the second-moment ellipse, and the median linear intercept perpendicular to each
  lath's long axis (laths = aspect ratio ≥ 2).
- **Colonies / packets**: α grains merged across Burgers 10.53° boundaries (mean orientations within 3°).
- **Prior-β grains**: ECD, and width / length relative to the build direction from ASTM E112 mean intercepts across /
  along BD (edge chords counted half), with chord-length distributions and per-grain calipers.
- **Statistics**: mean, SD, median, p10 / p90 and log-normal fits (maximum likelihood, KS test), number- and
  area-weighted; the retained-β fraction of the loaded map, the analysed map and the reconstruction.

<details><summary>Implementation: grain size</summary>

`ops_grainsize.py` (`GrainSizeParams`), Python-only `modules/grain_size.py` (moment ellipse, intercepts, log-normal
fits) on per-grain geometry from each backend (`grain_geometry`: pymtex `PymtexAnalysis.grain_geometry`, MATLAB
`+ti64/grainGeometry.m`; colonies via `merge_colonies`). Conformance: `tests/conformance/test_phase4.py`.
</details>

### 3.5 Texture and ODF

Orientations are taken in the specimen frame (map position from the map sheet, build direction from the sample
sheet; without them the map axes are used and the result says so). The ODF is a kernel density estimate (de la Vallée
Poussin kernel, halfwidth 5° by default); reported: maximum MRD and texture index. Pole figures: α {0001}, {10-10},
{11-20}, {10-11}; β {100}, {110}, {111}; inverse pole figures along the build direction, the beam axis, the width or a
custom direction; equal-area, upper hemisphere, shared colour range. Few grains give a warning: a texture from one map
of large prior-β grains is not representative (D35, D36).

<details><summary>Implementation: texture</summary>

`texture.py` (orientation sets, frames), `ops_texture.py` (`texture.run`, `texture.export_odf`); pymtex
`backends/pymtex_texture.py`; MATLAB `+ti64/odfBuild.m`, `odfEval.m`, `odfExport.m`, `renderTexture.m`. Conformance:
`tests/conformance/test_phase67.py`.
</details>

### 3.6 Elastic constants and Young's modulus

The single-crystal stiffness of α (and of retained β, by area fraction) is rotated into every orientation and averaged:
Voigt (mean stiffness), Reuss (inverse of the mean compliance) and Hill (their mean). Young's modulus is reported along
the build direction, the beam axis, the width or a custom direction, with a bootstrap standard deviation over grains
(200 runs), and as stereographic and 3D plots. Presets (Settings): α default Fisher & Renken 1964
(doi:10.1103/PhysRev.135.A482); alternatives Rossin et al. 2023 (EBM Ti64 by RUS, doi:10.1016/j.ndteint.2023.102803)
and Wielewski et al. 2017 (doi:10.1016/j.actamat.2016.12.026); β default Ti15Mo (Olejnak et al. 2023,
doi:10.1016/j.matdes.2023.112474) as a stand-in, because no constants of the V-rich β of Ti64 were found.
Optional porosity: homogeneous, randomly placed, near-spherical pores (Mori–Tanaka = Hashin–Shtrikman upper bound;
Mori & Tanaka 1973, doi:10.1016/0001-6160(73)90064-3; Hashin & Shtrikman 1963, doi:10.1016/0022-5096(63)90060-7);
elongated lack-of-fusion pores are not modelled (D35, D41).

<details><summary>Implementation: elastic properties</summary>

`elastic.py` (presets, averages, porosity), `ops_texture.py` (`elastic.run`, per-sample table); pymtex
`stiffness_rotate`, MATLAB `+ti64/stiffnessRotate.m`, `renderElastic.m`.
</details>

### 3.7 Stitching and registration

Tiles are placed from the stage positions (stage → image axes chosen from the data; measured default +Y → down,
+X → left on the JSM-IT500HR) and refined by image matching: phase correlation and normalised cross-correlation (NCC)
of the overlaps, sub-pixel refinement at full resolution, weak pairs (NCC < 0.3) rejected, then a global least-squares
solution anchored to the stage, dropping the worst pair while the residual is above 3 px. Rendering places tiles with
sub-pixel accuracy and blends only in a 32-px band around each seam (midline or minimum-difference path), so there is
no ghosting. SE images can use the BSE layout (same image numbers), giving aligned mosaics. The data bar height comes
from the `.txt` (64 / 128 / 256 px at 1280 / 2560 / 5120 px width) (D17, D21, D28, D30).

Registration of BSE images to EBSD maps uses PRIAS (else IQ) as the reference image; this module is not finished
(see [Known limitations](#6-known-limitations--open-points)).

<details><summary>Implementation: stitching and registration</summary>

`modules/stitching.py`, `modules/jeol_strip.py`, `ops_stitch.py`; `modules/registration.py` (stub). Tests:
`tests/unit/test_stitching.py` (synthetic tiles with known sub-pixel offsets), `tests/integration/test_stitching_real.py`
(data/test/stitch and the JU04–JU06 SEM images).
</details>

## 4. Projects, recipe and replay

- A project folder holds `recipe.json` (the steps), `files.json` (linked files and sheets), `gui_state.json` (what is
  shown), `export_log.json`, `outputs/<sample>_<step>/` (results), `exports/<id>/` (exported files and their JSON
  settings), `cache/` (rebuildable) and `.history/` (undo history and the last 20 recipe versions).
- Every write is atomic (temporary file + rename). If the app was closed during a step, it offers to re-run it.
- **Replay** re-runs the recipe into a scratch copy and compares the outputs (hashes for files, values for tables).

## 5. Implementation by backend

<details><summary>Implementation: the two backends and the conformance tests</summary>

- One interface, `backends/base.py` (`AnalysisBackend`, typed parameters, backend-neutral results). pymtex
  (`backends/pymtex_backend.py`, in-process) and MATLAB (`backends/matlab_backend.py`: its own headless MATLAB
  process `-nodesktop -nosplash`, never your open MATLAB; large objects stay in MATLAB, per-pixel arrays move through
  temporary HDF5 files; a dead engine is restarted once with a plain message; code in `matlab/+ti64/`).
- Each backend computes and draws; figures may look slightly different. Shared figure settings (IPF key, colour maps,
  line widths, scale bar, size, DPI) are passed to both renderers.
- MATLAB is unavailable (shown, not an error) when the MATLAB Engine or MTEX is not installed, when
  `TI64_NO_MATLAB=1`, or inside a Sandboxie box (licence error 5201); the engine is then never started.
- Known differences: OR refinement on full JU02 0.82° (MATLAB) vs 1.02° (pymtex) from Burgers (D12); MATLAB's
  halfQuadraticFilter is about 40× slower; MATLAB draws the corrected β IPF key from EBSD_part2.m; scale-bar length
  rules differ (see below); `parula` exists only in MATLAB (pymtex draws viridis); scratch repair is pymtex only.
- Conformance tests (`tests/conformance/`) run each core operation on both backends on the JU02 crops and the full map
  and compare numbers (grain counts, ECD, fit statistics, KAM maps) within stated tolerances; they never compare
  images. They and all other MATLAB tests are marked `matlab` and run only outside the Sandboxie box
  (`scripts\run_tests.py matlab`).
</details>

## 6. Known limitations / open points

- Crack analysis, 4-point-bending stress mapping, BSE ↔ EBSD registration and `.up2` re-indexing are not finished.
- Scratch repair is experimental and pymtex only.
- Elastic constants of the V-rich retained β of Ti64 are not available; the β preset is a Ti15Mo stand-in (D35).
- Prior-β boundaries are ragged at lath scale, so E112 intercepts are much smaller than the per-grain calipers (D14).
- The OIM grain-file format for **Compare with an OIM grain file…** has not been verified on a real export (D14).
- The scale-bar length rule differs between the renderers (pymtex 25 µm vs MATLAB 50 µm on the same figure).
- Legends in SVG exports are embedded raster images (maps and boundaries stay vector).
- The original Hough-indexed JU04 maps, their PRIAS exports and the OIM screenshots of JU04 were lost on 2026-12-04;
  tests that needed them use the reindexed maps or are skipped (the skip names the missing file).
- The build directions of RI02 and RM02 are not yet entered.
