const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// ---------- Drive auth ----------
let authState = {};
const DRIVE_ERRORS = {
  access_denied: "Google sign-in was cancelled or this account isn't on the app's test-user list.",
  session_expired: "Sign-in took too long or the session expired. Please try again.",
  sign_in_failed: "Google sign-in failed. Please try again.",
};

async function refreshAuth() {
  const s = (authState = await fetch("/auth/status").then((r) => r.json()));
  if (!s.enabled) { $("#drive-panel").classList.add("hidden"); return s; }
  $("#drive-panel").classList.remove("hidden");
  const msg = $("#auth-msg"), btn = $("#auth-btn");
  const err = new URLSearchParams(location.search).get("drive_error");
  if (s.mode === "web") {
    if (s.connected) {
      msg.innerHTML = `Connected as <b>${esc(s.email)}</b>. Drive links in your sheets will be read with your account (read-only).`;
      btn.textContent = "Disconnect"; btn.disabled = false;
    } else {
      msg.textContent = err ? DRIVE_ERRORS[err] || "Google sign-in failed." :
        "Connect your Google account to read resume links (e.g. Google Form uploads) from your Drive.";
      btn.textContent = "Connect Google Drive"; btn.disabled = false;
    }
    return s;
  }
  // desktop (local, single-user) mode
  if (s.connected) {
    msg.textContent = "Connected. Resumes will be fetched read-only.";
    btn.textContent = "Connected ✓"; btn.disabled = true;
  } else if (s.running) {
    msg.textContent = "Waiting for you to finish Google sign-in in the browser tab…";
    btn.disabled = true;
  } else {
    msg.textContent = s.error ? `Error: ${s.error}` :
      s.credentials_present ? "Not connected yet." : "credentials.json not found in project folder (see README).";
    btn.disabled = false; btn.textContent = "Connect Google Drive";
  }
  return s;
}

$("#auth-btn").onclick = async () => {
  if (authState.mode === "web") {
    if (authState.connected) {
      await fetch("/auth/logout", { method: "POST" });
      history.replaceState(null, "", location.pathname + "#rank");
      return refreshAuth();
    }
    location.href = "/auth/google/start";   // redirect to Google, comes back to /#rank
    return;
  }
  await fetch("/auth/google", { method: "POST" });
  const t = setInterval(async () => {
    const s = await refreshAuth();
    if (!s.running) clearInterval(t);
  }, 1500);
};

// ---------- presets ----------
async function loadPresets() {
  const p = await fetch("/api/presets").then((r) => r.json());
  $("#preset-excel").innerHTML = p.excel.map((n) => `<span class="chip" data-name="${esc(n)}">${esc(n)}</span>`).join("");
  $("#preset-jd").innerHTML = p.jd.map((n) => `<span class="chip" data-name="${esc(n)}">${esc(n)}</span>`).join("");
  $("#preset-excel").onclick = (e) => e.target.classList.contains("chip") && e.target.classList.toggle("on");
  $("#preset-jd").onclick = (e) => {
    if (!e.target.classList.contains("chip")) return;
    const wasOn = e.target.classList.contains("on");
    document.querySelectorAll("#preset-jd .chip").forEach((c) => c.classList.remove("on"));
    if (!wasOn) e.target.classList.add("on");
  };
}

$("#excel").onchange = (e) => { $("#excel-label").textContent = [...e.target.files].map((f) => f.name).join(", ") || "Drop or choose one or more .xlsx files"; };
$("#resumes").onchange = (e) => { const n = e.target.files.length; $("#resumes-label").textContent = n ? `${n} resume file(s) selected` : "Drop or choose PDF / DOCX resumes"; };
$("#jd").onchange = (e) => { $("#jd-label").textContent = e.target.files[0]?.name || "Drop or choose a PDF / DOCX / TXT"; };

// ---------- run ----------
$("#rank-form").onsubmit = async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  fd.append("preset_excel", [...document.querySelectorAll("#preset-excel .chip.on")].map((c) => c.dataset.name).join("|"));
  fd.append("preset_jd", document.querySelector("#preset-jd .chip.on")?.dataset.name || "");
  if (!$("#excel").files.length) fd.delete("excel_files");
  if (!$("#jd").files.length) fd.delete("jd_file");
  if (!$("#resumes").files.length) fd.delete("resume_files");

  const btn = $("#run-btn");
  btn.disabled = true; btn.textContent = "Ranking…";
  $("#progress").classList.remove("hidden");
  $("#logs").textContent = ""; $("#stage").textContent = "Uploading…";

  const res = await fetch("/api/rank", { method: "POST", body: fd });
  const data = await res.json();
  if (!res.ok) {
    $("#stage").textContent = data.detail || "Request failed";
    btn.disabled = false; btn.textContent = "Rank Resumes";
    return;
  }
  poll(data.job_id);
};

function poll(id) {
  const t = setInterval(async () => {
    const j = await fetch(`/api/jobs/${id}`).then((r) => r.json());
    $("#stage").textContent = j.state === "error" ? `Error: ${j.error}` : j.stage;
    $("#count").textContent = j.total ? `${j.done} / ${j.total}` : "";
    $("#bar-fill").style.width = j.total ? `${(100 * j.done) / j.total}%` : (j.state === "done" ? "100%" : "5%");
    $("#logs").textContent = j.logs.join("\n");
    $("#logs").scrollTop = 1e9;
    if (j.state !== "running") {
      clearInterval(t);
      const btn = $("#run-btn"); btn.disabled = false; btn.textContent = "Rank Resumes";
      if (j.state === "done") render(id, j.result);
    }
  }, 1200);
}

// ---------- results ----------
function countUp(el, to) {
  const start = performance.now();
  const step = (now) => {
    const k = Math.min(1, (now - start) / 900);
    el.textContent = Math.round(to * k);
    if (k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

function render(id, r) {
  countUp($("#s-total"), r.stats.total);
  countUp($("#s-fetched"), r.stats.fetched);
  countUp($("#s-scored"), r.stats.scored);
  countUp($("#s-top"), r.stats.top_k);
  $("#download").href = `/api/jobs/${id}/download`;
  $("#cards").innerHTML = r.top.map((c) => `
    <article class="card">
      <div class="rank"><small>Rank</small>${String(c.rank).padStart(2, "0")}</div>
      <div>
        <h3>${esc(c.name)}</h3>
        <div class="meta">${esc(c.branch || "")} · CGPA ${esc(c.cgpa ?? "—")} · ${esc(c.email)} · ${esc(c.phone)}</div>
        <p class="summary">${esc(c.summary)}</p>
        <div class="subscores">
          <span>Skills <b>${c.skills_match}</b></span>
          <span>Projects <b>${c.experience_projects}</b></span>
          <span>Education <b>${c.education_fit}</b></span>
          <span>Semantic <b>${c.embedding_score}</b></span>
        </div>
        <div class="chips">
          ${c.matched_skills.map((s) => `<span class="chip skill on">${esc(s)}</span>`).join("")}
          ${c.missing_skills.map((s) => `<span class="chip skill miss">${esc(s)}</span>`).join("")}
        </div>
        <details>
          <summary>Why this rank</summary>
          <p><b>Strengths:</b> ${esc(c.strengths)}</p>
          <p><b>Concerns:</b> ${esc(c.concerns)}</p>
          <p><a class="resume-link" href="${esc(c.resume_url)}" target="_blank" rel="noopener">Open resume</a></p>
        </details>
      </div>
      <div class="ring" style="--p:${c.final_score}"><div><b>${Math.round(c.final_score)}</b><span>Score</span></div></div>
    </article>`).join("");
  $("#results").classList.remove("hidden");
  $("#results").scrollIntoView({ behavior: "smooth" });
}

async function loadConfig() {
  const c = await fetch("/api/config").then((r) => r.json());
  if (c.demo) {
    $("#sub-local").classList.add("hidden");
    $("#sub-demo").classList.remove("hidden");
    if (c.max_candidates) $("#demo-cap").textContent = ` (up to ${c.max_candidates} per run)`;
  }
}

loadConfig();
refreshAuth();
loadPresets().then(() => {
  // preselect the sample dataset so a first-time visitor can just click "Rank"
  const ex = document.querySelector("#preset-excel .chip[data-name^='Sample']");
  const jd = document.querySelector("#preset-jd .chip[data-name^='Sample']");
  if (ex && jd && !document.querySelector(".chip.on")) { ex.classList.add("on"); jd.classList.add("on"); }
});
