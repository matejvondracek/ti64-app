# Ti64 EBSD/BSE analysis app – user manual

## 1. What the app is for

This app helps you analyse the microstructure of Ti-6Al-4V made by electron-beam melting (EBM). Its input is the
measurements you already have from the scanning electron microscope: EBSD orientation maps (`.ang` files exported
from EDAX OIM Analysis or APEX) and SEM images (backscattered-electron and secondary-electron images from a JEOL
microscope). Its output is what you need for a report or a paper: cleaned orientation maps, grain boundaries, the
prior-β grains reconstructed from the α laths, grain-size statistics, the crystallographic texture, the Young's
modulus that follows from that texture, and seamless mosaics of overlapping SEM images, each as a figure and as
numbers.

The app is built around a few promises that make this work reproducible:

- **Nothing happens to your measurement files.** A project only points to them. The app never copies, changes or
  deletes a measurement file, so the same file can be used in several projects.
- **Every analysis step is written down.** Each time you press **Apply**, the step, its settings, the files it
  used and the software versions are recorded in the project. You can undo any step, change its settings and run it
  again, or replay the whole project later and get the same results.
- **You decide, the app does not guess.** Facts that only you know, such as the build direction of a sample or the
  geometry of a bending specimen, are entered by you. Steps that need them tell you when they are missing.
- **Two calculation engines, one result.** The calculations use MTEX, the standard toolbox for EBSD analysis. You
  can use its Python version (*pymtex*, the default, which needs nothing else) or, if you have it, MATLAB with MTEX.
  Both give the same analysis within small, stated tolerances, so you can choose the one you prefer for a project.

Everything you do is saved immediately; there is no Save button.

Two parts of the planned analysis are not available yet: tracing fatigue cracks and mapping the stress in
4-point-bending specimens. The section [Known limitations](#6-known-limitations) lists what else is missing.

Throughout this manual, lines starting with "▶ Implementation" fold out technical notes: which MTEX functions an
analysis uses and with which settings. You do not need them to use the app.

### 1.1 Quick start

The first analysis of a map takes six steps:

1. **Start the app** from the Start menu or the Desktop shortcut **Ti64 EBSD-BSE**. The window opens on the home
   page shown below.
2. **Create a project.** Press **New Project**, type a name, choose the folder where the project should be kept and
   press **Create project**. The project folder will hold the results; your measurement files stay where they are.
3. **Add your files.** On the **Files** tab, press **Add file** and select one or more `.ang` maps (and SEM images,
   if you have them). Then press **Auto-assign**: the app sorts the files into samples by their names and shows you
   the list to confirm.
4. **Tell the app what it cannot know.** Select a map and open its **Map sheet**. Check the input state (whether the
   map is *raw* or was already *cleaned in OIM Analysis*; the app suggests it from the file name) and, if you know
   it, enter the build direction. You can also do this later; steps that need it will remind you.
5. **Look at the map.** Open the **EBSD** tab. The selected map loads by itself and is shown as an inverse pole
   figure (IPF) map. The sections on the left (Cleanup, Grains and boundaries, Prior-β reconstruction and so on)
   are the analysis steps; each **Apply** runs and records one step.
6. **Export a figure.** Press **Export** under the map, check the file name and the folder under **Save as**, and
   press **Export**.

![The home page](docs/img/home.png)

## 2. Working with the app

The bar at the top of the window is always there. On the left are the five tabs, in the order in which you usually
work: **Files** (add and organise files), **View** (look at SEM images and pattern files), **EBSD** (analyse
orientation maps), **Crack** (not available yet) and **Stitch** (join SEM images into a mosaic). The project name
sits in the middle; clicking it opens the project menu (New project…, Open project…, Rename…, Save copy as…, Show
project folder, Close project). On the right you find the memory use of the app and the computer, the **Help** menu
(?), the **Claude** panel, **Feedback** and the **Settings** gear. The word "Saved" next to the project name confirms
that every change has been written to disk.

### 2.1 Files tab: files and samples

![The Files tab of a new project](docs/img/files_empty.png)

A project is organised as **project → samples → files**. A sample is one physical specimen; its files are the maps
and images measured on it.

**Adding and removing files.** **Add file** links files to the project: EBSD maps (`.ang`), pattern files (`.up2`),
SEM images (`.bmp`, `.tif`, `.png`, `.jpg`) together with the `.txt` file the JEOL microscope writes next to each
image, and text exports from OIM Analysis. The `.txt` files do not appear in the list, because they belong to their
image. **Remove file** only removes the link; the file on disk is never touched.

**Sorting files into samples.** **New sample** adds a sample. **Auto-assign** looks at the name and folder of every
file that has no sample yet (for example `JU04` in `9445_MVH1_JU04_SED_1.bmp`), suggests a sample and shows the list;
nothing changes until you press **Assign checked files**. You can also drag a file onto a sample, or right-click it
and choose "Move to sample" or "New sample for this file". Clicking a sample's name folds its files away.

**Sample sheet and map sheet.** Information about the specimen is entered once per sample, and information about a
single measurement once per file:

- The **sample sheet** (select a sample) holds the material and process, the build direction in the specimen frame
  and, for bending specimens, the 4-point-bending geometry: outer and inner span, width and thickness in mm, and the
  load in N.
- The **map sheet** (select a map) holds what belongs to one measurement: the input state (**raw** or
  **OIM-cleaned**), the build direction in map coordinates (an angle measured from +x towards +y, or a vector), the
  position on the specimen, the role (tension, middle or compression side), a display name, the phases (only needed
  when the crystal symmetry does not decide them) and the PRIAS export that belongs to the map. A map inherits the
  values of its sample; inherited values are shown in grey with "from sample" until you override them.

The app never fills these in by guessing. A map loads, and most steps run, without them; the steps that need a value
say which one and offer **Open map sheet**. If you later change a value that results depend on (the input state, the
build direction, the bending geometry, the position or the file itself), the results that used it are marked as out
of date. Changing a name or a note does not affect any result.

**Indexing label.** When a map looks re-indexed (its name contains "Rescan", or it uses the older OIM phase names),
the app asks once whether it was re-indexed with spherical indexing. Your answer (Spherical, Hough or Not sure) is
kept with the file and written into reports and export descriptions; you can change it later in the file details or
by right-clicking the file.

**Missing and changed files.** If a linked file has been moved, it is shown in grey with **Relocate**. **Find
missing…** first searches the data folder (Settings → Paths), then the folders of the other linked files, with
their subfolders, by file name and size, and relinks every missing file it finds; **Search another folder…** picks
one yourself. Opening a map whose file is missing never fails with an
error: the **EBSD** tab names the missing file and offers **Find missing…** there too. A file that has changed on disk
(different size or date) is flagged.

**Names.** **Display name…** changes only the name shown in the app; **Rename file…** renames the file on disk and
updates the link; **Rename…** renames a sample. Double-click a file (or press Enter) to open it: maps open on the
EBSD tab, images and pattern files on the View tab.

### 2.2 View tab: images, mosaics and pattern files

The View tab shows everything that is not an EBSD map.

**SEM images and mosaics** can be zoomed and panned. Next to the image you see its metadata from the JEOL `.txt`
file: detector, accelerating voltage, working distance, magnification, pixel size and stage position. JEOL images
already carry the microscope's info bar with its own scale bar, so by default the bar is shown and the app's scale
bar is off. For images without an info bar the app's scale bar is on and can be dragged. **Export** saves the image
with these choices.

**Pattern files (`.up2`)** hold the raw diffraction patterns of an EBSD scan and can be tens of gigabytes large. The
app shows the file's header (pattern size, grid, step size and number of patterns) and finds the `.ang` map that was
measured in the same scan, using the scan ID stored in both files. **Compute overview** reads the file once and makes
two maps from it: a pattern-quality map and a "virtual BSE" map (the total intensity of each pattern). By default
every second row and point is used, which is four times faster than full resolution; the result is cached, and a
cancelled run continues where it stopped. Clicking a point loads just that pattern. The app never loads a whole
pattern file into memory.

<details><summary>Implementation: pattern-file overview</summary>

| Step | How | Notes |
| --- | --- | --- |
| Reading | the file is read in chunks of scan rows with `numpy.memmap` / `numpy.fromfile` (unsigned 16-bit patterns) | hexagonal files with the "extra patterns" flag hold one padding pattern per short row, which is skipped; header bytes 42–57 are the scan GUID = `# SCANID` of the matching `.ang` |
| Pattern quality | frequency-inertia image quality of Krieger Lassen (1994), as `kikuchipy.pattern.get_image_quality`: pattern normalised to mean 0 / SD 1, \|FFT\| weighted by the squared frequency, IQ = 1 − inertia / inertia_max | computed after the background correction kikuchipy recommends: static background (mean of ~4000 patterns) subtracted, dynamic background removed with a Gaussian high-pass (σ = pattern width / 8) in the Fourier domain; kikuchipy: [doi:10.5281/zenodo.3597646](https://doi.org/10.5281/zenodo.3597646) |
| Virtual BSE | mean raw intensity of the whole pattern | the detector as one diode |
| Subsampling | every n-th scan row and point (default 2: half the file read, a quarter of the patterns evaluated) | on a hex grid the kept points form a hex grid again |

Neither MTEX version reads `.up2` files. For indexing, the patterns are handed to PyEBSDIndex (`patsin=`) or kikuchipy
(a lazy array) in file order.
</details>

### 2.3 EBSD tab

![EBSD tab without a map](docs/img/ebsd_no_map.png)

The EBSD tab is where the analysis happens. The **sections** on the left are the analysis steps. The **map** is in the
middle, and the **History** of the steps is on the right (the History button shows and hides it). Above the map you
choose the sample and file and the kind of map, switch overlays on and off and pick a drawing tool. The row of map
tabs (**Map**, **prior β**, **Results**, **Pole figures**, **Inverse pole figures**, **Elastic**) switches between the
measured map, the reconstruction and the result figures; **prior β** appears once a reconstruction exists. Under the
map are **Export** and **Compare to original**: hold the latter with the mouse (or Space / Enter) to see the map as it
was before the last cleanup step.

**How the sections work.** Every section ends with an **Apply** button, and one Apply is one recorded step. The fields
of a section start with the values of the step you applied last. If you change a value but do not apply it, the
change is kept as a draft and the section is marked **● changed, not applied**. Other marks are "applied HH:MM" and
"stale", which means that something the step depended on has changed since. If you apply the same operation twice in a
row, the second run **replaces** the first one instead of adding a new step, which makes it easy to try out values;
Undo brings the previous version back. The app only offers what exists: the boundary overlays appear after grains
were computed, the **prior β** tab after a reconstruction, and so on.

One step, scratch repair, only exists in pymtex. If your project uses MATLAB, the app says so and offers **Run with
pymtex** for that one step; the project keeps its engine.

#### Loading a map

The selected map loads by itself when you open the tab; the progress is shown in the map area. **Load again** reloads
it, for example after you changed the input state on the map sheet, and **Map sheet** takes you to the sheet on the
Files tab. The phases are recognised by their crystal symmetry (hexagonal = α, cubic = β), not by their names, so maps
from APEX with names such as "Ti (Titanium, alpha)" work the same way as older exports.

#### Cleanup

Raw EBSD maps contain wrongly indexed points (noise) and points that could not be indexed (voids). The **Cleanup**
section removes them in separate operations. Each operation has its own Apply and works on the result of the
operation before it, so you choose the order and can check every step with **Compare to original**. The loaded map
itself is never changed.

The quickest start is **Add default cleanup**, which adds the usual sequence for the map's input state:

- for a **raw** map: CI threshold, then noise-grain removal, then void fill;
- for a map **already cleaned in OIM Analysis**: noise-grain removal and void fill only (OIM has already changed the
  confidence index, so a CI threshold would remove good points).

All operations and their default settings:

| Operation | What it does | Settings: default (other choices) |
| --- | --- | --- |
| CI threshold | Points whose confidence index (CI) is below the threshold become "not indexed". | CI threshold: 0.1 |
| Wild-spike removal | Single points whose orientation differs from all their neighbours become "not indexed". | spike angle: 5° |
| Noise-grain removal | Tiny "grains" of a few points are treated as noise and removed; by default the removed points then take the orientation of the grain around them. | grain angle: 3°; largest noise grain: 2 points; fill removed points: on (off: leave them not indexed) |
| Void fill | Small groups of not-indexed points take the orientation of the neighbouring grain most of their neighbours belong to. | largest void: 4 points; grain angle for the vote: 3° |
| Grain dilation | As in OIM Analysis: points that belong to no grain of the minimum size are grown into from the neighbouring grains. | tolerance angle: 5°; minimum grain size: 2 points; grain must span several rows: off; single iteration: on (off: repeat until nothing changes) |
| Grain CI standardization | As in OIM Analysis: every point of a grain gets the grain's mean CI. | tolerance angle: 5°; minimum grain size: 2 points; mean CI (or the grain's maximum CI) |
| Smoothing | Reduces the scatter of orientations inside grains without blurring across grain boundaries. | strength: 0.5; no smoothing across misorientations above 15° |

**highlight not-indexed points** colours the points that are still not indexed magenta, so you can see what is left.
The method behind these operations is explained in [3.1](#31-reading-the-data-and-cleaning-it-up).

#### Scratch repair (experimental)

Polishing scratches leave a band of badly indexed points across a map. Scratch repair fills such a band from both
sides. It needs a current prior-β reconstruction of the map, and it is only available with pymtex: without one, or
when the map changed after it, the app refuses and says which step to run. The repair uses the orientation
relationship that reconstruction used (Burgers or the refined one).

Draw a line along the scratch. **Preview** shows the band that will be repaired; the app suggests a band width from
the drop in pattern quality and confidence index across the line. **Apply** then fills the band: the prior-β grains on
both sides are continued straight across the band (where a prior-β boundary crosses the scratch, it is joined straight
from one side to the other), and inside each filled β grain the α laths are continued along their own direction, using
only the α orientations that this β grain can produce. Repaired points are marked in the legend (optionally in cyan)
and can be left out of the texture and elastic results. **Only damaged points** (on by default) keeps every point
inside the band that is already well indexed (confidence index at or above **CI below** and consistent with its β
grain) and refills only the others.

#### Map types, colours and overlays

The map selector above the map offers:

- the measured quantities: **IPF** (orientation colours), **phase**, **CI** (confidence index), **IQ** (image
  quality), **Fit** and, if available, **PRIAS** (from the file or a linked PRIAS export);
- local misorientation maps: **KAM**, **GROD**, **GOS** and **GND**, computed the first time you choose them with the
  settings of the section **KAM / GROD / GOS / GND** (see [3.2](#32-grains-boundaries-and-local-misorientation));
- after a reconstruction: the **prior-β IPF**, the **reconstruction fit**, the **variant** and the **packet** maps.

The section **Map colours** sets how orientations are coloured, per phase. The defaults are the OIM-like TSL colour
key for α and the HKL key for β, both with the reference direction Z (out of the map). You can choose another key
(HKL, TSL, HSV = the MTEX default, or Spot), another reference direction (X, Y, Z, the build direction or any vector),
the colour of not-indexed points and the colour ranges of value maps. **IPF key** shows the colour key; **Save as
default** uses the current choices for all new maps.

The **Overlays** menu draws boundaries on top of the map: high-angle and low-angle grain boundaries (HAGB, LAGB), α/β
interfaces, the Burgers boundary types, prior-β boundaries and drawn crack paths, each with its own colour and line
width.

**Legends** (scale bar, colour bar or IPF key) are switched on in the toolbar above the map and can be dragged and
resized on the map; an export places them exactly where you put them and at the same size. The **Style** button in
the same toolbar opens **Legend style and layout**; its **Style…** entry of each legend sets:

- **Size** in % of the map width (**auto** keeps the default size);
- the box, its colour and opacity, or **MTEX look** for a colour bar (no box, black text, as MTEX draws it);
- the **Title** of a colour bar, filled in with the quantity and its unit (for example "KAM (°)"); clear your own
  text to get that default back;
- the font, from a scrollable list of every font installed on the computer, and its size;
- for the scale bar also its style and length (the defaults for new maps are under **Settings → Scale bar**).

The colour map of a value map (KAM, CI, IQ, fit) is chosen per map under **Map colours → colour map**: viridis,
turbo, jet, plasma, inferno, cividis, gray or parula. Parula exists only in MATLAB; with the pymtex backend the app
says so and draws viridis instead.

For hexagonal-grid maps the viewer draws each measurement as a regular hexagon once it is at least 8 screen pixels
wide, and as a fast brick pattern when you are zoomed out. Hovering over the map shows the probe, as in the OIM status
bar: row and column, x and y, the Euler angles as written in the file and in the app's frame, IQ and CI.

#### Grains and boundaries

The section **Grains and boundaries** divides the map into grains. By default a grain boundary is a high-angle
boundary of at least 15°; inside a grain, boundaries between 2° and 15° are drawn as low-angle boundaries. Both angles
can be changed. On the **prior β** tab the same section divides the reconstructed β map into grains. In addition,
every boundary between two α grains is labelled with the nearest Burgers boundary type (10.53°, 60°, 60.83°, 63.26° or
90°; within 3°), which shows which α laths come from the same β grain. More in
[3.2](#32-grains-boundaries-and-local-misorientation).

#### Prior-β reconstruction

The α laths in the map were all once part of larger β grains. The section **Prior-β reconstruction** rebuilds these
prior-β grains. **Apply** runs the reconstruction with the settings in the section and opens the **prior β** tab.
Because the result depends on how strongly neighbouring candidate grains are merged, **Run sweep** tries several
merge settings at once and shows the results side by side in a table with thumbnails, so that you can choose the
setting for each map. The figures of a reconstruction (parent-grain IPF map, fit map, variants, packets, boundary
misorientations and histograms) appear on **Results**. The method and the effect of each setting are explained in
[3.3](#33-prior-β-reconstruction).

A reconstruction made with MATLAB is also drawn by MATLAB. When MATLAB is not available, the map area says so and
offers **Reconstruct with pymtex**.

#### Grain size

The section **Grain size** measures the grains of the map tab it is started from: on **Map** the α grains, laths and
colonies; on **prior β** the prior-β grains. The results are tables (CSV files and one Excel workbook) and histograms
with fitted log-normal distributions on **Results**; the bin width and the range shown can be adjusted. **Compare
with an OIM grain file…** compares the α grain sizes with a grain-file export from OIM Analysis, using the same rules
on both sides. The rules are described in [3.4](#34-grain-size).

#### Texture and Young's modulus

The section **Texture** computes the orientation distribution function (ODF) and draws pole figures and inverse pole
figures. By default it uses the α orientations of the whole map, every measurement point weighted by its area, and
draws density plots; you can instead use the reconstructed β orientations, an ROI or all maps of a sample, count each
grain once, and show the individual orientations as points (scatter) or both. The figures appear on **Pole figures**
and **Inverse pole figures**; **Export ODF…** saves the ODF as a text file that MTEX can read again. Details in
[3.5](#35-texture).

The section **Elastic properties** turns that texture into elastic constants of the polycrystal: the Voigt, Reuss and
Hill averages and the Young's modulus along the build direction, the beam axis, the width or a direction you enter,
each with an uncertainty from resampling the grains. By default retained β is included by its area fraction, there is
no porosity correction and 200 resampling runs are made. The plots (stereographic projection and 3D surface) are on
**Elastic**, together with a table for the whole sample. The single-crystal constants are chosen in Settings, see
[3.6](#36-elastic-constants-and-youngs-modulus).

#### Annotations, ROIs, cropping and comparison with OIM

The section **Annotations and ROIs** lets you draw on the map: texts, arrows, lines, polylines, points, crack paths and
regions of interest (rectangles or polygons). Annotations are recorded and can be undone like any other step. An ROI
can limit the texture, the elastic results and exports to a region, and **Crop** makes a new map from the points
inside an ROI (with their original coordinates).

An ROI always lies on the map: a rectangle drawn past an edge ends at that edge, and an edge drawn within a few
screen pixels of the map edge snaps onto it. To change an ROI rectangle afterwards, choose **pan / zoom** in the
**tool** list and click the rectangle: drag a corner or edge handle to resize it, or the round handle in the middle to
move it; click beside it to finish. In **Annotations and ROIs** every ROI rectangle also has **x**, **y** (top-left
corner), **width** and **height** in µm: type the values and click ✓. Every change is a step in the History panel and
can be undone.

The section **Compare with an OIM image** checks the orientation of the map: **Choose image and compare…** looks for
the map in an image exported from OIM Analysis, tries all 8 flips and rotations and shows the best match side by side.

#### History

The History panel lists the steps of the selected map and tab. Select a step to see its settings, the files it used and
the files it made; edit the settings and press **Re-run with these parameters** to run it again. **Undo** and **Redo**
are here and in the top bar.

You can also change the order of steps by dragging one onto another; if the new order is not possible, the app tells
you why, otherwise the steps are run again from the first one that moved. Right-clicking a step deletes it; if other
steps depend on it, you choose between **Delete them too** and **Keep them, mark stale**. **Delete all steps…** and
**Delete stale steps…** clean up in one go.

**Replay** runs the project's steps again, all of them or up to a chosen step, optionally with the other calculation
engine and with or without stale steps. **Run a recipe file…** applies the steps of another project, and **Restore
this version** goes back to an earlier state of the project (the last 20 are kept).

**Compare backends** runs one step with both pymtex and MATLAB and shows all numbers side by side (differences above
1 % are highlighted) together with both figures. It needs MATLAB.

### 2.4 Stitch tab: SEM mosaics

The Stitch tab joins overlapping SEM images from the JEOL JSM-IT500HR (`.bmp` + `.txt`) into one large mosaic per
detector.

**Choosing the images.** Pick **All images of sample …**, a folder, or single files. The app reads the detector, pixel
size, magnification, stage position and rotation of every image from its `.txt` file and groups the images into
**stitch sets**: images of the same magnification and pixel size whose positions overlap. Backscattered-electron
images ("BED-C") and secondary-electron images ("SED") are never mixed, and images of different magnifications are
never joined.

**Arranging and stitching.** The **Arrange** view shows the tiles at their stage positions. You can drag tiles, **Lock**
the ones that are right, or switch off **Stage positions** to place the tiles from the image content alone. **Stitch**
then fine-tunes every position within a search radius around the arrangement and renders the mosaic.

**Checking the result.** The mosaic opens zoomable; you can show the tile borders (coloured by how well each tile
matched) and the seams. Click a tile to nudge it or leave it out, then **Re-stitch**. The **Overlaps** view shows how
much misalignment is left in each overlap.

**Info strip and export.** The mosaic can have no info strip, keep the original JEOL data bar (only for a single column
of images) or get a newly drawn strip. **Export** writes a TIFF (a BigTIFF with reduced-size levels when the mosaic is
large) or a PNG; **Open on the View tab** shows the mosaic there. The method is described in
[3.7](#37-stitching-sem-images).

### 2.5 Crack tab

Not available yet. The Crack tab will trace fatigue cracks on BSE and EBSD maps and relate them to the
microstructure and to the bending stress. Crack paths can already be drawn as annotations on the EBSD tab and shown
with the crack overlay.

### 2.6 Exporting figures

**Export** opens the same dialog on the EBSD, View and Stitch tabs and when you right-click a figure on **Results**.
The dialog starts with the defaults below; every choice is shown with the size of the resulting file before you
export.

| Choice | Default | Other choices |
| --- | --- | --- |
| Format | PNG | TIFF, SVG, PDF |
| Resolution | native: one pixel per measurement step, square pixels, true proportions | 2×, 4× or 8× (from 4× on, hexagonal maps are drawn as regular hexagons); a figure of a given width in mm at a given DPI (default 120 mm at 600 DPI); an exact width or height in pixels; "raw grid" (one pixel per measurement point, which squashes hexagonal maps; only for checks) |
| Region | the whole map | the current view, or an ROI; optionally cut off the jagged edges of a hexagonal map |
| Include | what the map shows: its overlays, its annotations (if it has any) and the legends you placed | switch each of them off |

The dialog shows the final size in pixels and in µm and an estimate of the file size. After the export, a message gives
the real size and a **Show** button that opens the folder.

**Where the file goes.** The folder under **Save as** is, in this order of preference, the folder of the last export of
this map, the last export folder of the project, or your Pictures folder; **Browse…** chooses another one. If the
folder does not exist or cannot be written to, the dialog says so under **Save as** and offers **Use the project's
exports folder**; nothing is written until a usable folder is chosen. An existing file is never overwritten without
asking: you can rename the new file to the next free number or overwrite. **Earlier exports** lists the last exports of
the map with **Export again**, which repeats an export with exactly the same settings.

**File names** are built from what the export contains, and each part can be switched off under **Name parts**:
`<name>[_repaired]_<KIND>[_GB][_ROI-<roi>|_crop][_<range>][_scale|_scale_directions][_colourbar][_legend][_annotations][_<resolution>]`.
For example, `JU02_microstructure_IPF_GB_scale_8x_resolution.png` is the IPF map of JU02 with grain boundaries and a
scale bar at 8× resolution; `JU02_KAM_scale_colourbar_native_resolution.png` is a KAM map with a scale bar and its
colour bar. The ROI part is `_ROI-<name>`, or just the name when it already starts with "ROI" (an ROI called ROI1
gives `_ROI1`, one called crack gives `_ROI-crack`). Under **Include** each placed legend (colour bar, IPF key) can be left out of the export. Every export also writes a small description file (JSON) with all its settings into the
project and adds a line to the project's export log, which is what **Export again** uses.

**How the pictures are made.** In a pixel export (native, 2×–8×, exact size), every measurement gets the colour the
calculation engine gave it, and a pixel belongs to the picture only if its centre lies inside the map, so there is no
empty row or column at the edges. Figures of a given width in mm are drawn by the engine that computed the map. SVG
maps are true vector graphics: every measurement is a hexagon or square, neighbours of exactly the same colour are
joined into one shape, boundaries are lines and legends are shapes and text. Legends are drawn the same way for both
engines and sized in points, so a 60 mm figure has the same legend at every DPI. The scale bar has the length you
typed or, by default, the longest round length (1, 2 or 5 × 10ⁿ µm) that fits the box you drew. Files are written to a
temporary name first and renamed when complete, so a failed export never leaves half a file.

<details><summary>Implementation: figure rendering</summary>

| Step | MTEX (MATLAB) | pymtex | Notes |
| --- | --- | --- | --- |
| IPF colours | `key = feval(keyName, cs); key.inversePoleFigureDirection = vector3d(v); key.orientation2color(ori)` with `ipfTSLKey`, `ipfHKLKey`, `ipfHSVKey` or `ipfSpotKey` | `getattr(mtex, keyName)(cs, ipfDirection=vector3d(*v))` | for β with `ipfHKLKey`, MATLAB draws the key with the colour angle wrapped so there is no sliver along [001]–[101]; pymtex's HKL key has no sliver; per-pixel colours of the four keys agree to ≤ 4·10⁻⁴ |
| Value maps | colour map with 256 entries (`feval(cmap, 256)`) | `ebsd.plot(values, colormap=…, colorRange=…)` | `parula` exists only in MATLAB; pymtex draws `viridis` instead |
| Map image | the map as one image (`image()`): each hexagonal cell as two half-width columns, odd rows shifted; regular hexagons for exact exports at ≥ 4 pixels per step | `ebsd.plot(rgb, micronbar="off")`; exact exports with `backend="raster"` | MATLAB maps are drawn y down (`set(ax, 'YDir', 'reverse')`) |
| Saving | `exportgraphics(f, out, 'Resolution', dpi, 'BackgroundColor', 'white')`; vector PDF `'ContentType', 'vector'`; SVG `print -dsvg -vector`; exact sizes with `print(…, '-r<dpi>')` | matplotlib `savefig(out, dpi=dpi, bbox_inches="tight")` | the app adds the legends afterwards, identically for both |
| IPF key image | `plot(key)` (corrected β key as above) | `key.plot()` | |

The background of pixel exports is white; the MCP tool `export_map` and the command line also offer `background="black"` or `"transparent"`.
</details>

### 2.7 Settings

The gear at the right of the top bar opens **Settings**. Every change is saved at once. Most settings are your personal
preferences and apply to all projects; the calculation engine is chosen per project.

![Settings: calculation engine and IPF colour key (taken on a computer where MATLAB cannot run)](docs/img/settings_backend.png)

| Setting | Default | Other choices |
| --- | --- | --- |
| **Analysis backend** (per project) | pymtex | MATLAB, if installed. An engine that cannot run on this computer is shown with the reason. Switching never hides or invalidates earlier steps: each keeps the label of the engine that computed it. |
| **IPF colour key per phase** | α: TSL key (OIM-like colours, listed as ipfTSLKey); β: HKL key (ipfHKLKey); reference direction Z; key drawn in figures | HSV key (the MTEX default) or Spot key; reference direction X, Y, the build direction or a vector; key not drawn |
| **Figure style** | colour map for CI / IQ / fit: parula (drawn as viridis by pymtex); for KAM: turbo; boundary lines 1 pt, black; figure width 12 cm at 600 DPI; not-indexed points white; untransformed α on prior-β maps grey | other colour maps, widths, colours and sizes |
| **Scale bar** | the default for every new map, image and export | style, length, box |
| **Parent β phase** | lattice parameter 3.32 Å, used when a map has no β phase | another value |
| **Elastic constants** | α: Fisher & Renken 1964; β: Ti15Mo as a stand-in | the other presets listed, with source and DOI; **Reset to the literature values** |
| **App** | theme as Windows; **Update dependent results automatically** on | theme Light or Dark; off: out-of-date results are only marked and updated when you press **Update** |

![Settings: figure style](docs/img/settings_figure.png)

Further down are the **Claude panel** settings, **Paths (this machine)** (the MTEX folder, MATLAB, the literature
folder, the data folder and the cache), **Feedback**, and the disk space the project uses, with **Clear cache**.
Clearing the cache is safe: results are computed again from the recorded steps when they are needed.

### 2.8 The Claude panel and reports

**Claude** in the top bar (with a project open) opens your own Claude Code in a panel on the right of the window. It
can only use the app's own tools: it can read the project, run analysis steps (recorded like yours and marked "by
Claude" in the History, so you can undo them), change the view, draw annotations, export, and read this manual. It asks
before it deletes anything, changes settings or links files. The panel shares the usage limits of your other Claude
Code sessions; the rest of the app never needs it.

When something does not work as expected, **Help > Save report for Claude…** (Ctrl+Shift+R) writes a report with your
description, what you were doing, the last lines of the log and, if you like, a screenshot into the `reports/` folder,
where Claude Code can read it. **Feedback / GitHub issue…** prepares a GitHub issue instead; what you type there is
kept until you send it, even if you close the dialog. File paths are shortened
to file names, and no measurement data are included. **Open the reports folder** and **Open the log folder** are in
the same menu.

![The Help menu](docs/img/help_menu.png)

## 3. Methods

This chapter explains what the analysis steps compute and why, so that you can describe the method in a report and
judge the results.

### 3.1 Reading the data and cleaning it up

**Reference frame.** The `.ang` files exported by EDAX (often measured on a hexagonal grid) are read in the same way
by both engines, with the EDAX convention "setting 2". The map frame has x to the right and y downwards, and maps are
drawn with x pointing east and z pointing into the screen. This frame was checked against OIM Analysis on single
points (Euler angles, IQ, CI, crystal direction) and on whole IPF maps.

**Phases.** α and β are recognised by their crystal symmetry, hexagonal (Laue class 6/mmm) for α and cubic (m-3m) for
β, and are named "Ti (alpha)" and "Ti (beta)"; other phases keep their names. In the APEX exports the Fit column is
constant (180) and the SEM signal is 0, so only CI and IQ carry information. PRIAS images come from separate text
exports of OIM Analysis (`<map>_prias.txt`) when the map itself does not contain them.

**Input state.** Whether a map is raw or was already cleaned in OIM Analysis decides the default cleanup. A raw map
first loses all points with a CI below 0.1, then the noise is removed. An OIM-cleaned map skips the CI threshold,
because OIM's cleanup has already changed the CI values, and only the noise is removed. The input state is part of
every stored result, so changing it later recomputes everything that depends on it.

**Noise and voids.** To find noise, the map is divided into grains with a 3° threshold, using all points, including
the not-indexed ones, and without letting grains grow into not-indexed regions. In this way a void stays a region of
its own and can be measured. Indexed "grains" of at most 2 points are wrong orientations and are removed;
not-indexed regions of at most 4 points are filled. Retained β is kept by this rule, but β grains of only one or two
points are removed together with the noise.

**Filling.** A removed point or a small void takes the orientation of the grain that most of its neighbours belong to
(ties are broken in a fixed order of neighbours), and this is repeated until the region is filled. Grain dilation
follows OIM Analysis: points that do not belong to a grain of the minimum size are grown into from the neighbouring
grains, one layer per iteration.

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

Loaded and cleaned maps are cached per engine in the project, keyed by the file, the input state and the settings.
</details>

### 3.2 Grains, boundaries and local misorientation

**Grains.** By default an α grain is a region bounded by misorientations of at least 15° (high-angle boundaries).
Boundaries between 2° and 15° inside a grain are low-angle boundaries. Each grain may be as small as one point;
minimum sizes are applied later, in the grain-size statistics. Only boundaries between points of the same phase get a
misorientation angle.

**Burgers boundary types.** When a β grain transforms, its α laths take up to 12 orientations, the variants of the
Burgers orientation relationship ({110}β ∥ (0001)α, ⟨111⟩β ∥ ⟨11-20⟩α). Two variants of the same β grain are
misoriented by one of five angles: 10.53°, 60°, 60.83°, 63.26° or 90°. Every boundary between two α grains is labelled
with the nearest of these types; within 3° it counts as that type. Boundaries of these types are therefore boundaries
between laths of the same prior-β grain.

**Local misorientation maps.** These maps show how much the orientation changes over short distances, a sign of
plastic deformation:

- **KAM** (kernel average misorientation) is the mean misorientation of a point to its neighbours. By default only the
  nearest neighbours are used (order 1; orders 2 and 3 reach further), and pairs misoriented by more than 5° are
  ignored, because they are grain boundaries.
- **GROD** (grain reference orientation deviation) is the misorientation of each point to the mean orientation of its
  grain, and **GOS** (grain orientation spread) is the average GROD of a grain.
- **GND** (geometrically necessary dislocation density, α only) estimates the density of dislocations needed to
  produce the measured lattice curvature. The curvature is fitted with the dislocations of the α basal, prismatic ⟨a⟩,
  pyramidal ⟨a⟩ and pyramidal ⟨c+a⟩ slip systems, choosing the combination with the lowest total line energy (edge
  dislocations weighted 1, screw dislocations 1 − ν with Poisson's ratio ν = 0.34). By default the curvature is taken
  from the nearest neighbours; one-sided or full differences are the alternatives.

<details><summary>Implementation: grains and maps</summary>

| Step | MTEX (MATLAB) | pymtex | Notes |
| --- | --- | --- | --- |
| Grains | `calcGrains(ebsd, 'angle', [15 2]*degree, 'alpha', 3.1, 'minPixel', 1)` | `calcGrains(ebsd, angle=[15*degree, 2*degree], alpha=3.1, minPixel=1)` | `alpha` = 3.1 is the MTEX default for gridded maps, passed explicitly. Only the grain id of each point is kept: `calcGrains` also marks not-indexed points inside a grain as indexed, and the app does not use that changed map |
| HAGB / LAGB | `grains.boundary` / `grains.innerBoundary`; `angle(gb.misorientation)` for same-phase segments | same properties | not-indexed points next to a void can go to a different grain in the two engines: boundary lengths differ by ≤ 0.25 % |
| Burgers types | `p2c = orientation.Burgers(csBeta, csAlpha); oc = variants(p2c, orientation.id(csBeta)); mori = inv(oc(1)) .* oc(2:end)`; nearest type by `angle(mori, type)` | same calls | angles rounded to 0.01° |
| Colonies | neighbouring α grains within 3° of the 10.53° type merged: `merge(grains, pairs, 'calcMeanOrientation')` | `grains.merge(pairs=pairs)` | used by the grain-size statistics |
| KAM | `ebsd.KAM('order', 1, 'threshold', 5*degree)` | `ebsd.KAM(order=1, threshold=5*degree)` | not-indexed points NaN |
| GROD | `calcGROD(ebsd, grains)`, `angle` | `ebsd.calcGROD(grains)` | per phase |
| GOS | grain mean of GROD (`accumarray`) | `numpy.bincount` | not the MTEX `GOS` property |
| GND | `sS = [slipSystem.basal(cs), slipSystem.prismaticA(cs), slipSystem.pyramidalA(cs), slipSystem.pyramidalCA(cs)]; sS = sS.symmetrise('antipodal'); dS = dislocationSystem(sS)`; `dS(dS.isEdge).u = 1; dS(dS.isScrew).u = 1 - 0.34`; `kappa = ebsd.curvature('stencil', '1hop')`; per chunk of 50 000 points `[rho, f] = fitDislocationSystems(kappa, ori*dS)`, GND = `f * sum(abs(rho .* dS.u), 2)` | each family symmetrised (`antipodal=True`) and concatenated (24 edge + 9 screw systems); `ebsd.curvature(stencil="1hop")`; `fitDislocationSystems(curvatureTensor(…), ori*dS)` per chunk of 250 000 points | the formula of `calcGND`, written out. pymtex 1.0.0 takes the known curvature components from the first point, so a first point without curvature gave ρ = 0 everywhere; the app fits only points with complete in-plane curvature. With "1hop" both engines agree per point (relative 2·10⁻⁷); "oneSided" differs (median 26 %) because the engines choose different difference vectors |
</details>

### 3.3 Prior-β reconstruction

**The idea.** At high temperature Ti-6Al-4V is β, a body-centred cubic phase. On cooling, each β grain transforms into
α laths, which are hexagonal. The laths do not take random orientations: they follow the Burgers orientation
relationship ({110}β ∥ (0001)α and ⟨111⟩β ∥ ⟨11-20⟩α), which allows 12 orientations per β grain, the **variants**.
Because every α lath still carries the information about its parent, the β grains that existed before the
transformation, the **prior-β grains**, can be reconstructed from the α map. The app does this with MTEX's parent-grain
reconstruction and the variant-graph method of [Niessen et al. 2022](https://doi.org/10.1107/S1600576721011560) and
[Hielscher et al. 2022](https://doi.org/10.1016/j.mtla.2022.101399).

**The steps.** The reconstruction runs through the following steps. The names in bold are the fields of the section,
followed by their default values.

1. **Noise cleanup.** Very small grains (at most 2 indexed points) and small voids (at most 4 points) are removed
   first, so that they do not become parent grains of their own.
2. **α grains.** The map is divided into α grains with a small angle, **α grain angle** = 1.5°, and the grain
   boundaries are smoothed. The small angle keeps neighbouring variants apart; a larger angle would merge laths of
   different variants and make the parent orientations less certain.
3. **Orientation relationship (OR).** The reconstruction uses the ideal Burgers relationship
   ({110}β ∥ (0001)α, ⟨111⟩β ∥ ⟨11-20⟩α) unless you decide otherwise. **Check OR refinement** (box **Orientation
   relationship** in the section) fits the relationship to the boundaries between the α grains of this map, starting
   from Burgers, with the same noise cleanup and α grains as the reconstruction, and reports how far the fitted
   ("refined") relationship is from Burgers in degrees. **Details** under the result shows the refined relationship
   as parallel planes and directions, how many grain pairs it was fitted on and how well each relationship fits them
   (the median misfit of the α/α grain pairs to the nearest misorientation the relationship predicts). Then the
   button below the result switches between **Burgers OR** and **Refined OR**; its label always shows the
   relationship in use, and the line under the section title shows it too when the section is closed. For α/β
   Ti-6Al-4V a refined relationship is normally within 1–2° of Burgers. If the refined relationship does not fit the
   boundaries better than Burgers, or lies more than 5° from it, the fit has failed (too few suitable boundaries, a
   deformed or damaged map): the box shows **⚠ OR refinement failed – Burgers kept**, the switch stays on Burgers and
   the reconstruction uses Burgers. The check and your choice are recorded with the reconstruction, so a
   replay uses the same relationship. When the map (a cleanup, a scratch repair, a new load) or the α grain angle
   changes, the check becomes outdated and the reconstruction falls back to Burgers until you run the check again.
   **Run sweep** and the scratch repair use the same relationship. The two engines fit slightly differently (on JU02
   0.82° in MATLAB and 1.02° in pymtex); the angle shown is that of the engine used.
4. **Variant graph.** α grains whose misorientation matches two variants of one common parent are linked in a graph.
   **threshold** (5°) sets how closely they must match, **tolerance** (1.5°) how much scatter is accepted. A larger
   threshold links more grains: you get fewer, larger parent grains, but also a higher risk of joining two different
   parents. Thresholds of 5–8° are typical for Ti-6Al-4V ([Yang et al. 2025](https://doi.org/10.1016/j.ijlmm.2025.07.009)).
5. **Clustering and voting.** The graph is divided into clusters, each one a candidate parent grain, and every α grain
   receives the parent orientation with the most votes. The **method** field offers the older "graph" method as an
   alternative to the default "variantGraph"; it is kept for comparison.
6. **Merging.** Neighbouring parent grains whose orientations differ by less than the **merge threshold** (3°) are
   merged. With **merge** = single (the default) this happens once at that threshold; with progressive it happens in
   steps of 0.5° from 1° up to the threshold, which joins fewer unrelated grains. Finally, parent grains smaller than
   5 points that lie inside another grain are merged into it. A merge threshold of about 3° is typical
   ([Yang et al. 2025](https://doi.org/10.1016/j.ijlmm.2025.07.009)).
7. **Second vote** (off by default). With **reconsider left-over grains** switched on, α grains that are still
   untransformed get another vote from their neighbours (with its own **threshold**, default 2.5°).
   **Minimum grain size** (off by default). With **merge β <** above 0, every reconstructed β grain smaller than
   that is merged into a neighbouring β grain and takes its orientation; its α points then get the closest α variant
   of that orientation, and the fit map shows how well they fit. The **px | µm** switch next to the field says what
   the size is: **px** = the number of map points, **µm** = the equivalent circle diameter (the diameter of a circle
   with the grain's area; a long thin grain has a much smaller diameter than its length). **into neighbour by**
   chooses which neighbour: **boundary** (the one sharing the longest boundary, default) or **orientation** (the one
   with the closest β orientation). A neighbour that is large enough itself is always preferred; a small grain that
   touches no other β grain stays. **merge α (no β) <** does the same for the α grains that got no β orientation:
   smaller ones become part of a neighbouring β grain (**orientation** = the β grain with an α variant closest to
   the α grain). A chain of small α grains is followed until it reaches a β grain. **Results** lists how many grains
   were merged and how many α grains without β orientation are left: below the limit (they touch no β grain, e.g.
   surrounded by removed noise or the map edge) and above it.
8. **Parent map.** Every point receives the orientation of its parent grain and a **fit**: the misorientation between
   the measured α orientation and the nearest ideal variant of its parent. Points that were removed as noise in step 1
   take the parent grain they lie in. A map without a β phase gets one added, with a lattice parameter of 3.32 Å
   (changeable in Settings).

**What you see.** The **prior β** tab shows the parent-grain map in IPF colours. On **Results** you find:

- the fit map, the variant map (variants 1–12) and the packet map (packets 1–6; a packet is a group of variants that
  share the same {110}β ∥ (0001)α plane);
- a summary: the relationship used and its deviation from Burgers, the number of parent grains of at least 5 µm and of
  all fragments, the reconstructed area fraction, the mean fit and the share of points fitting worse than 3°, the
  area-weighted mean grain size and the variant and packet statistics;
- a histogram of the misorientations between neighbouring candidate parents before merging, which shows where a merge
  threshold falls;
- the boundary-misorientation map, where the final boundaries are grey and merged boundaries of at least 1.5° are
  coloured, so over-merging shows up as coloured lines inside grains;
- the grain-size histogram of the parent grains.

**Choosing the merge setting.** The merge threshold has the largest effect on the result, and the best value differs
from map to map. **Run sweep** therefore repeats only the merging for several settings (by default single 0.5°, 3°, 6°
and 8°, and progressive 3°) and reports for each of them the number of grains of at least 5 µm, the area-weighted
mean size, the **bridged steps** (the share of boundary length above 4° that ends up inside a final grain, a measure
of over-merging) and the **split noise** (the share of boundary length below 1° that stays a final boundary, a measure
of under-merging). On a full map of sample JU02 (2.6 million points) the sweep gave 768 grains of at least 5 µm at
0.5°, 46 at 3°, 26 at 6°, 22 at 8° and 126 with progressive merging up to 3°. A higher threshold gives fewer, larger
grains that fit their α laths less well; progressive merging fits better but leaves more grains.

<details><summary>Implementation: prior-β reconstruction</summary>

Parameter names as recorded in the project's steps: `cleanAngle` 3, `noiseMaxIndexed` 2, `noiseMaxVoid` 4,
`segAngle` 1.5, `smoothIter` 5, `method` variantGraph, `vgThreshold` 5, `vgTolerance` 1.5, `vgNumIter` 3,
`vgInflation` 1.05, `minProb` 0, `orChoice` burgers (`refined`: `orQuat` = refined OR of the OR check `orCheck`,
`orCheckDev` its deviation; steps recorded before the explicit choice keep `orRefine` / `orMode` / `orMaxDev` and
replay with them), `mergeMode` single,
`mergeThreshold` 3, `mergeStart` 1, `mergeStep` 0.5, `inclusionMaxSize` 5, `reconsider` false,
`reconsiderThreshold` 2.5, `minParentECD` 0 (µm, off), `minParentPx` 0 (px, off), `minParentHost` boundary, `minChildECD` 0 / `minChildPx` 0 / `minChildHost` boundary (untransformed α grains merged into a β neighbour; GUI: one size field with a px | µm switch per row), `betaLattice` 3.32; graph method `graphThreshold` 2, `graphTolerance` 1.5,
`graphInflation` 1.6.

| Step | MTEX (MATLAB) | pymtex | Notes |
| --- | --- | --- | --- |
| Noise cleanup | `calcGrains(ebsd, 'angle', 3*degree, 'alpha', 0)`; remove indexed grains `numPixel <= 2`, not-indexed `<= 4` | `calcGrains(ebsd, angle=3*degree, alpha=0)`, same rule | |
| α grains | `calcGrains(ebsd, 'angle', 1.5*degree)`, `smooth(grains, 5)` | `calcGrains(ebsd, angle=1.5*degree)`, `grains.smoothBoundary(5)` | |
| Reconstructor | `job = parentGrainReconstructor(ebsd, grains); job.csParent = csBeta; job.csChild = csAlpha; job.p2c = orientation.Burgers(job.csParent, job.csChild)` | same class and properties | β phase added if missing: `crystalSymmetry('m-3m', [3.32 3.32 3.32], 'mineral', 'Ti (beta)')` / `crystalFrame("m-3m", [3.32]*3, mineral="Ti (beta)")` |
| OR check (step `recon.or_check`) | `ti64.checkOR`: `job.calcParent2Child`; deviation `angle(job.p2c, p2cBurgers)`; pairs: α/α boundaries ≥ 5°, β/α when β > 1 % | `check_or`: `job.calcParent2Child()`, pairs from `job._pairs` | parallel planes / directions: `inv(p2c) * (0001)α` and `inv(p2c) * [2-1-10]α` in the β frame, nearest cubic equivalent of (110) / [-11-1]. Full JU02 map: refined OR 0.97° from Burgers (MATLAB, MTEX 7.2) and 1.01° (pymtex); with the same OR both agree within about 1 % (53 vs 52 grains, mean fit 3.566° vs 3.568°) |
| Variant graph | `job.calcVariantGraph('threshold', 5*degree, 'tolerance', 1.5*degree)`; `job.clusterVariantGraph('numIter', 3, 'inflationPower', 1.05)`; `job.calcParentFromVote('minProb', 0)` | same methods; `tol=` instead of `'tolerance'` | |
| Graph method | `job.calcGraph('threshold', 2*degree, 'tolerance', 1.5*degree)`; `job.clusterGraph('inflationPower', 1.6)`; `job.calcParentFromGraph`; `job.calcGBVotes('p2c', 'threshold', 2*degree, 'tolerance', 1.5*degree)`; `job.calcParentFromVote('minProb', 0)` | same; `calcGBVotes(p2c=True, threshold=…, tol=…)` | |
| Merging | `job.mergeSimilar('threshold', t)` once, or for t = 1:0.5:3 (progressive); `job.mergeInclusions('maxSize', 5)` | same methods | the sweep restores the state before merging for each setting |
| Second vote | `job.calcGBVotes('p2c', 'threshold', 2.5*degree, 'tolerance', 1*degree)`; `job.calcParentFromVote`; merge again | same | |
| Minimum β grain size | `ECD = 2*sqrt(area(job.grains)/pi)`; host from `job.grains.boundary` (`grainId`, summed `segLength`) or `angle(meanOrientation)`; host orientation copied into `grains.prop.meanRotation`; `[job.grains, parentId] = merge(job.grains, M)`, `job.mergeId = parentId(job.mergeId)`; up to 5 rounds | same with `grains.merge(pairs=…)` | after the second vote; the merge sweep is unaffected |
| Parent map, fit | `pe = job.calcParentEBSD`; `pe.fit`; areas `area(job.parentGrains)`, ECD = 2√(A/π); reconstructed fraction from `job.isTransformed` | same; fit from `pe.prop["fit"]` | |
| Variants, packets | — | — | computed in numpy from the child and parent orientations, the same for both engines: MTEX's packet numbering assumes steel |
</details>

### 3.4 Grain size

Grain sizes are measured following ISO 13067 and ASTM E2627. Grains with fewer than 5 points and grains that touch the
edge of the map are left out of the per-grain statistics, because their size is uncertain or cut off. The method used
is written next to every number. The app warns when the average grain used has fewer than 100 points or when fewer
than 100 grains are left, because the statistics are then unreliable.

What is measured:

- **α grains**: the equivalent circle diameter (ECD = √(4A/π), the diameter of a circle with the grain's area A),
  counted per grain (number-weighted) and in proportion to each grain's area (area-weighted). The grains are those
  of the grain step used, by default with 15° boundaries.
- **Lath thickness**: the short axis of the ellipse with the same second moments as the lath, and the median length
  of lines across the lath, perpendicular to its long axis. Grains count as laths when they are at least twice as long
  as they are wide.
- **Colonies**: groups of neighbouring α grains with the 10.53° Burgers boundary between them (mean orientations
  within 3°), which formed together from one β grain.
- **Prior-β grains**: the ECD, and the width and length relative to the build direction, measured with the mean
  linear intercept of ASTM E112 across and along the build direction (chords cut by the map edge count half), together
  with the distributions of the chord lengths and the extent of each grain along both directions. Because prior-β
  boundaries are ragged on the scale of the laths, the intercepts are much shorter than the extent of the grains.

For every quantity the app gives the mean, standard deviation, median, 10th and 90th percentiles and a log-normal fit
(maximum likelihood, checked with a Kolmogorov–Smirnov test), both number- and area-weighted. It also reports the
fraction of retained β in the loaded map, in the analysed map and in the reconstruction.

When you compare with a grain file from OIM Analysis, make sure the grain definition in OIM (tolerance angle and
minimum size) matches the one used in the app; otherwise the two size distributions are not comparable.

<details><summary>Implementation: grain size</summary>

Defaults: minimum 5 points, edge grains excluded, laths from aspect ratio 2, intercept lines one step apart and
sampled every quarter step, prior-β intercept lines 1 µm apart, warnings below 100 points per grain or 100 grains.

| Quantity | MTEX (MATLAB) | pymtex | Notes |
| --- | --- | --- | --- |
| Area, size, edge grains | `area(grains)`, `grains.numPixel`, `grains.isBoundary`, `grains.meanOrientation` | `grains.area`, same properties | ECD = 2√(A/π) |
| Perimeter, calipers | `grains.perimeter`; `caliper(grains, 'longest')`, `caliper(grains, 'shortest')` (length and angle) | same | |
| Colonies | `merge(grains, pairs, 'calcMeanOrientation')` | `grains.merge(pairs=pairs)` | see 3.2 |
| Ellipse, intercepts, fits | — | — | computed in numpy / scipy from each engine's grain geometry, the same for both: second-moment ellipse, linear intercepts, prior-β extent along / across the build direction from the point centres, log-normal fits and the Kolmogorov–Smirnov test with `scipy.stats` |
</details>

### 3.5 Texture

**Frame.** Texture is described in the frame of the specimen, so the orientations are first rotated from the map
frame into it, using the position of the map (map sheet) and the build direction (sample sheet). If these are missing,
the map axes are used and the result says so.

**ODF.** The orientation distribution function is estimated from the measured orientations with a smooth kernel (the
de la Vallée Poussin kernel). Its width is 5° by default and can be set between 0.5° and 30°: a smaller width shows
sharper peaks but needs more grains. By default every measurement point counts with its area; you can count every
grain once instead. Maps with more than 400 000 points are subsampled at random (with a fixed seed, so the result is
repeatable, and the number used is reported). The app reports the maximum of the ODF in multiples of a random
distribution (MRD) and the texture index.

**Figures.** Pole figures are drawn for α {0001}, {10-10}, {11-20} and {10-11} and for β {100}, {110} and {111};
inverse pole figures along the build direction, the beam axis, the width or a direction you enter. All use the
equal-area projection of the upper hemisphere with a shared colour range.

**How many grains are enough?** A texture is only meaningful if many grains contribute. The app counts the grains of
at least 5 µm and warns when there are fewer than 100. This matters especially for prior-β textures: one map often
contains only a few dozen large β grains.

<details><summary>Implementation: texture</summary>

| Step | MTEX (MATLAB) | pymtex | Notes |
| --- | --- | --- | --- |
| ODF | `calcDensity(ori, 'weights', w/sum(w), 'halfwidth', 5*degree)` | `calcDensity(ori, weights=w/w.sum(), halfwidth=5*degree)` | default kernel of `calcDensity` (de la Vallée Poussin) |
| Max MRD, texture index | `max(odf)`; `norm(odf)^2` (`textureindex` is deprecated in MTEX 7.2) | `odf.max()`; `odf.textureIndex()` | |
| Pole-figure values | `(calcPDF(odf, h, v) + calcPDF(odf, h, -v)) / 2` | `odf.radon(h, ±r)` | |
| Inverse pole figures | `calcPDF(odf, Miller(v, cs), ±r)` | `odf.inv().radon(±r, h)` | pymtex 1.0 broadcasts `radon` wrongly the other way round |
| Plots | `plotPDF(odf, h, 'contourf', 'antipodal', 'upper', 'projection', 'eangle', plottingConvention(zvector, xvector))`; scatter `plotPDF(ori, h, …, 'MarkerSize', 2)`; `plotIPDF(odf, r, 'contourf', 'antipodal')`; `setColorRange('equal')`; `mtexColorbar('title', 'MRD')` | matplotlib `contourf` (21 levels) of the `radon` values on an equal-area grid | colour map turbo in both |
| ODF export | `export(odf, file, 'Bunge')` | `exportODF(odf, file)` | MTEX text format: φ1 Φ φ2 value |
</details>

### 3.6 Elastic constants and Young's modulus

**Averaging.** A single crystal of α titanium is elastically anisotropic: its stiffness depends on the direction. The
stiffness of the polycrystal follows from rotating the single-crystal stiffness into every measured orientation and
averaging. The app gives the three classical averages: **Voigt** (the mean stiffness, an upper bound), **Reuss** (the
inverse of the mean compliance, a lower bound) and **Hill** (the mean of the two, usually closest to measurements).
Retained β is included by its area fraction unless you switch it off.

**Young's modulus.** From the averaged compliance S, the Young's modulus along a direction n is E(n) = 1 / (n n n n : S).
It is reported along the build direction, the beam axis, the width or a direction you enter. Its uncertainty is the
standard deviation over 200 resamplings of the grains (bootstrap), which shows how much the result depends on the
particular grains in the map. The full direction dependence is drawn as a stereographic plot and as a 3D surface.

**Single-crystal constants.** The constants are chosen in Settings. For α the default is
[Fisher & Renken 1964](https://doi.org/10.1103/PhysRev.135.A482); the alternatives are
[Rossin et al. 2023](https://doi.org/10.1016/j.ndteint.2023.102803) (measured on EBM Ti-6Al-4V by resonant ultrasound
spectroscopy) and [Wielewski et al. 2017](https://doi.org/10.1016/j.actamat.2016.12.026). For β the default is the
Ti15Mo alloy of [Olejnak et al. 2023](https://doi.org/10.1016/j.matdes.2023.112474), used as a stand-in, because no
measured constants of the vanadium-rich β of Ti-6Al-4V were found.

**Porosity.** Optionally the modulus can be corrected for porosity (0 % by default). The correction assumes
homogeneously and randomly distributed, nearly spherical pores (the Mori–Tanaka estimate, which equals the
Hashin–Shtrikman upper bound; [Mori & Tanaka 1973](https://doi.org/10.1016/0001-6160(73)90064-3),
[Hashin & Shtrikman 1963](https://doi.org/10.1016/0022-5096(63)90060-7)). Elongated lack-of-fusion pores are not
modelled.

<details><summary>Implementation: elastic properties</summary>

| Step | MTEX (MATLAB) | pymtex | Notes |
| --- | --- | --- | --- |
| Tensors | `C = stiffnessTensor(C66, cs); S = inv(C)` | `C = stiffnessTensor(C66, cs); S = C.inv()` | |
| Rotation | `rotate(C, ori)`, `rotate(S, ori)`, weighted sum of `.M`, chunks of 200 000 orientations | `C.rotate(ori).M`, weighted with `numpy.einsum`, same chunks | |
| Averages, E(n) | — | — | Voigt / Reuss / Hill, E(n), phase mixing, porosity and bootstrap in numpy, the same for both engines; MTEX's `calcYoungsModulus` and tensor `mean` are not used |
</details>

### 3.7 Stitching SEM images

**Placing the tiles.** Every tile is first placed at its stage position. The app works out from the data how the stage
axes map onto the image axes; on the JSM-IT500HR stage +Y points down and +X to the left in the image. These positions
are then refined by matching the image content in the overlaps: a fast comparison of the whole overlap gives candidate
shifts, the best candidate is chosen by how well the overlapping parts correlate, and the shift is refined to a
fraction of a pixel at full resolution. Pairs that match poorly (correlation below 0.3) are not used. Finally, all
tiles are placed at once so that all pairwise shifts agree as well as possible, anchored to the stage positions; while
the remaining error exceeds 3 pixels, the worst pair is dropped and the solution is repeated.

**Rendering.** Tiles are placed with sub-pixel accuracy. Neighbouring tiles are blended only in a 32-pixel band around
each seam, which runs along the middle of the overlap or along the path where the two images differ least. This avoids
the double edges ("ghosting") that blending the whole overlap would cause. SE images can reuse the layout found for the
BSE images of the same positions, so that both mosaics line up exactly. The height of the info strip follows the JEOL
data bar (64, 128 or 256 pixels for images 1280, 2560 or 5120 pixels wide).

Registering BSE images onto EBSD maps (using the PRIAS image, or else IQ, as the reference) is not available yet.

<details><summary>Implementation: stitching</summary>

| Step | How | Notes |
| --- | --- | --- |
| Coarse match | phase correlation with `scipy.fft.rfft2` / `irfft2` on downsampled overlaps, candidates scored by normalised cross-correlation (NCC) of the real overlap | no MTEX |
| Sub-pixel shift | `skimage.registration.phase_cross_correlation(a, b, upsample_factor=20, normalization=None)` at full resolution | |
| Global positions | weighted least squares (`numpy.linalg.lstsq`) anchored to the stage positions | worst pair dropped while the residual is > 3 px |
| Rendering | sub-pixel placement with `scipy.ndimage.shift`; blending weights from `scipy.ndimage.distance_transform_edt` in a 32-px band around each seam | |
</details>

## 4. Projects and reproducibility

A project is a folder. Besides the list of linked files and their sheets, it holds the recorded steps (the *recipe*),
the state of the screen, the export log, the results of every step, the exported files with their descriptions, a
cache of intermediate results (which can always be rebuilt) and the history used for Undo, including the last 20
versions of the recipe.

Every file in the project is written safely: first under a temporary name, then renamed, so a crash or a power cut
never leaves a half-written file. If the app was closed while a step was running, it offers to run that step again
when you open the project.

Before a step uses a map, the current contents of its map sheet are recorded as well, so the recipe alone is enough to
recreate the project. **Replay** does exactly that in a scratch copy and compares the new results with the stored ones
(files by their checksum, tables by their values), which shows whether a project is reproducible, for example after a
software update or on the other calculation engine.

<details><summary>Implementation: project files</summary>

| File or folder | Content |
| --- | --- |
| `recipe.json` | the recorded steps |
| `files.json` | linked files (absolute paths, size and date) and the sample and map sheets |
| `gui_state.json` | what is shown, unapplied drafts |
| `export_log.json` | every export with its settings |
| `outputs/<sample>_<step>/` | results of the steps |
| `exports/<id>/` | exported files and their JSON descriptions |
| `cache/` | loaded maps per engine, overviews; can be deleted |
| `.history/` | Undo history and the last 20 recipe versions |
</details>

## 5. The two calculation engines

The app can compute with pymtex (MTEX for Python, built in) or with MATLAB and MTEX 7.2 (optional, if installed). Both
run the same analysis with the same settings. Their results agree within small tolerances, but not to the last digit,
because the two MTEX versions differ in details such as the order of numerical operations. A figure always comes from
the engine that computed its result, so figures from the two engines can look slightly different (for example,
MATLAB's parula colour map has no exact counterpart in Python, and pymtex uses viridis instead).

The largest difference you may meet is in the prior-β reconstruction when you choose the refined orientation
relationship: the two engines fit it slightly differently (on the full JU02 map 0.97° from Burgers in MATLAB and
1.01° in pymtex), and **Check OR refinement** reports the angle of the engine you use. With the same relationship
(for example ideal Burgers, the default) both engines agree within about 1 %.

MATLAB runs as a separate process in the background, never in a MATLAB window you have open. If it stops
unexpectedly, the app starts it again and you can simply repeat the step. Scratch repair exists only in pymtex.

<details><summary>Implementation: the two engines side by side</summary>

| Analysis | MTEX (MATLAB) | pymtex | Known differences |
| --- | --- | --- | --- |
| Loading | `EBSD.load(f, 'setting', 2)` | `loadEBSD(f, setting=2)` | phase numbering of single-phase maps (0 vs 1), made equal; pymtex 1.0 does not read PRIAS columns, so they are read from the text |
| Cleanup | `calcGrains(…, 'alpha', 0)`, `l1TVFilter` | `calcGrains(…, alpha=0)`, `halfQuadraticFilter` | smoothing about 40× slower in MATLAB; results equal |
| Grains, boundaries | `calcGrains(…, 'angle', [15 2]*degree, 'alpha', 3.1)` | same | boundary lengths ≤ 0.25 % apart |
| KAM, GROD, GND | `KAM`, `calcGROD`, `curvature`, `fitDislocationSystems` | same | GND equal with the "1hop" stencil; pymtex 1.0.0 needs a workaround for points without curvature |
| Prior-β reconstruction | `parentGrainReconstructor`, `calcVariantGraph`, `clusterVariantGraph`, `calcParentFromVote`, `mergeSimilar`, `mergeInclusions` | same | refined OR 0.97° (MATLAB) vs 1.01° (pymtex) on the full JU02 map; with the same OR within about 1 % |
| Texture | `calcDensity`, `calcPDF`, `plotPDF`, `export` | `calcDensity`, `radon`, `exportODF` | texture index computed as `norm(odf)^2` vs `textureIndex()` |
| Elastic | `stiffnessTensor`, `rotate` | same | averages computed by the app for both |
| Figures | `image()` of the colours, `exportgraphics` / `print` | `ebsd.plot`, matplotlib | β IPF key without sliver in MATLAB; `parula` only in MATLAB (pymtex: viridis) |
| Scratch repair | not available | `orientation.variants(orientation.Burgers(csB, csA), parent)` | pymtex only |

- MATLAB is started without its desktop (`-nodesktop -nosplash`); large objects stay in the MATLAB session, per-pixel
  arrays are moved through temporary HDF5 files.
- Shared figure settings (IPF key, colour maps, line widths, scale bar, size, DPI) are passed to both renderers.
- The conformance tests run every operation with both engines on test crops and full maps and compare the numbers
  (grain counts, ECD, fit statistics, KAM maps) within stated tolerances; they never compare images.
</details>

## 6. Known limitations

- **Not available yet:** crack analysis, 4-point-bending stress maps, registration of BSE images on EBSD maps and
  re-indexing of `.up2` pattern files.
- **Scratch repair** is experimental and only available with pymtex.
- **Elastic constants of β:** no measured single-crystal constants of the vanadium-rich β of Ti-6Al-4V were found; the
  β preset is a Ti15Mo stand-in.
- **Prior-β grain shape:** prior-β boundaries are ragged on the scale of the laths, so the ASTM E112 intercepts are
  much shorter than the extent of the grains.
- **OIM grain files:** the format used by **Compare with an OIM grain file…** has not yet been checked on a real export.
- **SVG figures:** in SVG figures of a given width, the legends are embedded as images (the map and the boundaries stay
  vector graphics).
- **Different engines, different OR:** with the default OR rule the two engines can use different orientation
  relationships on the same map (see [5](#5-the-two-calculation-engines)).

## 7. Installing and running

The app runs in the conda environment `ti64` (Python 3.12). All commands below use the Python of that environment
(`…\miniforge3\envs\ti64\python.exe`).

| What | How |
| --- | --- |
| Desktop app | Shortcut **Ti64 EBSD-BSE**, or `Scripts\ti64-gui.exe` in the environment. One-time setup: `python -m pip install -e . --no-deps`, then `powershell -ExecutionPolicy Bypass -File scripts\make_shortcut.ps1`. Needs the Microsoft Edge WebView2 runtime. The log is in `%APPDATA%\ti64app\logs\ti64-gui.log`. |
| In a web browser | `python -m ti64app.gui --browser [--port 8064] [--project <folder or name>] [--no-show]` |
| Claude (MCP server) | `ti64 mcp`; register it once with `claude mcp add ti64 --scope local -- <ti64 env>\Scripts\ti64.exe mcp`. Every operation of the app is also an MCP tool, and a project's recipe is available as `ti64://projects/{project}/recipe`. |
| Command line | `ti64 backends`, `ti64 ops`, `ti64 run <recipe.json> [--project P] [--backend B]`, `ti64 replay <project>`, `ti64 stitch <folder or files> …` |
| Paths of this computer | `settings.local.toml` next to the app (template: `settings.example.toml`) or `%APPDATA%\ti64app\settings.toml`: `mtex_path` (MTEX for MATLAB), `matlab_root`, `literature_dir`, `data_dir` (measurement data; the environment variable `TI64_DATA_DIR` overrides it) and `cache_dir`. Your choices in the app are stored in `%APPDATA%\ti64app\preferences.json`. |
| Tests | `python scripts/run_tests.py [groups or paths] [--heavy]` runs the groups unit, conformance, integration, gui and matlab one after another and saves a summary in `logs/test_runs/`. |

MATLAB is optional. Without MATLAB, the MATLAB Engine for Python or MTEX for MATLAB, the MATLAB engine is shown as
unavailable with the reason, and everything else works with pymtex. Setting the environment variable
`TI64_NO_MATLAB=1` makes the app treat MATLAB as unavailable without trying to start it.
