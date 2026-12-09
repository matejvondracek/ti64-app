// Map viewer (phase 5): Leaflet (bundled with NiceGUI) on a flat CRS in micrometres.
//   lng = x (um, right), lat = y (um, down); zoom 0 = `base` um per screen pixel.
//   Base layer and overlays are server tiles (/api/ti64/...): pixels coloured by the active backend,
//   placed by ti64app.raster. Annotations / ROIs are vectors in map coordinates; drawing tools emit
//   'shape' events to Python, which records them as an annotations.set recipe step.
import { leaflet as L } from "nicegui-leaflet";

const TOOLS_2PT = ["arrow", "line", "roi_rect", "measure"];
const TOOLS_MULTI = ["polyline", "crack", "roi_poly"];
const TOOLS_1PT = ["text", "point", "probe"];
// legend snapping (fix 3.12): six positions on the map, default width of "auto size" items (fraction of the map width)
const ANCHORS = ["tl", "tc", "tr", "bl", "bc", "br"];
const AUTO_W = { scale_bar: 0.22, colorbar: 0.3, ipf_key: 0.18 };
const LEGEND_PX_PER_PT = 4;          // = tiles.LEGEND_PX_PER_PT
const SNAP_PX = 28;
// ROIs (fix 6.8.9 item 4): points of an ROI are clipped to the map, and an edge within ROI_SNAP_PX screen pixels of
// a map edge snaps onto it; a selected ROI rectangle gets corner / edge handles and a centre handle to move it
const ROI_TOOLS = ["roi_rect", "roi_poly"];
const ROI_SNAP_PX = 8;
const ROI_HANDLES = { nw: [0, 0], n: [0.5, 0], ne: [1, 0], e: [1, 0.5], se: [1, 1], s: [0.5, 1], sw: [0, 1], w: [0, 0.5],
                      move: [0.5, 0.5] };

export default {
  template: `<div class="ti64-viewer" style="position:relative;width:100%;height:100%"></div>`,
  props: {
    base: Number,
    extent: Array,             // [x0, x1, y0, y1] um
    layer_url: String,
    layer_opacity: Number,
    overlays: Array,           // [{url, opacity}]
    shapes: Array,             // [{id, type, xy: [[x, y], ...], color, text, width_pt}]
    tool: String,
    scale_bar: Boolean,
    alt_layer_url: String,     // "Compare to original": the unedited loaded map, shown while the button is held
    initial_view: Object,      // {x0, x1, y0, y1} restored on reopen (gui_state.json)
    legends: Array,            // [{kind: scale_bar|colorbar|ipf_key, x, y, w, frame: "map"}] fractions of the MAP
                               // extent (anchored to the map: they move and scale with zoom / pan; null = old
                               // scale-bar control); dragged / resized here, exported exactly so (legends.py)
    legend_data: Object,       // {colorbar: {stops, lo, hi, label} | null, swatches: [[label, hex]], key_url}
                               // items with anchor tl|tc|tr|bl|bc|br sit in that corner of the map at `margin`
                               // (fraction of the map width); auto = width AUTO_W[kind] of the map (fix 3.12)
    legend_margin: Number,     // default margin of snapped legends (fraction of the map width)
    hex_grid: Boolean,         // hexagonal map: the zoom indicator says whether cells are drawn as brick or hexagons
    cell_um: Number,           // measurement step dx (um)
    resourcePath: String,
  },
  data() {
    return { drawPts: [] };
  },
  async mounted() {
    await this.$nextTick();
    const href = window.path_prefix + `${this.resourcePath}/leaflet/leaflet.css`;
    if (!document.querySelector(`link[href="${href}"]`)) {
      const l = document.createElement("link");
      l.rel = "stylesheet";
      l.href = href;
      document.head.appendChild(l);
    }
    const base = this.base;
    const crs = L.extend({}, L.CRS.Simple, { transformation: new L.Transformation(1 / base, 0, 1 / base, 0) });
    this.map = L.map(this.$el, {
      // whole zoom levels: every tile is drawn pixel-exact at its zoom (fractional zooms scale tiles in the
      // browser, which blurs them and leaves hairline seams)
      crs, minZoom: -9, maxZoom: 7, zoomSnap: 1, zoomDelta: 1, wheelPxPerZoomLevel: 120,
      attributionControl: false, doubleClickZoom: false, boxZoom: true,
    });
    this.$el.style.background = "var(--ti-map-bg, #d8d8d8)";      // dark theme: theme.py (fix 6.8.4)
    this.shapeLayer = L.layerGroup().addTo(this.map);
    this.previewLayer = L.layerGroup().addTo(this.map);
    this.overlayLayers = [];
    this.setLayer();
    this.setOverlays();
    const v = this.initial_view;
    if (v && isFinite(v.x0) && v.x1 > v.x0 && v.y1 > v.y0) this.zoomTo(v.x0, v.y0, v.x1, v.y1, 0); else this.fit();
    this.drawShapes();
    this.makeScaleBar();
    this.makeOverlayUi();
    this.map.on("zoomend", () => { this.drawShapes(); this.updateScaleBar(); this.renderLegends(); this.updateZoomInfo();
                                   this.emitView(); });
    // overlay lines keep their width in SCREEN pixels: tiles are drawn per zoom level with the width in px; while
    // Leaflet animates a zoom it would stretch the old tiles (thicker / thinner lines), so the overlays are hidden
    // from the start of a zoom until the tiles of the new level have loaded
    this.map.on("zoomstart", () => { for (const l of this.overlayLayers) l.setOpacity(0);
                                     if (this.legendBox) this.legendBox.style.visibility = "hidden"; });
    this.map.on("zoomend", () => { for (const l of this.overlayLayers) this.showWhenLoaded(l);
                                   if (this.legendBox) this.legendBox.style.visibility = ""; });
    this.map.on("move", () => this.positionLegends());
    // fix 6.8.5 item 16 (report 1325): when the map area changes size (Claude panel / History panel opened or
    // closed, window resized) Leaflet keeps its old size and centre, so the map ran under the History panel; after
    // the size settles, Leaflet re-measures and the region visible before is fitted into the new size
    this.resizeObs = new ResizeObserver(() => { this.renderLegends(); this.onResize(); });
    this.resizeObs.observe(this.$el);
    this.map.on("moveend", () => { if (!this.resizeT) this.viewBounds = this.map.getBounds(); this.emitView(); });
    this.viewBounds = this.map.getBounds();
    this.map.on("click", (e) => this.onClick(e));
    this.map.on("dblclick", (e) => this.finishMulti(e));
    this.map.on("mousemove", (e) => this.onMove(e));
    this.keyHandler = (ev) => {
      if (ev.key === "Escape") { this.drawPts = []; this.previewLayer.clearLayers(); }
      if (ev.key === "Enter") this.finishMulti();
    };
    document.addEventListener("keydown", this.keyHandler);
    this.$emit("ready", {});
  },
  unmounted() {
    document.removeEventListener("keydown", this.keyHandler);
    if (this.resizeObs) this.resizeObs.disconnect();
    clearTimeout(this.resizeT);
    if (this.map) this.map.remove();
  },
  watch: {
    layer_url() { this.setLayer(); },
    layer_opacity() { if (this.baseLayer) this.baseLayer.setOpacity(this.layer_opacity ?? 1); },
    overlays: { handler() { this.setOverlays(); }, deep: true },
    shapes: { handler() { this.drawShapes(); }, deep: true },
    tool() {
      this.drawPts = [];
      this.previewLayer.clearLayers();
      this.$el.style.cursor = this.tool && this.tool !== "pan" ? "crosshair" : "";
    },
    scale_bar() { this.updateScaleBar(); },
    // re-fit only when the extent really changes (every set() sends a new array; refitting on each one threw the
    // user out of a zoomed-in view when an overlay, legend or tile selection changed)
    extent(n, o) { if (JSON.stringify(n) !== JSON.stringify(o)) this.fit(); },
    legends: { handler() { this.updateScaleBar(); this.renderLegends(); }, deep: true },
    legend_data: { handler() { this.renderLegends(); }, deep: true },
    hex_grid() { this.updateZoomInfo(); },
    cell_um() { this.updateZoomInfo(); },
  },
  methods: {
    ll(x, y) { return L.latLng(y, x); },
    bounds() {
      const [x0, x1, y0, y1] = this.extent;
      return L.latLngBounds(this.ll(x0, y0), this.ll(x1, y1));
    },
    onResize() {
      if (!this.map) return;
      const r = this.$el.getBoundingClientRect();
      const sz = [Math.round(r.width), Math.round(r.height)];
      if (sz[0] < 20 || sz[1] < 20) return;                       // hidden (other tab): nothing to fit
      if (!this.lastSize) { this.lastSize = sz; return; }
      if (sz[0] === this.lastSize[0] && sz[1] === this.lastSize[1]) return;
      this.lastSize = sz;
      if (!this.resizeT) this.preBounds = this.viewBounds;         // the view before the size started to change
      clearTimeout(this.resizeT);
      this.resizeT = setTimeout(() => {
        this.resizeT = null;
        this.map.invalidateSize({ animate: false, pan: false });
        const b = this.preBounds;
        if (b && b.isValid()) {
          const full = this.bounds();
          const clip = L.latLngBounds([Math.max(b.getSouth(), full.getSouth()), Math.max(b.getWest(), full.getWest())],
                                      [Math.min(b.getNorth(), full.getNorth()), Math.min(b.getEast(), full.getEast())]);
          this.map.fitBounds(clip.isValid() ? clip : full, { padding: [10, 10], animate: false });
        } else this.fit();
        this.viewBounds = this.map.getBounds();
        this.renderLegends();
      }, 160);
    },
    fit() {
      if (!this.map || !this.extent) return;
      this.map.fitBounds(this.bounds(), { padding: [10, 10] });
    },
    zoomTo(x0, y0, x1, y1, pad = 20) {
      this.map.fitBounds(L.latLngBounds(this.ll(x0, y0), this.ll(x1, y1)), { padding: [pad, pad] });
    },
    // hold-to-compare: swap the base layer for the original (unedited) map in the same view and zoom
    showAlt(on) {
      if (!this.map || !this.alt_layer_url) return;
      if (on && !this.altLayer) {
        this.altLayer = L.tileLayer(this.alt_layer_url, this.tileOptions(1, 2)).addTo(this.map);
        if (this.baseLayer) this.baseLayer.setOpacity(0);
        for (const l of this.overlayLayers) l.setOpacity(0);
        this.shapeLayer.remove();
        this.$el.classList.add("ti64-showing-original");
        this.$emit("compare", { on: true });
      } else if (!on && this.altLayer) {
        this.map.removeLayer(this.altLayer);
        this.altLayer = null;
        if (this.baseLayer) this.baseLayer.setOpacity(this.layer_opacity ?? 1);
        for (const l of this.overlayLayers) l.setOpacity(l._ti64Opacity ?? 1);
        this.shapeLayer.addTo(this.map);
        this.$el.classList.remove("ti64-showing-original");
        this.$emit("compare", { on: false });
      }
    },
    getView() {
      const b = this.map.getBounds();
      return { x0: b.getWest(), x1: b.getEast(), y0: b.getSouth(), y1: b.getNorth(), zoom: this.map.getZoom() };
    },
    emitView() {
      const b = this.map.getBounds();
      // lat grows downwards: 'south' (smaller lat) is the top edge of the screen
      this.$emit("view", { x0: b.getWest(), x1: b.getEast(), y0: Math.min(b.getSouth(), b.getNorth()),
                           y1: Math.max(b.getSouth(), b.getNorth()), zoom: this.map.getZoom() });
    },
    tileOptions(opacity, z) {
      return { tileSize: 256, minZoom: -9, maxZoom: 7, noWrap: true, bounds: this.bounds(), keepBuffer: 3,
               opacity: opacity ?? 1, zIndex: z, className: "ti64-pixelated", updateWhenZooming: false };
    },
    setLayer() {
      if (!this.map) return;
      if (this.baseLayer) { this.map.removeLayer(this.baseLayer); this.baseLayer = null; }
      if (this.layer_url) this.baseLayer = L.tileLayer(this.layer_url, this.tileOptions(this.layer_opacity, 1)).addTo(this.map);
    },
    setOverlays() {
      if (!this.map) return;
      for (const l of this.overlayLayers) this.map.removeLayer(l);
      this.overlayLayers = (this.overlays || []).map((o, i) => {
        const l = L.tileLayer(o.url, this.tileOptions(o.opacity, 10 + i));
        l._ti64Opacity = o.opacity ?? 1;
        return l.addTo(this.map);
      });
    },
    showWhenLoaded(l) {
      if (!l.isLoading || !l.isLoading()) { if (!this.altLayer) l.setOpacity(l._ti64Opacity ?? 1); return; }
      l.once("load", () => { if (!this.altLayer) l.setOpacity(l._ti64Opacity ?? 1); });
    },
    // ---- shapes ---------------------------------------------------------------------------------
    pxToUm(px) { return px * this.base / Math.pow(2, this.map.getZoom()); },
    arrowHead(p0, p1, color) {
      const dx = p1[0] - p0[0], dy = p1[1] - p0[1];
      const n = Math.hypot(dx, dy) || 1;
      const len = Math.min(this.pxToUm(14), 0.45 * n), w = 0.6 * len;
      const ux = dx / n, uy = dy / n;
      const bx = p1[0] - ux * len, by = p1[1] - uy * len;
      return L.polygon([this.ll(p1[0], p1[1]), this.ll(bx - uy * w / 2, by + ux * w / 2), this.ll(bx + uy * w / 2, by - ux * w / 2)],
                       { color, fillColor: color, fillOpacity: 1, weight: 1, interactive: false });
    },
    label(at, text, color, dx = 6, dy = -8) {
      return L.marker(at, { interactive: false, icon: L.divIcon({ className: "ti64-label", iconSize: null,
        html: `<span style="color:${color};position:relative;left:${dx}px;top:${dy}px">${text}</span>` }) });
    },
    drawShapes() {
      if (!this.map) return;
      this.shapeLayer.clearLayers();
      for (const s of this.shapes || []) {
        const c = s.color || "#000000";
        const lls = s.xy.map((p) => this.ll(p[0], p[1]));
        const w = Math.max(1, (s.width_pt || 1.5) * 1.33);
        let lyr = null;
        if (s.type === "text") {
          lyr = L.marker(lls[0], { icon: L.divIcon({ className: "ti64-label", html: `<span style="color:${c}">${s.text}</span>`, iconSize: null }) });
        } else if (s.type === "point") {
          lyr = L.circleMarker(lls[0], { radius: 5, color: c, fillColor: c, fillOpacity: 1, weight: 1 });
          if (s.text) this.label(lls[0], s.text, c).addTo(this.shapeLayer);
        } else if (s.type === "arrow") {
          lyr = L.layerGroup([L.polyline(lls, { color: c, weight: w }), this.arrowHead(s.xy[0], s.xy[1], c)]);
          if (s.text) this.label(lls[0], s.text, c, -14, -10).addTo(this.shapeLayer);
        } else if (s.type === "roi_rect" || s.type === "roi_poly") {
          lyr = s.type === "roi_rect"
            ? L.rectangle(L.latLngBounds(lls[0], lls[1]), { color: c, weight: 2, dashArray: "6 4", fill: false })
            : L.polygon(lls, { color: c, weight: 2, dashArray: "6 4", fill: false });
          // label at the top-left corner of the ROI
          const tl = L.latLng(Math.min(...s.xy.map((q) => q[1])), Math.min(...s.xy.map((q) => q[0])));
          if (s.text) this.label(tl, s.text, c, 2, -10).addTo(this.shapeLayer);
        } else {
          lyr = L.polyline(lls, { color: c, weight: s.type === "crack" ? Math.max(w, 3) : w });
          if (s.type === "crack" && s.text) this.label(lls[lls.length - 1], s.text, c).addTo(this.shapeLayer);
        }
        lyr.on && lyr.on("click", (ev) => {
          L.DomEvent.stop(ev);
          if (s.type === "roi_rect" && (!this.tool || this.tool === "pan")) {     // select it for editing
            this.selRoi = this.selRoi === s.id ? null : s.id;
            this.drawShapes();
          }
          this.$emit("shape_click", { id: s.id });
        });
        lyr.addTo(this.shapeLayer);
        if (s.type === "roi_rect" && s.id === this.selRoi && (!this.tool || this.tool === "pan")) this.roiHandles(s, lyr, c);
      }
    },
    // ---- ROI editing (fix 6.8.9 item 4) ---------------------------------------------------------
    snapPt(p) {
      if (!this.extent) return p;
      const [x0, x1, y0, y1] = this.extent;
      const s = this.pxToUm(ROI_SNAP_PX);
      let x = Math.min(Math.max(p[0], x0), x1), y = Math.min(Math.max(p[1], y0), y1);
      if (x - x0 < s) x = x0; else if (x1 - x < s) x = x1;
      if (y - y0 < s) y = y0; else if (y1 - y < s) y = y1;
      return [x, y];
    },
    rectOf(xy) {
      return { xa: Math.min(xy[0][0], xy[1][0]), xb: Math.max(xy[0][0], xy[1][0]),
               ya: Math.min(xy[0][1], xy[1][1]), yb: Math.max(xy[0][1], xy[1][1]) };
    },
    // the rectangle after dragging handle k to p (um); 'move' shifts it, kept inside the map
    dragRect(r0, k, p, start) {
      const r = { ...r0 };
      if (k === "move") {
        let dx = p[0] - start[0], dy = p[1] - start[1];
        if (this.extent) {
          const [x0, x1, y0, y1] = this.extent;
          dx = Math.min(Math.max(dx, x0 - r0.xa), x1 - r0.xb);
          dy = Math.min(Math.max(dy, y0 - r0.ya), y1 - r0.yb);
        }
        r.xa += dx; r.xb += dx; r.ya += dy; r.yb += dy;
        // a moved edge near a map edge snaps onto it (the size stays)
        const q = this.snapPt([r.xa, r.ya]), q2 = this.snapPt([r.xb, r.yb]);
        if (q[0] !== r.xa) { r.xb += q[0] - r.xa; r.xa = q[0]; } else if (q2[0] !== r.xb) { r.xa += q2[0] - r.xb; r.xb = q2[0]; }
        if (q[1] !== r.ya) { r.yb += q[1] - r.ya; r.ya = q[1]; } else if (q2[1] !== r.yb) { r.ya += q2[1] - r.yb; r.yb = q2[1]; }
        return r;
      }
      const sp = this.snapPt(p);
      if (k.includes("w")) r.xa = sp[0];
      if (k.includes("e")) r.xb = sp[0];
      if (k.includes("n")) r.ya = sp[1];
      if (k.includes("s")) r.yb = sp[1];
      return { xa: Math.min(r.xa, r.xb), xb: Math.max(r.xa, r.xb), ya: Math.min(r.ya, r.yb), yb: Math.max(r.ya, r.yb) };
    },
    roiHandles(s, rect, color) {
      const r0 = this.rectOf(s.xy);
      const markers = {};
      const place = (r) => {
        for (const [k, [fx, fy]] of Object.entries(ROI_HANDLES))
          markers[k].setLatLng(this.ll(r.xa + fx * (r.xb - r.xa), r.ya + fy * (r.yb - r.ya)));
      };
      for (const [k, [fx, fy]] of Object.entries(ROI_HANDLES)) {
        const mv = k === "move";
        const html = mv
          ? `<div title="Drag to move the ROI" style="width:18px;height:18px;border-radius:50%;background:${color};` +
            `border:2px solid #fff;box-shadow:0 0 2px #000;cursor:move"></div>`
          : `<div title="Drag to resize the ROI" style="width:10px;height:10px;background:#fff;border:2px solid ${color};` +
            `box-shadow:0 0 2px #000;cursor:${k.length === 2 ? k + "-resize" : (k === "n" || k === "s" ? "ns-resize" : "ew-resize")}"></div>`;
        const sz = mv ? 22 : 14;
        const m = L.marker(this.ll(r0.xa + fx * (r0.xb - r0.xa), r0.ya + fy * (r0.yb - r0.ya)), {
          draggable: true, zIndexOffset: 1000, keyboard: false,
          icon: L.divIcon({ className: "ti64-roi-handle", html, iconSize: [sz, sz], iconAnchor: [sz / 2, sz / 2] }),
        });
        markers[k] = m;
        let start = null, cur = r0;
        m.on("dragstart", (ev) => { start = [ev.target.getLatLng().lng, ev.target.getLatLng().lat]; });
        m.on("drag", (ev) => {
          cur = this.dragRect(r0, k, [ev.latlng.lng, ev.latlng.lat], start);
          rect.setBounds(L.latLngBounds(this.ll(cur.xa, cur.ya), this.ll(cur.xb, cur.yb)));
          place(cur);
        });
        m.on("dragend", () => {
          if (cur.xb - cur.xa <= 0 || cur.yb - cur.ya <= 0) { this.drawShapes(); return; }
          this.$emit("shape_edit", { id: s.id, xy: [[cur.xa, cur.ya], [cur.xb, cur.yb]] });
        });
        m.addTo(this.shapeLayer);
      }
    },
    // ---- drawing --------------------------------------------------------------------------------
    pt(e) { return [e.latlng.lng, e.latlng.lat]; },
    onClick(e) {
      const t = this.tool;
      if (!t || t === "pan") {                      // a click beside a selected ROI ends its editing
        if (this.selRoi) { this.selRoi = null; this.drawShapes(); }
        return;
      }
      const p = ROI_TOOLS.includes(t) ? this.snapPt(this.pt(e)) : this.pt(e);
      if (TOOLS_1PT.includes(t)) { this.$emit(t === "probe" ? "probe" : "shape", { type: t, xy: [p] }); return; }
      this.drawPts.push(p);
      if (TOOLS_2PT.includes(t) && this.drawPts.length === 2) {
        const xy = this.drawPts;
        this.drawPts = [];
        this.previewLayer.clearLayers();
        this.$emit(t === "measure" ? "measure" : "shape", { type: t, xy });
      }
    },
    finishMulti() {
      if (!TOOLS_MULTI.includes(this.tool)) return;
      // a double click adds the same point twice: drop duplicates
      const xy = this.drawPts.filter((p, i, a) => i === 0 || Math.hypot(p[0] - a[i - 1][0], p[1] - a[i - 1][1]) > 1e-9);
      this.drawPts = [];
      this.previewLayer.clearLayers();
      if (xy.length >= (this.tool === "roi_poly" ? 3 : 2)) this.$emit("shape", { type: this.tool, xy });
    },
    onMove(e) {
      const p0 = this.pt(e);
      this.$emit("cursor", { x: p0[0], y: p0[1] });
      if (!this.drawPts.length) return;
      const p = ROI_TOOLS.includes(this.tool) ? this.snapPt(p0) : p0;
      this.previewLayer.clearLayers();
      const pts = [...this.drawPts, p].map((q) => this.ll(q[0], q[1]));
      if (this.tool === "roi_rect") L.rectangle(L.latLngBounds(pts[0], pts[pts.length - 1]), { color: "#00a0ff", weight: 1, dashArray: "4 4", fill: false, interactive: false }).addTo(this.previewLayer);
      else L.polyline(pts, { color: "#ff00ff", weight: 1.5, dashArray: "4 4", interactive: false }).addTo(this.previewLayer);
    },
    // ---- scale bar ------------------------------------------------------------------------------
    makeScaleBar() {
      const Ctl = L.Control.extend({
        onAdd: () => {
          const d = L.DomUtil.create("div", "ti64-scalebar");
          d.innerHTML = `<div class="bar"></div><div class="lab"></div>`;
          return d;
        },
      });
      this.scaleCtl = new Ctl({ position: "bottomleft" });
      this.scaleCtl.addTo(this.map);
      this.updateScaleBar();
    },
    updateScaleBar() {
      if (!this.scaleCtl) return;
      const el = this.scaleCtl.getContainer();
      el.style.display = this.scale_bar && !this.legends ? "" : "none";
      const umPerPx = this.pxToUm(1);
      const target = 120 * umPerPx;
      const p = Math.pow(10, Math.floor(Math.log10(target)));
      let len = p;
      for (const m of [5, 2, 1]) { if (m * p <= target) { len = m * p; break; } }
      el.querySelector(".bar").style.width = `${len / umPerPx}px`;
      el.querySelector(".lab").textContent = len >= 1000 ? `${len / 1000} mm` : `${+len.toPrecision(3)} µm`;
    },
    // width of a scale-bar box: a typed bar length longer than the style's share of the box widens it (the same rule
    // as legends.bar_length, so screen and export agree)
    scaleBarWidth(it, wpx) {
      const fill = { app: 0.8, mtex: 0.8, mtex_axes: 0.7 }[it.style || "app"] || 0.8;
      const bar = it.length_um ? it.length_um / this.pxToUm(1) : 0;
      return bar > fill * wpx ? bar / fill : wpx;
    },
    minBoxPx(it) {
      if (it.kind !== "scale_bar" || !it.length_um) return 20;
      const fill = { app: 0.8, mtex: 0.8, mtex_axes: 0.7 }[it.style || "app"] || 0.8;
      return Math.max(20, it.length_um / this.pxToUm(1) / fill);
    },
    niceLength(maxUm) {
      const p = Math.pow(10, Math.floor(Math.log10(maxUm)));
      for (const m of [5, 2, 1]) if (m * p <= maxUm) return m * p;
      return p / 2;
    },
    barLabel(L) {
      if (L >= 1000) return `${+(L / 1000).toPrecision(3)} mm`;
      if (L < 1) return `${+(L * 1000).toPrecision(3)} nm`;
      return `${+L.toPrecision(3)} µm`;
    },
    // ---- legends on the map (drag to move, drag the corner to resize; positions = fractions of the view) --------
    makeOverlayUi() {
      this.legendBox = document.createElement("div");
      this.legendBox.style.cssText = "position:absolute;inset:0;pointer-events:none;z-index:750;overflow:hidden";
      this.$el.appendChild(this.legendBox);
      this.zoomInfo = document.createElement("div");
      this.zoomInfo.className = "ti64-zoominfo";
      this.zoomInfo.setAttribute("tabindex", "0");
      this.zoomInfo.setAttribute("data-testid", "viewer_zoominfo");
      this.zoomInfo.style.cssText = "position:absolute;left:50%;transform:translateX(-50%);top:8px;z-index:760;" +
        "font:11px sans-serif;white-space:nowrap;color:#1f2937;" +
        "background:rgba(255,255,255,.9);padding:2px 8px;border-radius:10px;border:1px solid #cbd5e1;cursor:help";
      this.$el.appendChild(this.zoomInfo);
      // hover / keyboard-focus tooltip drawn in the page (the explanation of brick vs hexagons)
      this.zoomTip = document.createElement("div");
      this.zoomTip.setAttribute("data-testid", "viewer_zoomtip");
      this.zoomTip.style.cssText = "position:absolute;left:50%;transform:translateX(-50%);top:34px;z-index:770;" +
        "max-width:380px;font:13px 'Segoe UI',sans-serif;line-height:1.35;color:#fff;background:#4b5563;" +
        "padding:6px 10px;border-radius:6px;display:none;pointer-events:none";
      this.$el.appendChild(this.zoomTip);
      const show = () => { this.zoomTip.textContent = this.zoomInfo.dataset.tip || ""; this.zoomTip.style.display = ""; };
      const hide = () => { this.zoomTip.style.display = "none"; };
      this.zoomInfo.addEventListener("mouseenter", show);
      this.zoomInfo.addEventListener("focus", show);
      this.zoomInfo.addEventListener("mouseleave", hide);
      this.zoomInfo.addEventListener("blur", hide);
      this.renderLegends();
      this.updateZoomInfo();
    },
    updateZoomInfo() {
      if (!this.zoomInfo || !this.map) return;
      const umPerPx = this.pxToUm(1);
      const cellPx = (this.cell_um || 0) / umPerPx;
      let txt = `${Math.round(100 * Math.pow(2, this.map.getZoom()))} %`;
      let tip = "Zoom of the view (100 % = one screen pixel per image pixel).";
      if (this.cell_um) {
        txt += ` · cell ${cellPx >= 10 ? cellPx.toFixed(0) : cellPx.toFixed(1)} px`;
        if (this.hex_grid) {
          txt += cellPx >= 8 ? " · hexagons" : " · brick";
          tip = "Hexagonal grid. Brick: each measurement is drawn as a rectangle (one step wide, one row high) and " +
                "every other row is shifted by half a step, like hexRaster in EBSD_part2.m - exact, but the cell " +
                "corners look square. Hexagons: from 8 screen pixels per cell on, each measurement is drawn as its " +
                "true regular hexagon (neighbouring rows offset by half a cell). The analysis always uses the " +
                "hexagonal grid; this only changes the drawing. Exports: native and 2x are brick, 4x and larger " +
                "are hexagons.";
        } else {
          tip = "Square grid: one square cell per measurement.";
        }
      }
      this.zoomInfo.textContent = txt;
      this.zoomInfo.dataset.tip = tip;
      this.zoomInfo.setAttribute("aria-label", `${txt}. ${tip}`);
      this.zoomInfo.dataset.mode = this.hex_grid ? (cellPx >= 8 ? "hexagons" : "brick") : "square";
    },
    legendHtml(it, wpx) {
      // fix 6.8.2: every legend is the SAME picture as in exports (legends.item_image), drawn by the server at
      // LEGEND_PX_PER_PT pixels per point; its size follows the font size in points, not the box (legendDisplayW)
      const d = this.legend_data || {};
      if (!d.pt_um || !this.extent) return "";
      const cb = d.colorbar;
      const hasBar = cb && cb.stops && cb.stops.length;
      if (it.kind === "colorbar" && !hasBar && !(d.swatches && d.swatches.length)) return "";   // nothing to show
      if (it.kind === "ipf_key" && !d.key) return "";                                          // no IPF colouring
      const [x0, x1] = this.extent;
      const info = { axes: d.axes || [], colorbar: hasBar ? cb.stops : null,
                     clim: hasBar ? [cb.lo, cb.hi] : null, colorbar_label: hasBar ? (cb.label || "") : "",
                     legend: d.swatches || [] };
      const item = { ...it, w: it.auto ? (AUTO_W[it.kind] || it.w) : it.w };
      const json = JSON.stringify({ item, map_w_um: x1 - x0, pt_um: d.pt_um, info, key: d.key || "" });
      const b64 = btoa(unescape(encodeURIComponent(json))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
      return `<img src="/api/ti64/legend.png?d=${b64}" draggable="false" alt="${it.kind}" ` +
             `style="width:100%;display:block;pointer-events:none">`;
    },
    // screen width of a legend picture: natural width / px per point x screen px per point
    legendDisplayW(img) {
      const d = this.legend_data || {};
      if (!d.pt_um || !img || !img.naturalWidth) return 0;
      return img.naturalWidth / LEGEND_PX_PER_PT * d.pt_um / this.pxToUm(1);
    },
    // map fractions <-> container pixels (legends are anchored to the map extent)
    mapToPx(fx, fy) {
      const [x0, x1, y0, y1] = this.extent;
      return this.map.latLngToContainerPoint(this.ll(x0 + fx * (x1 - x0), y0 + fy * (y1 - y0)));
    },
    pxToMap(px, py) {
      const [x0, x1, y0, y1] = this.extent;
      const ll = this.map.containerPointToLatLng(L.point(px, py));
      return [(ll.lng - x0) / (x1 - x0), (ll.lat - y0) / (y1 - y0)];
    },
    mapWidthPx() {
      const [x0, x1] = this.extent;
      return (x1 - x0) / this.pxToUm(1);
    },
    positionLegends() {
      if (!this.legendBox || !this.map || !this.extent) return;
      for (const box of this.legendBox.children) {
        const it = (this.legends || [])[+box.dataset.index];
        if (!it || box.dataset.dragging) continue;
        const w = parseFloat(box.style.width);
        const p = it.anchor ? this.anchorPx(it.anchor, w, box.offsetHeight, this.marginOf(it))
                            : this.mapToPx(it.x, it.y);
        box.style.left = `${p.x}px`;
        box.style.top = `${p.y}px`;
      }
    },
    marginOf(it) {
      const m = it.margin ?? this.legend_margin;
      return (m === null || m === undefined ? 0.02 : m) * this.mapWidthPx();
    },
    // top-left corner (container px) of a w x h box snapped to an anchor of the map with margin m (px)
    anchorPx(a, w, h, m) {
      const p0 = this.mapToPx(0, 0), p1 = this.mapToPx(1, 1);
      const x = a[1] === "l" ? p0.x + m : a[1] === "r" ? p1.x - m - w : (p0.x + p1.x - w) / 2;
      const y = a[0] === "t" ? p0.y + m : p1.y - m - h;
      return { x, y };
    },
    nearestAnchor(left, top, w, h, m) {
      let best = null, bd = SNAP_PX;
      for (const a of ANCHORS) {
        const p = this.anchorPx(a, w, h, m);
        const d = Math.hypot(p.x - left, p.y - top);
        if (d < bd) { bd = d; best = a; }
      }
      return best;
    },
    renderLegends() {
      if (!this.legendBox || !this.map || !this.extent) return;
      this.legendBox.innerHTML = "";
      const items = this.legends || [];
      const MW = this.mapWidthPx();
      const fix = [];                        // anchored items whose stored x / y differ from where they sit now
      items.forEach((it, i) => {
        const box = document.createElement("div");
        let wpx = Math.max(4, (it.auto ? (AUTO_W[it.kind] || it.w) : it.w) * MW);
        if (it.kind === "scale_bar") wpx = this.scaleBarWidth(it, wpx);
        const p0 = this.mapToPx(it.x, it.y);
        box.className = "ti64-legend";
        box.dataset.kind = it.kind;
        box.dataset.index = String(i);
        box.setAttribute("data-testid", `legend_${it.kind}`);
        box.style.cssText = `position:absolute;left:${p0.x}px;top:${p0.y}px;width:${wpx}px;` +
                            "pointer-events:auto;cursor:move;user-select:none;outline:1px dashed transparent";
        box.title = "Fixed to the map: it moves and scales with zoom and pan. Drag to move it (it snaps to the corners " +
                    "and edge centres of the map), drag the blue corner to resize it. Exports put it exactly here.";
        const handle = document.createElement("div");
        handle.style.cssText = "position:absolute;right:-6px;bottom:-6px;width:12px;height:12px;background:#2563eb;" +
                               "border:2px solid #fff;border-radius:3px;cursor:nwse-resize";
        const fill = (w) => {
          // resizing a server-drawn scale bar: stretch the picture while dragging, redraw it on release
          const img = it.kind === "scale_bar" && box.dataset.dragging ? box.querySelector("img") : null;
          if (img) return;
          const html = this.legendHtml(it, w);
          box.innerHTML = html;
          box.appendChild(handle);
          box.style.display = html ? "" : "none";       // nothing to draw for this map: no box at all
        };
        fill(wpx);
        // a server-drawn picture has its size only once loaded: the box takes the picture's width at its point size
        // (fix 6.8.2), an anchored box is placed again then, and the stored position (used by exports) follows
        const fitImg = (img) => { const dw = this.legendDisplayW(img); if (dw) box.style.width = `${dw}px`; };
        for (const img of box.querySelectorAll("img")) {
          if (img.complete && img.naturalWidth) continue;          // placed below, after the box is in the page
          img.addEventListener("load", () => {
            if (box.dataset.dragging || !box.isConnected) return;
            fitImg(img);
            if (!it.anchor) return;
            const w = parseFloat(box.style.width);
            const p = this.anchorPx(it.anchor, w, box.offsetHeight, this.marginOf(it));
            box.style.left = `${p.x}px`;
            box.style.top = `${p.y}px`;
            const [fx, fy] = this.pxToMap(p.x, p.y);
            const cur = (this.legends || [])[i];
            if (cur && (Math.abs(fx - cur.x) > 1e-4 || Math.abs(fy - cur.y) > 1e-4)) {
              this.$emit("legends", { items: (this.legends || []).map((o, j) => (j === i
                ? { ...o, x: fx, y: fy, frame: "map" } : { ...o, frame: "map" })) });
            }
          }, { once: true });
        }
        box.onmouseenter = () => { box.style.outlineColor = "#2563eb"; };
        box.onmouseleave = () => { box.style.outlineColor = "transparent"; };
        const start = (e, mode) => {
          e.preventDefault();
          e.stopPropagation();
          this.map.dragging.disable();
          box.dataset.dragging = "1";
          const r0 = { x: e.clientX, y: e.clientY, left: parseFloat(box.style.left), top: parseFloat(box.style.top),
                       w: parseFloat(box.style.width) };
          const move = (m) => {
            if (mode === "move") {
              let nl = r0.left + m.clientX - r0.x, nt = r0.top + m.clientY - r0.y;
              const a = this.nearestAnchor(nl, nt, r0.w, box.offsetHeight, this.marginOf(it));
              if (a) { const p = this.anchorPx(a, r0.w, box.offsetHeight, this.marginOf(it)); nl = p.x; nt = p.y; }
              box.dataset.snap = a || "";
              box.style.outline = a ? "2px solid #2563eb" : "1px dashed #2563eb";
              box.style.left = `${nl}px`;
              box.style.top = `${nt}px`;
            } else {
              // a typed bar length sets the smallest box: the bar may fill at most its style's share (legends.py
              // min_scale_bar_w, fix 6.8.1 item 6); the drag stops there and the app says so
              const minPx = this.minBoxPx(it);
              let nw = Math.max(r0.w + m.clientX - r0.x, 20);
              if (nw < minPx) { nw = minPx; box.dataset.limited = "1"; }
              box.style.width = `${nw}px`;
              fill(nw);
            }
          };
          const up = () => {
            document.removeEventListener("pointermove", move);
            document.removeEventListener("pointerup", up);
            this.map.dragging.enable();
            delete box.dataset.dragging;
            box.style.outline = "1px dashed transparent";
            const nw = parseFloat(box.style.width), nl = parseFloat(box.style.left), nt = parseFloat(box.style.top);
            const [fx, fy] = this.pxToMap(nl, nt);
            const upd = mode === "move" ? { anchor: box.dataset.snap || null }
                                        : { auto: false, anchor: it.anchor || null };     // a manual size
            delete box.dataset.snap;
            const next = (this.legends || []).map((o, j) => (j === i
              ? { ...o, ...upd, x: fx, y: fy, w: nw / this.mapWidthPx(), frame: "map" } : { ...o, frame: "map" }));
            const limited = box.dataset.limited ? nw / this.mapWidthPx() : 0;
            delete box.dataset.limited;
            this.$emit("legends", limited ? { items: next, limited } : { items: next });
          };
          document.addEventListener("pointermove", move);
          document.addEventListener("pointerup", up);
        };
        box.addEventListener("pointerdown", (e) => start(e, e.target === handle ? "resize" : "move"));
        box.addEventListener("click", (e) => e.stopPropagation());
        box.addEventListener("dblclick", (e) => e.stopPropagation());
        this.legendBox.appendChild(box);
        const im0 = box.querySelector("img");
        if (im0 && im0.complete && im0.naturalWidth) fitImg(im0);
        if (it.anchor && box.style.display !== "none") {           // snapped: place it in its corner (needs height)
          const p = this.anchorPx(it.anchor, parseFloat(box.style.width), box.offsetHeight, this.marginOf(it));
          box.style.left = `${p.x}px`;
          box.style.top = `${p.y}px`;
          const [fx, fy] = this.pxToMap(p.x, p.y);
          const fw = wpx / MW;
          if (Math.abs(fx - it.x) > 1e-4 || Math.abs(fy - it.y) > 1e-4 || Math.abs(fw - it.w) > 1e-4)
            fix.push([i, fx, fy, fw]);
        } else if (it.auto && Math.abs(wpx / MW - it.w) > 1e-4) {
          fix.push([i, it.x, it.y, wpx / MW]);
        }
      });
      if (fix.length) {                        // keep the stored fractions = what is shown (exports use them)
        const next = items.map((o, j) => { const f = fix.find((q) => q[0] === j);
          return f ? { ...o, x: f[1], y: f[2], w: f[3], frame: "map" } : { ...o, frame: "map" }; });
        this.$emit("legends", { items: next });
      }
    },
  },
};
