const $ = (id) => document.getElementById(id);
const projectId = location.pathname.split("/")[2];
const state = { kind: "tsumego", fmt: "portrait", crop: "auto", lines: [], choices: {}, summary: null };

function toast(text) {
  const t = $("toast");
  t.textContent = text;
  t.classList.add("show");
  setTimeout(() => t.classList.remove("show"), 1800);
}

// ---------------------------------------------------------------- tabs

function showTab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll("[data-panel]").forEach((p) => (p.hidden = p.dataset.panel !== name));
  if (name === "edit" && !$("editor").src) $("editor").src = `/p/${projectId}/editor`;
}
document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));

// ---------------------------------------------------------------- segmented controls

function bindSeg(id, key) {
  const seg = $(id);
  seg.querySelectorAll("button").forEach((b) =>
    b.addEventListener("click", () => {
      state[key] = b.dataset.v;
      syncSeg(id, key);
      refresh();
    }),
  );
}
function syncSeg(id, key) {
  $(id).querySelectorAll("button").forEach((b) => b.classList.toggle("active", b.dataset.v === state[key]));
}
bindSeg("kind", "kind");
bindSeg("fmt", "fmt");
bindSeg("crop", "crop");

for (const [input, out, unit] of [["move-seconds", "move-seconds-out", "s"], ["mps", "mps-out", "/s"]]) {
  const update = () => { $(out).textContent = $(input).value + unit; replayLength(); };
  $(input).addEventListener("input", update);
  update();
}
["numbers", "comments-t", "include-wrong", "comments-r"].forEach((id) => $(id).addEventListener("change", refresh));
$("move-seconds").addEventListener("change", refresh);
$("mps").addEventListener("change", refresh);
let titleTimer;
$("title").addEventListener("input", () => { clearTimeout(titleTimer); titleTimer = setTimeout(refresh, 400); });

function replayLength() {
  if (!state.summary) return;
  const secs = state.summary.moves / parseFloat($("mps").value) + 4.5;
  $("replay-length").textContent = `${state.summary.moves} moves ≈ ${Math.round(secs)} s of video`;
}

// ---------------------------------------------------------------- lines

function defaultChoices(lines) {
  const choices = {};
  let solution = false, wrong = 0;
  for (const line of lines) {
    if (line.verdict === "correct" && !solution) { choices[line.index] = "solution"; solution = true; }
    else if (line.verdict === "wrong" && wrong < 6) { choices[line.index] = "wrong"; wrong++; }
    else choices[line.index] = "skip";
  }
  return choices;
}

function renderLines() {
  const root = $("lines");
  root.innerHTML = "";
  if (!state.lines.length) {
    root.innerHTML = '<div class="hint">No variations in this SGF. You will get a thumbnail only. Add the solution in the editor.</div>';
    return;
  }
  for (const line of state.lines) {
    const choice = state.choices[line.index];
    const el = document.createElement("div");
    el.className = `line ${choice === "solution" ? "correct" : choice}`;
    const head = document.createElement("div");
    head.className = "head";
    const sel = document.createElement("select");
    for (const [v, label] of [["solution", "Solution"], ["wrong", "Wrong answer"], ["skip", "Skip"]]) {
      const o = new Option(label, v);
      o.selected = v === choice;
      sel.append(o);
    }
    sel.addEventListener("change", () => { state.choices[line.index] = sel.value; renderLines(); });
    const info = document.createElement("span");
    info.className = "hint";
    info.style.margin = 0;
    info.textContent = `${line.moves} moves · SGF says ${line.verdict}${line.explicit ? "" : " (guessed)"}`;
    head.append(sel, info);
    const moves = document.createElement("div");
    moves.className = "moves";
    moves.textContent = line.label;
    el.append(head, moves);
    if (line.comment) {
      const c = document.createElement("div");
      c.className = "comment";
      c.textContent = `“${line.comment}”`;
      el.append(c);
    }
    root.append(el);
  }
}

// ---------------------------------------------------------------- options / preview

function options() {
  const pick = (v) => state.lines.filter((l) => state.choices[l.index] === v).map((l) => l.index);
  const opts = {
    kind: state.kind,
    fmt: state.fmt,
    title: $("title").value || null,
    number_moves: $("numbers").checked,
    move_seconds: parseFloat($("move-seconds").value),
    include_wrong: $("include-wrong").checked,
    solution_lines: pick("solution"),
    wrong_lines: pick("wrong"),
    moves_per_second: parseFloat($("mps").value),
    show_comments: state.kind === "tsumego" ? $("comments-t").checked : $("comments-r").checked,
  };
  if (state.crop === "full" && state.summary) {
    const [w, h] = state.summary.size;
    opts.region = { x0: 0, y0: 0, x1: w - 1, y1: h - 1 };
  }
  return opts;
}

let previewSeq = 0;
async function refresh() {
  document.querySelectorAll("[data-only]").forEach((el) => (el.hidden = el.dataset.only !== state.kind));
  const seq = ++previewSeq;
  const res = await fetch(`/api/projects/${projectId}/preview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(options()),
  });
  if (seq !== previewSeq || !res.ok) return;
  const url = URL.createObjectURL(await res.blob());
  const img = $("preview");
  if (img.src.startsWith("blob:")) URL.revokeObjectURL(img.src);
  img.src = url;
}

// ---------------------------------------------------------------- load / save

async function load() {
  const res = await fetch(`/api/projects/${projectId}`);
  if (!res.ok) {
    document.querySelector("main").innerHTML = `<p class="error">${(await res.json()).detail}</p>`;
    return;
  }
  const p = await res.json();
  document.title = `${p.name} · tsumegolab`;
  $("name").value = p.name;
  $("sgf").value = p.sgf;
  $("download-sgf").href = URL.createObjectURL(new Blob([p.sgf], { type: "application/x-go-sgf" }));
  $("download-sgf").download = `${p.name}.sgf`;
  applySummary(p.summary, true);
  if (Object.keys(p.outputs).length) showResults(p.outputs, p.caption);
}

const KINDS = [
  ["best", "!!", "#1880ff", "Best"],
  ["good", "!", "#28be50", "Good"],
  ["bad", "?", "#ffa800", "Bad", "#3c2400"],
  ["very_bad", "??", "#f02828", "Mistake"],
];

function renderKinds(counts) {
  const root = $("kinds");
  root.innerHTML = "";
  for (const [key, glyph, color, label, ink = "#fff"] of KINDS) {
    const n = counts[key] || 0;
    const el = document.createElement("span");
    el.className = `kind${n ? "" : " zero"}`;
    el.innerHTML = `<i style="background:${color};color:${ink}">${glyph}</i>${label} · ${n}`;
    root.append(el);
  }
}

function applySummary(summary, first) {
  state.summary = summary;
  if (first) state.kind = summary.kind;
  state.lines = summary.lines;
  state.choices = defaultChoices(summary.lines);
  const info = summary.info;
  const players = info.PB || info.PW ? `${info.PB || "?"} vs ${info.PW || "?"}` : "";
  $("kind-hint").textContent = `${summary.size.join("×")} · ${summary.moves} moves in main line · ${summary.setup_stones} setup stones${players ? " · " + players : ""}`;
  if (first && summary.kind === "replay") state.fmt = "reel";
  syncSeg("kind", "kind");
  syncSeg("fmt", "fmt");
  syncSeg("crop", "crop");
  renderLines();
  renderKinds(summary.move_kinds || {});
  replayLength();
  refresh();
}

async function saveSgf(sgf) {
  const res = await fetch(`/api/projects/${projectId}/sgf`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sgf }),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || res.statusText);
  $("sgf").value = sgf;
  $("download-sgf").href = URL.createObjectURL(new Blob([sgf], { type: "application/x-go-sgf" }));
  applySummary(data.summary, false);
}

$("save-sgf").addEventListener("click", async () => {
  $("sgf-error").textContent = "";
  try {
    await saveSgf($("sgf").value);
    $("editor").removeAttribute("src");
    toast("SGF saved");
  } catch (err) {
    $("sgf-error").textContent = err.message;
  }
});

window.addEventListener("message", async (e) => {
  if (e.origin !== location.origin || e.data?.type !== "tsumegolab:sgf") return;
  try {
    await saveSgf(e.data.sgf);
    toast("Saved from editor");
  } catch (err) {
    toast(`Could not save: ${err.message}`);
  }
});

$("name").addEventListener("change", async () => {
  await fetch(`/api/projects/${projectId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: $("name").value }),
  });
  toast("Renamed");
});

// ---------------------------------------------------------------- render

const LABELS = {
  thumbnail: "Thumbnail (cover)",
  solution: "Solution video",
  wrong: "Wrong answers video",
  replay: "Replay video",
};

function showResults(files, caption, seconds) {
  const fileFor = (role) => files[role] || files[`${role}.${role === "thumbnail" ? "png" : "mp4"}`];
  const root = $("assets");
  root.innerHTML = "";
  for (const role of ["thumbnail", "solution", "wrong", "replay"]) {
    const url = fileFor(role);
    if (!url) continue;
    const card = document.createElement("div");
    card.className = "asset";
    const ext = role === "thumbnail" ? "png" : "mp4";
    card.innerHTML = `<div class="head"><b>${LABELS[role]}</b><a href="${url}" download="${$("name").value}-${role}.${ext}">Download</a></div>`;
    const media = document.createElement(role === "thumbnail" ? "img" : "video");
    media.src = url;
    if (role !== "thumbnail") Object.assign(media, { controls: true, loop: true, muted: true, playsInline: true });
    card.append(media);
    root.append(card);
  }
  $("caption").value = caption || "";
  $("render-time").textContent = seconds ? `rendered in ${seconds}s` : "";
  $("results").hidden = false;
}

$("render").addEventListener("click", async () => {
  const btn = $("render");
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span> Rendering…';
  $("render-error").textContent = "";
  try {
    const res = await fetch(`/api/projects/${projectId}/render`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(options()),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail));
    showResults(data.files, data.caption, data.seconds);
    loadPublish();
    $("results").scrollIntoView({ behavior: "smooth" });
  } catch (err) {
    $("render-error").textContent = err.message;
  } finally {
    btn.disabled = false;
    btn.textContent = "Generate post";
  }
});

$("copy-caption").addEventListener("click", async () => {
  await navigator.clipboard.writeText($("caption").value);
  toast("Caption copied");
});

// ---------------------------------------------------------------- publish to Instagram

const ig = { status: null, publish: null, timer: null, connectError: "" };

function igText(id, text) { $(id).textContent = text || ""; }

function renderPublish() {
  const s = ig.status, p = ig.publish;
  if (!s || !p) return;
  const running = p.status === "running";
  $("ig-connect").hidden = !s.configured || s.connected;
  $("ig-connect").href = `/auth/instagram?next=${encodeURIComponent(location.pathname)}`;
  $("ig-publish").hidden = !s.connected;
  $("ig-publish").disabled = running || !!p.plan_error;
  if (!s.configured) igText("ig-account", "Not set up: see Publishing in the README");
  else if (s.connected) {
    const days = Math.round((s.account.expires_at * 1000 - Date.now()) / 86400000);
    $("ig-account").innerHTML = "";
    const who = document.createElement("span");
    who.textContent = `@${s.account.username} · token valid ${days} more days · `;
    const off = document.createElement("a");
    off.href = "#";
    off.textContent = "Disconnect";
    off.addEventListener("click", async (e) => {
      e.preventDefault();
      if (!confirm(`Disconnect @${s.account.username}?`)) return;
      await fetch("/api/instagram/disconnect", { method: "POST" });
      loadPublish();
    });
    $("ig-account").append(who, off);
  } else igText("ig-account", "Not connected");
  igText("ig-plan", p.plan_error || p.plan);
  $("ig-plan").classList.toggle("error", !!p.plan_error);
  igText("ig-quota", s.quota && s.quota.total ? `${s.quota.usage} of ${s.quota.total} posts used in the last 24 h` : "");
  const status = $("ig-status");
  status.innerHTML = "";
  if (running) {
    status.innerHTML = '<span class="spinner"></span>';
    status.append(`Publishing: ${p.stage}… Videos can take a few minutes.`);
  } else if (p.status === "published") {
    status.append(`Published ${new Date(p.finished).toLocaleString()} `);
    if (p.permalink) {
      const a = document.createElement("a");
      a.href = p.permalink;
      a.target = "_blank";
      a.rel = "noopener";
      a.textContent = "View on Instagram ↗";
      status.append(a);
    }
  } else if (p.previous?.permalink) {
    const a = document.createElement("a");
    a.href = p.previous.permalink;
    a.target = "_blank";
    a.textContent = "last post ↗";
    status.append("Published before: ", a);
  }
  igText("ig-error", p.status === "error" ? p.error : s.error || ig.connectError);
}

async function loadPublish() {
  clearTimeout(ig.timer);
  if (!$("publish")) return;
  const [s, p] = await Promise.all([
    fetch("/api/instagram").then((r) => r.json()),
    fetch(`/api/projects/${projectId}/publish`).then((r) => r.json()),
  ]);
  ig.status = s;
  ig.publish = p;
  renderPublish();
  if (p.status === "running") ig.timer = setTimeout(pollPublish, 3000);
}

async function pollPublish() {
  const p = await fetch(`/api/projects/${projectId}/publish`).then((r) => r.json());
  ig.publish = p;
  renderPublish();
  if (p.status === "running") ig.timer = setTimeout(pollPublish, 3000);
  else if (p.status === "published") { toast("Published to Instagram"); loadPublish(); }
}

$("ig-publish").addEventListener("click", async () => {
  const p = ig.publish;
  const again = p.status === "published" || p.previous?.permalink ? "\n\nThis project was published before; this makes a second post." : "";
  if (!confirm(`Post to @${ig.status.account.username} now?\n\n${p.plan}${again}`)) return;
  $("ig-error").textContent = "";
  const res = await fetch(`/api/projects/${projectId}/publish`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ caption: $("caption").value }),
  });
  const data = await res.json();
  if (!res.ok) { $("ig-error").textContent = data.detail; return; }
  ig.publish = data;
  renderPublish();
  ig.timer = setTimeout(pollPublish, 3000);
});

const params = new URLSearchParams(location.search);
if (params.get("instagram_error")) {
  ig.connectError = `Could not connect Instagram: ${params.get("instagram_error")}`;
  history.replaceState(null, "", location.pathname + location.hash);
}
fetch("/api/me").then((r) => r.json()).then((me) => { $("signout").hidden = !(me.auth && me.user); });

if (location.hash === "#edit") showTab("edit");
load().then(loadPublish);
