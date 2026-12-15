const $ = (id) => document.getElementById(id);
let current = null, solution = null, lastCheck = null;
let colorMode = "set";
const fmt = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 });
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (x, d = 0) => { const v = Number(x); return Number.isFinite(v) ? v : d; };

/* ---------- log & status ---------- */
let logN = 0;
function log(msg, kind = "") {
  const t = new Date().toLocaleTimeString("vi-VN", { hour12: false });
  $("log").insertAdjacentHTML("afterbegin", `<li class="${kind}"><time>${t}</time>${esc(msg)}</li>`);
  $("logCount").textContent = `(${++logN})`;
}
function conn(state, txt) { $("conn").className = "dot " + state; $("connTxt").textContent = txt; }

async function api(path, body) {
  const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  const j = await r.json();
  if (!r.ok || j.error) throw new Error(j.error || r.statusText);
  return j;
}

/* ---------- colors ---------- */
const PALETTE = ["#10b981", "#3b82f6", "#f59e0b", "#ec4899", "#8b5cf6", "#06b6d4", "#84cc16", "#f97316", "#14b8a6", "#6366f1", "#eab308", "#ef4444"];
let pieceIdx = {};
function colorOf(p) {
  if (colorMode === "set") return `hsl(${(p.set_id * 137.5) % 360},62%,58%)`;
  return PALETTE[pieceIdx[p.piece_id] % PALETTE.length];
}

/* ---------- sheet viewer with zoom/pan ---------- */
let vb = null;   // [x, y, w, h]
function fitView() {
  if (!current) return;
  const m = current.L * 0.02;
  vb = [-m, -m, current.L + 2 * m, current.W + 2 * m];
  applyVB();
}
function applyVB() { const s = $("stage").querySelector("svg"); if (s && vb) s.setAttribute("viewBox", vb.join(" ")); }

function drawSheet(inp, out) {
  const L = num(inp.L, 6000), W = num(inp.W, 1500);
  const rad = Object.fromEntries(inp.pieces.map((p) => [p.id, num(p.radius, 0)]));
  const sw = L / 1500;
  let s = `<svg xmlns="http://www.w3.org/2000/svg" preserveAspectRatio="xMidYMid meet" role="img" aria-label="Sơ đồ cắt ${L} x ${W} mm">`;
  s += `<defs><pattern id="g" width="100" height="100" patternUnits="userSpaceOnUse"><path d="M100 0H0V100" fill="none" stroke="var(--grid)" stroke-width="${sw}"/></pattern></defs>`;
  s += `<g transform="translate(0,${W}) scale(1,-1)">`;
  s += `<rect width="${L}" height="${W}" fill="var(--sheet)"/><rect width="${L}" height="${W}" fill="url(#g)"/>`;
  let maxX = 0;
  for (const p of out?.placements || []) {
    const c = colorOf(p);
    const sid = esc(p.set_id);
    const st = `fill="${c}" fill-opacity=".78" stroke="${c}" stroke-width="${sw}" data-set="${sid}" data-piece="${esc(p.piece_id)}"`;
    if (Array.isArray(p.vertices)) {
      const pts = p.vertices.map((v) => { const x = num(v[0]), y = num(v[1]); maxX = Math.max(maxX, x); return x.toFixed(2) + "," + y.toFixed(2); }).join(" ");
      s += `<polygon points="${pts}" ${st}/>`;
    } else if (Array.isArray(p.center)) {
      const cx = num(p.center[0]), cy = num(p.center[1]), r = num(rad[p.piece_id], 0);
      maxX = Math.max(maxX, cx + r);
      s += `<circle cx="${cx}" cy="${cy}" r="${r}" ${st}/>`;
    }
  }
  s += `<rect width="${L}" height="${W}" fill="none" stroke="var(--muted)" stroke-width="${sw * 2}"/>`;
  if (maxX > 0) s += `<line x1="${maxX}" x2="${maxX}" y1="-20" y2="${W + 20}" stroke="var(--warn)" stroke-width="${sw * 1.5}" stroke-dasharray="${sw * 8} ${sw * 6}"/>`;
  s += "</g>";
  // rulers (not flipped)
  for (let x = 0; x <= L; x += 500) s += `<text x="${x}" y="${W + L * 0.012}" font-size="${L * 0.008}" fill="var(--muted)" text-anchor="middle" font-family="system-ui,sans-serif">${x}</text>`;
  s += "</svg>";
  $("stage").innerHTML = s;
  $("empty").style.display = "none";
  if (!vb) fitView(); else applyVB();
  const n = out?.placements?.length || 0;
  $("legend").textContent = n ? `${n} mảnh · dùng tới x = ${fmt.format(maxX)} mm (${fmt.format((maxX / L) * 100)}% chiều dài)` : `Tấm vải ${L} × ${W} mm`;
}

const viewer = $("viewer");
viewer.addEventListener("wheel", (e) => {
  if (!vb) return; e.preventDefault();
  const r = viewer.getBoundingClientRect();
  const k = e.deltaY > 0 ? 1.15 : 1 / 1.15;
  const scale = Math.max(vb[2] / r.width, vb[3] / r.height);
  const ox = vb[0] + (vb[2] - r.width * scale) / 2, oy = vb[1] + (vb[3] - r.height * scale) / 2;
  const px = ox + (e.clientX - r.left) * scale, py = oy + (e.clientY - r.top) * scale;
  vb = [px - (px - vb[0]) * k, py - (py - vb[1]) * k, vb[2] * k, vb[3] * k];
  applyVB();
}, { passive: false });
let drag = null;
viewer.addEventListener("pointerdown", (e) => {
  if (!vb || e.target.closest(".toolbar")) return;
  drag = { x: e.clientX, y: e.clientY, vb: [...vb] }; viewer.classList.add("drag"); viewer.setPointerCapture(e.pointerId);
});
viewer.addEventListener("pointermove", (e) => {
  if (drag) {
    const r = viewer.getBoundingClientRect();
    const scale = Math.max(vb[2] / r.width, vb[3] / r.height);
    vb[0] = drag.vb[0] - (e.clientX - drag.x) * scale; vb[1] = drag.vb[1] - (e.clientY - drag.y) * scale; applyVB();
    return;
  }
  const el = e.target.closest("[data-set]");
  const tip = $("tip");
  viewer.querySelectorAll(".hl").forEach((n) => { n.classList.remove("hl"); n.setAttribute("fill-opacity", ".78"); });
  if (!el) { tip.style.display = "none"; return; }
  viewer.querySelectorAll(`[data-set="${CSS.escape(el.dataset.set)}"]`).forEach((n) => { n.classList.add("hl"); n.setAttribute("fill-opacity", "1"); });
  const r = viewer.getBoundingClientRect();
  tip.innerHTML = `Bộ #${esc(el.dataset.set)}<br>Mảnh ${esc(el.dataset.piece)}`;
  tip.style.display = "block"; tip.style.left = e.clientX - r.left + 14 + "px"; tip.style.top = e.clientY - r.top + 14 + "px";
});
viewer.addEventListener("pointerup", () => { drag = null; viewer.classList.remove("drag"); });
const zoom = (k) => { if (!vb) return; const cx = vb[0] + vb[2] / 2, cy = vb[1] + vb[3] / 2; vb = [cx - vb[2] * k / 2, cy - vb[3] * k / 2, vb[2] * k, vb[3] * k]; applyVB(); };
$("zin").onclick = () => zoom(1 / 1.3);
$("zout").onclick = () => zoom(1.3);
$("zfit").onclick = fitView;
$("colorBy").onclick = () => {
  colorMode = colorMode === "set" ? "piece" : "set";
  $("colorBy").textContent = colorMode === "set" ? "Màu theo bộ" : "Màu theo loại mảnh";
  if (current) drawSheet(current, solution);
};

/* ---------- pieces ---------- */
function drawPieces(inp) {
  pieceIdx = Object.fromEntries(inp.pieces.map((p, i) => [p.id, i]));
  $("pieces").innerHTML = inp.pieces.map((p, i) => {
    const c = PALETTE[i % PALETTE.length];
    let shape;
    if (Array.isArray(p.vertices)) {
      const pts = p.vertices.map((v) => [num(v[0]), num(v[1])]);
      const xs = pts.map((v) => v[0]), ys = pts.map((v) => v[1]);
      const x0 = Math.min(...xs), y0 = Math.min(...ys), w = Math.max(...xs) - x0, h = Math.max(...ys) - y0;
      const m = Math.max(w, h, 1) * 0.08;
      shape = `<svg viewBox="${x0 - m} ${-y0 - h - m} ${w + 2 * m} ${h + 2 * m}"><polygon transform="scale(1,-1)" points="${pts.map((v) => v.join(",")).join(" ")}" fill="${c}" fill-opacity=".35" stroke="${c}" stroke-width="${Math.max(w, h, 1) / 40}"/></svg>`;
    } else shape = `<svg viewBox="-1.2 -1.2 2.4 2.4"><circle r="1" fill="${c}" fill-opacity=".35" stroke="${c}" stroke-width="0.06"/></svg>`;
    return `<figure title="${esc(p.id)}">${shape}<figcaption>${esc(p.id)} ×${esc(p.quantity)}</figcaption></figure>`;
  }).join("");
}

/* ---------- KPIs ---------- */
function resetKpis() {
  $("kValid").textContent = "—"; $("kValid").className = ""; $("kErr").textContent = "chưa có lời giải";
  ["kN", "kU", "kWA", "kT"].forEach((k) => ($(k).textContent = "—"));
  $("kUbar").style.width = "0";
  $("kUb").textContent = "cận trên —";
}
function showCheck(c, seconds) {
  lastCheck = c;
  const empty = c.valid && c.n === 0;
  $("kValid").textContent = empty ? "Chưa xếp được" : c.valid ? "Hợp lệ" : "Không hợp lệ";
  $("kValid").className = c.valid && !empty ? "ok-t" : "bad-t";
  if (empty) log("Chưa xếp được bộ nào. Hãy tăng thời gian chạy rồi thử lại.", "err");
  $("kErr").textContent = c.errors.length ? `${c.errors.length} lỗi, xem nhật ký` : "0 lỗi · validator hình học";
  $("kN").textContent = c.n;
  const ub = c.set_area > 0 ? Math.floor((current.L * current.W) / c.set_area) : 0;
  $("kUb").textContent = `cận trên ${ub} · đạt ${ub ? fmt.format((c.n / ub) * 100) : 0}%`;
  $("kU").textContent = fmt.format(c.utilization * 100) + "%";
  $("kUbar").style.width = c.utilization * 100 + "%";
  $("kWA").textContent = fmt.format(c.WA / 1e6);
  $("kT").textContent = seconds != null ? fmt.format(seconds) : "—";
  c.errors.slice(0, 20).forEach((e) => log(e, "err"));
}

/* ---------- input ---------- */
function openInput(inp, name) {
  current = inp; solution = null; vb = null;
  $("download").disabled = $("svgdl").disabled = true;
  drawPieces(inp); drawSheet(inp, null); resetKpis();
  const n = inp.pieces.reduce((a, p) => a + p.quantity, 0);
  $("inMeta").textContent = `${inp.pieces.length} loại mảnh · ${n} mảnh/bộ`;
  $("step1").classList.add("done"); $("step2").classList.remove("done"); $("step3").classList.remove("done");
  log(`Đã mở đề ${name || ""}: ${inp.pieces.length} loại mảnh, ${n} mảnh mỗi bộ.`);
}
async function loadSample(name) {
  try { openInput(await api("/api/sample/" + encodeURIComponent(name)), name); }
  catch (e) { log("Không tải được đề: " + e.message, "err"); }
}
const readFile = async (f) => JSON.parse(await f.text());

async function useInputFile(f) {
  try { openInput(await readFile(f), f.name); } catch (err) { log("File đề không hợp lệ: " + err.message, "err"); }
}
async function useOutputFile(f) {
  if (!current) return log("Hãy mở đề trước khi chấm lời giải.", "err");
  try {
    const out = await readFile(f);
    const { check } = await api("/api/check", { input: current, output: out });
    solution = out; drawSheet(current, out); showCheck(check);
    $("svgdl").disabled = false; $("step3").classList.add("done");
    log(`Đã chấm ${f.name}: n = ${check.n}, ${check.valid ? "hợp lệ" : "không hợp lệ"}.`, check.valid ? "ok" : "err");
  } catch (err) { log("Lỗi kiểm tra: " + err.message, "err"); }
}
function dropZone(zone, input, handler) {
  input.addEventListener("change", () => input.files[0] && handler(input.files[0]));
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (e) => { e.preventDefault(); zone.classList.remove("over"); const f = e.dataTransfer.files[0]; if (f) handler(f); });
}
dropZone($("dropIn"), $("file"), useInputFile);
dropZone($("dropOut"), $("outfile"), useOutputFile);
$("sample").addEventListener("change", (e) => loadSample(e.target.value));

/* ---------- time ---------- */
const setT = (t) => { $("time").value = t; $("timeOut").textContent = t + " s"; };
$("time").addEventListener("input", (e) => setT(e.target.value));
document.querySelectorAll(".presets button").forEach((b) => (b.onclick = () => setT(b.dataset.t)));

/* ---------- run ---------- */
$("run").addEventListener("click", async () => {
  if (!current) return log("Hãy chọn đề trước.", "err");
  const t = Number($("time").value) || 30;
  const total = t + 8;
  $("run").disabled = true; $("run").textContent = "Đang tối ưu...";
  $("prog").classList.add("on"); $("overlay").classList.add("on"); conn("run", "Đang chạy");
  const t0 = performance.now();
  const timer = setInterval(() => {
    const el = (performance.now() - t0) / 1000;
    $("prog").firstElementChild.style.width = Math.min(100, (el / total) * 100) + "%";
    $("cd").textContent = Math.max(0, Math.ceil(t - el)) + " s";
  }, 200);
  log(`Bắt đầu tối ưu, giới hạn ${t} giây.`);
  try {
    const r = await api("/api/solve", { input: current, time: t });
    solution = r.output; drawSheet(current, r.output); showCheck(r.check, r.seconds);
    $("download").disabled = $("svgdl").disabled = false;
    $("step2").classList.add("done"); $("step3").classList.add("done");
    log(`Xong sau ${fmt.format(r.seconds)} s: ${r.check.n} bộ, sử dụng ${fmt.format(r.check.utilization * 100)}% vải.`, "ok");
  } catch (e) { log("Solver lỗi: " + e.message + ". Bấm Chạy tối ưu để thử lại.", "err"); }
  finally {
    clearInterval(timer);
    $("prog").firstElementChild.style.width = "100%";
    setTimeout(() => $("prog").classList.remove("on"), 600);
    $("overlay").classList.remove("on"); conn("ok", "Sẵn sàng");
    $("run").disabled = false; $("run").textContent = "Chạy tối ưu";
  }
});

/* ---------- export ---------- */
function download(data, name, type) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([data], { type })); a.download = name; a.click();
}
$("download").onclick = () => download(JSON.stringify(solution), "solution.json", "application/json");
$("svgdl").onclick = () => {
  const svg = $("stage").querySelector("svg").cloneNode(true);
  svg.setAttribute("viewBox", `-60 -60 ${current.L + 120} ${current.W + 160}`);
  const cs = getComputedStyle(document.documentElement);
  let txt = new XMLSerializer().serializeToString(svg);
  for (const v of ["--sheet", "--grid", "--muted", "--warn"]) txt = txt.split(`var(${v})`).join(cs.getPropertyValue(v).trim());
  download(txt, "so-do-cat.svg", "image/svg+xml");
};

/* ---------- theme ---------- */
const root = document.documentElement;
root.dataset.theme = localStorage.getItem("theme") || "dark";
$("theme").onclick = () => { root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark"; localStorage.setItem("theme", root.dataset.theme); };

/* ---------- init ---------- */
(async () => {
  try {
    const { samples } = await api("/api/samples");
    conn("ok", "Sẵn sàng");
    if (!samples.length) { $("sample").innerHTML = "<option>Không có dữ liệu mẫu</option>"; return log("Không thấy dữ liệu mẫu; hãy tải file đề lên."); }
    $("sample").innerHTML = samples.map((s) => `<option>${esc(s)}</option>`).join("");
    log(`Kết nối server, có ${samples.length} đề mẫu.`, "ok");
    // ?sample=set_000000.json&sol=demo/set_000000.json : mở sẵn một lời giải đã lưu (dùng khi trình diễn)
    const q = new URLSearchParams(location.search);
    const first = q.get("sample") || samples[0];
    $("sample").value = first;
    await loadSample(first);
    const solParam = q.get("sol");
    if (solParam && /^demo\/[\w.-]+\.json$/.test(solParam)) {
      try {
        const out = await (await fetch(solParam)).json();
        const { check } = await api("/api/check", { input: current, output: out });
        solution = out; drawSheet(current, out); showCheck(check);
        $("download").disabled = $("svgdl").disabled = false;
        ["step2", "step3"].forEach((s) => $(s).classList.add("done"));
        log(`Đã mở lời giải lưu sẵn: ${check.n} bộ, sử dụng ${fmt.format(check.utilization * 100)}% vải.`, "ok");
      } catch (e) { log("Không mở được lời giải lưu sẵn: " + e.message, "err"); }
    }
  } catch (e) { conn("err", "Mất kết nối"); log("Không kết nối được server: " + e.message, "err"); }
})();
