/* Seamly AI Studio & Marketplace Client */
const state = {
  token: localStorage.getItem("seamly_token") || "",
  user: null,
  demoAccounts: [],
  projects: [],
  currentProjectId: null,
  projectDetail: null,
  activeVersionId: null,
  compareMode: false,
  drawMode: false,
  selectedTier: "tier3_object",
  presetAssetUrl: "/storage/demo_assets/pulse_can.png",
  presetAssetName: "pulse_can.png",
  customFile: null,
  pollTimer: null,
  activeJobStartMs: 0,
};

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.remove("show"), 3600);
}

async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (state.token) headers["Authorization"] = `Bearer ${state.token}`;
  if (opts.json !== undefined) {
    headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(opts.json);
  }
  const res = await fetch(path, { ...opts, headers });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const err = await res.json();
      detail = err.detail ? (typeof err.detail === "string" ? err.detail : JSON.stringify(err.detail)) : JSON.stringify(err);
    } catch (_) {}
    throw new Error(detail);
  }
  return res.json();
}

function fmtNum(n) {
  if (n == null) return "0";
  if (n >= 1e6) return (n / 1e6).toFixed(1) + "M";
  if (n >= 1e3) return (n / 1e3).toFixed(1) + "K";
  return String(n);
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/* ---- Cluster Health ---- */
async function refreshClusterHealth() {
  const dot = document.getElementById("clusterDot");
  const txt = document.getElementById("clusterText");
  const box = document.getElementById("clusterJsonBox");
  try {
    const h = await api("/health");
    if (box) box.textContent = JSON.stringify(h, null, 2);
    const hn = h.heavy_node || {};
    if (hn.status === "ok") {
      dot.className = "dot ok";
      const drv = hn.active_vace_driver || "standby";
      const vlm = (hn.planner_model || "VLM").split("/").pop();
      const freeGb = hn.gpu_vram ? (hn.gpu_vram.free_mb / 1024).toFixed(1) + "GB free" : "";
      txt.textContent = `2-GPU Live · ${vlm} + Wan(${drv}) · ${freeGb}`;
    } else if (hn.status === "busy") {
      dot.className = "dot busy";
      txt.textContent = "2-GPU Busy · Rendering on Heavy Node...";
    } else {
      dot.className = "dot err";
      txt.textContent = `Gateway Ready · Heavy Node Offline`;
    }
  } catch (e) {
    dot.className = "dot err";
    txt.textContent = "API Disconnected";
  }
}

/* ---- Auth & Demo Switcher ---- */
async function initAuth() {
  try {
    state.demoAccounts = await api("/auth/demo-accounts");
    const sel = document.getElementById("demoAccountSelect");
    sel.innerHTML = `<option value="">Switch Demo Account...</option>` +
      state.demoAccounts.map((u) =>
        `<option value="${esc(u.email)}">[${u.role.toUpperCase()}] ${esc(u.display_name)} (${esc(u.handle_or_company)})</option>`
      ).join("");

    if (state.token) {
      try {
        state.user = await api("/auth/me");
      } catch (_) {
        state.token = "";
        localStorage.removeItem("seamly_token");
      }
    }
    if (!state.user && state.demoAccounts.length) {
      await loginDemo(state.demoAccounts[0].email, false);
    } else {
      updateAuthBadge();
    }

    sel.addEventListener("change", async () => {
      if (sel.value) await loginDemo(sel.value, true);
    });
  } catch (e) {
    console.warn("Auth init:", e);
  }
}

async function loginDemo(email, notify = true) {
  try {
    const resp = await api("/auth/login", { method: "POST", json: { email, password: "seamly123" } });
    state.token = resp.access_token;
    state.user = resp.user;
    localStorage.setItem("seamly_token", state.token);
    updateAuthBadge();
    if (notify) toast(`Switched to ${state.user.display_name} (${state.user.role})`);
    loadCampaignsAndProposals();
  } catch (e) {
    toast("Login failed: " + e.message);
  }
}

function updateAuthBadge() {
  const b = document.getElementById("activeRoleBadge");
  const sel = document.getElementById("demoAccountSelect");
  if (state.user) {
    b.textContent = `${state.user.role.toUpperCase()}: ${state.user.display_name}`;
    b.className = `badge ${state.user.role === "brand" ? "badge-in_review" : "badge-approved"}`;
    sel.value = state.user.email;
  } else {
    b.textContent = "Guest";
  }
}

/* ---- Navigation ---- */
function switchView(viewName) {
  document.querySelectorAll(".nav-tab").forEach((t) => t.classList.toggle("active", t.dataset.view === viewName));
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${viewName}`));
  if (viewName === "creators") loadPartners();
  if (viewName === "campaigns") loadCampaignsAndProposals();
  if (viewName === "overview") {
    refreshClusterHealth();
    loadAnalytics();
  }
}

/* ---- Projects & Studio ---- */
async function loadProjects(selectId = null) {
  state.projects = await api("/projects");
  const list = document.getElementById("projectList");
  if (!state.projects.length) {
    list.innerHTML = `<div style="color:var(--text-2);font-size:12.5px;">No workspaces yet. Click <b>+ New Project</b>.</div>`;
    return;
  }
  if (selectId) state.currentProjectId = selectId;
  if (!state.currentProjectId || !state.projects.some((p) => p.id === state.currentProjectId)) {
    state.currentProjectId = state.projects[0].id;
  }
  renderProjectList();
  await selectProject(state.currentProjectId);
}

function renderProjectList() {
  const list = document.getElementById("projectList");
  list.innerHTML = state.projects.map((p) => {
    const active = p.id === state.currentProjectId ? "active" : "";
    const party = [p.brand?.display_name, p.partner?.display_name].filter(Boolean).join(" × ") || `Project #${p.id}`;
    const vNum = p.latest_version ? `v${p.latest_version.version_num}` : "empty";
    return `
      <div class="project-card ${active}" data-pid="${p.id}">
        <div class="project-card-title">${esc(p.title)}</div>
        <div class="project-card-meta">
          <span>${esc(party)} &middot; ${vNum}</span>
          <span class="badge badge-${esc(p.review_status)}">${esc(p.review_status)}</span>
        </div>
      </div>
    `;
  }).join("");
  list.querySelectorAll(".project-card").forEach((el) => {
    el.addEventListener("click", () => selectProject(Number(el.dataset.pid)));
  });
}

async function selectProject(pid, preferVersionId = null) {
  state.currentProjectId = pid;
  renderProjectList();
  const d = await api(`/projects/${pid}`);
  state.projectDetail = d;

  document.getElementById("projTitleHdr").textContent = d.project.title;
  const sub = [
    d.brand ? `Brand: ${d.brand.display_name}` : null,
    d.partner ? `Creator: ${d.partner.display_name}` : null,
    d.project.brand_guidelines ? `Guidelines: ${d.project.brand_guidelines}` : null,
  ].filter(Boolean).join("  ·  ");
  document.getElementById("projSubHdr").textContent = sub || `Workspace #${pid}`;

  const versions = d.versions || [];
  if (preferVersionId && versions.some((v) => v.id === preferVersionId)) {
    state.activeVersionId = preferVersionId;
  } else if (versions.length) {
    if (!state.activeVersionId || !versions.some((v) => v.id === state.activeVersionId)) {
      state.activeVersionId = versions[versions.length - 1].id;
    }
  } else {
    state.activeVersionId = null;
  }

  renderVersions();
  renderChat();

  // Check if any job is active (or show latest job QA from project list summary)
  const summary = state.projects.find((p) => p.id === pid);
  if (d.active_jobs && d.active_jobs.length) {
    startJobPolling(d.active_jobs[d.active_jobs.length - 1].id);
  } else if (summary?.latest_job) {
    renderJobCard(summary.latest_job);
  } else {
    document.getElementById("activeJobCard").style.display = "none";
  }
}

function getActiveVersion() {
  const vs = state.projectDetail?.versions || [];
  return vs.find((v) => v.id === state.activeVersionId) || vs[vs.length - 1] || null;
}

function renderVersions() {
  const vs = state.projectDetail?.versions || [];
  const pills = document.getElementById("versionPills");
  const btnCmp = document.getElementById("btnToggleCompare");
  const btnDl = document.getElementById("btnDownloadVideo");
  const hint = document.getElementById("emptyVideoHint");
  const vid = document.getElementById("studioVideo");

  if (!vs.length) {
    pills.innerHTML = "";
    btnCmp.style.display = "none";
    btnDl.style.display = "none";
    hint.style.display = "block";
    vid.removeAttribute("src");
    vid.load();
    renderAnalysis(null);
    updateBboxOverlays();
    return;
  }

  hint.style.display = "none";
  const activeV = getActiveVersion();
  pills.innerHTML = vs.map((v) => {
    const flag = v.is_approved ? " ✓" : v.is_rejected ? " ✕" : "";
    const lbl = v.version_num === 1 ? `v1 Source${flag}` : `v${v.version_num} Edit${flag}`;
    return `<button class="v-pill ${v.id === activeV.id ? "active" : ""}" data-vid="${v.id}">${esc(lbl)}</button>`;
  }).join("");

  pills.querySelectorAll(".v-pill").forEach((b) => {
    b.addEventListener("click", () => {
      state.activeVersionId = Number(b.dataset.vid);
      renderVersions();
    });
  });

  const playUrl = activeV.file_url || activeV.proxy_url;
  if (vid.getAttribute("data-url") !== playUrl) {
    const curT = vid.currentTime || 0;
    vid.src = playUrl;
    vid.setAttribute("data-url", playUrl);
    vid.onloadedmetadata = () => {
      if (curT > 0 && curT < vid.duration) vid.currentTime = curT;
      updateBboxOverlays();
    };
  }

  btnDl.style.display = "inline-flex";
  btnDl.href = activeV.file_url;

  if (vs.length >= 2) {
    btnCmp.style.display = "inline-flex";
    const v1 = vs[0];
    const vAfter = activeV.id === v1.id ? vs[vs.length - 1] : activeV;
    document.getElementById("diffVideoBefore").src = v1.file_url || v1.proxy_url;
    document.getElementById("diffVideoAfter").src = vAfter.file_url || vAfter.proxy_url;
    document.getElementById("diffAfterLabel").textContent = `AFTER (v${vAfter.version_num} Edited)`;
  } else {
    state.compareMode = false;
    btnCmp.style.display = "none";
  }
  applyCompareView();
  renderAnalysis(activeV.analysis || vs[0].analysis);
  updateBboxOverlays();
}

function applyCompareView() {
  const single = document.getElementById("singlePlayerWrap");
  const diff = document.getElementById("diffPlayerWrap");
  const btn = document.getElementById("btnToggleCompare");
  single.style.display = state.compareMode ? "none" : "grid";
  diff.classList.toggle("active", state.compareMode);
  btn.textContent = state.compareMode ? "Exit Compare Mode" : "Compare Before / After";
}

function renderAnalysis(analysis) {
  const badge = document.getElementById("complianceBadge");
  const body = document.getElementById("analysisBody");
  if (!analysis) {
    badge.className = "badge badge-no_video";
    badge.textContent = "Awaiting Video";
    body.innerHTML = "Upload a video to run Qwen3-VL scene analysis, brand-safety compliance &amp; photogrammetric ad-spot planning.";
    return;
  }

  const plan = analysis.plan || {};
  const comp = plan.compliance || {};
  const score = comp.brand_safety_score ?? (analysis.compliant ? 92 : 35);
  badge.className = `badge ${analysis.compliant ? "badge-approved" : "badge-rejected"}`;
  badge.textContent = analysis.compliant ? `Approved · Safety ${score}/100` : `Flagged · Safety ${score}/100`;

  const seg = (analysis.segments || [])[0];
  const sp = plan.surface_placement;
  const segHtml = seg
    ? `<span class="ts-chip" onclick="seekStudio(${seg.start_sec})">${seg.start_sec.toFixed(1)}s – ${seg.end_sec.toFixed(1)}s</span> · <code>${esc(seg.label)}</code> (${seg.bbox.w}&times;${seg.bbox.h}px @ ${seg.bbox.x},${seg.bbox.y})`
    : "None";
  const spHtml = sp
    ? `Base (${Math.round(sp.base_xy[0])}, ${Math.round(sp.base_xy[1])}) · Height <b>${Math.round(sp.height_px)}px</b> (${sp.product_real_height_cm}cm real) @ <span class="ts-chip" onclick="seekStudio(${sp.key_frame_time_sec})">${sp.key_frame_time_sec.toFixed(1)}s</span>`
    : "Standard proxy bbox scale";

  body.innerHTML = `
    <div style="color:var(--text-1);margin-bottom:8px;">${esc(plan.editorial_reasoning || comp.notes || "Scene analyzed and cleared for sponsorship insertion.")}</div>
    <div class="analysis-grid">
      <div class="stat-mini">
        <div class="stat-mini-k">Proxy Resolution &amp; Duration</div>
        <div class="stat-mini-v">${analysis.proxy_width}&times;${analysis.proxy_height} &middot; ${analysis.duration_sec.toFixed(1)}s</div>
      </div>
      <div class="stat-mini">
        <div class="stat-mini-k">AI Recommended Ad-Spot</div>
        <div style="font-size:12.5px;margin-top:4px;color:var(--text-0);">${segHtml}</div>
      </div>
      <div class="stat-mini">
        <div class="stat-mini-k">Photogrammetric Surface Scale</div>
        <div style="font-size:12.5px;margin-top:4px;color:var(--text-0);">${spHtml}</div>
      </div>
    </div>
  `;
}

window.seekStudio = function (t) {
  const v = document.getElementById("studioVideo");
  if (v && v.duration) {
    v.currentTime = Math.min(Math.max(0, t), v.duration);
  }
};

/* ---- Letterbox-Exact 720p Proxy Bounding Box Selector ---- */
function getProxyDims() {
  const vs = state.projectDetail?.versions || [];
  const an = getActiveVersion()?.analysis || vs[0]?.analysis;
  const vid = document.getElementById("studioVideo");
  if (an && an.proxy_width && an.proxy_height) return { pw: an.proxy_width, ph: an.proxy_height };
  if (vid && vid.videoWidth) {
    const s = Math.min(1.0, 720 / vid.videoHeight);
    return { pw: Math.round((vid.videoWidth * s) / 2) * 2, ph: Math.round((vid.videoHeight * s) / 2) * 2 };
  }
  return { pw: 1280, ph: 720 };
}

function getViewportTransform() {
  const ov = document.getElementById("bboxOverlay");
  const { pw, ph } = getProxyDims();
  const vw = ov.clientWidth || 1;
  const vh = ov.clientHeight || 1;
  const scale = Math.min(vw / pw, vh / ph);
  const offX = (vw - pw * scale) / 2;
  const offY = (vh - ph * scale) / 2;
  return { pw, ph, scale, offX, offY };
}

function updateBboxOverlays() {
  const aiRect = document.getElementById("aiSpotRect");
  const userRect = document.getElementById("userBoxRect");
  const readout = document.getElementById("proxyCoordReadout");
  const vs = state.projectDetail?.versions || [];
  if (!vs.length) {
    aiRect.style.display = "none";
    userRect.style.display = "none";
    return;
  }

  const { pw, ph, scale, offX, offY } = getViewportTransform();
  const an = getActiveVersion()?.analysis || vs[0]?.analysis;
  const seg = an?.segments?.[0];
  if (seg && seg.bbox) {
    aiRect.style.display = "block";
    aiRect.style.left = `${offX + seg.bbox.x * scale}px`;
    aiRect.style.top = `${offY + seg.bbox.y * scale}px`;
    aiRect.style.width = `${seg.bbox.w * scale}px`;
    aiRect.style.height = `${seg.bbox.h * scale}px`;
    document.getElementById("aiSpotTag").textContent = `AI Spot (${seg.start_sec.toFixed(1)}-${seg.end_sec.toFixed(1)}s)`;
  } else {
    aiRect.style.display = "none";
  }

  const bx = document.getElementById("bboxX").value;
  const by = document.getElementById("bboxY").value;
  const bw = document.getElementById("bboxW").value;
  const bh = document.getElementById("bboxH").value;
  if (bx !== "" && by !== "" && bw !== "" && bh !== "" && Number(bw) >= 4 && Number(bh) >= 4) {
    userRect.style.display = "block";
    userRect.style.left = `${offX + Number(bx) * scale}px`;
    userRect.style.top = `${offY + Number(by) * scale}px`;
    userRect.style.width = `${Number(bw) * scale}px`;
    userRect.style.height = `${Number(bh) * scale}px`;
    document.getElementById("userBoxTag").textContent = `Target ${bw}×${bh}px`;
    readout.textContent = `720p Proxy (${pw}×${ph}): x=${bx}, y=${by}, w=${bw}, h=${bh}`;
  } else {
    userRect.style.display = "none";
    readout.textContent = `720p Proxy (${pw}×${ph}): Auto (AI Plan)`;
  }
}

function initBboxDrawing() {
  const btn = document.getElementById("btnDrawBox");
  const ov = document.getElementById("bboxOverlay");
  let dragging = false;
  let startP = null;

  btn.addEventListener("click", () => {
    state.drawMode = !state.drawMode;
    ov.classList.toggle("drawing-enabled", state.drawMode);
    btn.textContent = state.drawMode ? "Draw Placement Box: ON (Drag on Video)" : "Draw Placement Box: OFF";
    btn.classList.toggle("btn-primary", state.drawMode);
  });

  function toProxyXY(ev) {
    const r = ov.getBoundingClientRect();
    const { pw, ph, scale, offX, offY } = getViewportTransform();
    const x = Math.round(Math.min(Math.max((ev.clientX - r.left - offX) / scale, 0), pw));
    const y = Math.round(Math.min(Math.max((ev.clientY - r.top - offY) / scale, 0), ph));
    return { x, y };
  }

  ov.addEventListener("mousedown", (ev) => {
    if (!state.drawMode) return;
    dragging = true;
    startP = toProxyXY(ev);
    ev.preventDefault();
  });

  window.addEventListener("mousemove", (ev) => {
    if (!dragging || !startP) return;
    const cur = toProxyXY(ev);
    const x0 = Math.min(startP.x, cur.x);
    const y0 = Math.min(startP.y, cur.y);
    const w = Math.max(8, Math.abs(cur.x - startP.x));
    const h = Math.max(8, Math.abs(cur.y - startP.y));
    document.getElementById("bboxX").value = x0;
    document.getElementById("bboxY").value = y0;
    document.getElementById("bboxW").value = w;
    document.getElementById("bboxH").value = h;
    updateBboxOverlays();
  });

  window.addEventListener("mouseup", () => {
    if (dragging) {
      dragging = false;
      state.drawMode = false;
      ov.classList.remove("drawing-enabled");
      btn.textContent = "Draw Placement Box: OFF";
      btn.classList.remove("btn-primary");
    }
  });

  ["bboxX", "bboxY", "bboxW", "bboxH"].forEach((id) => {
    document.getElementById(id).addEventListener("input", updateBboxOverlays);
  });

  document.getElementById("btnClearBbox").addEventListener("click", () => {
    ["bboxX", "bboxY", "bboxW", "bboxH"].forEach((id) => (document.getElementById(id).value = ""));
    updateBboxOverlays();
  });

  document.getElementById("btnUseAiSpot").addEventListener("click", () => {
    const vs = state.projectDetail?.versions || [];
    const an = getActiveVersion()?.analysis || vs[0]?.analysis;
    const seg = an?.segments?.[0];
    if (!seg) {
      toast("No AI segment available yet — upload a video first.");
      return;
    }
    document.getElementById("bboxX").value = seg.bbox.x;
    document.getElementById("bboxY").value = seg.bbox.y;
    document.getElementById("bboxW").value = seg.bbox.w;
    document.getElementById("bboxH").value = seg.bbox.h;
    document.getElementById("editStartSec").value = seg.start_sec.toFixed(1);
    document.getElementById("editEndSec").value = Math.min(seg.end_sec, seg.start_sec + 4.0).toFixed(1);
    if (an.plan?.vace_inpaint_prompt) {
      document.getElementById("editPromptInput").value = an.plan.vace_inpaint_prompt;
    }
    seekStudio(seg.start_sec);
    updateBboxOverlays();
    toast("Loaded Qwen3-VL recommended ad-spot coordinates & timing.");
  });

  window.addEventListener("resize", updateBboxOverlays);
}

/* ---- Upload & 1-Click Demo Video ---- */
async function uploadVideoBlob(fileOrBlob, filename) {
  if (!state.currentProjectId) {
    const p = await api("/projects", {
      method: "POST",
      json: { title: "Live Demo Workspace", brand_guidelines: "Clean tech/creator studio aesthetic." },
    });
    await loadProjects(p.id);
  }
  const fd = new FormData();
  fd.append("video", fileOrBlob, filename);
  fd.append("sender_role", state.user?.role || "partner");
  toast("Uploading video & dispatching Qwen3-VL analysis...");
  const job = await api(`/projects/${state.currentProjectId}/upload`, { method: "POST", body: fd });
  startJobPolling(job.id);
}

/* ---- Tier Controls & Rendering ---- */
function selectTier(tier) {
  state.selectedTier = tier;
  document.querySelectorAll(".tier-card").forEach((c) => c.classList.toggle("active", c.dataset.tier === tier));
  document.getElementById("tier2MaskRow").style.display = tier === "tier2_inpaint" ? "block" : "none";
  document.getElementById("tier3LatheRow").style.display = tier === "tier3_object" ? "block" : "none";
}

async function resolveProductFile() {
  if (state.customFile) return state.customFile;
  const r = await fetch(state.presetAssetUrl);
  if (!r.ok) throw new Error("Could not load preset brand PNG");
  const blob = await r.blob();
  return new File([blob], state.presetAssetName, { type: "image/png" });
}

async function submitEditJob() {
  if (!state.currentProjectId || !(state.projectDetail?.versions?.length)) {
    toast("Upload or load a video in this project first.");
    return;
  }
  const btn = document.getElementById("btnRunEdit");
  btn.disabled = true;
  try {
    const prodFile = await resolveProductFile();
    const fd = new FormData();
    fd.append("product", prodFile);
    fd.append("tier", state.selectedTier);
    fd.append("prompt", document.getElementById("editPromptInput").value.trim() || "Brand placement");
    fd.append("sender_role", state.user?.role || "brand");
    fd.append("mask_mode", document.getElementById("editMaskMode").value);
    fd.append("use_lathe", document.getElementById("editUseLathe").checked ? "true" : "false");

    const s = document.getElementById("editStartSec").value;
    const e = document.getElementById("editEndSec").value;
    if (s !== "" && e !== "") {
      fd.append("start_sec", s);
      fd.append("end_sec", e);
    }
    const bx = document.getElementById("bboxX").value;
    const by = document.getElementById("bboxY").value;
    const bw = document.getElementById("bboxW").value;
    const bh = document.getElementById("bboxH").value;
    if (bx !== "" && by !== "" && bw !== "" && bh !== "") {
      fd.append("bbox_x", bx);
      fd.append("bbox_y", by);
      fd.append("bbox_w", bw);
      fd.append("bbox_h", bh);
    }

    const job = await api(`/projects/${state.currentProjectId}/edits`, { method: "POST", body: fd });
    toast(`Started ${state.selectedTier} render (Job #${job.id})`);
    startJobPolling(job.id);
  } catch (err) {
    toast("Edit error: " + err.message);
  } finally {
    btn.disabled = false;
  }
}

/* ---- Live Job Poller & Qwen3-VL Final QA Card ---- */
function renderJobCard(job, elapsedSec = null) {
  const card = document.getElementById("activeJobCard");
  const title = document.getElementById("jobTitleText");
  const badge = document.getElementById("jobStatusBadge");
  const detail = document.getElementById("jobDetailText");
  card.style.display = "block";

  const tLabel = job.tier ? job.tier.replace("_", " ").toUpperCase() : "UPLOAD & VLM PLAN";
  title.textContent = `Job #${job.id} · ${tLabel}`;
  badge.className = `badge badge-${esc(job.status)}`;
  badge.textContent = elapsedSec != null && job.status !== "ready" && job.status !== "failed"
    ? `${job.status} (${elapsedSec}s)`
    : job.status;

  if (job.status === "failed") {
    detail.innerHTML = `<span style="color:var(--rose);">${esc(job.error || "Render failed")}</span>`;
    return;
  }
  if (job.status !== "ready") {
    const hint = job.tier === "tier2_inpaint"
      ? "Running SAM 2 + Wan 2.1 VACE 1.3B diffusion on Heavy Node + RIFE/ESRGAN..."
      : job.tier === "tier3_object"
      ? "Tracking surface + RVM person matting & Depth-Anything-V2 occlusion..."
      : job.tier === "tier1_planar"
      ? "Tracking planar surface with CoTracker3 GPU + perspective warp..."
      : "Generating 720p proxy, storyboard & running Qwen3-VL-8B compliance + planning...";
    detail.textContent = hint;
    return;
  }

  let html = "";
  if (job.driver_used) {
    html += `<div style="margin-bottom:4px;">Driver: <code style="color:var(--cyan);">${esc(job.driver_used)}</code></div>`;
  }
  if (job.qa) {
    const qa = job.qa;
    html += `
      <div style="margin-top:6px;padding-top:6px;border-top:1px solid var(--border);">
        <div style="font-weight:600;color:var(--text-0);">Qwen3-VL Final QA: ${qa.qa_passed ? "PASSED ✓" : "REVIEW"} · Action: <code>${esc(qa.recommended_action)}</code></div>
        <div>Visual Quality: <b>${qa.visual_quality_score}/100</b> &middot; Brand Visibility: <b>${qa.brand_visibility_score}/100</b></div>
        <div style="font-size:11.5px;color:var(--text-2);margin-top:2px;">${esc(qa.temporal_seam_notes || "")}</div>
      </div>
    `;
  } else {
    html += `<div>Completed cleanly.</div>`;
  }
  detail.innerHTML = html;
}

function startJobPolling(jobId) {
  clearInterval(state.pollTimer);
  state.activeJobStartMs = Date.now();
  async function tick() {
    try {
      const job = await api(`/jobs/${jobId}`);
      const elapsed = Math.round((Date.now() - state.activeJobStartMs) / 1000);
      renderJobCard(job, elapsed);
      refreshClusterHealth();
      if (job.status === "ready" || job.status === "failed") {
        clearInterval(state.pollTimer);
        state.projects = await api("/projects");
        await selectProject(state.currentProjectId, job.output_version_id || null);
        renderJobCard(job);
        if (job.status === "ready") toast(`Job #${job.id} ready!`);
      }
    } catch (e) {
      console.warn("Poll error:", e);
    }
  }
  tick();
  state.pollTimer = setInterval(tick, 1600);
}

/* ---- Chat & Approval ---- */
function renderChat() {
  const msgs = state.projectDetail?.messages || [];
  document.getElementById("chatCount").textContent = msgs.length ? `(${msgs.length})` : "";
  const list = document.getElementById("chatList");
  if (!msgs.length) {
    list.innerHTML = `<div style="color:var(--text-2);font-size:12.5px;">No messages yet.</div>`;
    return;
  }
  list.innerHTML = msgs.map((m) => {
    const ts = m.timestamp_ref != null
      ? `<span class="ts-chip" onclick="seekStudio(${m.timestamp_ref})">@ ${m.timestamp_ref.toFixed(1)}s</span>`
      : "";
    return `
      <div class="chat-msg ${esc(m.sender_role)}">
        <div class="chat-hdr">
          <strong style="text-transform:uppercase;">${esc(m.sender_role)}</strong>
          ${ts}
        </div>
        <div>${esc(m.content)}</div>
      </div>
    `;
  }).join("");
  list.scrollTop = list.scrollHeight;
}

/* ---- Creators & Live Social Stats ---- */
async function loadPartners() {
  const q = document.getElementById("partnerSearchInput").value.trim();
  const pf = document.getElementById("partnerPlatformFilter").value;
  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (pf) params.set("platform", pf);
  const items = await api(`/partners?${params.toString()}`);
  const grid = document.getElementById("partnersGrid");
  grid.innerHTML = items.map((item) => {
    const u = item.user;
    const p = item.profile;
    const socials = (item.socials || item.social_accounts || []).map((s) =>
      `<a class="social-pill" href="${esc(s.profile_url || "#")}" target="_blank" rel="noopener" style="text-decoration:none;color:var(--text-0);">
        <strong style="color:var(--cyan);text-transform:capitalize;">${esc(s.platform)}</strong>
        <span>${fmtNum(s.followers)}</span>
        <span style="color:var(--text-2);">(${s.engagement_rate}%)</span>
      </a>`
    ).join("");
    return `
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;">
          <div>
            <div style="font-weight:700;font-size:15.5px;">${esc(u.display_name)}</div>
            <div style="font-size:12px;color:var(--cyan);">${esc(u.handle_or_company)} &middot; ${esc(p.niche)}</div>
          </div>
          <span class="badge badge-approved">${fmtNum(p.total_followers)} Reach</span>
        </div>
        <div style="font-size:12.5px;color:var(--text-2);margin:8px 0;">${esc(u.bio || "")}</div>
        <div class="grid-2" style="margin:10px 0;">
          <div class="stat-mini">
            <div class="stat-mini-k">Avg Engagement</div>
            <div class="stat-mini-v">${p.avg_engagement_rate}%</div>
          </div>
          <div class="stat-mini">
            <div class="stat-mini-k">Rate / Location</div>
            <div class="stat-mini-v" style="font-size:14px;">$${p.rate_per_video_usd ?? p.base_rate_usd ?? 500} &middot; ${esc(p.location || "Global")}</div>
          </div>
        </div>
        <div>${socials}</div>
      </div>
    `;
  }).join("");
}

async function inspectSocialUrl() {
  const url = document.getElementById("socialUrlInput").value.trim();
  if (!url) return;
  const out = document.getElementById("socialPreviewResult");
  out.style.display = "block";
  out.innerHTML = `<span style="color:var(--text-2);">Fetching live telemetry for <code>${esc(url)}</code>...</span>`;
  try {
    const s = await api(`/socials/preview?handle=${encodeURIComponent(url)}`);
    out.innerHTML = `
      <div class="analysis-grid" style="margin-top:4px;">
        <div class="stat-mini">
          <div class="stat-mini-k">Platform &amp; Handle</div>
          <div class="stat-mini-v" style="font-size:14px;text-transform:capitalize;">${esc(s.platform)} &middot; ${esc(s.handle)}</div>
        </div>
        <div class="stat-mini">
          <div class="stat-mini-k">Followers / Subscribers</div>
          <div class="stat-mini-v">${fmtNum(s.followers)}</div>
        </div>
        <div class="stat-mini">
          <div class="stat-mini-k">Avg Views &amp; Engagement</div>
          <div class="stat-mini-v">${fmtNum(s.avg_views)} &middot; ${s.engagement_rate}%</div>
        </div>
        <div class="stat-mini">
          <div class="stat-mini-k">Telemetry Source</div>
          <div class="stat-mini-v" style="font-size:13px;color:var(--emerald);">${esc(s.source || s.stats_source || "live")}</div>
        </div>
      </div>
    `;
  } catch (e) {
    out.innerHTML = `<span style="color:var(--rose);">Error: ${esc(e.message)}</span>`;
  }
}

/* ---- Campaigns & Proposals ---- */
async function loadCampaignsAndProposals() {
  const [camps, props] = await Promise.all([api("/campaigns"), api("/proposals")]);
  const cGrid = document.getElementById("campaignsGrid");
  cGrid.innerHTML = camps.map((item) => {
    const c = item.campaign || item;
    const brand = item.brand || c.brand;
    const canPropose = state.user && state.user.role === "partner";
    return `
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
          <div>
            <div style="font-weight:700;font-size:15px;">${esc(c.title)}</div>
            <div style="font-size:12px;color:var(--cyan);">${esc(brand?.display_name || "Brand")} &middot; ${esc(c.placement_mode)}</div>
          </div>
          <span class="badge badge-in_review">$${fmtNum(c.budget_usd)}</span>
        </div>
        <div style="font-size:12.5px;color:var(--text-2);margin:8px 0;">${esc(c.description || c.brand_guidelines || "")}</div>
        <div style="font-size:12px;color:var(--text-1);">Product: <b>${esc(c.product_name || "Brand Asset")}</b> ${c.product_real_height_cm ? `(${c.product_real_height_cm} cm)` : ""} &middot; Proposals: <b>${item.proposals_count ?? 0}</b></div>
        ${canPropose ? `<button class="btn btn-primary btn-sm" style="margin-top:10px;" onclick="quickApplyCampaign(${c.id})">1-Click Pitch Creator Proposal</button>` : ""}
      </div>
    `;
  }).join("");

  const pGrid = document.getElementById("proposalsGrid");
  pGrid.innerHTML = props.map((item) => {
    const p = item.proposal || item;
    const brand = item.brand || p.brand;
    const partner = item.partner || p.partner;
    const campLabel = item.campaign_title ? esc(item.campaign_title) : `Campaign #${p.campaign_id}`;
    const actionBtn = p.status === "accepted" && p.project_id
      ? `<button class="btn btn-success btn-sm" onclick="jumpToProject(${p.project_id})">Open AI Studio Workspace #${p.project_id}</button>`
      : p.status === "pending"
      ? `<button class="btn btn-primary btn-sm" onclick="acceptProposal(${p.id})">Accept &amp; Launch AI Studio</button>`
      : "";
    return `
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
          <strong>Proposal #${p.id} &middot; ${campLabel}</strong>
          <span class="badge badge-${p.status === "accepted" ? "approved" : p.status === "pending" ? "in_review" : "rejected"}">${esc(p.status)}</span>
        </div>
        <div style="font-size:12.5px;color:var(--text-1);margin:6px 0;">
          ${esc(brand?.display_name || "Brand")} &times; ${esc(partner?.display_name || "Creator")} &middot; <b>$${fmtNum(p.proposed_rate_usd)}</b>
        </div>
        <div style="font-size:12px;color:var(--text-2);margin-bottom:10px;">${esc(p.pitch || p.message || "")}</div>
        ${actionBtn}
      </div>
    `;
  }).join("");
}

window.quickApplyCampaign = async function (campaignId) {
  try {
    await api("/proposals", {
      method: "POST",
      json: {
        campaign_id: campaignId,
        proposed_rate_usd: 1200,
        pitch: "Ready to integrate your product natively into my next 4K studio upload via Seamly.",
      },
    });
    toast("Proposal submitted!");
    loadCampaignsAndProposals();
  } catch (e) {
    toast("Proposal error: " + e.message);
  }
};

window.acceptProposal = async function (proposalId) {
  try {
    const resp = await api(`/proposals/${proposalId}/accept`, { method: "POST" });
    const pid = resp.project?.id || resp.proposal?.project_id || resp.project_id;
    toast(`Deal accepted! Workspace #${pid} created.`);
    await jumpToProject(pid);
  } catch (e) {
    toast("Accept error: " + e.message);
  }
};

window.jumpToProject = async function (projectId) {
  switchView("studio");
  await loadProjects(projectId);
};

/* ---- Analytics ---- */
async function loadAnalytics() {
  const a = await api("/analytics/overview");
  document.getElementById("analyticsKpiGrid").innerHTML = [
    ["Verified Creators", a.total_partners],
    ["Active Brands", a.total_brands],
    ["Combined Social Reach", fmtNum(a.total_creator_reach ?? a.total_social_reach ?? 0)],
    ["Avg Engagement Rate", `${a.avg_partner_engagement_rate ?? a.avg_engagement_rate ?? 0}%`],
    ["Open Campaigns", a.open_campaigns],
    ["AI Video Workspaces", a.total_projects],
    ["Approved Deliverables", a.approved_projects],
  ].map(([k, v]) => `
    <div class="kpi-card">
      <div class="stat-mini-k">${esc(k)}</div>
      <div class="kpi-val">${esc(v)}</div>
    </div>
  `).join("");
}

/* ---- Synced Diff Video Playback ---- */
function initDiffSync() {
  const a = document.getElementById("diffVideoBefore");
  const b = document.getElementById("diffVideoAfter");
  let locking = false;
  a.addEventListener("play", () => { if (b.paused) b.play().catch(() => {}); });
  a.addEventListener("pause", () => { if (!b.paused) b.pause(); });
  a.addEventListener("seeking", () => {
    if (locking) return;
    locking = true;
    b.currentTime = a.currentTime;
    setTimeout(() => (locking = false), 60);
  });
}

/* ---- Wire DOM Events ---- */
document.addEventListener("DOMContentLoaded", async () => {
  document.querySelectorAll(".nav-tab").forEach((t) => {
    t.addEventListener("click", () => switchView(t.dataset.view));
  });

  document.querySelectorAll(".panel-tab").forEach((t) => {
    t.addEventListener("click", () => {
      document.querySelectorAll(".panel-tab").forEach((x) => x.classList.toggle("active", x === t));
      document.getElementById("ptab-edit").style.display = t.dataset.ptab === "edit" ? "block" : "none";
      document.getElementById("ptab-chat").style.display = t.dataset.ptab === "chat" ? "block" : "none";
    });
  });

  document.querySelectorAll(".tier-card").forEach((c) => {
    c.addEventListener("click", () => selectTier(c.dataset.tier));
  });

  document.querySelectorAll("[data-preset-png]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.customFile = null;
      document.getElementById("productFileInput").value = "";
      state.presetAssetUrl = btn.dataset.presetPng;
      state.presetAssetName = btn.dataset.presetName;
      document.getElementById("assetPreviewImg").src = state.presetAssetUrl;
      document.getElementById("assetPreviewName").textContent = `${state.presetAssetName} (Demo Preset)`;
      if (state.presetAssetName.includes("sign")) {
        document.getElementById("editPromptInput").value = "Glowing cyan TechNova neon wall sign mounted on the studio background wall";
      } else {
        document.getElementById("editPromptInput").value = "Pulse Zero Sugar energy drink can standing naturally in the creator studio";
      }
    });
  });

  document.getElementById("productFileInput").addEventListener("change", (ev) => {
    const f = ev.target.files?.[0];
    if (f) {
      state.customFile = f;
      document.getElementById("assetPreviewImg").src = URL.createObjectURL(f);
      document.getElementById("assetPreviewName").textContent = f.name;
    }
  });

  document.getElementById("videoUploadInput").addEventListener("change", async (ev) => {
    const f = ev.target.files?.[0];
    if (f) {
      try {
        await uploadVideoBlob(f, f.name);
      } catch (e) {
        toast("Upload error: " + e.message);
      }
      ev.target.value = "";
    }
  });

  document.getElementById("btnLoadDemoClip").addEventListener("click", async () => {
    const btn = document.getElementById("btnLoadDemoClip");
    btn.disabled = true;
    try {
      const r = await fetch("/storage/demo_assets/creator_1080p_10s.mp4");
      if (!r.ok) throw new Error("Demo clip not found on server");
      const blob = await r.blob();
      await uploadVideoBlob(blob, "creator_1080p_10s.mp4");
    } catch (e) {
      toast("Demo clip error: " + e.message);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("btnTimeFromPlayer").addEventListener("click", () => {
    const v = document.getElementById("studioVideo");
    const t0 = Number((v.currentTime || 0).toFixed(1));
    const dur = v.duration || t0 + 3.0;
    document.getElementById("editStartSec").value = t0;
    document.getElementById("editEndSec").value = Math.min(dur, t0 + 3.0).toFixed(1);
  });

  document.getElementById("btnTimeFromAi").addEventListener("click", () => {
    const vs = state.projectDetail?.versions || [];
    const seg = (getActiveVersion()?.analysis || vs[0]?.analysis)?.segments?.[0];
    if (!seg) return toast("No AI segment yet.");
    document.getElementById("editStartSec").value = seg.start_sec.toFixed(1);
    document.getElementById("editEndSec").value = seg.end_sec.toFixed(1);
  });

  document.getElementById("btnToggleCompare").addEventListener("click", () => {
    state.compareMode = !state.compareMode;
    applyCompareView();
  });

  document.getElementById("btnRunEdit").addEventListener("click", submitEditJob);

  document.getElementById("btnApproveVersion").addEventListener("click", async () => {
    const v = getActiveVersion();
    if (!v) return;
    try {
      await api(`/versions/${v.id}/approve`, { method: "POST", json: { sender_role: "brand" } });
      toast(`Approved v${v.version_num}!`);
      await loadProjects(state.currentProjectId);
    } catch (e) {
      toast(e.message);
    }
  });

  document.getElementById("btnRejectVersion").addEventListener("click", async () => {
    const v = getActiveVersion();
    if (!v) return;
    const reason = prompt("Reason for requesting changes:", "Adjust placement height slightly");
    if (reason === null) return;
    try {
      await api(`/versions/${v.id}/reject`, { method: "POST", json: { sender_role: "brand", reason } });
      toast(`Flagged v${v.version_num} for revision.`);
      await loadProjects(state.currentProjectId);
    } catch (e) {
      toast(e.message);
    }
  });

  document.getElementById("btnSendChat").addEventListener("click", async () => {
    const inp = document.getElementById("chatInput");
    const txt = inp.value.trim();
    if (!txt || !state.currentProjectId) return;
    const attach = document.getElementById("chatAttachTs").checked;
    const v = document.getElementById("studioVideo");
    const ts = attach && v && v.duration ? Number(v.currentTime.toFixed(1)) : null;
    try {
      await api(`/projects/${state.currentProjectId}/messages`, {
        method: "POST",
        json: { sender_role: state.user?.role || "brand", content: txt, timestamp_ref: ts },
      });
      inp.value = "";
      await selectProject(state.currentProjectId);
    } catch (e) {
      toast(e.message);
    }
  });

  /* Modals */
  const mProj = document.getElementById("modalNewProject");
  document.getElementById("btnNewProject").addEventListener("click", () => mProj.classList.add("open"));
  document.getElementById("btnCancelNewProject").addEventListener("click", () => mProj.classList.remove("open"));
  document.getElementById("btnConfirmNewProject").addEventListener("click", async () => {
    const title = document.getElementById("newProjTitle").value.trim() || "Untitled Workspace";
    const brand_guidelines = document.getElementById("newProjGuidelines").value.trim();
    const p = await api("/projects", { method: "POST", json: { title, brand_guidelines } });
    mProj.classList.remove("open");
    await loadProjects(p.id);
    toast(`Created workspace #${p.id}`);
  });

  const mCamp = document.getElementById("modalNewCampaign");
  document.getElementById("btnOpenNewCampaign").addEventListener("click", () => mCamp.classList.add("open"));
  document.getElementById("btnCancelCampaign").addEventListener("click", () => mCamp.classList.remove("open"));
  document.getElementById("btnConfirmCampaign").addEventListener("click", async () => {
    try {
      if (state.user?.role !== "brand") {
        const firstBrand = state.demoAccounts.find((a) => a.role === "brand");
        if (firstBrand) await loginDemo(firstBrand.email, false);
      }
      await api("/campaigns", {
        method: "POST",
        json: {
          title: document.getElementById("campTitle").value.trim(),
          product_name: document.getElementById("campProduct").value.trim(),
          product_real_height_cm: Number(document.getElementById("campHeightCm").value) || 15.0,
          placement_mode: document.getElementById("campPlacementMode").value,
          budget_usd: Number(document.getElementById("campBudget").value) || 3000,
          brand_guidelines: document.getElementById("campGuidelines").value.trim(),
          description: document.getElementById("campGuidelines").value.trim(),
          niche: "Gaming & Tech",
        },
      });
      mCamp.classList.remove("open");
      toast("Published new brand campaign!");
      loadCampaignsAndProposals();
    } catch (e) {
      toast("Campaign error: " + e.message);
    }
  });

  /* Creators & Social Inspector */
  document.getElementById("btnFilterPartners").addEventListener("click", loadPartners);
  document.getElementById("btnInspectSocial").addEventListener("click", inspectSocialUrl);
  document.getElementById("btnLinkSocialToMe").addEventListener("click", async () => {
    const url = document.getElementById("socialUrlInput").value.trim();
    if (!url) return;
    try {
      if (!state.user || state.user.role !== "partner") {
        const firstCreator = state.demoAccounts.find((a) => a.role === "partner");
        if (firstCreator) await loginDemo(firstCreator.email, false);
      }
      await api(`/partners/${state.user.id}/socials/links`, { method: "POST", json: { links: [url] } });
      toast(`Linked ${url} to ${state.user.display_name}!`);
      loadPartners();
    } catch (e) {
      toast("Link error: " + e.message);
    }
  });

  initBboxDrawing();
  initDiffSync();
  selectTier("tier3_object");
  await refreshClusterHealth();
  await initAuth();
  await loadProjects();
  setInterval(refreshClusterHealth, 12000);
});
