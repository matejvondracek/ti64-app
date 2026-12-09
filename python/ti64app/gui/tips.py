"""Hover explanations in plain words for every option of the edit menu (EBSD tab), the sheets (Files tab) and
the stitching options. Defaults come from CLAUDE.md and docs/beta_reconstruction_method.md."""

TIPS: dict[str, str] = {
    # cleanup
    "ci_threshold": "CI = confidence index: how sure the indexing software was about each point (0 to 1). "
                    "Points below this value are removed (set to not indexed). Empty = preset from the input "
                    "state: 0.1 for raw maps, no CI filter for OIM-cleaned maps.",
    "noise_angle_deg": "Angle used to group points into tiny grains when looking for noise. Points that differ "
                       "by more than this are in different grains (EBSD_part2 cleanAngle, default 3°).",
    "noise_max_indexed_px": "Indexed 'grains' this small (in points) are treated as noise and removed "
                            "(default 2).",
    "noise_max_void_px": "Not-indexed holes up to this size (in points) are filled from their neighbours "
                         "(default 4).",
    "fill": "Fill the removed noise and small holes from the neighbouring grains.",
    "spike_removal": "Remove single wild points whose orientation differs from all neighbours by more than "
                     "the spike angle.",
    "spike_angle_deg": "A single point that differs from its neighbours by more than this is a wild spike.",
    "hq_filter": "Smooth orientation noise inside grains (MTEX halfQuadraticFilter). Off by default: it "
                 "changes KAM / GND values.",
    "hq_alpha": "Strength of the smoothing filter (larger = smoother).",
    "hq_threshold_deg": "The filter never smooths across boundaries larger than this angle.",
    # map / IPF
    "layer": "What the map shows: IPF orientation colours, phase, CI, IQ (image quality) or a computed map "
             "(KAM, GROD, GOS, GND, reconstruction).",
    "ipf_key": "IPF colour key: how orientations become colours. HKL = as in the Research Assignment, TSL = "
               "like OIM Analysis, HSV = MTEX default, Spot = only near chosen directions.",
    "ipf_dir": "Reference direction of the IPF colours: X, Y, Z of the map, the build direction from the "
               "sample sheet, or a custom vector. In OIM terms (EDAX setting 2, checked against OIM on JU04_area4): "
               "X (right) = -A2, Y (down) = -A1, Z (into the screen) = -A3; IPF colours of a direction and its "
               "opposite are the same, so IPF-X = OIM IPF along A2, IPF-Y = along A1, IPF-Z = OIM [001] (A3).",
    "clean_ci_threshold": "Indexed points with a confidence index below this become not indexed (raw maps: 0.1).",
    "clean_spike_angle_deg": "A single indexed point (1-pixel grain at this angle) that differs from all its "
                             "neighbours becomes not indexed.",
    "clean_noise_angle_deg": "Grains for the noise test are built with this misorientation angle (EBSD_part2: 3°).",
    "clean_noise_max_indexed_px": "Indexed grains with at most this many points are noise and are removed.",
    "clean_fill": "The removed noise points take the orientation of the neighbouring grain with the most neighbours "
                  "(off: they stay not indexed).",
    "clean_max_void_px": "Connected not-indexed regions with at most this many points are filled from the "
                         "neighbouring grains; larger voids stay not indexed (shown in the report).",
    "clean_angle_deg": "Grain angle used to decide which neighbouring grain a filled point joins.",
    "clean_tolerance_deg": "OIM 'grain tolerance angle': neighbours within this misorientation form a grain.",
    "clean_min_grain_px": "OIM 'minimum grain size': smaller groups of points do not count as grains. Grain dilation: "
                          "their points (and not-indexed points) are dilated into the neighbouring grain with the most "
                          "neighbours. Grain CI standardization: their points keep their own CI.",
    "clean_multi_row": "OIM 'grain must span multiple rows': grains within one scan row do not count as grains.",
    "clean_single_iteration": "OIM 'single iteration': one dilation sweep only (on by default; off: repeat until "
                              "nothing changes).",
    "clean_mode": "Grain CI standardization: every point of a grain gets the grain's average CI (default) or its "
                  "maximum CI (as OIM's 'Grain CI Standardization'). Orientations are not changed.",
    "clean_hq_alpha": "Strength of the halfQuadraticFilter smoothing (larger = smoother).",
    "clean_hq_threshold_deg": "No smoothing across misorientations above this (keeps grain boundaries sharp).",
    "clim": "Colour range of value maps (CI, IQ, KAM ...). Empty = automatic.",
    "opacity": "Transparency of the map (lets annotations and overlays stand out).",
    "line_width": "Width of the boundary overlay lines on screen (pixels).",
    # grains
    "hagb_deg": "High-angle grain boundary: neighbours misoriented more than this belong to different grains "
                "(default 15°).",
    "lagb_deg": "Low-angle boundary: drawn between neighbours misoriented more than this but less than the "
                "high-angle limit (default 2°).",
    "alpha": "MTEX grain-reconstruction 'alpha' (how readily not-indexed gaps are bridged; default 3.1).",
    "grain_min_px": "Grains smaller than this number of points are merged into their neighbours.",
    "burgers_tol_deg": "Boundaries within this angle of an ideal Burgers α/α misorientation are marked as "
                       "Burgers boundaries (default 3°).",
    # KAM / GND
    "kam_kind": "KAM = kernel average misorientation (local strain), GROD = deviation from the grain mean, "
                "GOS = grain orientation spread, GND = geometrically necessary dislocation density.",
    "kam_order": "How many rings of neighbours KAM averages over (1 = nearest neighbours only).",
    "kam_threshold_deg": "Neighbours misoriented more than this are ignored in KAM (they are grain "
                         "boundaries, not strain; default 5°).",
    "gnd_stencil": "Neighbours used for the curvature in GND: 1hop = nearest, oneSided / full = wider stencils.",
    "poisson": "Poisson's ratio of Ti-6Al-4V used by the GND estimate (0.34).",
    # reconstruction
    "method": "variantGraph = MTEX variant-graph method (Niessen 2022, Hielscher 2022, default); graph = older "
              "grain-graph clustering.",
    "vgThreshold": "Largest misfit (°) between α grains and a common β parent for them to be grouped. "
                   "Yang 2025: 5-8°; default 5°.",
    "vgTolerance": "Tolerance (°) of the variant graph: how far a boundary may deviate from an ideal Burgers "
                   "relation (default 1.5°).",
    "segAngle": "Angle that splits the α map into grains before reconstruction (default 1.5°).",
    "orChoice": "Orientation relationship of the reconstruction: ideal Burgers (default) or the refined OR of "
                "'Check OR refinement', chosen with the OR button below the check.",
    "mergeMode": "How similar neighbouring parent grains are merged after reconstruction: once at one angle "
                 "(single) or in steps (progressive).",
    "mergeThreshold": "Neighbouring prior-β grains closer than this are merged (Yang 2025: ~3°).",
    "inclusionMaxSize": "Prior-β grains smaller than this (in points) inside another grain are merged into it.",
    "minParentECD": "Minimum reconstructed β grain size (in px or µm ECD, switch next to it): smaller β grains are "
                    "merged into a neighbouring β grain and take its orientation (their α points then get the closest "
                    "α variant of it; the fit map shows how well they fit). 0 = off.",
    "minParentHost": "Which neighbouring β grain takes a grain that is too small: 'boundary' = the one it shares the "
                     "longest boundary with, 'orientation' = the one with the closest β orientation. A neighbour that "
                     "is large enough is always preferred.",
    "minParentUnit": "Size limit for merging small β grains: px = number of map points, µm = equivalent circle "
                     "diameter.",
    "minChildECD": "Minimum size of α grains left without a β orientation: smaller ones are merged into a neighbouring "
                   "β grain and take its orientation (their α points then get its closest α variant). 0 = off.",
    "minChildUnit": "Size limit for merging untransformed α grains: px = number of map points, µm = equivalent circle "
                    "diameter.",
    "minChildHost": "Which neighbouring β grain takes an untransformed α grain: 'boundary' = the longest shared "
                    "boundary, 'orientation' = the β grain with a Burgers variant closest to the α orientation.",
    "reconsider": "Second voting round (off by default): alpha grains left without a parent vote again with their "
                  "boundaries to the β grains already reconstructed (MTEX calcGBVotes 'p2c') and take a parent where "
                  "the fit is within the threshold; then similar parents and inclusions are merged again. The summary "
                  "says how many grains / pixels changed.",
    "reconsiderThreshold": "Second voting round: largest misfit [°] between an untransformed alpha grain and the "
                           "variant of a reconstructed neighbour for it to take that parent (probability 1/2 here, "
                           "ramp ± 0.5°).",
    "sweep_thr": "Thresholds to try in the parameter sweep (comma-separated, °).",
    "sweep_merge": "Merge thresholds to try in the sweep (comma-separated, °).",
    "recon_fig": "Which reconstruction figure to draw with the backend.",
    # grain size
    "gs_hagb": "Boundary angle that separates α laths for the grain-size measurement (15° keeps 10.53° packet "
               "pairs in one grain).",
    "gs_min_px": "Grains smaller than this number of points are not counted (ISO 13067).",
    "exclude_edge": "Do not count grains that touch the map edge (their size is unknown; ISO 13067 / ASTM E2627).",
    "lath_min_aspect": "Only grains at least this elongated count as laths for the thickness measurement.",
    "colony_tol": "α grains whose misorientation is within this angle are grouped into one colony.",
    "beta_line_spacing_um": "Spacing of the test lines for prior-β width / length (µm).",
    "gs_fig": "Which grain-size figure to draw with the backend that computed the grain size. Drawing is display: no "
              "recipe step; the settings are kept for this map.",
    "gs_lognormal": "Draw the log-normal fit of the grains shown (inside 'shown from' / 'up to'), scaled to the bars, "
                    "with its median and σ; off: only the bins. Also shows the log-normal numbers in the grain-size "
                    "summary on the Results tab.",
    "gs_range": "Smallest and largest grain size shown in the histogram (µm; empty = from 0 / up to the largest grains). Grains outside are not drawn (the title says how many); the log-normal fit (if ticked) is that of the shown grains. The grain-size statistics of the step stay those of all grains.",
    "gs_bin": "Histogram bin width in µm (empty = automatic, Freedman-Diaconis). The log-normal fit (if ticked) is "
              "scaled to the bars.",
    "gs_oim": "Grain file exported from OIM Analysis, to compare the grain sizes with OIM.",
    # files / sheets
    "sample_id": "Specimen ID, e.g. JU04. Output folders and export names start with it.",
    "material": "Material of the specimen (e.g. Ti-6Al-4V).",
    "process": "How the specimen was made (e.g. EBM).",
    "heat_treatment": "Heat treatment after building, if any (e.g. HIP 920 °C / 2 h).",
    "bending": "4-point bending: outer and inner roller span, specimen width and thickness (mm) and the load (N). "
               "Enter all four sizes or none.",
    "bd_specimen": "Build direction in the specimen frame (X = beam axis, Y = thickness, Z = width).",
    "tension_side": "Which face of the specimen is in tension (+Y or -Y). Used to suggest each map's role.",
    "input_state": "raw = straight from indexing; OIM-cleaned = already cleaned in OIM Analysis. Selects the "
                   "cleanup preset; changing it marks this map's results stale.",
    "phases": "Which phase of the .ang is α and which is β. Found from the crystal symmetry (hexagonal 6/mmm = α, "
              "cubic m-3m = β), never from the name (APEX writes 'Ti (Titanium, alpha)', older OIM 'Ti (alpha)'). "
              "Change a role only when the symmetry does not decide; this marks the map's results stale.",
    "prias": "PRIAS images exported from OIM as text next to the .ang (<map>_prias.txt: x y value per point). "
             "Shown as grey maps in the 'Maps' list of the EBSD tab and used as the reference image when BSE / crack "
             "images are registered to the map (else the IQ map).",
    "bd_map": "Build direction in MAP coordinates (x right, y down): angle from +x toward +y (clockwise on "
              "screen), or a vector. Not needed to load the map; steps that use it ask for it. Never guessed.",
    "position": "Where the map's first pixel sits on the specimen (sample frame, mm) and which specimen axes "
                "the map +x / +y point along.",
    "role": "Which part of the bent specimen the map shows: tension, middle (near the neutral axis) or "
            "compression. Suggested from the position.",
    "notes": "Free notes (kept with the project).",
    # stitch
    "st_detector": "Which detector's images to stitch. BSE and SE are never mixed in one mosaic.",
    "st_se_layout": "Register the BSE images and place the SE images at the same positions (aligned mosaics).",
    "st_strip": "The JEOL data bar under each image: none (pixels only), keep the original (single column) or "
                "generate a new one for the mosaic.",
    "st_blend": "How overlapping tiles are combined. Narrow band (default): each pixel comes from one tile, mixed "
                "only in a band around the seam, so a tiny misalignment cannot show as double edges across the "
                "whole overlap. Whole overlap: smooth feathering (older behaviour). No blending: raw pixel values "
                "for measurements.",
    "st_seam": "Where one tile ends and the next begins: the middle of the overlap, or a path through the overlap "
               "where the two tiles differ least (hides the seam in uniform areas).",
    "st_band": "Width of the blending band around a seam, in pixels (0 = hard cut).",
    "st_radius": "Refine searches each match only this far from your arrangement (percent of the tile size).",
    "st_refine": "Register the ticked images starting from the positions in this view: matches are searched only "
                 "within the refine radius; locked tiles stay where you put them. The arrangement is saved in the "
                 "recipe.",
    "st_sets": "Images that can be stitched together: same magnification and pixel size, and stage positions whose "
               "fields of view overlap. Different magnifications are never stitched together.",
    "st_no_stage": "Ignore the stage positions in the .txt files (e.g. a faulty stage, or all images saved with the "
                   "same position): the tiles are placed only by image matching of every pair, or from your positions "
                   "on the 'Arrange' tab once you moved a tile there. Sets are then not split by stage position.",
    "st_min_score": "Matches with a lower normalised cross-correlation are not trusted; such tiles are placed "
                    "from the stage position (red border).",
}


ROI_HELP = ("ROI = region of interest: an area drawn on the map; analyses can run on the whole map or only inside "
            "it. Draw one with 'ROI ▭' or 'ROI polygon' in the 'tool' list of the map toolbar; it ends at the map "
            "edges and snaps onto an edge you draw close to. To change a rectangle, click it with 'pan / zoom' and "
            "drag its handles, or type x, y, width and height under it in 'Annotations and ROIs'.")
TIPS.update({
    "roi": ROI_HELP,
    "tex_roi": ROI_HELP + " Choose which ROI the texture / elastic properties use.",
    "tex_region": "Which orientations are used: the whole map, only inside an ROI (" + ROI_HELP[:ROI_HELP.index(";")]
                  + ") or all maps of the sample.",
    "annotations": "Annotations and ROIs: texts, arrows, lines, crack paths and " + ROI_HELP,
    "viewer_tool": "Map tool: pan / zoom, probe a point, measure, draw annotations, a crack path or an ROI. " + ROI_HELP,
    "exp_region": "Part of the map to export: the whole map, the current view or an ROI. " + ROI_HELP,
})


TIPS.update({
    "map_axes": "How the map's axes are defined. Exact: the build direction (angle or vector in map coordinates) and "
                "the position on the specimen give the specimen frame (beam axis, thickness, width, BD). Approximate: "
                "name the map's horizontal (x), vertical (y) and normal (z, beam) axes yourself, e.g. L / S / T or "
                "BD / TD / ND, and mark one as the build direction. The names then appear wherever directions are "
                "named (pole figures, IPFs, texture and elastic results, exports, MCP).",
    "axis_x": "Name of the map's horizontal axis (x, to the right), e.g. L, TD or BD.",
    "axis_y": "Name of the map's vertical axis (y, down on screen), e.g. S, ND or BD.",
    "axis_z": "Name of the axis normal to the map (z, along the electron beam), e.g. T or ND.",
    "axis_bd": "Which of the three named axes is the build direction (used for IPFs along BD and prior-β length / "
               "width along BD). Not set: steps that need BD say so.",
})

# fix 6.8.3: porosity (report 1433) and figure styles (reports 1431, 1433)
TIPS.update({
    "el_porosity": "Volume fraction of pores in %, 0 = fully dense. Assumes the pores are spread homogeneously, placed "
                   "at random and nearly spherical, so they lower the stiffness equally in every direction and add no "
                   "anisotropy of their own. The texture-averaged stiffness is reduced with the Mori-Tanaka estimate "
                   "for spherical voids, which equals the Hashin-Shtrikman upper bound (Mori & Tanaka 1973, "
                   "doi:10.1016/0001-6160(73)90064-3; Hashin & Shtrikman 1963, doi:10.1016/0022-5096(63)90060-7). "
                   "The result lists the factors used and the density, 4.43 g/cm³ × (1 − porosity). Elongated or "
                   "aligned pores (lack of fusion) would lower E more along some directions: not modelled.",
    "fig_cmap": "Colour scale of this figure type. Changing it redraws the figure (no new analysis step); exports use "
                "it too. 'Save as default' makes it the start value of new projects.",
    "fig_cbar": "Height of the colour bar as a share of the plot height.",
    "fig_values": "Write E (GPa) next to the axis labels and the named directions.",
    "scratch_width": "Full width of the band around the scratch line (µm); every point in it is repaired.",
    "map_cmap": "Colour map of KAM, GROD, GOS, GND, CI and fit maps of this map, on screen and in exports. parula is "
                "MATLAB only (pymtex draws viridis instead).",
    "scratch_reach": "How far beyond the band edge (µm) parent grains and α neighbours are taken from.",
    "scratch_only_damaged": "On (default): only band points that are not indexed, have a CI below the limit, "
                            "belong to no (large enough) parent grain or fit their parent worse than 5° are "
                            "replaced; the measured points that fit their parent stay. Off: every point of the band "
                            "is replaced.",
    "scratch_ci_min": "Band points with a confidence index below this count as damaged (default 0.1).",
    "scratch_min_parent": "Only prior-β grains at least this large (µm²) fill the band: the reconstruction breaks the "
                          "damaged fringe next to a scratch into many small wrong parent grains, which would otherwise "
                          "be extended across it.",
    "scratch_exclude": "Leave the repaired points out of texture and elastic results (they are estimated, not "
                       "measured). They stay on the map and in later reconstructions.",
    "fig_view": "Which axis of the map / specimen points to the right and which up, in the projection and in the 3D "

                "sphere. The third axis points out of the page (right-handed: right × up); a '−' means the negative "
                "direction.",
})



def tip(key: str) -> str:
    return TIPS.get(key, "")
