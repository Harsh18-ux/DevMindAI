const state = {
  token: localStorage.getItem("dm_token") || "",
  user: null,
  mode: "login",
  workspaces: [],
  activeWsId: null,
  messages: [],
  recorder: null,
  audioChunks: [],
};

const $ = (id) => document.getElementById(id);

async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  if (opts.json !== undefined) {
    headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(opts.json);
    delete opts.json;
  }
  const resp = await fetch(path, { ...opts, headers });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(data.detail || `Request failed (${resp.status})`);
  return data;
}

function setStatus(text) {
  $("statusPill").textContent = text;
}

function showAuth(show) {
  $("authView").classList.toggle("hidden", !show);
  $("appView").classList.toggle("hidden", show);
}

function renderWorkspaces() {
  const ul = $("workspaceList");
  ul.innerHTML = "";
  for (const ws of state.workspaces) {
    const li = document.createElement("li");
    li.className = `ws-item${ws.id === state.activeWsId ? " active" : ""}`;
    const label = document.createElement("span");
    label.textContent = ws.name;
    li.appendChild(label);

    if (state.workspaces.length > 1) {
      const del = document.createElement("button");
      del.className = "btn-ghost small-btn";
      del.textContent = "×";
      del.title = "Delete workspace";
      del.onclick = async (e) => {
        e.stopPropagation();
        if (!confirm(`Delete workspace "${ws.name}" including all PDFs, indexed excerpts, messages and bookmarks?`)) return;
        try {
          await api(`/workspaces/${ws.id}`, { method: "DELETE" });
          await loadWorkspaces();
        } catch (err) { alert(err.message); }
      };
      li.appendChild(del);
    }
    li.onclick = () => selectWorkspace(ws.id);
    ul.appendChild(li);
  }
}

function renderMessages() {
  const box = $("messages");
  box.innerHTML = "";
  if (!state.messages.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "Start a conversation or tap a prompt template in the sidebar.";
    box.appendChild(empty);
    return;
  }
  for (const m of state.messages) {
    const card = document.createElement("article");
    card.className = `msg ${m.role}`;
    if (m.mode && m.role === "assistant") {
      const tag = document.createElement("div");
      tag.className = "mode-tag";
      tag.textContent = m.mode;
      card.appendChild(tag);
    }
    const text = document.createElement("div");
    if (m.retrieval_error) {
      const warning = document.createElement("p");
      warning.textContent = "Search unavailable. " + m.retrieval_error;
      warning.setAttribute("role", "alert");
      card.appendChild(warning);
    }
    text.textContent = m.content;
    card.appendChild(text);

    if (m.citations && m.citations.length) {
      const row = document.createElement("div");
      row.className = "chip-row";
      for (const c of m.citations) {
        const chip = document.createElement("span");
        chip.className = "chip";
        chip.textContent = c.label;
        row.appendChild(chip);
      }
      card.appendChild(row);
    }

    if (m.role === "assistant") {
      const tools = document.createElement("div");
      tools.className = "msg-tools";
      const listen = document.createElement("button");
      listen.textContent = "🔊 Listen";
      listen.onclick = () => {
        if (!("speechSynthesis" in window)) return;
        window.speechSynthesis.cancel();
        window.speechSynthesis.speak(new SpeechSynthesisUtterance(m.content));
      };
      const save = document.createElement("button");
      save.textContent = "Save";
      save.onclick = async () => {
        await api(`/workspaces/${state.activeWsId}/bookmarks`, {
          method: "POST",
          json: { content: m.content, mode: m.mode || "Assistant", citations: m.citations || [] },
        });
        await loadBookmarks();
        setStatus("Saved");
      };
      tools.append(listen, save);
      card.appendChild(tools);
    }
    box.appendChild(card);
  }
  box.scrollTop = box.scrollHeight;
}

async function loadBookmarks() {
  const id = state.activeWsId;
  if (!id) return;
  const res = await api(`/workspaces/${id}/bookmarks`);
  if (id !== state.activeWsId) return;
  const wrap = $("bookmarkList");
  wrap.innerHTML = "";
  if (!res.bookmarks.length) {
    wrap.innerHTML = '<span class="muted small">None yet.</span>';
    return;
  }
  for (const bm of res.bookmarks) {
    const item = document.createElement("div");
    item.className = "mini-item";
    item.textContent = bm.content.slice(0, 72) + (bm.content.length > 72 ? "…" : "");
    item.title = "Click to remove";
    item.onclick = async () => {
      await api(`/workspaces/${state.activeWsId}/bookmarks/${bm.bookmark_id}`, { method: "DELETE" });
      await loadBookmarks();
    };
    wrap.appendChild(item);
  }
}

async function loadPrompts() {
  const res = await api("/prompts");
  const wrap = $("promptList");
  wrap.innerHTML = "";
  for (const p of res.prompts || []) {
    const btn = document.createElement("button");
    btn.className = "mini-item";
    btn.type = "button";
    btn.textContent = p.title;
    btn.onclick = () => {
      $("chatInput").value = p.prompt;
      $("chatInput").focus();
    };
    wrap.appendChild(btn);
  }
}

async function loadWorkspaceDocs() {
  const id = state.activeWsId;
  if (!id) return;
  const list = $("wsDocuments");
  list.replaceChildren();
  try {
    const stats = await api(`/workspaces/${id}/documents`);
    if (id !== state.activeWsId) return;
    $("wsDocStats").textContent = `${stats.pdf_count} PDFs · ${stats.unindexed_files.length} pending`;
    list.replaceChildren();
    if (stats.error) list.textContent = stats.error;
    for (const doc of stats.documents) {
      const row = document.createElement("div");
      row.className = "mini-item";
      row.style.overflowWrap = "anywhere";
      row.textContent = `${doc.filename} · ${doc.status} `;
      const del = document.createElement("button");
      del.type = "button";
      del.className = "btn-ghost small-btn";
      del.textContent = "Delete";
      del.onclick = async () => {
        if (state.activeWsId !== id || !confirm(`Delete ${doc.filename} and its indexed excerpts?`)) return;
        try {
          await api(`/workspaces/${id}/documents/${encodeURIComponent(doc.filename)}`, {method: "DELETE"});
          if (id === state.activeWsId) await loadWorkspaceDocs();
        } catch (err) { alert(err.message); }
      };
      row.appendChild(del);
      list.appendChild(row);
    }
  } catch (err) {
    if (id !== state.activeWsId) return;
    $("wsDocStats").textContent = "Unavailable";
    list.textContent = err.message;
  }
}

async function selectWorkspace(id) {
  state.activeWsId = id;
  state.messages = [];
  renderMessages();
  $("bookmarkList").replaceChildren();
  $("wsDocuments").replaceChildren();
  $("wsDocStats").textContent = "Loading…";
  const ws = state.workspaces.find((w) => w.id === id);
  if (ws) {
    $("wsTitle").textContent = ws.name;
    $("wsDesc").textContent = ws.description || "";
  }
  renderWorkspaces();
  const res = await api(`/workspaces/${id}/messages`);
  if (id !== state.activeWsId) return;
  state.messages = res.messages || [];
  renderMessages();
  await Promise.all([loadBookmarks(), loadWorkspaceDocs()]);
}

async function loadWorkspaces() {
  const res = await api("/workspaces");
  state.workspaces = res.workspaces || [];
  if (!state.workspaces.length) {
    const created = await api("/workspaces", { method: "POST", json: { name: "Default Workspace" } });
    state.workspaces = [created.workspace];
  }
  const keep = state.workspaces.some((w) => w.id === state.activeWsId);
  await selectWorkspace(keep ? state.activeWsId : state.workspaces[0].id);
}

async function bootSession() {
  if (!state.token) return showAuth(true);
  try {
    const me = await api("/auth/me");
    state.user = me.user;
    $("userDisplay").textContent = me.user.display_name;
    $("userHandle").textContent = `@${me.user.username}`;
    showAuth(false);
    await Promise.all([loadWorkspaces(), loadPrompts()]);
  } catch {
    state.token = "";
    localStorage.removeItem("dm_token");
    showAuth(true);
  }
}

// Auth UI handlers
$("loginTab").onclick = () => {
  state.mode = "login";
  $("loginTab").classList.add("active");
  $("registerTab").classList.remove("active");
  $("displayNameWrap").classList.add("hidden");
  $("authSubmit").textContent = "Sign in";
};
$("registerTab").onclick = () => {
  state.mode = "register";
  $("registerTab").classList.add("active");
  $("loginTab").classList.remove("active");
  $("displayNameWrap").classList.remove("hidden");
  $("authSubmit").textContent = "Create account";
};
$("authForm").onsubmit = async (e) => {
  e.preventDefault();
  $("authError").classList.add("hidden");
  try {
    const path = state.mode === "register" ? "/auth/register" : "/auth/login";
    const json = { username: $("authUsername").value, password: $("authPassword").value };
    if (state.mode === "register") json.display_name = $("authDisplayName").value;
    const res = await api(path, { method: "POST", json });
    state.token = res.token;
    localStorage.setItem("dm_token", res.token);
    await bootSession();
  } catch (err) {
    $("authError").textContent = err.message;
    $("authError").classList.remove("hidden");
  }
};
$("logoutBtn").onclick = async () => {
  await api("/auth/logout", { method: "POST" }).catch(() => {});
  state.token = "";
  localStorage.removeItem("dm_token");
  showAuth(true);
};
$("newWsBtn").onclick = async () => {
  const name = prompt("New workspace name:");
  if (!name || !name.trim()) return;
  const res = await api("/workspaces", { method: "POST", json: { name: name.trim() } });
  await loadWorkspaces();
  await selectWorkspace(res.workspace.id);
};
$("clearChatBtn").onclick = async () => {
  if (!state.activeWsId || !confirm("Clear all messages in this workspace?")) return;
  await api(`/workspaces/${state.activeWsId}/messages`, { method: "DELETE" });
  state.messages = [];
  renderMessages();
};
$("wsPdfInput").onchange = async (e) => {
  const file = e.target.files && e.target.files[0];
  if (!file || !state.activeWsId) return;
  const form = new FormData();
  form.append("file", file);
  setStatus("Uploading PDF…");
  try {
    const res = await api(`/workspaces/${state.activeWsId}/upload`, { method: "POST", body: form });
    setStatus(res.status === "duplicate" ? "Duplicate skipped" : "Saved · indexing required");
    await loadWorkspaceDocs();
  } catch (err) {
    setStatus("Upload error");
    alert(err.message);
  }
  e.target.value = "";
};
async function indexWorkspace(reset) {
  if (!state.activeWsId) return;
  if (reset && !confirm("Re-embed every PDF in this workspace? This uses Gemini quota.")) return;
  setStatus("Indexing…");
  try {
    const res = await api(`/workspaces/${state.activeWsId}/index?reset=${reset}`, { method: "POST" });
    setStatus(res.warning || res.message);
    await loadWorkspaceDocs();
  } catch (err) {
    setStatus("Index error");
    alert(err.message);
  }
}
$("wsIndexBtn").onclick = () => indexWorkspace(false);
$("wsRebuildBtn").onclick = () => indexWorkspace(true);
$("exportBtn").onclick = () => {
  const blob = new Blob([JSON.stringify(state.messages, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `devmind_ws_${state.activeWsId}.json`;
  a.click();
  URL.revokeObjectURL(url);
};

// Chat + Voice input
$("chatForm").onsubmit = async (e) => {
  e.preventDefault();
  const query = $("chatInput").value.trim();
  const id = state.activeWsId;
  if (!query || !id || $("sendBtn").disabled) return;
  $("sendBtn").disabled = true;
  $("clearChatBtn").disabled = true;
  $("chatInput").value = "";
  state.messages.push({ role: "user", content: query });
  renderMessages();
  setStatus("Thinking…");
  try {
    const res = await api(`/workspaces/${id}/ask`, { method: "POST", json: { query } });
    if (id !== state.activeWsId) return;
    state.messages.push({ role: "assistant", mode: res.mode, content: res.answer, citations: res.citations || [], retrieval_error: res.retrieval_error });
    setStatus(res.mode);
  } catch (err) {
    if (id !== state.activeWsId) return;
    state.messages.push({ role: "assistant", mode: "Error", content: err.message });
    setStatus("Error");
  } finally {
    $("sendBtn").disabled = false;
    $("clearChatBtn").disabled = false;
  }
  renderMessages();
};

$("micBtn").onclick = async () => {
  if (state.recorder && state.recorder.state === "recording") {
    state.recorder.stop();
    $("micBtn").classList.remove("recording");
    return;
  }
  if (!navigator.mediaDevices || !window.MediaRecorder) {
    alert("Voice recording is not supported in this browser.");
    return;
  }
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  state.audioChunks = [];
  state.recorder = new MediaRecorder(stream);
  state.recorder.ondataavailable = (ev) => state.audioChunks.push(ev.data);
  state.recorder.onstop = async () => {
    stream.getTracks().forEach((t) => t.stop());
    const blob = new Blob(state.audioChunks, { type: "audio/webm" });
    const form = new FormData();
    form.append("file", blob, "voice.webm");
    setStatus("Transcribing…");
    try {
      const tx = await api("/transcribe", { method: "POST", body: form });
      $("chatInput").value = tx.text;
      $("chatInput").focus();
      setStatus("Transcribed");
    } catch (err) {
      setStatus("Voice error");
      alert(err.message);
    }
  };
  state.recorder.start();
  $("micBtn").classList.add("recording");
  setStatus("Recording…");
};

bootSession();
