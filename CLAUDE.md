# Ti64 EBSD/BSE microstructure analysis app

## Purpose
Local app for EBSD + BSE analysis of EBM Ti-6Al-4V (alpha + retained beta):
IPF/phase/CI/IQ/KAM maps, cleanup, grain boundaries, prior-beta reconstruction,
grain size, 4-point-bending stress mapping, fatigue-crack/microstructure analysis.
Used by a human through a GUI and by Claude through MCP tools. Same core functions for both.

## This repository is PUBLIC
- Never commit measurement data, literature, results, caches or credentials. .gitignore covers
  data/, literature, outputs and caches; run `git status` before every commit and stop if any of
  those appear.
- Test data live in data/test/ (git-ignored). All other measurement data and the literature live OUTSIDE
  the repo (see "Sandbox setup" and "Data rules").

## Sandbox setup ("Blackwall")
Claude Code runs inside a Sandboxie box ("Blackwall"), started in auto mode. Inside the box:
- C:\Claude (this repo with data/test, projects/, reports/) is real read/write.
- G:\SEM_data holds ALL measurement data, read-only: G:\SEM_data\<sample>\EBSD and \SE_BSE
  (e.g. G:\SEM_data\JU04\EBSD). data/JU04-JU07 and data/reference no longer exist in the repo;
  data/test (the 3 test maps, crops, stitch tiles) stays in the repo.
- Literature: C:\Users\matej\Documents\Literature, read-only.
- The conda env (C:\Users\matej\miniforge3) is read-only: pip/conda install fails. If a package is
  needed, add it to environment.yml and tell the user; they install it outside the box.
- Desktop, Downloads, Pictures, OneDrive, other drives and most of Documents are closed (no access).
  Everything else on C: is copy-on-write: writes land only in the box and the user never sees them
  (this includes ~/.claude.json and %APPDATA%).
- MATLAB does not work in the box (licence error 5201). Use pymtex; the user runs the MATLAB tests
  outside the box with `scripts\run_tests.py matlab`. The app detects the box (SbieDll.dll loaded) or
  TI64_NO_MATLAB=1 and shows the matlab backend as unavailable without starting the engine.
- The user runs the app OUTSIDE the box (MATLAB, Pictures, their own settings). Running it in the box
  is for tests and screenshots only.
- Never create junctions, symlinks or git worktrees. Never point anything (links, caches, outputs,
  test folders) at G:\ or C:\Users\...; read data there in place. Never delete anything outside the
  repo; inside it, delete only files you created in the current round, never data/test.

## Architecture (do not change without asking)
- Two interchangeable analysis backends behind ONE interface, chosen by the user in Settings:
  - pymtex  (default): MTEX for Python (`mtex` on PyPI, pinned 1.0.0), runs in-process, no MATLAB.
  - matlab  (optional): MATLAB R2025b+ + MTEX 7.2 (pin the 7.x version) via the MATLAB Engine
                        (`matlabengine==25.2.*` for R2025b); code in matlab/+ti64/.
- python/ti64app/backends/base.py   AnalysisBackend protocol: every core operation, typed params
                                    (pydantic) and a backend-neutral result schema
- python/ti64app/backends/pymtex_backend.py, matlab_backend.py   the two implementations
- python/ti64app/   service layer: project + recipe model, job runner, settings,
                    Python-only modules (up2 indexing, BSE metadata, image stitching, registration, crack,
                    4PB mechanics)
- python/ti64app/gui/          NiceGUI front end as a desktop window (native mode, pywebview; --browser for
                               tests), layout per docs/gui_mockups/: tabs Files | View | EBSD | Crack | Stitch,
                               project name centred, Settings dialog (backend, IPF key, figure style, paths)
- Project files are LINKED by absolute path, never copied; removing a file from a project never deletes it.
- Autosave: every change (recipe step, sample sheet, file list, settings, view state, unapplied drafts)
  is written immediately with atomic writes (temp file + rename). There is no Save button.
- python/ti64app/mcp_server.py MCP tools = thin wrappers over the service layer
- python/ti64app/cli.py        CLI for batch runs
- Each backend computes AND draws: MATLAB figures with MTEX plotting + exportgraphics, pymtex figures
  with its own (matplotlib) plotting. A figure always comes from the engine that computed it; the two
  may look slightly different and the user chooses the backend for their project/paper.
- Backends also return data (per-pixel arrays, grain/boundary tables, scalars) for the GUI, the
  Python-only modules and the conformance tests.
- Shared figure settings (IPF key per phase, reference direction, colour maps, line widths, scale bar,
  size, DPI) live in Settings and are passed to both renderers so the output is as close as possible.
- Overlays from Python-only modules (crack paths, positions, annotations) are passed as vector data to
  the active backend's renderer, so each exported figure comes from one renderer.
- Python-only modules consume backend results and never call a backend directly.
- Every ANALYSIS action from the GUI or MCP is a recipe step in project/recipe.json, recording the backend name and
  versions (app, mtex/pymtex, MATLAB). Replay uses the recorded backend unless the user overrides it.
  Switching backend for a project never makes existing steps stale or hidden: they keep their backend label.
- Exports are not recipe steps: they go to a separate export log (settings, file, date) for re-export.
- If MATLAB or the engine is not installed, the matlab backend is shown as unavailable, not an error.

## Backend contract and conformance
- Same parameter names, units and defaults in both backends (taken from docs/beta_reconstruction_method.md).
- tests/conformance/ runs every core operation on both backends on the JU02 crop and full map and
  compares results within stated tolerances (grain counts, ECD, fit statistics, KAM maps).
  Bit-identical results are NOT expected (e.g. OR refinement: MATLAB 0.82 deg vs pymtex 1.02 deg on JU02).
- A "compare backends" tool (GUI + MCP) runs one step on both and shows the numbers and both figures
  side by side. Conformance tests compare numbers, not images.
- New core features are added to both backends in the same change, or marked backend-specific in the
  interface with a clear "not available in <backend>" message.

## Legacy MATLAB (reuse the logic, not the structure)
- matlab_reference/ holds my earlier scripts: EBSD_part2.m (cleanup + prior-beta reconstruction +
  diagnostics), XRD_part2.m (XRD pole figures/ODF), stereograph_settings.m (stereographic plots of
  directional Young's modulus). Port them into matlab/+ti64 functions AND into the pymtex backend.
- docs/beta_reconstruction_method.md describes that method, its diagnostics and the JU02 reference results.
- docs/pymtex_recon_test.py is a working pymtex port of the reconstruction core (tested on JU02).
- Do NOT copy the old Python wrapper pattern (temp .m script, variables pushed into the workspace, clear all).
- hexRaster/hexRasterImage (fast hex-grid image) and the custom beta IPF key stay in the MATLAB
  backend. In pymtex use its native hex-grid plotting; add a raster shortcut only if it is too slow.
- EBSD_part2.m was written for MTEX 6.1. MTEX 7 changes that matter: default plotting convention is now
  y-down (set how2plot explicitly, as the script does), EBSD.load returns grid-ordered data (map to file
  rows via ebsd.oldId; check hexRaster's use of ids), calcGrains is tuned by 'angle', 'minPixel', 'alpha'.
  See the MTEX changelog ("Technical Changes").
- In MTEX 7.2 ebsd.how2plot is read-only, so `ebsd.how2plot.east = xvector` from EBSD_part2.m fails;
  set the convention through MTEX 7's plottingConvention API instead (check the 7.2 docs).

## IPF colour key (setting)
- Per phase, stored in the project recipe: key type ipfHKLKey (default, as in the Research Assignment),
  ipfTSLKey (OIM-like colours), ipfHSVKey (MTEX default), ipfSpotKey; reference direction X / Y / Z /
  build direction / custom vector; key drawn in the figure or exported as its own image.
- Same key names in both backends. The fixed beta key from EBSD_part2.m (no sliver along [001]-[101])
  is the MATLAB default for beta; check whether pymtex's HKL key shows the sliver.

## Data rules
- Measurement data are read-only for the app and for tests. Outputs go to projects/<name>/ or a test's
  tmp_path (both never next to the data).
  - data/test/ (in the repo, git-ignored): 3 OIM-cleaned .ang maps (JU02, RI02, RM02; hex grid, 0.2 um
    step, ~2.6 M points each); crops/ (300x300 and 1000x1000 test crops, made by scripts/make_crops.py);
    stitch/ (JEOL SEM tiles: 8 positions x (BSE "BED-C" + SE "SED") .bmp + .txt in one folder; filter by
    $SM_DETECTOR / file name, never mix detectors).
  - data_dir = G:\SEM_data (read-only; settings paths.data_dir; TI64_DATA_DIR overrides), restored
    2026-12-07. One folder per sample: JU02, JU04, JU05, JU06, JU07, JU09, each with EBSD\ and/or SE_BSE\
    (JU02 and JU05 have only one of them). Tests take EVERY sample folder found there, never a fixed list.
    Also: reference\JU (earlier results to reproduce, copy of EBSD_data/JU from my Research Assignment:
    the JU02 map, JU_IPF_map.png, figures_prior_beta\); IPFKey\ (old IPF key figures and scripts);
    MVH1-3.edaxh5 (APEX project files, not read by the app); old\ (an older JU02 export); test\ (a copy of
    data/test - the tests keep using data/test in the repo); Ti64_DED_Area 2_OIM Map 2.up2 (43 GB, 6 M
    patterns of 60x60 px, square grid, 0.5 um step).
  - <sample>\EBSD: reindexed maps MVH<n>_<sample>_..._Rescan.ang (raw) and _Rescan_cleaned_cleaned.ang
    (OIM-cleaned). JU04: Areas 1-4, two hex .up2 files paired with the Area 1/2 _Rescan.ang by scan ID,
    and the PRIAS exports JU04_area1-4_prias.txt (area1 is named JU04_area1_prias.txt.txt). JU06:
    JU06_compression / _tensile / _tensile_mid / _tensile_crack.ang (raw APEX, alpha only, the 4PB maps)
    with their _prias.txt, MVH1_JU06_* rescans and 'EBSD positioning'. JU07 (MVH2, Area 3) and JU09
    (MVH3, Area 1): one rescan each, raw + cleaned.
  - <sample>\SE_BSE: JEOL SEM images (.bmp + .txt, mixed magnifications) at the top and in subfolders
    (e.g. 'typical microstructure', 'stitch 1', 'stich along crack path', 'large EBSD pos'); tests that
    loop over images include the subfolders.
  - Still missing (do not look for them): the Hough-indexed JU04_area1-4.ang (their PRIAS exports are
    there) and the OIM screenshots of data/reference/JU04.
- Tests find data under data_dir through tests/conftest.py (find_data / data_files: sample folder +
  file pattern, never fixed paths). A missing file -> an equivalent file that exists, or a skip that
  names the exact missing file. G: is an HDD: load each big file once per session (fixture scope).
- .ang files are TSL/OIM exports, possibly HEXAGONAL grid. Each map has an input-state toggle
  raw | OIM-cleaned (set by the user, auto-suggested from the file name); it selects the cleanup/CI/KAM
  preset, is part of the cache key, and changing it marks all downstream results stale.
  Load with EDAX setting 2 in both backends (MATLAB: EBSD.load(f,'setting',2); pymtex:
  loadEBSD(f, setting=2)) and use the same plotting convention in both (east = x, out of screen = -z).
  Verify the IPF map against an OIM screenshot before trusting any reference-frame-dependent result.
- .ang exports declare PRIAS columns in the header, but the data rows have only 10 columns (no PRIAS);
  Fit is constant 180 and SEM 0, so only CI and IQ are usable. PRIAS comes from separate OIM text exports
  <map>_prias.txt (x y value 0 0, channel name in the header). Use PRIAS (else IQ) as the registration
  reference for BSE images. If an .ang ever contains PRIAS columns, read them from the text.
- APEX .ang exports name phases "Ti (Titanium, alpha)" / "Ti (Titanium, beta)": identify phases by
  crystal symmetry (6/mmm alpha, m-3m beta), never by name.
- Hex .up2 files with the 'extra patterns' flag hold nrows x ncols_odd patterns (one padding pattern per
  short row). Header bytes 42-57 = scan GUID = '# SCANID' of the matching .ang.
- .up2 = EDAX pattern file. Never load fully; stream in chunks (PyEBSDIndex or kikuchipy lazy=True).
  Neither MTEX version reads it.
- BSE images: JEOL JSM-IT500HR; metadata from the accompanying .txt (stage X/Y/Z/T/R, WD, kV, mag, pixel size).

## Literature (outside the repo)
- C:\Users\matej\Documents\Literature holds the reference PDFs (read-only; settings
  paths.literature_dir). Read them from there; never copy PDFs into the repo.
- Cite methods by DOI in code comments and docs/decisions.md.

## Environment and performance
- Always run Python, pip and pytest from the ti64 env: C:\Users\matej\miniforge3\envs\ti64\python.exe
  (e.g. `...\python.exe -m pytest`), never the system Python 3.10. Sessions started from the Claude
  desktop app do not activate conda.
- Windows, 16 GB RAM, conda env `ti64` with Python 3.12; mtex==1.0.0 pinned; MATLAB R2025b + MTEX 7.2
  optional. GPU optional (Intel Arc B580 via OpenCL), used only for .up2 indexing; everything else must
  run on CPU. Keep peak RAM < 8 GB.
- Cache each loaded + cleaned map per backend (pymtex: .npz/.h5; MATLAB: <name>_mtexcache.mat) under
  projects/ or a cache folder, never next to the raw data; keyed by file, input state and cleanup parameters.
- matlab backend: start the engine without the desktop (-nodesktop -nosplash), never attach to the user's
  open MATLAB; if the engine dies, restart it and report it in plain language.
- matlab backend: keep large objects in the MATLAB session; move per-pixel arrays to Python through
  temporary HDF5/.mat files (h5py), not element-wise engine conversion.
- Unit tests use the 300x300 crops (about 60 x 52 um, smaller than one prior-beta grain). Reconstruction
  tests use a larger crop (about 1000x1000 points, ~200 um) that contains whole prior-beta grains; the JU02 reference numbers are checked
  on the full map only, in slow integration tests.

## Science defaults (cite in code comments)
- Burgers OR beta->alpha: orientation.Burgers(csBeta, csAlpha), parent-to-child direction.
- Prior-beta reconstruction: follow docs/beta_reconstruction_method.md (my Research Assignment);
  background: MTEX parentGrainReconstructor, variant-graph method
  (Niessen 2022 doi:10.1107/S1600576721011560; Hielscher 2022 doi:10.1016/j.mtla.2022.101399).
  Threshold ranges from Yang 2025 (doi:10.1016/j.ijlmm.2025.07.009): reconstruction 5-8 deg, merging ~3 deg.
  The "use refined OR if <= 1 deg from Burgers" limit is a visible setting; report the deviation.
- Grain size: ISO 13067 / ASTM E2627 rules (min pixels per grain, exclude edge grains, report method).
- Samples: Project -> Sample -> files. Specimen data (4PB geometry: outer/inner span, width,
  thickness, load; material/process; build direction in the specimen frame) is entered once per
  sample; map data (input state, build direction in map coordinates, position, role) per file,
  inheriting from its sample. All entered by the user, never guessed. Build direction drives the IPF reference
  direction default and beta-grain length/width relative to the build direction.
- Units: um, deg, MPa. Sample frame: X = beam axis, Y = thickness (neutral axis at Y=0), Z = width.

## Working rules
- Plan first, then implement; small commits per feature with tests (pytest; matlab.unittest for +ti64).
- Push after every commit (`git push origin master`). If a push fails, say so at the end of the round.
- Build each core feature in pymtex first, then in MATLAB, then pass the conformance test.
- After each feature, run it on the real maps in data/test/ and save a PNG for visual check (in projects/).
- When I mention a report, first read the newest file(s) in reports/ (git-ignored, written by the app).
- When unsure about a physical/method choice, ask instead of guessing; list assumptions in docs/decisions.md.
- If a file named in my prompt is not where I said: search data/, G:\SEM_data, docs/ and reports/ for the same base
  name with any extension (.png/.jpg/.jpeg/.bmp/.tif) and close variants of the name. One clear match ->
  use it and tell me the real path; none or several -> stop and ask me before doing that part.
  Never skip a check or invent a substitute because a file is missing.
- Memory rule for tests and screenshots (16 GB PC): run them ONE AT A TIME. No parallel pytest (no -n /
  xdist), never two app instances or browsers at once, one Playwright browser that is closed after each
  screenshot session, at most one MATLAB engine, and wait for one heavy test (full maps, reconstruction,
  MATLAB) to finish before starting the next. Check free RAM before a heavy run and say so if it is low.
  Show screenshots of every changed screen, taken this way.
  Run tests only with scripts/run_tests.py. Unfinished or out-of-memory tests are retried automatically
  (up to 5 attempts) before reporting; a round is only done when every test has finished.
  If a test run runs out of memory or is stopped for low memory (by the runner, by Claude Code or by the system),
  run the tests it had not finished ONE BY ONE (one scripts/run_tests.py call per test, e.g.
  `scripts/run_tests.py "tests/x.py::test_y[param]"`), waiting for each to finish. Make at least 2 such
  one-by-one attempts per test before giving up, and name every test that still did not finish.
- MATLAB tests run only OUTSIDE the box, by the user. Every test that can start the MATLAB engine has the
  matlab marker; tests/conftest.py fails any unmarked test that tries to start it, and skips the matlab
  group in the box ("MATLAB not available in the box - run outside"). `--find-matlab-tests` (pytest
  option) finds missing markers inside the box.
  - At the START of every round: read the newest MATLAB run in logs/test_runs/ (a run whose command
    includes matlab). If it is older than the last commit that changed MATLAB code (matlab/, the matlab
    backend) or MATLAB/conformance tests, remind the user first; otherwise fix its failures in this round.
  - The LAST lines of the final message of every round that touched MATLAB code, MATLAB tests or
    conformance tests are this reminder, with the tests that changed:
    "Run outside the box (normal PowerShell, any folder):
    cd C:\Claude\ti64-app; C:\Users\matej\miniforge3\envs\ti64\python.exe scripts\run_tests.py matlab".
    Directly above it, give a second command that runs ONLY the MATLAB tests of what changed since the user's
    last MATLAB run (files or node ids, e.g. `scripts\run_tests.py tests/conformance/test_x.py
    tests/conformance/test_y.py::test_z`), for a quick check; the full `run_tests.py matlab` stays the last line
    and is run before a larger change is called done. A targeted run counts as a MATLAB run for the tests it ran.
    Never call the round done without it.
