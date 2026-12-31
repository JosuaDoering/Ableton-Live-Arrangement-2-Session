(() => {
  "use strict";

  const state = {
    path: null,
    preview: null,
    report: null,
    busy: false,
    addNext: true,
    error: null,
  };

  const $ = (id) => document.getElementById(id);
  const numberFmt = new Intl.NumberFormat("en-US");

  function apiAvailable() {
    return !!(window.pywebview && window.pywebview.api);
  }

  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (char) => {
      const map = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
      return map[char];
    });
  }

  function fmt(value) {
    const number = Number(value);
    return Number.isFinite(number) ? numberFmt.format(number) : String(value ?? "");
  }

  function plural(count, one, many) {
    return Number(count) === 1 ? one : many;
  }

  function checkBridge() {
    const warning = $("bridge-warning");
    warning.classList.toggle("hidden", apiAvailable());
  }

  function toast(message, kind = "info") {
    const node = document.createElement("div");
    node.className = `toast ${kind}`;
    node.textContent = message;
    $("toast-stack").appendChild(node);
    window.setTimeout(() => node.remove(), 5200);
  }

  function renderRecents(recents) {
    if (!recents || !recents.length) {
      $("recent-row").innerHTML = "";
      return;
    }
    $("recent-row").innerHTML = `
      <div class="recent-dropdown">
        <button type="button" class="recent-trigger" aria-haspopup="listbox" aria-expanded="false">
          <span>Recent…</span><span class="recent-arrow" aria-hidden="true"></span>
        </button>
        <div class="recent-menu" role="listbox" hidden>
          ${recents
            .map(
              (item) =>
                `<button type="button" class="recent-option" data-recent-path="${esc(item.path)}">${esc(item.name || item.path)}</button>`
            )
            .join("")}
        </div>
      </div>`;
  }

  function renderSetSlot() {
    const slot = $("set-slot");
    if (!state.preview) {
      slot.innerHTML = `<div class="slot empty"><div class="slot-body">
        <div class="empty-label">No set selected</div>
      </div></div>`;
      return;
    }
    const p = state.preview;
    slot.innerHTML = `<div class="slot filled">
      <div class="slot-main">
        <div class="slot-body">
          <div class="slot-title-row">
            <span class="file-name">${esc(p.name)}</span>
          </div>
          <div class="slot-meta">
            <span class="meta-item">${esc(p.project.live_version)}</span>
            <span class="meta-item">${esc(p.project.time_signature)}</span>
            <span class="meta-item">${p.project.bpm ? `${fmt(p.project.bpm)} BPM` : "BPM unknown"}</span>
            <span class="meta-item">${fmt(p.project.locator_count)} ${plural(p.project.locator_count, "locator", "locators")}</span>
          </div>
        </div>
      </div>
    </div>`;
  }

  function renderPreview() {
    const card = $("preview-card");
    if (!state.preview) {
      card.classList.add("hidden");
      return;
    }
    const p = state.preview;
    card.classList.remove("hidden");
    $("preview-sub").textContent =
      `Project ${p.project.time_signature} · ${fmt(p.scenes.length)} scenes · ` +
      `${fmt(p.summary.clips_copied)} clips · ${fmt(p.summary.tracks)} tracks`;

    $("preview-stats").innerHTML = `
      <div class="stat accent"><strong>${fmt(p.summary.scenes_created)}</strong><span>Scenes</span></div>
      <div class="stat"><strong>${fmt(p.summary.clips_copied)}</strong><span>Clips copied</span></div>
      <div class="stat"><strong>${fmt(p.summary.warped_tracks)}</strong><span>Audio tracks warped</span></div>
      <div class="stat"><strong>${fmt(p.summary.ltc_tracks)}</strong><span>LTC tracks untouched</span></div>`;

    const rows = p.scenes
      .map(
        (scene) => `<tr>
          <td class="scene-index">${scene.index + 1}</td>
          <td class="scene-name">${esc(scene.name)}</td>
          <td>${scene.start_beat}<span class="scene-dim">–</span>${scene.end_beat}</td>
          <td>${fmt(scene.clips)}</td>
        </tr>`
      )
      .join("");
    $("scene-table-wrap").innerHTML = `<div class="prep-section">
      <h3>Scenes <span>named from locators, white, project time signature</span></h3>
      <div class="table-scroll"><table class="prep-table">
        <thead><tr><th>#</th><th>Scene name</th><th>Beats</th><th>Clips</th></tr></thead>
        <tbody>${rows}</tbody>
      </table></div>
    </div>`;

    const trackRows = p.tracks
      .map(
        (track) => `<tr>
          <td><span class="track-type">${track.kind === "AudioTrack" ? "Audio" : "MIDI"}</span></td>
          <td class="track-name">${esc(track.name)}</td>
          <td><span class="pill pill-warp">${esc(track.warp_mode)}</span></td>
          <td>${fmt(track.clips_copied)}</td>
        </tr>`
      )
      .join("");
    $("track-table-wrap").innerHTML = `<div class="prep-section">
      <h3>Tracks &amp; Warp Rules <span>by track name</span></h3>
      <div class="table-scroll"><table class="prep-table">
        <thead><tr><th>Type</th><th>Track</th><th>Warp</th><th>Clips</th></tr></thead>
        <tbody>${trackRows}</tbody>
      </table></div>
    </div>`;

    const warnings = $("preview-warnings");
    if (p.warnings && p.warnings.length) {
      warnings.classList.remove("hidden");
      warnings.innerHTML = p.warnings
        .map((warning) => `<div class="warning-item">${esc(warning)}</div>`)
        .join("");
    } else {
      warnings.classList.add("hidden");
      warnings.innerHTML = "";
    }
  }

  function renderAction() {
    const p = state.preview;
    $("sum-scenes").textContent = p ? fmt(p.summary.scenes_created) : "0";
    $("sum-clips").textContent = p ? fmt(p.summary.clips_copied) : "0";
    $("sum-warped").textContent = p ? fmt(p.summary.warped_tracks) : "0";
    $("sum-tracks").textContent = p ? fmt(p.summary.tracks) : "–";
    $("scene-count").textContent = `${p ? fmt(p.scenes.length) : 0} ${plural(p ? p.scenes.length : 0, "scene", "scenes")}`;
    $("prepare-btn").disabled = !p || state.busy;
    $("add-next").disabled = state.busy;
    $("prepare-btn").querySelector(".btn-label").textContent = state.busy
      ? "Building Session View…"
      : "Build Session View";
    $("choose-set").disabled = state.busy;
    const error = $("action-error");
    if (state.error) {
      error.classList.remove("hidden");
      error.textContent = state.error;
    } else {
      error.classList.add("hidden");
      error.textContent = "";
    }
  }

  function renderResult() {
    const card = $("result-card");
    const report = state.report;
    if (!report) {
      card.classList.add("hidden");
      return;
    }
    card.classList.remove("hidden");
    const s = report.summary;
    card.innerHTML = `<div class="result-head">
      <div class="result-icon" aria-hidden="true">✓</div>
      <div class="result-head-text">
        <div class="eyebrow">${report.written ? "Saved" : "Preview"}</div>
        <h2>${esc(report.name)}</h2>
      </div>
      <button class="icon-btn result-close" type="button" data-result-action="close" title="Close" aria-label="Close">×</button>
    </div>
    <p class="result-sub">Session View rebuilt from ${fmt(report.project.locator_count)} locators${report.summary.next_track_enabled ? ` · NEXT track with ${fmt(report.summary.next_clips)} empty clips` : ""}. Reopen the set in Ableton Live to review it.</p>
    <div class="stat-grid">
      <div class="stat accent"><strong>${fmt(s.scenes_created)}</strong><span>Scenes</span></div>
      <div class="stat"><strong>${fmt(s.clips_copied)}</strong><span>Clips copied</span></div>
      <div class="stat"><strong>${fmt(s.audio_clips_warped ?? 0)}</strong><span>Audio clips warped</span></div>
      <div class="stat"><strong>${fmt(s.ltc_tracks)}</strong><span>LTC tracks untouched</span></div>
    </div>
    ${report.backup_path ? `<div class="backup-box">
      <div class="backup-text"><div class="backup-label">Original backup</div><div class="backup-path">${esc(report.backup_path)}</div></div>
      <button class="btn small" type="button" data-result-action="reveal" data-path="${esc(report.backup_path)}">Reveal</button>
    </div>` : ""}
    <div class="action-buttons">
      <button class="btn primary" type="button" data-result-action="open" data-path="${esc(report.path)}">Open set info</button>
    </div>`;
  }

  function render() {
    renderSetSlot();
    renderPreview();
    renderAction();
    renderResult();
  }

  async function loadPreview(path) {
    state.busy = true;
    state.error = null;
    state.report = null;
    render();
    try {
      const response = await window.pywebview.api.load_set(path);
      if (!response || !response.ok) {
        state.preview = null;
        state.path = null;
        state.error = response?.error || "The set could not be read.";
      } else {
        state.preview = response.preview;
        state.path = response.preview.path;
        toast(`Loaded ${response.preview.name}`, "success");
      }
    } catch (error) {
      state.preview = null;
      state.path = null;
      state.error = String(error);
    } finally {
      state.busy = false;
      render();
    }
  }

  async function chooseSet() {
    state.busy = true;
    state.error = null;
    render();
    try {
      const response = await window.pywebview.api.choose_set();
      if (response && response.ok && !response.cancelled) {
        state.preview = response.preview;
        state.path = response.preview.path;
        state.report = null;
        await syncRecents();
      } else if (response && !response.ok) {
        state.error = response.error || "The set could not be read.";
      }
    } catch (error) {
      state.error = String(error);
    } finally {
      state.busy = false;
      render();
    }
  }

  async function prepare() {
    if (!state.path || state.busy) return;
    state.busy = true;
    state.error = null;
    render();
    try {
      const response = await window.pywebview.api.prepare(state.path, state.addNext);
      if (!response || !response.ok) {
        state.error = response?.error || "The set could not be prepared.";
      } else {
        state.report = response.report;
        toast("Session View built and saved.", "success");
      }
    } catch (error) {
      state.error = String(error);
    } finally {
      state.busy = false;
      render();
    }
  }

  async function syncRecents() {
    if (!apiAvailable() || typeof window.pywebview.api.get_recents !== "function") return;
    try {
      const response = await window.pywebview.api.get_recents();
      if (response && response.ok) renderRecents(response.recents);
    } catch (error) {
      // Recents are a convenience only.
    }
  }

  $("choose-set").addEventListener("click", chooseSet);
  $("prepare-btn").addEventListener("click", prepare);
  $("add-next").addEventListener("change", (event) => {
    state.addNext = event.target.checked;
  });

  $("recent-row").addEventListener("click", (event) => {
    const trigger = event.target.closest(".recent-trigger");
    if (trigger) {
      const menu = trigger.closest(".recent-dropdown").querySelector(".recent-menu");
      const willOpen = menu.hidden;
      document.querySelectorAll(".recent-menu").forEach((m) => (m.hidden = true));
      document.querySelectorAll(".recent-trigger").forEach((t) => t.setAttribute("aria-expanded", "false"));
      menu.hidden = !willOpen;
      trigger.setAttribute("aria-expanded", String(willOpen));
      return;
    }
    const option = event.target.closest(".recent-option");
    if (option) {
      loadPreview(option.dataset.recentPath);
    }
  });

  document.addEventListener("click", (event) => {
    if (!event.target.closest(".recent-dropdown")) {
      document.querySelectorAll(".recent-menu").forEach((m) => (m.hidden = true));
      document.querySelectorAll(".recent-trigger").forEach((t) => t.setAttribute("aria-expanded", "false"));
    }
  });

  $("result-card").addEventListener("click", async (event) => {
    const button = event.target.closest("button[data-result-action]");
    if (!button) return;
    const action = button.dataset.resultAction;
    if (action === "close") {
      state.report = null;
      render();
    } else if (action === "reveal") {
      await window.pywebview.api.reveal(button.dataset.path);
    } else if (action === "open") {
      const response = await window.pywebview.api.load_set(button.dataset.path);
      if (response && response.ok) {
        state.preview = response.preview;
        state.path = response.preview.path;
      }
      render();
    }
  });

  window.addEventListener("pywebviewready", () => {
    checkBridge();
    syncRecents();
  });

  render();
  window.setTimeout(checkBridge, 500);
  window.setTimeout(syncRecents, 700);
})();
