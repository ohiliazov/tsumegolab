const $ = (id) => document.getElementById(id);

async function createProject(form) {
  const res = await fetch("/api/projects", { method: "POST", body: form });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return data.id;
}

async function uploadFiles(files) {
  $("upload-error").textContent = "";
  const ids = [];
  for (const file of files) {
    const form = new FormData();
    form.append("file", file);
    try {
      ids.push(await createProject(form));
    } catch (err) {
      $("upload-error").textContent += `${file.name}: ${err.message}\n`;
    }
  }
  if (ids.length === 1 && !$("upload-error").textContent) location.href = `/p/${ids[0]}`;
  else loadProjects();
}

const drop = $("drop");
$("file").addEventListener("change", (e) => uploadFiles(e.target.files));
drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (e) => {
  e.preventDefault();
  drop.classList.remove("over");
  uploadFiles(e.dataTransfer.files);
});

$("paste-go").addEventListener("click", async () => {
  $("paste-error").textContent = "";
  const form = new FormData();
  form.append("sgf", $("paste").value);
  try {
    location.href = `/p/${await createProject(form)}`;
  } catch (err) {
    $("paste-error").textContent = err.message;
  }
});

$("new-go").addEventListener("click", async () => {
  const form = new FormData();
  form.append("size", $("size").value);
  const id = await createProject(form);
  location.href = `/p/${id}#edit`;
});

async function loadProjects() {
  const list = await (await fetch("/api/projects")).json();
  const root = $("projects");
  root.innerHTML = "";
  if (!list.length) {
    root.innerHTML = '<p class="hint">Nothing yet. Upload an SGF to start.</p>';
    return;
  }
  for (const p of list) {
    const a = document.createElement("a");
    a.className = "project";
    a.href = `/p/${p.id}`;
    const thumb = document.createElement("div");
    thumb.className = "thumb";
    if (p.thumbnail) thumb.style.backgroundImage = `url(${p.thumbnail})`;
    else thumb.textContent = "No render yet";
    const meta = document.createElement("div");
    meta.className = "meta";
    const name = document.createElement("b");
    name.textContent = p.name;
    const date = document.createElement("small");
    date.textContent = new Date(p.updated).toLocaleString();
    meta.append(name, date);
    a.append(thumb, meta);
    root.append(a);
  }
}

fetch("/api/me").then((r) => r.json()).then((me) => { $("signout").hidden = !(me.auth && me.user); });
loadProjects();
