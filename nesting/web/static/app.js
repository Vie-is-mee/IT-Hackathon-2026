(() => {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const PALETTE = [
    "#0f766e", "#1d5f8a", "#c26d1f", "#b83b5e", "#2b8a9e", "#5b8220",
    "#c9512b", "#2a7b6f", "#3a6ea5", "#a97c17", "#a83842", "#477865",
  ];
  const MAX_LOG_ITEMS = 150;
  const CANVAS_PLACE_THRESH = 3000;
  const CANVAS_VERT_THRESH = 40000;
  const MAX_INPUT_FILE_BYTES = 5 * 1024 * 1024;
  const MAX_OUTPUT_FILE_BYTES = 8 * 1024 * 1024;

  const $ = (id) => document.getElementById(id);
  const fmtInt = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 0 });
  const fmt2 = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 });
  const fmt2Fix = new Intl.NumberFormat("vi-VN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const fmt4 = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 4 });
  const fmt6 = new Intl.NumberFormat("vi-VN", { minimumFractionDigits: 6, maximumFractionDigits: 6 });

  function isFin(x) { return typeof x === "number" && Number.isFinite(x); }
  function clearEl(el) { while (el && el.firstChild) el.removeChild(el.firstChild); }
  function mk(tag, cls, text) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined) el.textContent = String(text);
    return el;
  }
  function mkSvg(tag, attrs) {
    const el = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
    }
    return el;
  }
  function niceStep(approx) {
    if (!Number.isFinite(approx) || approx <= 0) return 500;
    const p = Math.pow(10, Math.floor(Math.log10(approx)));
    const f = approx / p;
    if (f <= 1) return p;
    if (f <= 2) return 2 * p;
    if (f <= 5) return 5 * p;
    return 10 * p;
  }
  function cssVar(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }
  function setColorFor(setId, pieceId, colorMode, pieceIdxMap) {
    if (colorMode === "piece") {
      const idx = pieceIdxMap.has(pieceId) ? pieceIdxMap.get(pieceId) : 0;
      return PALETTE[idx % PALETTE.length];
    }
    const s = Number.isFinite(Number(setId)) ? Math.abs(Math.trunc(Number(setId))) : 0;
    const raw = ((s % 290000) * 137.508) % 290;
    const hue = Number.isFinite(raw) ? (raw < 248 ? raw : raw + 70) : 0;
    return `hsl(${hue.toFixed(1)}, 48%, 48%)`;
  }
  function formatUb(ub) {
    if (typeof ub === "string") return ub.length > 12 ? `${ub.slice(0, 6)}... (${ub.length} chữ số)` : ub;
    return isFin(ub) ? fmtInt.format(ub) : "—";
  }

  /* ---------- Application state ---------- */
  const state = {
    activeTab: "solve",
    health: null,
    demos: [],
    samples: [],
    // Generation counters incremented BEFORE every first await (P0.7)
    inputSeq: 0,
    resultSeq: 0,
    compareSeq: 0,
    // Current primary input & output
    input: null,
    inputHash: null,
    inputName: "",
    inputMeta: null,
    pieceIdx: new Map(),
    solution: null,
    check: null,
    sourceLabel: "",
    sourceTag: "",
    sourceTagKind: "",
    activeDemoId: null,
    mode: "competition_strict",
    submitting: false,
    // Display options
    colorMode: "set",
    showTightest: true,
    selectedViolIdx: -1,
    // Active job tracking
    job: null, // {id, inputHash, inputName, since, timerId, abortCtrl, backoffMs}
    // Compare state
    cmp: null, // {demo, input, inputHash, labelA, outA, chkA, labelB, outB, chkB}
    cmpSync: true,
    cmpColorMode: "set",
    // Log counter
    logCount: 0,
  };

  /* ---------- Logging & connection ---------- */
  function addLog(msg, kind = "") {
    state.logCount += 1;
    const ul = $("logList");
    const li = mk("li", kind);
    const tm = mk("time", "", new Date().toLocaleTimeString("vi-VN", { hour12: false }));
    li.appendChild(tm);
    li.appendChild(document.createTextNode(String(msg)));
    ul.insertBefore(li, ul.firstChild);
    while (ul.children.length > MAX_LOG_ITEMS) ul.removeChild(ul.lastChild);
    $("logCount").textContent = `(${state.logCount})`;
  }

  function setConn(kind, txt) {
    $("connDot").className = `dot ${kind}`;
    $("connTxt").textContent = txt;
  }

  async function apiFetch(path, body, signal) {
    const opts = body !== undefined
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
          signal,
        }
      : { method: "GET", signal };
    const r = await fetch(path, opts);
    let data = null;
    try { data = await r.json(); } catch { data = null; }
    if (!r.ok) {
      const msg = (data && data.error) ? String(data.error) : `HTTP ${r.status}`;
      const err = new Error(msg);
      err.status = r.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  /* ---------- Reusable CAD Viewer (SVG with O(1) hover map + Canvas fallback) ---------- */
  class SheetViewer {
    constructor(wrapEl, stageEl, emptyEl, legendEl, tipEl, onViewBoxChange) {
      this.wrap = wrapEl;
      this.stage = stageEl;
      this.empty = emptyEl;
      this.legend = legendEl;
      this.tip = tipEl;
      this.onViewBoxChange = onViewBoxChange || null;
      this.vb = null; // [x, y, w, h] in SVG space (y down; sheet flipped via scale(1,-1))
      this.L = 6000;
      this.W = 1500;
      this.drag = null;
      this.svgEl = null;
      this.canvasEl = null;
      this.mode = "svg";
      this.setIndex = new Map(); // str(set_id) -> Element[]
      this.highlighted = [];
      this.lastDrawArgs = null;
      this.isFitted = true;
      this._bindEvents();
    }

    _bindEvents() {
      this.wrap.addEventListener("wheel", (e) => {
        if (!this.vb) return;
        e.preventDefault();
        const r = this.wrap.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) return;
        const k = e.deltaY > 0 ? 1.16 : 1 / 1.16;
        const scale = Math.max(this.vb[2] / r.width, this.vb[3] / r.height);
        const ox = this.vb[0] + (this.vb[2] - r.width * scale) / 2;
        const oy = this.vb[1] + (this.vb[3] - r.height * scale) / 2;
        const px = ox + (e.clientX - r.left) * scale;
        const py = oy + (e.clientY - r.top) * scale;
        const nw = Math.max(2, Math.min(this.L * 8, this.vb[2] * k));
        const ratio = nw / this.vb[2];
        const nh = this.vb[3] * ratio;
        this.isFitted = false;
        this.setViewBox([px - (px - this.vb[0]) * ratio, py - (py - this.vb[1]) * ratio, nw, nh], true);
      }, { passive: false });

      this.wrap.addEventListener("pointerdown", (e) => {
        if (!this.vb || e.target.closest(".viewer-toolbar")) return;
        this.drag = { x: e.clientX, y: e.clientY, vb: [...this.vb], moved: false };
        this.wrap.classList.add("drag");
        try { this.wrap.setPointerCapture(e.pointerId); } catch {}
      });

      this.wrap.addEventListener("pointermove", (e) => {
        if (this.drag && this.vb) {
          if (!this.drag.moved) {
            if (Math.hypot(e.clientX - this.drag.x, e.clientY - this.drag.y) <= 2) return;
            this.drag.moved = true;
          }
          const r = this.wrap.getBoundingClientRect();
          if (r.width <= 0 || r.height <= 0) return;
          const scale = Math.max(this.drag.vb[2] / r.width, this.drag.vb[3] / r.height);
          this.setViewBox([
            this.drag.vb[0] - (e.clientX - this.drag.x) * scale,
            this.drag.vb[1] - (e.clientY - this.drag.y) * scale,
            this.drag.vb[2],
            this.drag.vb[3],
          ], true);
          return;
        }
        if (this.mode !== "svg" || !this.tip) return;
        const el = e.target && e.target.dataset && e.target.dataset.setKey !== undefined ? e.target : null;
        this._clearHighlight();
        if (!el) {
          this.tip.classList.add("hidden");
          return;
        }
        const nodes = this.setIndex.get(el.dataset.setKey) || [];
        for (const n of nodes) n.setAttribute("fill-opacity", "0.96");
        this.highlighted = nodes;
        const r = this.wrap.getBoundingClientRect();
        this.tip.textContent = `Bộ #${el.dataset.setLbl}\nMảnh: ${el.dataset.pieceLbl}\nPlacement #${el.dataset.plIdx}`;
        this.tip.classList.remove("hidden");
        const left = Math.min(r.width - 170, Math.max(8, e.clientX - r.left + 12));
        const top = Math.min(r.height - 64, Math.max(8, e.clientY - r.top + 12));
        this.tip.style.left = `${left}px`;
        this.tip.style.top = `${top}px`;
      });

      const endDrag = () => { this.drag = null; this.wrap.classList.remove("drag"); };
      this.wrap.addEventListener("pointerup", endDrag);
      this.wrap.addEventListener("pointercancel", endDrag);
      this.wrap.addEventListener("pointerleave", () => {
        this._clearHighlight();
        if (this.tip) this.tip.classList.add("hidden");
      });
    }

    _clearHighlight() {
      for (const n of this.highlighted) {
        n.setAttribute("fill-opacity", n.dataset.bad === "1" ? "0.45" : "0.72");
      }
      this.highlighted = [];
    }

    setViewBox(vb, notify = false, fitted = false) {
      this.isFitted = !!fitted;
      this.vb = [vb[0], vb[1], vb[2], vb[3]];
      if (this.mode === "svg" && this.svgEl) {
        this.svgEl.setAttribute("viewBox", this.vb.join(" "));
      } else if (this.mode === "canvas" && this.lastDrawArgs) {
        this._renderCanvas();
      }
      if (notify && this.onViewBoxChange) this.onViewBoxChange(this.vb);
    }

    _computeFitViewBox() {
      const m = Math.max(this.L, this.W) * 0.03;
      let topPad = Math.max(m * 3.4, this.W * 0.24);
      let botPad = Math.max(m * 3.0, this.W * 0.2);
      const ch = this.wrap ? this.wrap.clientHeight : 0;
      const cw = this.wrap ? this.wrap.clientWidth : 0;
      if (ch >= 180 && cw >= 200) {
        const pxTop = 64;
        const pxBot = 46;
        const availH = Math.max(80, ch - pxTop - pxBot);
        const scaleY = availH / this.W;
        if (scaleY > 0) {
          topPad = Math.max(topPad, pxTop / scaleY);
          botPad = Math.max(botPad, pxBot / scaleY);
        }
      }
      return [-m, -topPad, this.L + 2 * m, this.W + topPad + botPad];
    }

    fit(notify = false) {
      if (!this.L || !this.W) return;
      this.setViewBox(this._computeFitViewBox(), notify, true);
    }

    zoom(factor) {
      if (!this.vb) return;
      const cx = this.vb[0] + this.vb[2] / 2;
      const cy = this.vb[1] + this.vb[3] / 2;
      const nw = Math.max(2, Math.min(this.L * 8, this.vb[2] * factor));
      const nh = this.vb[3] * (nw / this.vb[2]);
      this.isFitted = false;
      this.setViewBox([cx - nw / 2, cy - nh / 2, nw, nh], true);
    }

    focusWorldRect(x0, y0, x1, y1, notify = true) {
      // Đổi trục Y từ hệ tọa độ toán học (y lên) sang SVG (y xuống)
      const sx0 = Math.min(x0, x1);
      const sx1 = Math.max(x0, x1);
      const sy0 = this.W - Math.max(y0, y1);
      const sy1 = this.W - Math.min(y0, y1);
      const span = Math.max(sx1 - sx0, sy1 - sy0, 40);
      const pad = Math.max(span * 1.4, 30);
      const cx = (sx0 + sx1) / 2;
      const cy = (sy0 + sy1) / 2;
      this.isFitted = false;
      this.setViewBox([cx - pad, cy - pad, pad * 2, pad * 2], notify);
    }

    clear(msg) {
      clearEl(this.stage);
      this.svgEl = null;
      this.canvasEl = null;
      this.setIndex.clear();
      this.highlighted = [];
      this.lastDrawArgs = null;
      this.vb = null;
      if (this.empty) {
        this.empty.textContent = msg || "";
        this.empty.classList.remove("hidden");
      }
      if (this.legend) this.legend.textContent = "—";
    }

    draw(inp, out, opts = {}) {
      if (!inp || !isFin(Number(inp.L)) || !isFin(Number(inp.W)) || !Array.isArray(inp.pieces)) {
        this.clear("Chưa có đề hợp lệ.");
        return;
      }
      const L = Number(inp.L);
      const W = Number(inp.W);
      if (L <= 0 || W <= 0 || L > 1e7 || W > 1e7) {
        this.clear("Kích thước tấm vải vượt phạm vi hiển thị.");
        return;
      }
      const sameSheet = this.L === L && this.W === W;
      this.L = L;
      this.W = W;
      const pls = (out && Array.isArray(out.placements)) ? out.placements : [];
      let totalVerts = 0;
      for (const pl of pls) {
        if (pl && Array.isArray(pl.vertices)) totalVerts += pl.vertices.length;
      }
      const useCanvas = (pls.length > CANVAS_PLACE_THRESH || totalVerts > CANVAS_VERT_THRESH) && !opts.forceSvg;
      this.lastDrawArgs = { inp, out, opts, L, W, pls };
      if (this.empty) this.empty.classList.add("hidden");
      if (!this.vb || !sameSheet || opts.resetView) {
        this.vb = this._computeFitViewBox();
        this.isFitted = true;
      }
      if (useCanvas) {
        this.mode = "canvas";
        this._setupCanvas();
        this._renderCanvas();
      } else {
        this.mode = "svg";
        this._renderSvg();
      }
    }

    _setupCanvas() {
      clearEl(this.stage);
      this.svgEl = null;
      this.setIndex.clear();
      this.highlighted = [];
      const cv = document.createElement("canvas");
      this.stage.appendChild(cv);
      this.canvasEl = cv;
    }

    _renderCanvas() {
      const { inp, opts, L, W, pls } = this.lastDrawArgs;
      const cv = this.canvasEl;
      if (!cv || !this.vb) return;
      const rect = this.wrap.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const cw = Math.max(1, Math.round(rect.width * dpr));
      const ch = Math.max(1, Math.round(rect.height * dpr));
      if (cv.width !== cw || cv.height !== ch) { cv.width = cw; cv.height = ch; }
      const ctx = cv.getContext("2d");
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, cw, ch);

      const scale = Math.min(cw / this.vb[2], ch / this.vb[3]);
      const ox = (cw - this.vb[2] * scale) / 2 - this.vb[0] * scale;
      const oy = (ch - this.vb[3] * scale) / 2 - this.vb[1] * scale;
      // Hệ tọa độ toán học: (x, y) -> (ox + x*scale, oy + (W - y)*scale)
      ctx.setTransform(scale, 0, 0, -scale, ox, oy + W * scale);
      ctx.fillStyle = cssVar("--sheet");
      ctx.fillRect(0, 0, L, W);

      const radMap = new Map();
      const pIdx = new Map();
      inp.pieces.forEach((p, i) => {
        pIdx.set(p.id, i);
        if (isFin(Number(p.radius))) radMap.set(p.id, Number(p.radius));
      });
      const colorMode = opts.colorMode || "set";
      const badIndices = opts.badIndices || new Set();
      let maxX = 0;
      let skipped = 0;
      ctx.lineWidth = Math.max(0.5 / scale, L / 4000);

      for (let i = 0; i < pls.length; i++) {
        const pl = pls[i];
        if (!pl || typeof pl !== "object") { skipped++; continue; }
        const isBad = badIndices.has(i);
        ctx.fillStyle = isBad ? cssVar("--bad") : setColorFor(pl.set_id, pl.piece_id, colorMode, pIdx);
        ctx.globalAlpha = isBad ? 0.55 : 0.78;
        if (Array.isArray(pl.vertices)) {
          if (pl.vertices.length < 3) { skipped++; continue; }
          let ok = true;
          ctx.beginPath();
          for (let j = 0; j < pl.vertices.length; j++) {
            const pt = pl.vertices[j];
            if (!Array.isArray(pt) || pt.length !== 2 || !isFin(pt[0]) || !isFin(pt[1])) { ok = false; break; }
            if (pt[0] > maxX) maxX = pt[0];
            if (j === 0) ctx.moveTo(pt[0], pt[1]);
            else ctx.lineTo(pt[0], pt[1]);
          }
          if (!ok) { skipped++; continue; }
          ctx.closePath();
          ctx.fill();
        } else if (Array.isArray(pl.center) && pl.center.length === 2 && isFin(pl.center[0]) && isFin(pl.center[1])) {
          const r = radMap.get(pl.piece_id);
          if (!isFin(r) || r <= 0) { skipped++; continue; }
          if (pl.center[0] + r > maxX) maxX = pl.center[0] + r;
          ctx.beginPath();
          ctx.arc(pl.center[0], pl.center[1], r, 0, Math.PI * 2);
          ctx.fill();
        } else {
          skipped++;
        }
      }
      ctx.globalAlpha = 1.0;
      ctx.strokeStyle = cssVar("--line-strong");
      ctx.lineWidth = Math.max(1.2 / scale, L / 1800);
      ctx.strokeRect(0, 0, L, W);

      if (this.legend) {
        const extra = skipped ? ` · bỏ qua ${skipped} lỗi tọa độ` : "";
        this.legend.textContent = `Canvas · ${fmtInt.format(pls.length)} mảnh · maxX = ${fmt2.format(maxX)} mm${extra}`;
      }
    }

    _renderSvg() {
      const { inp, opts, L, W, pls } = this.lastDrawArgs;
      clearEl(this.stage);
      this.canvasEl = null;
      this.setIndex.clear();
      this.highlighted = [];

      const sw = Math.max(L, W) / 1800;
      const uid = `g-${Math.random().toString(36).slice(2, 8)}`;
      const svg = mkSvg("svg", {
        preserveAspectRatio: "xMidYMid meet",
        viewBox: this.vb.join(" "),
        role: "img",
        "aria-label": `Sơ đồ cắt ${L} nhân ${W} mm`,
      });

      const gridStep = niceStep(Math.max(L, W) / 40);
      const defs = mkSvg("defs");
      const pat = mkSvg("pattern", { id: uid, width: gridStep, height: gridStep, patternUnits: "userSpaceOnUse" });
      pat.appendChild(mkSvg("path", {
        d: `M${gridStep} 0H0V${gridStep}`,
        fill: "none",
        stroke: "var(--grid)",
        "stroke-width": sw * 0.7,
      }));
      defs.appendChild(pat);
      svg.appendChild(defs);

      const world = mkSvg("g", { transform: `translate(0,${W}) scale(1,-1)` });
      world.appendChild(mkSvg("rect", { width: L, height: W, fill: "var(--sheet)" }));
      world.appendChild(mkSvg("rect", { width: L, height: W, fill: `url(#${uid})` }));

      const radMap = new Map();
      const pIdx = new Map();
      inp.pieces.forEach((p, i) => {
        pIdx.set(p.id, i);
        if (isFin(Number(p.radius))) radMap.set(p.id, Number(p.radius));
      });
      const colorMode = opts.colorMode || "set";
      const badIndices = opts.badIndices || new Set();
      let maxX = 0;
      let skipped = 0;

      for (let i = 0; i < pls.length; i++) {
        const pl = pls[i];
        if (!pl || typeof pl !== "object") { skipped++; continue; }
        const isBad = badIndices.has(i);
        const col = isBad ? "var(--bad)" : setColorFor(pl.set_id, pl.piece_id, colorMode, pIdx);
        let node = null;

        if (Array.isArray(pl.vertices)) {
          if (pl.vertices.length < 3) { skipped++; continue; }
          const pts = [];
          let ok = true;
          for (const pt of pl.vertices) {
            if (!Array.isArray(pt) || pt.length !== 2 || !isFin(pt[0]) || !isFin(pt[1])) { ok = false; break; }
            if (pt[0] > maxX) maxX = pt[0];
            pts.push(`${pt[0].toFixed(3)},${pt[1].toFixed(3)}`);
          }
          if (!ok) { skipped++; continue; }
          node = mkSvg("polygon", { points: pts.join(" ") });
        } else if (Array.isArray(pl.center) && pl.center.length === 2 && isFin(pl.center[0]) && isFin(pl.center[1])) {
          const r = radMap.get(pl.piece_id);
          if (!isFin(r) || r <= 0) { skipped++; continue; }
          if (pl.center[0] + r > maxX) maxX = pl.center[0] + r;
          node = mkSvg("circle", { cx: pl.center[0].toFixed(3), cy: pl.center[1].toFixed(3), r: r.toFixed(3) });
        } else {
          skipped++;
          continue;
        }

        node.setAttribute("fill", col);
        node.setAttribute("fill-opacity", isBad ? "0.42" : "0.72");
        node.setAttribute("stroke", isBad ? "var(--bad)" : col);
        node.setAttribute("stroke-width", isBad ? "2.2" : "1.0");
        node.setAttribute("vector-effect", "non-scaling-stroke");
        const sKey = `s:${String(pl.set_id)}`;
        node.dataset.setKey = sKey;
        node.dataset.setLbl = String(pl.set_id);
        node.dataset.pieceLbl = String(pl.piece_id);
        node.dataset.plIdx = String(i);
        if (isBad) node.dataset.bad = "1";
        world.appendChild(node);
        let arr = this.setIndex.get(sKey);
        if (!arr) { arr = []; this.setIndex.set(sKey, arr); }
        arr.push(node);
      }

      // Khung tấm vải
      world.appendChild(mkSvg("rect", {
        width: L, height: W, fill: "none",
        stroke: "var(--line-strong)", "stroke-width": "1.6",
        "vector-effect": "non-scaling-stroke",
      }));

      // Vạch maxX
      if (maxX > 0 && pls.length > 0) {
        world.appendChild(mkSvg("line", {
          x1: maxX, x2: maxX, y1: -W * 0.02, y2: W * 1.02,
          stroke: "var(--gold)", "stroke-width": "1.5",
          "stroke-dasharray": "6 4",
          "vector-effect": "non-scaling-stroke",
        }));
      }

      // Overlay cặp khe sát nhất hợp lệ
      const tp = opts.tightestPair;
      if (opts.showTightest && tp && Array.isArray(tp.p1) && Array.isArray(tp.p2)) {
        const [x1, y1] = tp.p1;
        const [x2, y2] = tp.p2;
        if (isFin(x1) && isFin(y1) && isFin(x2) && isFin(y2)) {
          world.appendChild(mkSvg("line", {
            x1, y1, x2, y2, stroke: "var(--gold)", "stroke-width": "2.4",
            "vector-effect": "non-scaling-stroke",
          }));
          const rMark = Math.max(Math.hypot(x2 - x1, y2 - y1) * 0.6, sw * 4.5);
          world.appendChild(mkSvg("circle", { cx: (x1 + x2) / 2, cy: (y1 + y2) / 2, r: rMark, fill: "none", stroke: "var(--gold)", "stroke-width": "1.8", "vector-effect": "non-scaling-stroke" }));
        }
      }

      // Overlay các đoạn chứng nhân p1-p2 của vi phạm QA (dùng non-scaling-stroke để phóng to khe < 1 mm vẫn sắc nét!)
      if (Array.isArray(opts.violations)) {
        opts.violations.forEach((v, vi) => {
          const isSel = vi === opts.selectedViolIdx;
          const wLn = isSel ? "2.8" : "1.8";
          if (Array.isArray(v.p1) && Array.isArray(v.p2)) {
            const [x1, y1] = v.p1;
            const [x2, y2] = v.p2;
            if (isFin(x1) && isFin(y1) && isFin(x2) && isFin(y2)) {
              world.appendChild(mkSvg("line", { x1, y1, x2, y2, stroke: "var(--bad)", "stroke-width": wLn, "vector-effect": "non-scaling-stroke" }));
              const d = Math.hypot(x2 - x1, y2 - y1);
              const rDot = isSel ? Math.max(d * 0.85, 0.35) : Math.max(d * 0.6, sw * 4);
              world.appendChild(mkSvg("circle", { cx: (x1 + x2) / 2, cy: (y1 + y2) / 2, r: rDot, fill: "none", stroke: "var(--bad)", "stroke-width": wLn, "stroke-dasharray": "4 3", "vector-effect": "non-scaling-stroke" }));
            }
          } else if (Array.isArray(v.p1) && isFin(v.p1[0]) && isFin(v.p1[1])) {
            world.appendChild(mkSvg("circle", { cx: v.p1[0], cy: v.p1[1], r: isSel ? 18 : sw * 6, fill: "none", stroke: "var(--bad)", "stroke-width": wLn, "vector-effect": "non-scaling-stroke" }));
          }
        });
      }

      svg.appendChild(world);

      // Thước động (không bao giờ dùng bước cố định 500 gây treo với L lớn)
      const rStepX = niceStep(L / 10);
      const rFont = Math.max(L, W) * 0.0115;
      for (let x = 0; x <= L + 1e-6; x += rStepX) {
        const tx = mkSvg("text", {
          x: Math.min(x, L), y: W + rFont * 1.7,
          "font-size": rFont, fill: "var(--muted)",
          "text-anchor": "middle", "font-family": "var(--mono)",
        });
        tx.textContent = fmtInt.format(Math.round(x));
        svg.appendChild(tx);
      }

      this.stage.appendChild(svg);
      this.svgEl = svg;

      if (this.legend) {
        if (!pls.length) {
          this.legend.textContent = `Tấm ${fmtInt.format(L)} × ${fmtInt.format(W)} mm`;
        } else {
          const pct = L > 0 ? (maxX / L) * 100 : 0;
          const extra = skipped ? ` · bỏ qua ${skipped} lỗi tọa độ` : "";
          this.legend.textContent = `${fmtInt.format(pls.length)} mảnh · maxX = ${fmt2.format(maxX)} mm (${fmt2.format(pct)}% chiều dài)${extra}`;
        }
      }
    }
  }

  let syncing = false;
  const solveViewer = new SheetViewer($("solveViewer"), $("solveStage"), $("solveEmpty"), $("solveLegend"), $("solveTip"));
  const qaViewer = new SheetViewer($("qaViewer"), $("qaStage"), $("qaEmpty"), $("qaLegend"), $("qaTip"));
  const cmpViewerA = new SheetViewer($("cmpViewerA"), $("cmpStageA"), $("cmpEmptyA"), $("cmpLegendA"), $("cmpTipA"), (vb) => {
    if (state.cmpSync && !syncing) { syncing = true; try { cmpViewerB.setViewBox(vb, false); } finally { syncing = false; } }
  });
  const cmpViewerB = new SheetViewer($("cmpViewerB"), $("cmpStageB"), $("cmpEmptyB"), $("cmpLegendB"), $("cmpTipB"), (vb) => {
    if (state.cmpSync && !syncing) { syncing = true; try { cmpViewerA.setViewBox(vb, false); } finally { syncing = false; } }
  });

  /* ---------- Pieces thumbnail grid (zero innerHTML) ---------- */
  function drawPiecesGrid(inp) {
    const grid = $("piecesGrid");
    clearEl(grid);
    state.pieceIdx.clear();
    if (!inp || !Array.isArray(inp.pieces)) {
      $("pieceCount").textContent = "";
      return;
    }
    const totalQty = inp.pieces.reduce((a, p) => a + (Number.isInteger(p.quantity) ? p.quantity : 0), 0);
    $("pieceCount").textContent = `${inp.pieces.length} loại · ${totalQty} mảnh`;
    inp.pieces.forEach((p, i) => {
      state.pieceIdx.set(p.id, i);
      const col = PALETTE[i % PALETTE.length];
      const fig = document.createElement("figure");
      fig.title = `${String(p.id)} (×${String(p.quantity)})`;
      if (Array.isArray(p.vertices) && p.vertices.length >= 3) {
        let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
        const pts = [];
        for (const v of p.vertices) {
          if (Array.isArray(v) && v.length === 2 && isFin(v[0]) && isFin(v[1])) {
            x0 = Math.min(x0, v[0]); y0 = Math.min(y0, v[1]);
            x1 = Math.max(x1, v[0]); y1 = Math.max(y1, v[1]);
            pts.push(`${v[0]},${v[1]}`);
          }
        }
        const w = Math.max(x1 - x0, 1);
        const h = Math.max(y1 - y0, 1);
        const m = Math.max(w, h) * 0.1;
        const svg = mkSvg("svg", { viewBox: `${x0 - m} ${-y0 - h - m} ${w + 2 * m} ${h + 2 * m}` });
        if (pts.length >= 3) {
          svg.appendChild(mkSvg("polygon", {
            transform: "scale(1,-1)",
            points: pts.join(" "),
            fill: col, "fill-opacity": "0.3",
            stroke: col, "stroke-width": Math.max(w, h) / 28,
          }));
        }
        fig.appendChild(svg);
      } else {
        const svg = mkSvg("svg", { viewBox: "-1.25 -1.25 2.5 2.5" });
        svg.appendChild(mkSvg("circle", { r: "1", fill: col, "fill-opacity": "0.3", stroke: col, "stroke-width": "0.08" }));
        fig.appendChild(svg);
      }
      fig.appendChild(mk("figcaption", "", `${String(p.id)} ×${String(p.quantity)}`));
      grid.appendChild(fig);
    });
  }

  /* ---------- KPI rendering (STRICT-ONLY) ---------- */
  const VERDICT_MAP = {
    valid_competition: { text: "Đạt chuẩn thi", cls: "ok" },
    valid_over_time: { text: "Vượt hạn 120s", cls: "warn" },
    valid_unverified_time: { text: "Hợp lệ (chưa đo giờ)", cls: "ok" },
    valid_research: { text: "Hợp lệ (Research)", cls: "warn" },
    empty: { text: "Chưa xếp được", cls: "warn" },
    invalid: { text: "Không hợp lệ", cls: "bad" },
    incomplete: { text: "Chưa xác minh", cls: "bad" },
  };

  function resetKpis() {
    $("kVerdict").textContent = "—";
    $("kVerdict").className = "val";
    $("kVerdictSub").textContent = "chưa có lời giải";
    $("kN").textContent = "—";
    $("kUb").textContent = state.inputMeta ? `cận trên ${formatUb(state.inputMeta.upper_bound)}` : "cận trên —";
    $("kUtil").textContent = "—";
    $("kUtilBar").style.transform = "scaleX(0)";
    $("kWa").textContent = "—";
    $("kWaSub").textContent = "m² · mm²";
    $("kGap").textContent = "—";
    $("kGapSub").textContent = "ngưỡng ≥ 1,0 mm";
    $("kTime").textContent = "—";
    $("kEngine").textContent = "—";
    setHiddenAndRefit($("rawBar"), true);
    $("qaTabBadge").classList.add("hidden");
    syncTabIndicator(false);
    updateExportButtons();
  }

  function updateExportButtons() {
    const hasOut = !!(state.solution && Array.isArray(state.solution.placements));
    const canPhys = !!(hasOut && state.check && state.check.valid && !state.check.incomplete);
    $("dlJsonBtn").disabled = !hasOut;
    $("dlSvgIllusBtn").disabled = !hasOut;
    $("dlSvgPhysBtn").disabled = !canPhys;
    $("runBtn").disabled = !(state.input && !state.job && !state.submitting);
    $("cancelBtn").classList.toggle("hidden", !state.job);
  }

  function setHiddenAndRefit(el, hide) {
    if (!el) return;
    const wasHidden = el.classList.contains("hidden");
    el.classList.toggle("hidden", !!hide);
    if (wasHidden !== !!hide) requestAnimationFrame(refitIfNeeded);
  }

  function renderSourceNote() {
    const box = $("sourceNote");
    const wasHidden = box.classList.contains("hidden");
    clearEl(box);
    if (!state.sourceLabel) {
      box.className = "source-note hidden";
      if (!wasHidden) requestAnimationFrame(refitIfNeeded);
      return;
    }
    const kind = ["ok", "bad", "warn"].includes(state.sourceTagKind) ? state.sourceTagKind : "";
    box.className = kind ? `source-note tone-${kind}` : "source-note";
    if (state.sourceTag) {
      box.appendChild(mk("span", `tag ${kind}`.trim(), state.sourceTag));
    }
    box.appendChild(mk("span", "source-text", state.sourceLabel));
    if (wasHidden) requestAnimationFrame(refitIfNeeded);
  }

  function renderCheck(c) {
    if (!c) { resetKpis(); return; }
    const vm = VERDICT_MAP[c.verdict] || { text: "Không xác định", cls: "bad" };
    $("kVerdict").textContent = vm.text;
    $("kVerdict").className = `val ${vm.cls}`;
    if (c.incomplete) {
      $("kVerdictSub").textContent = "kiểm định bị cắt (vượt giới hạn Web)";
    } else if (c.error_count > 0) {
      $("kVerdictSub").textContent = `${c.error_count} lỗi · n_strict bị phạt = 0`;
    } else if (c.input_mode === "research") {
      $("kVerdictSub").textContent = "0 lỗi · chế độ research";
    } else if (!c.time_verified) {
      $("kVerdictSub").textContent = "0 lỗi · chưa xác minh thời gian";
    } else if (c.within_120s === false) {
      $("kVerdictSub").textContent = "0 lỗi · VƯỢT hạn 120s";
    } else {
      $("kVerdictSub").textContent = "0 lỗi · validator strict ≤ 120s";
    }

    $("kN").textContent = fmtInt.format(c.n_strict);
    const ubNum = typeof c.upper_bound === "number" ? c.upper_bound : 0;
    const pctUb = ubNum > 0 ? ` · đạt ${fmt2.format((c.n_strict / ubNum) * 100)}%` : "";
    $("kUb").textContent = `cận trên ${formatUb(c.upper_bound)}${pctUb}`;

    const uPct = c.utilization_strict * 100;
    $("kUtil").textContent = `${fmt2Fix.format(uPct)}%`;
    const uRatio = Number.isFinite(uPct) ? Math.max(0, Math.min(1, uPct / 100)) : 0;
    $("kUtilBar").style.transform = `scaleX(${uRatio})`;

    $("kWa").textContent = `${fmt2.format(c.WA_strict / 1e6)} m²`;
    $("kWaSub").textContent = `${fmtInt.format(Math.round(c.WA_strict))} mm²`;

    const diag = c.diagnostics || {};
    if (isFin(diag.min_gap_mm)) {
      $("kGap").textContent = `${fmt6.format(diag.min_gap_mm)} mm`;
      $("kGapSub").textContent = diag.min_gap_exact ? "chính xác toàn cục" : "ước lượng cận (chưa vét hết)";
    } else {
      $("kGap").textContent = "—";
      $("kGapSub").textContent = diag.min_gap_exact ? "ít hơn 2 mảnh" : "không nằm trong bán kính quét";
    }

    if (c.time_verified && isFin(c.wall_seconds)) {
      $("kTime").textContent = `${fmt2Fix.format(c.wall_seconds)} s`;
      const showSol = isFin(c.solver_seconds) && Math.abs(c.solver_seconds - c.wall_seconds) >= 0.05;
      const engTxt = c.engine_used || "—";
      $("kEngine").textContent = showSol ? `${engTxt} · solver ${fmt2.format(c.solver_seconds)}s` : engTxt;
    } else {
      $("kTime").textContent = "—";
      $("kEngine").textContent = `${c.engine_used || "tệp tải lên"} · chưa đo giờ`;
    }

    // Raw Diagnostics (thu gọn, tách biệt KPI strict)
    const raw = c.raw || {};
    const rb = $("rawBody");
    clearEl(rb);
    const items = [
      `n_raw = ${raw.n_raw ?? 0}`,
      `WA_raw = ${fmtInt.format(Math.round(raw.WA_raw ?? 0))} mm²`,
      `util_raw = ${fmt2.format((raw.utilization_raw ?? 0) * 100)}%`,
      `input_mode = ${c.input_mode}`,
      `bad_sets = ${c.bad_sets && c.bad_sets.length ? c.bad_sets.join(", ") : "0"}`,
      `violations_truncated = ${diag.violations_truncated ? "true" : "false"}`,
      `incomplete = ${c.incomplete ? "true" : "false"}`,
      `hash = ${String(c.input_hash || "").slice(0, 12)}`,
    ];
    for (const it of items) rb.appendChild(mk("span", "", it));
    if (c.warnings && c.warnings.length) {
      rb.appendChild(mk("span", "", `warnings: ${c.warnings.join(" | ")}`));
    }
    setHiddenAndRefit($("rawBar"), false);

    const vCount = (diag.violations || []).length;
    const badge = $("qaTabBadge");
    if (vCount > 0 || c.error_count > 0) {
      badge.textContent = String(c.error_count || vCount);
      badge.classList.remove("hidden");
    } else {
      badge.classList.add("hidden");
    }
    syncTabIndicator(false);

    updateExportButtons();
  }

  /* ---------- Primary & QA drawing ---------- */
  function collectBadIndices(check) {
    const s = new Set();
    const vs = (check && check.diagnostics && check.diagnostics.violations) || [];
    for (const v of vs) {
      if (Array.isArray(v.indices)) {
        for (const idx of v.indices) {
          if (Number.isInteger(idx)) s.add(idx);
        }
      }
    }
    return s;
  }

  function redrawPrimary(resetView = false) {
    if (!state.input) {
      solveViewer.clear("Chọn một kịch bản demo ở góc trái hoặc nạp tệp đề JSON để bắt đầu.");
      return;
    }
    const diag = (state.check && state.check.diagnostics) || {};
    solveViewer.draw(state.input, state.solution, {
      colorMode: state.colorMode,
      badIndices: collectBadIndices(state.check),
      tightestPair: diag.tightest_pair || null,
      showTightest: state.showTightest && !!(state.check && state.check.valid),
      violations: diag.violations || [],
      selectedViolIdx: -1,
      resetView,
    });
  }

  const VIOL_KIND_LABEL = {
    gap: "Khe < 1 mm",
    bounds: "Vượt biên",
    rigid: "Biến dạng hình",
    incomplete: "Thiếu mảnh",
    schema: "Sai cấu trúc",
  };

  function renderQaView(resetView = false) {
    const list = $("qaList");
    clearEl(list);
    if (!state.input) {
      qaViewer.clear("Nạp hoặc chấm một lời giải để kiểm định.");
      $("qaSummary").textContent = "Chưa có dữ liệu kiểm định.";
      return;
    }
    const c = state.check;
    const diag = (c && c.diagnostics) || {};
    const vs = diag.violations || [];
    qaViewer.draw(state.input, state.solution, {
      colorMode: "set",
      badIndices: collectBadIndices(c),
      tightestPair: diag.tightest_pair || null,
      showTightest: !!(c && c.valid),
      violations: vs,
      selectedViolIdx: state.selectedViolIdx,
      resetView,
    });

    if (!c) {
      $("qaSummary").textContent = "Chưa có lời giải để chấm.";
      return;
    }
    if (c.incomplete) {
      $("qaSummary").textContent = "Kiểm định chưa hoàn thành (vượt giới hạn placement/đỉnh Web). Đã khóa xuất SVG vật lý và PPJ.";
    } else if (vs.length === 0 && c.error_count === 0) {
      const tp = diag.tightest_pair;
      $("qaSummary").textContent = tp
        ? `0 vi phạm. Cặp sát nhất: ${fmt6.format(tp.gap_mm)} mm (${diag.min_gap_exact ? "chính xác toàn cục" : "ước lượng cận"}).`
        : "0 vi phạm hình học.";
      if (tp && Array.isArray(tp.p1) && Array.isArray(tp.p2)) {
        const btn = mk("button", "viol-item");
        btn.type = "button";
        const top = mk("div", "v-top");
        top.appendChild(mk("span", "tag ok", "Khe sát nhất"));
        top.appendChild(mk("span", "v-gap", `${fmt6.format(tp.gap_mm)} mm`));
        btn.appendChild(top);
        btn.appendChild(mk("div", "v-msg", `Bộ #${(tp.set_ids || []).join(" & #")} · Bấm để phóng to tới đoạn p1–p2.`));
        btn.onclick = () => {
          if (isFin(tp.p1[0]) && isFin(tp.p1[1]) && isFin(tp.p2[0]) && isFin(tp.p2[1])) {
            qaViewer.focusWorldRect(tp.p1[0], tp.p1[1], tp.p2[0], tp.p2[1], false);
          }
        };
        list.appendChild(btn);
      }
      return;
    } else {
      const truncTxt = diag.violations_truncated ? " (danh sách hiển thị đã bị cắt gọn, vẫn còn thêm lỗi)" : "";
      $("qaSummary").textContent = `${c.error_count} lỗi (${vs.length} chi tiết)${truncTxt}. Bấm từng dòng để zoom tới vị trí lỗi.`;
    }

    vs.forEach((v, idx) => {
      const btn = mk("button", `viol-item${idx === state.selectedViolIdx ? " selected" : ""}`);
      btn.type = "button";
      const top = mk("div", "v-top");
      top.appendChild(mk("span", "tag bad", VIOL_KIND_LABEL[v.kind] || String(v.kind || "lỗi")));
      if (Array.isArray(v.set_ids) && v.set_ids.length) {
        top.appendChild(mk("span", "mono", `set ${v.set_ids.join(",")}`));
      }
      if (isFin(v.gap_mm)) {
        top.appendChild(mk("span", "v-gap", `${fmt6.format(v.gap_mm)} mm`));
      }
      btn.appendChild(top);
      const msgDiv = mk("div", "v-msg", String(v.message || ""));
      if (!v.p1 && !v.p2 && v.kind === "gap") {
        msgDiv.appendChild(document.createTextNode(" (Không có cặp điểm biên rời — xem mã lỗi & vị trí mảnh.)"));
      }
      btn.appendChild(msgDiv);
      btn.onclick = () => {
        state.selectedViolIdx = idx;
        renderQaView(false);
        zoomToViolation(v);
      };
      list.appendChild(btn);
    });
  }

  function placementBbox(plIdx) {
    const pls = (state.solution && state.solution.placements) || [];
    const pl = pls[plIdx];
    if (!pl) return null;
    if (Array.isArray(pl.vertices) && pl.vertices.length >= 3) {
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (const pt of pl.vertices) {
        if (Array.isArray(pt) && isFin(pt[0]) && isFin(pt[1])) {
          x0 = Math.min(x0, pt[0]); y0 = Math.min(y0, pt[1]);
          x1 = Math.max(x1, pt[0]); y1 = Math.max(y1, pt[1]);
        }
      }
      return isFin(x0) ? [x0, y0, x1, y1] : null;
    }
    if (Array.isArray(pl.center) && isFin(pl.center[0]) && isFin(pl.center[1])) {
      const p = (state.input && state.input.pieces || []).find((x) => x.id === pl.piece_id);
      const r = p && isFin(Number(p.radius)) ? Number(p.radius) : 10;
      return [pl.center[0] - r, pl.center[1] - r, pl.center[0] + r, pl.center[1] + r];
    }
    return null;
  }

  function zoomToViolation(v) {
    if (Array.isArray(v.p1) && Array.isArray(v.p2) && isFin(v.p1[0]) && isFin(v.p1[1]) && isFin(v.p2[0]) && isFin(v.p2[1])) {
      qaViewer.focusWorldRect(v.p1[0], v.p1[1], v.p2[0], v.p2[1], false);
      return;
    }
    if (Array.isArray(v.p1) && isFin(v.p1[0]) && isFin(v.p1[1])) {
      qaViewer.focusWorldRect(v.p1[0] - 80, v.p1[1] - 80, v.p1[0] + 80, v.p1[1] + 80, false);
      return;
    }
    if (Array.isArray(v.indices) && v.indices.length) {
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (const i of v.indices) {
        const bb = placementBbox(i);
        if (bb) {
          x0 = Math.min(x0, bb[0]); y0 = Math.min(y0, bb[1]);
          x1 = Math.max(x1, bb[2]); y1 = Math.max(y1, bb[3]);
        }
      }
      if (isFin(x0)) {
        qaViewer.focusWorldRect(x0, y0, x1, y1, false);
        return;
      }
    }
    qaViewer.fit(false);
  }

  /* ---------- Compare A/B ---------- */
  function renderCompareView(resetView = false) {
    const tbody = $("cmpTableBody");
    clearEl(tbody);
    const cmp = state.cmp;
    if (!cmp) {
      cmpViewerA.clear("Chọn một kịch bản so sánh ở thanh trên.");
      cmpViewerB.clear("Chọn một kịch bản so sánh ở thanh trên.");
      $("cmpTitleA").textContent = "Phương án A";
      $("cmpTitleB").textContent = "Phương án B";
      $("cmpColA").textContent = "Phương án A";
      $("cmpColB").textContent = "Phương án B";
      $("cmpUseLiveBtn").classList.add("hidden");
      return;
    }
    $("cmpTitleA").textContent = cmp.labelA;
    $("cmpTitleB").textContent = cmp.labelB;
    $("cmpColA").textContent = cmp.labelA;
    $("cmpColB").textContent = cmp.labelB;

    const canUseLive = !!(state.solution && state.check && state.inputHash === cmp.inputHash && state.solution !== cmp.outB);
    $("cmpUseLiveBtn").classList.toggle("hidden", !canUseLive);

    cmpViewerA.draw(cmp.input, cmp.outA, { colorMode: state.cmpColorMode, badIndices: collectBadIndices(cmp.chkA), resetView });
    cmpViewerB.draw(cmp.input, cmp.outB, { colorMode: state.cmpColorMode, badIndices: collectBadIndices(cmp.chkB), resetView });

    const a = cmp.chkA;
    const b = cmp.chkB;
    const addRow = (lbl, va, vb, vd, dCls = "") => {
      const tr = document.createElement("tr");
      tr.appendChild(mk("td", "", lbl));
      tr.appendChild(mk("td", "num", va));
      tr.appendChild(mk("td", "num", vb));
      tr.appendChild(mk("td", `num ${dCls}`.trim(), vd));
      tbody.appendChild(tr);
    };

    const dn = b.n_strict - a.n_strict;
    addRow("Trạng thái strict", (VERDICT_MAP[a.verdict] || {}).text || a.verdict, (VERDICT_MAP[b.verdict] || {}).text || b.verdict, "—");
    addRow("n_strict (bộ)", fmtInt.format(a.n_strict), fmtInt.format(b.n_strict), (dn > 0 ? `+${dn}` : String(dn)), dn > 0 ? "pos" : (dn < 0 ? "neg" : ""));

    const du = (b.utilization_strict - a.utilization_strict) * 100;
    addRow("Sử dụng vải strict", `${fmt2Fix.format(a.utilization_strict * 100)}%`, `${fmt2Fix.format(b.utilization_strict * 100)}%`, `${du >= 0 ? "+" : ""}${fmt2Fix.format(du)} pp`, du > 0 ? "pos" : (du < 0 ? "neg" : ""));

    const dwa = b.WA_strict - a.WA_strict;
    const dwaPct = a.WA_strict > 0 ? ` (${dwa >= 0 ? "+" : ""}${fmt2Fix.format((dwa / a.WA_strict) * 100)}%)` : "";
    addRow("Vải thừa WA_strict (mm²)", fmtInt.format(Math.round(a.WA_strict)), fmtInt.format(Math.round(b.WA_strict)), `${dwa >= 0 ? "+" : ""}${fmtInt.format(Math.round(dwa))}${dwaPct}`, dwa < 0 ? "pos" : (dwa > 0 ? "neg" : ""));

    const ga = a.diagnostics && isFin(a.diagnostics.min_gap_mm) ? `${fmt6.format(a.diagnostics.min_gap_mm)} mm` : "—";
    const gb = b.diagnostics && isFin(b.diagnostics.min_gap_mm) ? `${fmt6.format(b.diagnostics.min_gap_mm)} mm` : "—";
    addRow("min_gap_mm", ga, gb, "—");
    addRow("Engine", a.engine_used || "—", b.engine_used || "—", "—");
    const ta = a.time_verified && isFin(a.wall_seconds) ? `${fmt2.format(a.wall_seconds)} s` : "chưa đo";
    const tb = b.time_verified && isFin(b.wall_seconds) ? `${fmt2.format(b.wall_seconds)} s` : "chưa đo";
    addRow("Thời gian chạy (wall)", ta, tb, "—");
  }

  /* ---------- PPJ Order Fabric & Cost Simulator ---------- */
  function calcPpj(nStrict, Lmm, Wmm, Q, h, unit, price) {
    if (!Number.isInteger(nStrict) || nStrict < 1) return null;
    const S = Math.ceil(Q / nStrict);
    const Lm = Lmm / 1000;
    const Wm = Wmm / 1000;
    const M = S * (Lm + h);
    const area = M * Wm;
    const cost = unit === "linear" ? M * price : area * price;
    return { S, M, area, cost };
  }

  function renderPpjView() {
    const tbody = $("ppjTableBody");
    const dbody = $("ppjDeltaBody");
    const warn = $("ppjWarn");
    clearEl(tbody);
    clearEl(dbody);
    warn.classList.add("hidden");
    $("ppjDeltaBox").classList.add("hidden");

    const rawQ = Number($("ppjQty").value);
    const rawP = Number($("ppjPrice").value);
    const rawH = Number($("ppjLoss").value);
    if (!Number.isFinite(rawQ) || !Number.isFinite(rawP) || !Number.isFinite(rawH)) {
      warn.textContent = "Tham số đơn hàng / đơn giá / hao hụt không hợp lệ.";
      warn.classList.remove("hidden");
      return;
    }
    const Q = Math.min(10_000_000, Math.max(1, Math.floor(rawQ || 0)));
    const unit = $("ppjUnit").value === "sqm" ? "sqm" : "linear";
    const price = Math.min(1e8, Math.max(0, rawP || 0));
    const h = Math.min(5, Math.max(0, rawH || 0));

    const candidates = [];
    if (state.cmp && state.cmp.inputHash === state.inputHash) {
      candidates.push({ label: state.cmp.labelA, chk: state.cmp.chkA });
      candidates.push({ label: state.cmp.labelB, chk: state.cmp.chkB });
    } else if (state.check) {
      candidates.push({ label: state.inputName || "Phương án hiện tại", chk: state.check });
    } else if (state.cmp) {
      candidates.push({ label: state.cmp.labelA, chk: state.cmp.chkA });
      candidates.push({ label: state.cmp.labelB, chk: state.cmp.chkB });
    }

    if (!candidates.length) {
      warn.textContent = "Chưa có lời giải để mô phỏng. Hãy nạp một kịch bản so sánh (vd. set_000045) hoặc chạy tối ưu trước.";
      warn.classList.remove("hidden");
      return;
    }

    const ref = candidates[0].chk;
    const fBox = $("ppjFormula");
    clearEl(fBox);
    const fParts = [
      `S = ceil(${fmtInt.format(Q)} / n_strict)`,
      `M = S × (${fmt4.format(ref.L / 1000)} + ${fmt2.format(h)}) m`,
      unit === "linear"
        ? `C = M × ${fmtInt.format(price)} VND/m`
        : `C = M × ${fmt4.format(ref.W / 1000)} × ${fmtInt.format(price)} VND/m²`,
    ];
    for (const part of fParts) fBox.appendChild(mk("span", "formula-part", part));

    const computed = candidates.map((item) => {
      const c = item.chk;
      const tr = document.createElement("tr");
      tr.appendChild(mk("td", "", item.label));
      if (!c.valid || c.incomplete || c.n_strict < 1) {
        const reason = c.incomplete ? "chưa xác minh" : (!c.valid ? "không hợp lệ" : "chưa xếp được");
        tr.appendChild(mk("td", "num", `${c.n_strict} (${reason})`));
        for (let k = 0; k < 4; k++) tr.appendChild(mk("td", "num", "Không khả dụng"));
        tbody.appendChild(tr);
        return null;
      }
      const res = calcPpj(c.n_strict, c.L, c.W, Q, h, unit, price);
      if (!res || !isFin(res.S) || !isFin(res.M) || !isFin(res.area) || !isFin(res.cost)) {
        tr.appendChild(mk("td", "num", fmtInt.format(c.n_strict)));
        for (let k = 0; k < 4; k++) tr.appendChild(mk("td", "num", "Vượt phạm vi"));
        tbody.appendChild(tr);
        return null;
      }
      tr.appendChild(mk("td", "num", fmtInt.format(c.n_strict)));
      tr.appendChild(mk("td", "num", fmtInt.format(res.S)));
      tr.appendChild(mk("td", "num", `${fmt2.format(res.M)} m`));
      tr.appendChild(mk("td", "num", `${fmt2.format(res.area)} m²`));
      tr.appendChild(mk("td", "num", fmtInt.format(Math.round(res.cost))));
      tbody.appendChild(tr);
      return { res, chk: c };
    });

    if (candidates.length === 2 && computed[0] && computed[1]) {
      const a = computed[0];
      const b = computed[1];
      if (a.chk.input_hash !== b.chk.input_hash || a.chk.L !== b.chk.L || a.chk.W !== b.chk.W) {
        warn.textContent = "Hai phương án không cùng đề bài hoặc không cùng kích thước tấm — không tính tiết kiệm A/B.";
        warn.classList.remove("hidden");
        return;
      }
      const dS = a.res.S - b.res.S;
      const dM = a.res.M - b.res.M;
      const dA = a.res.area - b.res.area;
      const dC = a.res.cost - b.res.cost;
      const absPct = a.res.cost > 0 ? `${fmt2Fix.format((Math.abs(dC) / a.res.cost) * 100)}%` : "— (giá A = 0)";
      const dwaPct = a.chk.WA_strict > 0 ? ((a.chk.WA_strict - b.chk.WA_strict) / a.chk.WA_strict) * 100 : 0;

      const addD = (lbl, val, cls = "") => {
        const tr = document.createElement("tr");
        tr.appendChild(mk("td", "", lbl));
        tr.appendChild(mk("td", `num ${cls}`.trim(), val));
        dbody.appendChild(tr);
      };
      addD("Số tấm vải tiết kiệm (S_A − S_B)", `${dS >= 0 ? "" : "Tăng "}${fmtInt.format(Math.abs(dS))} tấm`, dS > 0 ? "pos" : (dS < 0 ? "neg" : ""));
      addD("Chiều dài vải tiết kiệm (M_A − M_B)", `${dM >= 0 ? "" : "Tăng "}${fmt2.format(Math.abs(dM))} m`, dM > 0 ? "pos" : (dM < 0 ? "neg" : ""));
      addD("Diện tích vải tiết kiệm", `${dA >= 0 ? "" : "Tăng "}${fmt2.format(Math.abs(dA))} m²`, dA > 0 ? "pos" : (dA < 0 ? "neg" : ""));
      const dcTxt = dC === 0
        ? (dS === 0 ? "0 VND (số tấm nguyên không đổi)" : "0 VND (đơn giá = 0)")
        : `${dC > 0 ? "Tiết kiệm " : "Tăng thêm "}${fmtInt.format(Math.round(Math.abs(dC)))} VND`;
      addD("Chênh lệch chi phí vải (C_A − C_B)", dcTxt, dC > 0 ? "pos" : (dC < 0 ? "neg" : ""));
      const pctDisp = a.res.cost <= 0 ? "— (giá A = 0)" : (dC === 0 ? "0%" : (dC < 0 ? `Tăng ${absPct}` : absPct));
      addD("% tiết kiệm chi phí vải (từ số tấm nguyên)", pctDisp, dC > 0 ? "pos" : (dC < 0 ? "neg" : ""));
      addD("Đối chiếu % giảm vải thừa (%ΔWA — KHÁC % chi phí)", `${dwaPct >= 0 ? "-" : "+"}${fmt2Fix.format(Math.abs(dwaPct))}%`);
      $("ppjDeltaBox").classList.remove("hidden");
    }
  }

  /* ---------- Tabs ---------- */
  function syncTabIndicator(animate) {
    const bar = $("mainTabs");
    const ind = $("tabIndicator");
    if (!bar || !ind) return;
    const active = bar.querySelector(".tab.active");
    const tabs = bar.querySelectorAll(".tab");
    const last = tabs.length ? tabs[tabs.length - 1] : null;
    const overflows = last ? (last.offsetLeft + last.offsetWidth + 4 > bar.clientWidth + 2) : false;
    if (!active || overflows || bar.clientWidth <= 0) {
      bar.classList.remove("is-ready", "is-anim");
      return;
    }
    const wasReady = bar.classList.contains("is-ready");
    const left = Math.max(4, active.offsetLeft);
    const width = Math.max(0, active.offsetWidth);
    bar.classList.toggle("is-anim", !!animate && wasReady);
    ind.style.setProperty("--ind-x", `${left}px`);
    ind.style.setProperty("--ind-w", `${width}px`);
    bar.classList.add("is-ready");
  }

  function switchTab(tab, opts) {
    state.activeTab = tab;
    const map = { solve: "viewSolve", compare: "viewCompare", qa: "viewQa", ppj: "viewPpj" };
    for (const [k, vid] of Object.entries(map)) {
      $(vid).classList.toggle("hidden", k !== tab);
    }
    let activeBtn = null;
    document.querySelectorAll(".tab[data-tab]").forEach((btn) => {
      const on = btn.dataset.tab === tab;
      btn.classList.toggle("active", on);
      btn.setAttribute("aria-selected", on ? "true" : "false");
      btn.setAttribute("tabindex", on ? "0" : "-1");
      if (on) activeBtn = btn;
    });
    syncTabIndicator(true);
    if (opts && opts.focus && activeBtn) activeBtn.focus();
    if (tab === "solve") redrawPrimary(false);
    else if (tab === "compare") renderCompareView(false);
    else if (tab === "qa") renderQaView(false);
    else if (tab === "ppj") renderPpjView();
    requestAnimationFrame(refitIfNeeded);
  }

  /* ---------- Background job banner ---------- */
  function updateBgBanner() {
    const b = $("bgJobBanner");
    const wasHidden = b.classList.contains("hidden");
    const show = !!(state.job && state.job.inputHash !== state.inputHash);
    if (show) {
      $("bgJobTxt").textContent = `Tác vụ #${state.job.id} đang chạy cho đề khác (${state.job.inputName || state.job.inputHash.slice(0, 8)}). Kết quả sẽ không ghi đè đề hiện tại.`;
      b.classList.remove("hidden");
    } else {
      b.classList.add("hidden");
    }
    if (wasHidden !== !show) requestAnimationFrame(refitIfNeeded);
  }

  /* ---------- Input / Output Loading (strict generation tokens) ---------- */
  function commitInput(inp, name, hash, meta) {
    state.input = inp;
    state.inputHash = hash;
    state.inputName = name;
    state.inputMeta = meta;
    state.solution = null;
    state.check = null;
    state.selectedViolIdx = -1;
    state.sourceLabel = "";
    state.sourceTag = "";
    state.sourceTagKind = "";
    $("platePill").textContent = `${fmtInt.format(Number(inp.L))} × ${fmtInt.format(Number(inp.W))} mm`;
    const warnTxt = meta && meta.warnings && meta.warnings.length ? ` · ${meta.warnings.length} cảnh báo` : "";
    $("inMeta").textContent = `${name} · ${meta.n_types} loại · ${meta.total_qty} mảnh/bộ · UB ${formatUb(meta.upper_bound)} · ${hash.slice(0, 8)}${warnTxt}`;
    $("inMeta").className = `meta-line meta-box${warnTxt ? " warn" : ""}`;
    drawPiecesGrid(inp);
    resetKpis();
    renderSourceNote();
    redrawPrimary(true);
    if (state.activeTab === "qa") renderQaView(true);
    if (state.activeTab === "ppj") renderPpjView();
    if (state.activeTab === "compare") renderCompareView(false);
    updateBgBanner();
    updateExportButtons();
    // Ẩn live panel nếu job thuộc đề khác hoặc chế độ kiểm định khác
    if (!state.job || state.job.inputHash !== hash || (state.job.inputMode && state.job.inputMode !== state.mode)) {
      setHiddenAndRefit($("livePanel"), true);
    }
  }

  function setDemoButtonsActive(id) {
    state.activeDemoId = id;
    document.querySelectorAll(".demo-btn").forEach((b) => b.classList.toggle("active", b.dataset.demoId === id));
  }

  async function validateAndOpenInput(inp, name, myInputSeq) {
    const mode = $("modeSelect").value;
    const meta = await apiFetch("/api/validate", { input: inp, mode });
    if (myInputSeq !== state.inputSeq) return false;
    state.mode = mode;
    commitInput(inp, name, meta.input_hash, meta);
    addLog(`Đã nạp đề ${name} (${meta.n_types} loại, ${meta.total_qty} mảnh/bộ, mode=${mode}).`, "ok");
    return true;
  }

  async function loadSample(name) {
    if (!name) return;
    const mySeq = ++state.inputSeq;
    state.resultSeq += 1;
    setDemoButtonsActive(null);
    $("inMeta").textContent = `Đang tải ${name}...`;
    $("inMeta").className = "meta-line meta-box";
    try {
      const data = await apiFetch(`/api/sample/${encodeURIComponent(name)}`);
      if (mySeq !== state.inputSeq) return;
      await validateAndOpenInput(data.input, data.name || name, mySeq);
    } catch (e) {
      if (mySeq !== state.inputSeq) return;
      $("inMeta").textContent = `Lỗi nạp đề: ${e.message}`;
      $("inMeta").className = "meta-line meta-box err";
      addLog(`Không nạp được đề ${name}: ${e.message}`, "err");
    }
  }

  async function handleInputFile(file) {
    if (!file) return;
    if (file.size > MAX_INPUT_FILE_BYTES) {
      addLog(`Tệp đề vượt giới hạn 5 MB (${fmt2.format(file.size / 1e6)} MB).`, "err");
      return;
    }
    const mySeq = ++state.inputSeq;
    state.resultSeq += 1;
    setDemoButtonsActive(null);
    $("inMeta").textContent = `Đang kiểm định ${file.name}...`;
    $("inMeta").className = "meta-line meta-box";
    try {
      const txt = await file.text();
      if (mySeq !== state.inputSeq) return;
      const inp = JSON.parse(txt);
      await validateAndOpenInput(inp, file.name, mySeq);
    } catch (e) {
      if (mySeq !== state.inputSeq) return;
      $("inMeta").textContent = `Tệp đề không hợp lệ: ${e.message}`;
      $("inMeta").className = "meta-line meta-box err";
      addLog(`Tệp đề ${file.name} bị từ chối: ${e.message}`, "err");
    }
  }

  async function handleOutputFile(file) {
    if (!file) return;
    if (!state.input || !state.inputHash) {
      addLog("Hãy nạp đề bài trước khi chấm tệp lời giải.", "err");
      return;
    }
    if (file.size > MAX_OUTPUT_FILE_BYTES) {
      addLog(`Tệp lời giải vượt giới hạn 8 MB (${fmt2.format(file.size / 1e6)} MB).`, "err");
      return;
    }
    const myInSeq = state.inputSeq;
    const myResSeq = ++state.resultSeq;
    const myHash = state.inputHash;
    const mode = $("modeSelect").value;
    addLog(`Đang chấm ${file.name} ở chế độ ${mode}...`);
    try {
      const txt = await file.text();
      if (myInSeq !== state.inputSeq || myResSeq !== state.resultSeq) return;
      const out = JSON.parse(txt);
      const res = await apiFetch("/api/check", { input: state.input, output: out, mode });
      if (myInSeq !== state.inputSeq || myResSeq !== state.resultSeq || state.inputHash !== myHash) return;
      const chk = res.check;
      if (chk.input_hash !== state.inputHash) {
        addLog("Bỏ qua kết quả chấm vì không khớp đề hiện tại.", "warn");
        return;
      }
      state.solution = out;
      state.check = chk;
      state.selectedViolIdx = -1;
      state.sourceTag = "Tệp tải lên";
      state.sourceTagKind = chk.valid ? "ok" : "bad";
      state.sourceLabel = `${file.name} · Đã kiểm định trực tiếp bằng validator.py (chưa xác minh thời gian chạy).`;
      renderSourceNote();
      renderCheck(chk);
      redrawPrimary(false);
      renderQaView(false);
      if (state.activeTab === "ppj") renderPpjView();
      if (state.activeTab === "compare") renderCompareView(false);
      addLog(`Đã chấm ${file.name}: verdict=${chk.verdict}, n_strict=${chk.n_strict}, lỗi=${chk.error_count}.`, chk.valid ? "ok" : "err");
    } catch (e) {
      if (myInSeq !== state.inputSeq || myResSeq !== state.resultSeq) return;
      addLog(`Lỗi chấm ${file.name}: ${e.message}`, "err");
    }
  }

  async function loadDemoScenario(demoId, targetTab = null) {
    if (!demoId) return;
    const myInSeq = ++state.inputSeq;
    const myResSeq = ++state.resultSeq;
    const myCmpSeq = ++state.compareSeq;
    setDemoButtonsActive(demoId);
    addLog(`Đang nạp & tái kiểm định demo lưu sẵn: ${demoId}...`);
    try {
      const res = await apiFetch(`/api/demo/load/${encodeURIComponent(demoId)}`);
      if (myInSeq !== state.inputSeq) return;
      const demo = res.demo;
      const inp = res.input;
      const mode = demo.mode || "competition_strict";
      $("modeSelect").value = mode;
      state.mode = mode;
      const meta = {
        n_types: inp.pieces.length,
        total_qty: inp.pieces.reduce((a, p) => a + (p.quantity || 0), 0),
        upper_bound: (res.run_b || res.run_a).check.upper_bound,
        warnings: [],
      };
      commitInput(inp, demo.input_name || demo.id, res.input_hash, meta);
      if (myResSeq !== state.resultSeq) return;

      const primary = res.run_b || res.run_a;
      state.solution = primary.output;
      state.check = primary.check;
      state.sourceTag = "Lưu sẵn · Đã tái kiểm định";
      state.sourceTagKind = primary.check.valid ? "ok" : "bad";
      state.sourceLabel = `${demo.source_note || demo.title} (SHA-256 khớp manifest).`;
      renderSourceNote();
      renderCheck(primary.check);
      redrawPrimary(true);

      if (demo.kind === "compare" && res.run_a && res.run_b && myCmpSeq === state.compareSeq) {
        state.cmp = {
          demo,
          input: inp,
          inputHash: res.input_hash,
          labelA: res.run_a.meta.label || "A",
          outA: res.run_a.output,
          chkA: res.run_a.check,
          labelB: res.run_b.meta.label || "B",
          outB: res.run_b.output,
          chkB: res.run_b.check,
        };
        if ($("cmpDemoSelect").querySelector(`option[value="${CSS.escape(demoId)}"]`)) {
          $("cmpDemoSelect").value = demoId;
        }
        renderCompareView(true);
      }

      renderQaView(true);
      renderPpjView();
      addLog(`Đã nạp demo "${demo.title}" (tái kiểm định live OK: n_strict=${primary.check.n_strict}).`, primary.check.valid ? "ok" : "warn");
      if (targetTab) switchTab(targetTab);
      else if (demo.kind === "qa") switchTab("qa");
    } catch (e) {
      if (myInSeq !== state.inputSeq) return;
      addLog(`Không nạp được demo ${demoId}: ${e.message}`, "err");
    }
  }

  /* ---------- Live Solver Job & Sequential Polling ---------- */
  function stopJobPolling() {
    if (state.job) {
      if (state.job.timerId) clearTimeout(state.job.timerId);
      if (state.job.abortCtrl) {
        try { state.job.abortCtrl.abort(); } catch {}
      }
    }
  }

  function renderLivePanel(snap) {
    const lp = $("livePanel");
    const wasHidden = lp.classList.contains("hidden");
    if (!snap || snap.input_hash !== state.inputHash) {
      lp.classList.add("hidden");
      if (!wasHidden) requestAnimationFrame(refitIfNeeded);
      return;
    }
    lp.classList.remove("hidden");
    if (wasHidden) requestAnimationFrame(refitIfNeeded);
    const stLabels = {
      starting: "Đang khởi tạo (lần đầu nạp thư viện có thể mất vài giây)",
      running: "Đang tối ưu",
      finalizing: "Đang kiểm định",
      cancelling: "Đang hủy...",
      completed: "Hoàn tất",
      cancelled: "Đã hủy",
      timed_out: "Quá hạn",
      failed: "Thất bại",
    };
    const lat = snap.latest || {};
    const stEl = $("liveStage");
    if (snap.status === "running" && lat.kind === "starting") {
      stEl.textContent = "Đang nạp engine...";
    } else {
      stEl.textContent = stLabels[snap.status] || snap.status;
    }
    stEl.className = `tag ${snap.status === "completed" ? "ok" : (snap.status === "failed" || snap.status === "timed_out" ? "bad" : "warn")}`;
    $("liveEngine").textContent = `engine: ${lat.engine || snap.engine_used || snap.engine}`;
    $("liveBest").textContent = `n_best: ${lat.n_best ?? 0}`;
    $("liveTry").textContent = `đang thử: ${lat.n_try != null ? lat.n_try : "—"}`;
    const L = state.input ? Number(state.input.L) : 6000;
    $("liveW").textContent = isFin(lat.w_best_mm) ? `w_best: ${fmt2.format(lat.w_best_mm)} / ${fmtInt.format(L)} mm` : "w_best: —";
    $("liveRescue").classList.toggle("hidden", !lat.rescue_active);
    $("liveTrack").classList.toggle("rescue", !!lat.rescue_active);

    const el = isFin(snap.elapsed_s) ? snap.elapsed_s : 0;
    const lim = isFin(snap.time_limit) && snap.time_limit > 0 ? snap.time_limit : 1;
    $("liveClock").textContent = `${fmt2.format(el)} / ${fmtInt.format(lim)} s`;
    const lRatio = (Number.isFinite(el) && Number.isFinite(lim) && lim > 0) ? Math.max(0, Math.min(1, el / lim)) : 0;
    $("liveBar").style.transform = `scaleX(${lRatio})`;
    const gMap = { job_object: "Win32 Job Object (cây tiến trình)", process_group: "POSIX process group", best_effort: "best-effort" };
    $("cancelHint").textContent = `Cơ chế hủy: ${gMap[snap.cancel_guarantee] || snap.cancel_guarantee}.`;
  }

  async function startSolveJob() {
    if (!state.input || !state.inputHash || state.job || state.submitting) return;
    const tVal = Number($("timeSlider").value) || 15;
    const engine = $("engineSelect").value;
    const mode = $("modeSelect").value;
    const myHash = state.inputHash;
    const myName = state.inputName;
    const myInSeq = state.inputSeq;
    const myResSeq = ++state.resultSeq;

    state.submitting = true;
    updateExportButtons();
    setConn("run", "Đang chạy");
    addLog(`Gửi tác vụ tối ưu ${myName} (engine=${engine}, time=${tVal}s, mode=${mode})...`);
    try {
      const snap = await apiFetch("/api/jobs", {
        input: state.input,
        name: myName,
        time: tVal,
        engine,
        mode,
      });
      state.submitting = false;
      state.job = {
        id: snap.id,
        inputHash: snap.input_hash,
        inputName: myName,
        inputMode: snap.input_mode || mode,
        resSeq: myResSeq,
        since: 0,
        timerId: null,
        abortCtrl: null,
        backoffMs: 400,
      };
      if (myInSeq === state.inputSeq && state.inputHash === myHash) {
        setDemoButtonsActive(null);
      }
      updateExportButtons();
      updateBgBanner();
      if (myInSeq === state.inputSeq && state.inputHash === myHash) {
        renderLivePanel(snap);
      }
      addLog(`Đã tạo job #${snap.id} (${snap.status}).`);
      schedulePoll(snap.id, 300);
    } catch (e) {
      state.submitting = false;
      setConn("ok", "Sẵn sàng");
      updateExportButtons();
      addLog(`Không khởi chạy được solver: ${e.message}`, "err");
    }
  }

  function schedulePoll(jobId, delayMs) {
    if (!state.job || state.job.id !== jobId) return;
    state.job.timerId = setTimeout(() => pollJob(jobId), delayMs);
  }

  async function pollJob(jobId) {
    const j = state.job;
    if (!j || j.id !== jobId) return;
    const ctrl = new AbortController();
    j.abortCtrl = ctrl;
    try {
      const snap = await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}?since=${j.since}&meta=1`, undefined, ctrl.signal);
      if (!state.job || state.job.id !== jobId) return;
      j.backoffMs = 400;
      if (Array.isArray(snap.events)) {
        for (const ev of snap.events) {
          if (ev.seq > j.since) j.since = ev.seq;
          if (["engine_selected", "incumbent_validated", "rescue_started", "rescue_finished"].includes(ev.kind)) {
            addLog(`[#${jobId}] ${ev.kind}: n_best=${ev.n_best}${ev.n_try != null ? `, try=${ev.n_try}` : ""}${ev.detail ? ` (${ev.detail})` : ""}`);
          }
        }
      }
      const sameModeLive = !snap.input_mode || snap.input_mode === $("modeSelect").value;
      if (snap.input_hash === state.inputHash && sameModeLive) renderLivePanel(snap);
      else if (snap.input_hash === state.inputHash) setHiddenAndRefit($("livePanel"), true);

      const terminal = ["completed", "cancelled", "timed_out", "failed"].includes(snap.status);
      if (!terminal) {
        schedulePoll(jobId, 400);
        return;
      }

      if (snap.status === "completed") {
        // Chỉ tải full output nếu vẫn đang xem đúng đề & cùng chế độ kiểm định
        const sameMode = !snap.input_mode || snap.input_mode === $("modeSelect").value;
        const stillSameInput = (snap.input_hash === state.inputHash && j.resSeq === state.resultSeq && sameMode);
        if (stillSameInput) {
          const full = await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}?since=${j.since}`);
          const stillMatch = (snap.input_hash === state.inputHash && j.resSeq === state.resultSeq && (!snap.input_mode || snap.input_mode === $("modeSelect").value));
          if (stillMatch) {
            if (!full || !full.output || !full.check) {
              addLog(`Job #${jobId} hoàn tất nhưng không tải được tệp kết quả${full && full.error ? `: ${full.error}` : ""}.`, "err");
            } else {
              state.solution = full.output;
              state.check = full.check;
              state.selectedViolIdx = -1;
              state.sourceTag = "Chạy trực tiếp";
              state.sourceTagKind = full.check.verdict === "valid_over_time" ? "warn" : (full.check.valid ? "ok" : "bad");
              const otNote = full.check.verdict === "valid_over_time" ? " (vượt hạn 120s)" : "";
              state.sourceLabel = `Job #${jobId} · ${full.check.engine_used} · wall=${fmt2Fix.format(full.check.wall_seconds)}s${otNote} · Đã xác minh strict bởi validator.py.`;
              renderSourceNote();
              renderCheck(full.check);
              redrawPrimary(false);
              renderQaView(false);
              renderPpjView();
              if (state.cmp && state.cmp.inputHash === state.inputHash) renderCompareView(false);
              addLog(`Job #${jobId} hoàn tất: ${full.check.verdict}, n_strict=${full.check.n_strict}, wall=${fmt2.format(full.check.wall_seconds)}s.`, full.check.valid ? "ok" : "err");
            }
          }
        } else {
          const ns = snap.check ? snap.check.n_strict : "?";
          const why = !sameMode ? `chế độ ${snap.input_mode}` : "đề khác";
          addLog(`Job #${jobId} (${why}) đã hoàn tất: n_strict=${ns}. Không ghi đè giao diện hiện tại.`, "ok");
        }
      } else {
        addLog(`Job #${jobId} kết thúc với trạng thái ${snap.status}${snap.error ? `: ${snap.error}` : ""}.`, snap.status === "cancelled" ? "warn" : "err");
      }

      if (state.job && state.job.id === jobId) {
        state.job = null;
        setConn("ok", "Sẵn sàng");
        updateBgBanner();
        updateExportButtons();
        const sameModeEnd = !snap.input_mode || snap.input_mode === $("modeSelect").value;
        if (snap.status !== "completed" && snap.input_hash === state.inputHash && sameModeEnd) {
          renderLivePanel(snap);
        } else if (snap.input_hash === state.inputHash) {
          setTimeout(() => {
            if (!state.job && state.inputHash === snap.input_hash) setHiddenAndRefit($("livePanel"), true);
          }, 1200);
        }
      }
    } catch (e) {
      if (e && e.name === "AbortError") return;
      if (!state.job || state.job.id !== jobId) return;
      if (e && (e.status === 404 || e.status === 410)) {
        state.job = null;
        setConn("ok", "Sẵn sàng");
        setHiddenAndRefit($("livePanel"), true);
        updateBgBanner();
        updateExportButtons();
        addLog(`Job #${jobId} không còn tồn tại trên máy chủ (HTTP ${e.status}). Đã dừng theo dõi.`, "warn");
        return;
      }
      j.backoffMs = Math.min(3000, Math.round(j.backoffMs * 1.8));
      addLog(`Tạm mất kết nối khi theo dõi job #${jobId}, thử lại sau ${j.backoffMs} ms...`, "warn");
      schedulePoll(jobId, j.backoffMs);
    }
  }

  async function cancelActiveJob() {
    if (!state.job) return;
    const jid = state.job.id;
    $("cancelBtn").disabled = true;
    try {
      const r = await apiFetch(`/api/jobs/${encodeURIComponent(jid)}/cancel`, {});
      addLog(`Đã gửi lệnh hủy job #${jid} (trạng thái: ${r.status}).`, "warn");
    } catch (e) {
      addLog(`Lỗi gửi lệnh hủy: ${e.message}`, "err");
    } finally {
      $("cancelBtn").disabled = false;
    }
  }

  /* ---------- Exports (revoked Blob URLs, zero user text in physical SVG) ---------- */
  function downloadBlob(data, filename, mime) {
    const url = URL.createObjectURL(new Blob([data], { type: mime }));
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function exportIllustratedSvg() {
    if (!state.input || !state.solution) return;
    // Dựng mới SVG minh họa sạch từ dữ liệu đã kiểm định (không chứa script/CSS var chưa resolve)
    const L = Number(state.input.L);
    const W = Number(state.input.W);
    const pad = Math.max(L, W) * 0.02;
    const sw = Math.max(L, W) / 1800;
    const svg = mkSvg("svg", {
      xmlns: SVG_NS,
      viewBox: `${-pad} ${-pad} ${L + 2 * pad} ${W + 2.6 * pad}`,
      width: `${L}mm`,
      height: `${W}mm`,
    });
    const bg = cssVar("--sheet") || "#ffffff";
    const border = cssVar("--line-strong") || "#64748b";
    svg.appendChild(mkSvg("rect", { x: -pad, y: -pad, width: L + 2 * pad, height: W + 2.6 * pad, fill: cssVar("--bg") || "#f5f4ef" }));
    const world = mkSvg("g", { transform: `translate(0,${W}) scale(1,-1)` });
    world.appendChild(mkSvg("rect", { width: L, height: W, fill: bg, stroke: border, "stroke-width": sw * 1.8 }));
    const radMap = new Map();
    const pIdx = new Map();
    state.input.pieces.forEach((p, i) => {
      pIdx.set(p.id, i);
      if (isFin(Number(p.radius))) radMap.set(p.id, Number(p.radius));
    });
    const bad = collectBadIndices(state.check);
    const pls = state.solution.placements || [];
    for (let i = 0; i < pls.length; i++) {
      const pl = pls[i];
      if (!pl) continue;
      const col = bad.has(i) ? "#dc2626" : setColorFor(pl.set_id, pl.piece_id, state.colorMode, pIdx);
      if (Array.isArray(pl.vertices) && pl.vertices.length >= 3) {
        const pts = pl.vertices.filter((v) => Array.isArray(v) && isFin(v[0]) && isFin(v[1])).map((v) => `${v[0].toFixed(3)},${v[1].toFixed(3)}`);
        if (pts.length === pl.vertices.length) {
          world.appendChild(mkSvg("polygon", { points: pts.join(" "), fill: col, "fill-opacity": "0.72", stroke: col, "stroke-width": sw * 0.9 }));
        }
      } else if (Array.isArray(pl.center) && isFin(pl.center[0]) && isFin(pl.center[1])) {
        const r = radMap.get(pl.piece_id);
        if (isFin(r) && r > 0) {
          world.appendChild(mkSvg("circle", { cx: pl.center[0].toFixed(3), cy: pl.center[1].toFixed(3), r: r.toFixed(3), fill: col, "fill-opacity": "0.72", stroke: col, "stroke-width": sw * 0.9 }));
        }
      }
    }
    svg.appendChild(world);
    const xml = `<?xml version="1.0" encoding="UTF-8"?>\n${new XMLSerializer().serializeToString(svg)}`;
    downloadBlob(xml, "so-do-minh-hoa.svg", "image/svg+xml");
  }

  function exportPhysicalSvg() {
    if (!state.input || !state.solution || !state.check || !state.check.valid || state.check.incomplete) return;
    // SVG vật lý sạch: 100% mm, 9 chữ số thập phân (khớp solver.dump), KHÔNG chữ/lưới/nền/tô màu, chỉ ID nhóm chỉ số nội bộ
    const L = Number(state.input.L);
    const W = Number(state.input.W);
    const svg = mkSvg("svg", {
      xmlns: SVG_NS,
      width: `${L.toFixed(9)}mm`,
      height: `${W.toFixed(9)}mm`,
      viewBox: `0 0 ${L.toFixed(9)} ${W.toFixed(9)}`,
    });
    const world = mkSvg("g", { id: "sheet-world", transform: `translate(0,${W.toFixed(9)}) scale(1,-1)` });
    world.appendChild(mkSvg("rect", {
      id: "sheet-boundary", x: "0", y: "0", width: L.toFixed(9), height: W.toFixed(9),
      fill: "none", stroke: "#000000", "stroke-width": "0.2",
    }));
    const radMap = new Map();
    state.input.pieces.forEach((p) => { if (isFin(Number(p.radius))) radMap.set(p.id, Number(p.radius)); });
    const groups = new Map();
    let gCounter = 0;
    for (const pl of state.solution.placements || []) {
      if (!pl) continue;
      const sk = String(pl.set_id);
      let g = groups.get(sk);
      if (!g) {
        gCounter += 1;
        g = mkSvg("g", { id: `set-idx-${gCounter}` });
        groups.set(sk, g);
        world.appendChild(g);
      }
      if (Array.isArray(pl.vertices) && pl.vertices.length >= 3) {
        const pts = pl.vertices.map((v) => `${Number(v[0]).toFixed(9)},${Number(v[1]).toFixed(9)}`).join(" ");
        g.appendChild(mkSvg("polygon", { points: pts, fill: "none", stroke: "#000000", "stroke-width": "0.2" }));
      } else if (Array.isArray(pl.center)) {
        const r = radMap.get(pl.piece_id);
        if (isFin(r) && r > 0) {
          g.appendChild(mkSvg("circle", {
            cx: Number(pl.center[0]).toFixed(9),
            cy: Number(pl.center[1]).toFixed(9),
            r: r.toFixed(9),
            fill: "none", stroke: "#000000", "stroke-width": "0.2",
          }));
        }
      }
    }
    svg.appendChild(world);
    const xml = `<?xml version="1.0" encoding="UTF-8"?>\n${new XMLSerializer().serializeToString(svg)}`;
    downloadBlob(xml, "so-do-vat-ly-mm.svg", "image/svg+xml");
  }

  /* ---------- UI Wiring ---------- */
  function setupDropZone(zone, inputEl, onFile) {
    inputEl.addEventListener("change", () => {
      if (inputEl.files && inputEl.files[0]) onFile(inputEl.files[0]);
      inputEl.value = "";
    });
    zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("over"); });
    zone.addEventListener("dragleave", () => zone.classList.remove("over"));
    zone.addEventListener("drop", (e) => {
      e.preventDefault();
      zone.classList.remove("over");
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]) onFile(e.dataTransfer.files[0]);
    });
  }

  function applyTheme(theme) {
    const t = theme === "dark" ? "dark" : "light";
    document.documentElement.dataset.theme = t;
    $("themeTxt").textContent = t === "dark" ? "Sáng" : "Tối";
    const metaTheme = document.querySelector('meta[name="theme-color"]');
    if (metaTheme) metaTheme.setAttribute("content", t === "dark" ? "#11171b" : "#eef2f1");
    try { localStorage.setItem("tac_theme", t); } catch {}
    for (const v of [solveViewer, qaViewer, cmpViewerA, cmpViewerB]) {
      if (v.mode === "canvas" && v.lastDrawArgs) v._renderCanvas();
    }
  }

  const tabBtns = Array.from(document.querySelectorAll(".tab[data-tab]"));
  tabBtns.forEach((btn, idx) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    btn.addEventListener("keydown", (e) => {
      if (!tabBtns.length) return;
      let next = -1;
      if (e.key === "ArrowRight") next = (idx + 1) % tabBtns.length;
      else if (e.key === "ArrowLeft") next = (idx - 1 + tabBtns.length) % tabBtns.length;
      else if (e.key === "Home") next = 0;
      else if (e.key === "End") next = tabBtns.length - 1;
      if (next >= 0) {
        e.preventDefault();
        switchTab(tabBtns[next].dataset.tab, { focus: true });
      }
    });
  });
  $("themeBtn").addEventListener("click", () => {
    applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
  });
  $("sampleSelect").addEventListener("change", (e) => { if (e.target.value) loadSample(e.target.value); });
  setupDropZone($("dropIn"), $("fileIn"), handleInputFile);
  setupDropZone($("dropOut"), $("fileOut"), handleOutputFile);

  $("modeSelect").addEventListener("change", async () => {
    const newMode = $("modeSelect").value;
    const prevMode = state.mode || "competition_strict";
    if (!state.input) {
      state.mode = newMode;
      return;
    }
    const mySeq = ++state.inputSeq;
    const hadSol = state.solution;
    const inpCopy = state.input;
    const nameCopy = state.inputName;
    let ok = false;
    try {
      ok = await validateAndOpenInput(inpCopy, nameCopy, mySeq);
    } catch (e) {
      if (mySeq === state.inputSeq) {
        $("modeSelect").value = prevMode;
        state.mode = prevMode;
        addLog(`Đề hiện tại không đạt chế độ ${newMode}: ${e.message}. Đã hoàn tác về ${prevMode}.`, "err");
      }
      return;
    }
    if (!ok || mySeq !== state.inputSeq) return;
    state.mode = newMode;
    const myResSeq = ++state.resultSeq;
    if (hadSol) {
      try {
        const res = await apiFetch("/api/check", { input: state.input, output: hadSol, mode: newMode });
        if (mySeq === state.inputSeq && myResSeq === state.resultSeq) {
          state.solution = hadSol;
          state.check = res.check;
          state.sourceTag = "Tái kiểm định";
          state.sourceTagKind = res.check.valid ? "ok" : "bad";
          state.sourceLabel = `${nameCopy} · Đã tái kiểm định ở chế độ ${newMode} (chưa xác minh thời gian chạy).`;
          renderSourceNote();
          renderCheck(res.check);
          redrawPrimary(false);
          renderQaView(false);
          renderPpjView();
        }
      } catch (e) {
        if (mySeq === state.inputSeq && myResSeq === state.resultSeq) {
          addLog(`Không thể tái kiểm định lời giải ở chế độ ${newMode}: ${e.message}`, "err");
        }
      }
    }
  });

  function setTimeVal(v) {
    const n = Math.max(5, Math.min(110, Math.round(Number(v) || 15)));
    $("timeSlider").value = String(n);
    const pct = ((n - 5) / 105) * 100;
    $("timeSlider").style.setProperty("--pct", `${Math.max(0, Math.min(100, pct)).toFixed(2)}%`);
    $("timeOut").textContent = `${n} s`;
    document.querySelectorAll("#timePresets button").forEach((b) => b.classList.toggle("on", Number(b.dataset.t) === n));
  }
  $("timeSlider").addEventListener("input", (e) => setTimeVal(e.target.value));
  document.querySelectorAll("#timePresets button").forEach((b) => b.addEventListener("click", () => setTimeVal(b.dataset.t)));

  $("runBtn").addEventListener("click", startSolveJob);
  $("cancelBtn").addEventListener("click", cancelActiveJob);
  $("bgJobCancelBtn").addEventListener("click", cancelActiveJob);

  $("solveZin").addEventListener("click", () => solveViewer.zoom(1 / 1.3));
  $("solveZout").addEventListener("click", () => solveViewer.zoom(1.3));
  $("solveZfit").addEventListener("click", () => solveViewer.fit(false));
  $("solveColorBtn").addEventListener("click", () => {
    state.colorMode = state.colorMode === "set" ? "piece" : "set";
    $("solveColorBtn").textContent = state.colorMode === "set" ? "Màu theo bộ" : "Màu theo loại mảnh";
    redrawPrimary(false);
  });
  $("solveTightBtn").addEventListener("click", () => {
    state.showTightest = !state.showTightest;
    $("solveTightBtn").classList.toggle("on", state.showTightest);
    $("solveTightBtn").setAttribute("aria-pressed", state.showTightest ? "true" : "false");
    redrawPrimary(false);
  });

  $("qaZin").addEventListener("click", () => qaViewer.zoom(1 / 1.3));
  $("qaZout").addEventListener("click", () => qaViewer.zoom(1.3));
  $("qaZfit").addEventListener("click", () => qaViewer.fit(false));
  $("qaLoadDemoBtn").addEventListener("click", () => loadDemoScenario("qa_invalid_set_000000", "qa"));

  $("cmpDemoSelect").addEventListener("change", (e) => {
    if (e.target.value) loadDemoScenario(e.target.value, "compare");
  });
  $("cmpSyncChk").addEventListener("change", (e) => { state.cmpSync = !!e.target.checked; });
  $("cmpFitBtn").addEventListener("click", () => { cmpViewerA.fit(false); cmpViewerB.fit(false); });
  $("cmpColorBtn").addEventListener("click", () => {
    state.cmpColorMode = state.cmpColorMode === "set" ? "piece" : "set";
    $("cmpColorBtn").textContent = state.cmpColorMode === "set" ? "Màu theo bộ" : "Màu theo loại mảnh";
    renderCompareView(false);
  });
  $("cmpUseLiveBtn").addEventListener("click", () => {
    if (!state.cmp || !state.solution || !state.check || state.inputHash !== state.cmp.inputHash) return;
    state.cmp.labelB = `Kết quả hiện tại (${state.check.engine_used || "live"})`;
    state.cmp.outB = state.solution;
    state.cmp.chkB = state.check;
    renderCompareView(false);
    renderPpjView();
    addLog("Đã cập nhật Phương án B bằng kết quả hiện tại (cùng đề bài).", "ok");
  });

  ["ppjQty", "ppjUnit", "ppjPrice", "ppjLoss"].forEach((id) => {
    $(id).addEventListener("input", renderPpjView);
    $(id).addEventListener("change", renderPpjView);
  });

  $("dlJsonBtn").addEventListener("click", () => {
    if (!state.solution) return;
    downloadBlob(JSON.stringify(state.solution), "solution.json", "application/json");
  });
  $("dlSvgIllusBtn").addEventListener("click", exportIllustratedSvg);
  $("dlSvgPhysBtn").addEventListener("click", exportPhysicalSvg);

  let resizeRaf = 0;
  function refitIfNeeded() {
    for (const v of [solveViewer, qaViewer, cmpViewerA, cmpViewerB]) {
      const visible = !!(v.wrap && v.wrap.clientHeight > 0 && v.wrap.clientWidth > 0);
      if (!visible || !v.lastDrawArgs) continue;
      if (v.isFitted) {
        v.fit(false);
      } else if (v.mode === "canvas") {
        v._renderCanvas();
      }
    }
  }
  ["consoleBox", "rawBar"].forEach((id) => {
    const el = $(id);
    if (el) el.addEventListener("toggle", () => requestAnimationFrame(refitIfNeeded));
  });
  window.addEventListener("resize", () => {
    if (!resizeRaf) {
      resizeRaf = requestAnimationFrame(() => {
        resizeRaf = 0;
        syncTabIndicator(false);
        refitIfNeeded();
      });
    }
  });

  /* ---------- Bootstrap (100% offline-safe even when train folder is missing) ---------- */
  async function init() {
    try { applyTheme(localStorage.getItem("tac_theme") || "light"); } catch { applyTheme("light"); }
    setTimeVal(15);
    if (window.innerHeight <= 760 && $("consoleBox")) $("consoleBox").removeAttribute("open");
    requestAnimationFrame(() => syncTabIndicator(false));
    state.mode = $("modeSelect").value || "competition_strict";

    const [healthRes, demosRes, samplesRes] = await Promise.allSettled([
      apiFetch("/api/health"),
      apiFetch("/api/demos"),
      apiFetch("/api/samples"),
    ]);

    let reconnectedSnap = null;
    if (healthRes.status === "fulfilled") {
      state.health = healthRes.value;
      setConn("ok", "Sẵn sàng");
      const spOk = !!healthRes.value.spyrrow_available;
      $("engineCaps").textContent = spOk
        ? `spyrrow ${healthRes.value.spyrrow_version || ""} · ${healthRes.value.cpus} CPU`
        : `chỉ C1 · ${healthRes.value.cpus} CPU`;
      const spOpt = $("engineSelect").querySelector('option[value="sparrow"]');
      if (spOpt) {
        spOpt.disabled = !spOk;
        if (!spOk && $("engineSelect").value === "sparrow") $("engineSelect").value = "auto";
      }
      addLog(`Kết nối server OK (spyrrow=${spOk ? healthRes.value.spyrrow_version : "không có"}, ${healthRes.value.cpus} CPU).`, "ok");
      // Nếu có job đang chạy sẵn (vd user reload trang) -> nối lại theo dõi (trì hoãn poll sau auto-load để đồng bộ resSeq)
      if (healthRes.value.active_job_id) {
        try {
          const snap = await apiFetch(`/api/jobs/${encodeURIComponent(healthRes.value.active_job_id)}?since=0&meta=1`);
          reconnectedSnap = snap;
          state.job = {
            id: snap.id, inputHash: snap.input_hash, inputName: snap.input_name || "",
            inputMode: snap.input_mode || "",
            resSeq: state.resultSeq, since: Math.max(0, (snap.next_seq || 1) - 1), timerId: null, abortCtrl: null, backoffMs: 400,
          };
          setConn("run", "Đang chạy");
          updateBgBanner();
          updateExportButtons();
        } catch {}
      }
    } else {
      setConn("err", "Mất kết nối");
      addLog(`Không kết nối được server: ${healthRes.reason && healthRes.reason.message}`, "err");
      return;
    }

    // Demos (tự chứa, không phụ thuộc samples!)
    const demoList = $("demoList");
    const cmpSel = $("cmpDemoSelect");
    clearEl(demoList);
    clearEl(cmpSel);
    if (demosRes.status === "fulfilled" && Array.isArray(demosRes.value.demos) && demosRes.value.demos.length) {
      state.demos = demosRes.value.demos;
      for (const d of state.demos) {
        const btn = mk("button", "demo-btn");
        btn.type = "button";
        btn.dataset.demoId = d.id;
        btn.appendChild(mk("strong", "", d.title));
        btn.appendChild(mk("span", "", d.subtitle));
        btn.addEventListener("click", () => loadDemoScenario(d.id, d.kind === "compare" ? "compare" : "qa"));
        demoList.appendChild(btn);
        if (d.kind === "compare") {
          const opt = document.createElement("option");
          opt.value = d.id;
          opt.textContent = d.title;
          cmpSel.appendChild(opt);
        }
      }
    } else {
      demoList.appendChild(mk("div", "meta-line", "Không có kịch bản demo lưu sẵn."));
    }

    // Samples (tùy chọn — không làm hỏng khởi động khi thiếu thư mục train)
    const sel = $("sampleSelect");
    clearEl(sel);
    if (samplesRes.status === "fulfilled" && Array.isArray(samplesRes.value.samples) && samplesRes.value.samples.length) {
      state.samples = samplesRes.value.samples;
      $("sampleCount").textContent = `${state.samples.length} tệp`;
      const ph = document.createElement("option");
      ph.value = "";
      ph.textContent = "— Chọn tệp mẫu —";
      sel.appendChild(ph);
      for (const s of state.samples) {
        const opt = document.createElement("option");
        opt.value = s;
        opt.textContent = s;
        sel.appendChild(opt);
      }
    } else {
      $("sampleCount").textContent = "0 tệp";
      const ph = document.createElement("option");
      ph.value = "";
      ph.textContent = "Không có thư mục train (dùng demo hoặc tải JSON)";
      sel.appendChild(ph);
      sel.disabled = true;
    }

    // Mở mặc định kịch bản URL hoặc demo Trans-SLP set_000045 (trên tab Tối ưu để BGK thấy sơ đồ đẹp ngay lập tức!)
    const autoInSeq = state.inputSeq + 1;
    const q = new URLSearchParams(window.location.search);
    const demoParam = q.get("demo");
    const sampleParam = q.get("sample");
    if (demoParam && state.demos.some((d) => d.id === demoParam)) {
      await loadDemoScenario(demoParam, "solve");
    } else if (sampleParam && state.samples.includes(sampleParam)) {
      sel.value = sampleParam;
      await loadSample(sampleParam);
    } else if (state.demos.some((d) => d.id === "slp_set_000045")) {
      await loadDemoScenario("slp_set_000045", "solve");
    } else if (state.demos.length) {
      await loadDemoScenario(state.demos[0].id, "solve");
    } else if (state.samples.length) {
      sel.value = state.samples[0];
      await loadSample(state.samples[0]);
    }
    if (reconnectedSnap && state.job && state.job.id === reconnectedSnap.id) {
      const sameMode = !reconnectedSnap.input_mode || reconnectedSnap.input_mode === $("modeSelect").value;
      if (state.job.inputHash === state.inputHash && state.inputSeq === autoInSeq && sameMode) {
        state.job.resSeq = state.resultSeq;
        renderLivePanel(reconnectedSnap);
      }
      updateBgBanner();
      if (!state.job.timerId) schedulePoll(state.job.id, 150);
    }
  }

  init();
})();
