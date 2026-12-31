(() => {
  "use strict";

  const state = {
    path: null,
    preview: null,
    report: null,
    busy: false,
    addNext: true,
    warpOverrides: {},
    error: null,
  };

  const $ = (id) => document.getElementById(id);
  const numberFmt = new Intl.NumberFormat("en-US");
  const FOLDER_ICON =
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3.5 7.2A1.7 1.7 0 0 1 5.2 5.5h4.3l1.8 2h7.5a1.7 1.7 0 0 1 1.7 1.7v7.6a1.7 1.7 0 0 1-1.7 1.7H5.2a1.7 1.7 0 0 1-1.7-1.7V7.2Z"/><path d="M3.8 9.8h16.4"/></svg>';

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
                `<div class="recent-item"><button type="button" class="recent-option" data-recent-path="${esc(item.path)}">${esc(item.name || item.path)}</button><button type="button" class="recent-remove" data-recent-remove="${esc(item.path)}" title="Remove from recent" aria-label="Remove from recent">×</button></div>`
            )
            .join("")}
        </div>
      </div>`;
  }

  function renderSetSlot() {
    const slot = $("set-slot");
    $("choose-set").classList.toggle("hidden", !!state.preview);
    if (!state.preview) {
      slot.innerHTML = `<div class="slot empty"><div class="slot-body">
        <div class="empty-label">No set selected</div>
      </div></div>`;
      return;
    }
    const p = state.preview;
    const disabled = state.busy ? "disabled" : "";
    slot.innerHTML = `<div class="slot filled">
      <div class="slot-title-row">
        <span class="file-name" title="${esc(state.path || "")}">${esc(p.name)}</span>
      </div>
      <div class="slot-body">
        <div class="slot-meta">
          <span class="meta-item meta-version">${esc(p.project.live_version)}</span>
          <span class="meta-item">${esc(p.project.time_signature)}</span>
          <span class="meta-item">${p.project.bpm ? `${fmt(p.project.bpm)} BPM` : "BPM unknown"}</span>
          <span class="meta-item">${fmt(p.project.locator_count)} ${plural(p.project.locator_count, "locator", "locators")}</span>
        </div>
        <div class="slot-actions">
          <button class="btn small ghost" type="button" data-set-action="choose" title="Choose a different set" ${disabled}>${state.busy ? '<span class="spinner"></span>' : "Change set…"}</button>
          <button class="icon-btn folder" type="button" data-set-action="reveal" title="Reveal in Finder" aria-label="Reveal set in Finder" ${disabled}>${FOLDER_ICON}</button>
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
    const locked = state.busy || (state.report && state.report.written);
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
    $("scene-table-wrap").innerHTML = `<details class="prep-section prep-collapsible">
      <summary><span class="prep-title">Scenes</span> <span class="prep-hint">named from locators, white, project time signature</span></summary>
      <div class="table-scroll"><table class="prep-table">
        <thead><tr><th>#</th><th>Scene name</th><th>Beats</th><th>Clips</th></tr></thead>
        <tbody>${rows}</tbody>
      </table></div>
    </details>`;

    const WARP_OPTIONS = ["Beats", "Complex", "Complex Pro", "not warped"];
    const trackRows = p.tracks
      .map((track) => {
        const isAudio = track.kind === "AudioTrack";
        const current = state.warpOverrides[track.name] ?? track.warp_mode;
        const warpCell = isAudio
          ? `<div class="warp-dropdown recent-dropdown" data-track-name="${esc(track.name)}">
              <button type="button" class="recent-trigger warp-trigger" aria-haspopup="listbox" aria-expanded="false" ${locked ? "disabled" : ""}>
                <span>${esc(current)}</span><span class="recent-arrow" aria-hidden="true"></span>
              </button>
              <div class="recent-menu" role="listbox" hidden>
                ${WARP_OPTIONS.map(
                  (option) => `<button type="button" class="recent-option" data-warp-option="${esc(option)}">${esc(option)}</button>`
                ).join("")}
              </div>
            </div>`
          : "";
        return `<tr>
          <td><span class="track-type">${isAudio ? "Audio" : "MIDI"}</span></td>
          <td class="track-name">${esc(track.name)}</td>
          <td>${warpCell}</td>
          <td>${fmt(track.clips_copied)}</td>
        </tr>`;
      })
      .join("");
    $("track-table-wrap").innerHTML = `<details class="prep-section prep-collapsible">
      <summary><span class="prep-title">Tracks &amp; Warp Rules</span> <span class="prep-hint">by track name</span></summary>
      <div class="table-scroll"><table class="prep-table">
        <thead><tr><th>Type</th><th>Track</th><th>Warp</th><th>Clips</th></tr></thead>
        <tbody>${trackRows}</tbody>
      </table></div>
    </details>`;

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
    const applied = !!(state.report && state.report.written);
    $("sum-scenes").textContent = p ? fmt(p.summary.scenes_created) : "0";
    $("sum-clips").textContent = p ? fmt(p.summary.clips_copied) : "0";
    $("sum-warped").textContent = p ? fmt(p.summary.warped_tracks) : "0";
    $("sum-tracks").textContent = p ? fmt(p.summary.tracks) : "–";
    const tempoBlocked = !!(p && p.tempo_automation && p.tempo_automation.blocked);
    $("prepare-btn").disabled = !p || state.busy || applied || tempoBlocked;
    $("add-next").disabled = state.busy || applied;
    $("prepare-btn").querySelector(".btn-label").textContent = state.busy
      ? "Building Session View…"
      : applied
        ? "✓ Applied"
        : "Build Session View";
    $("build-no-tempo").classList.toggle("hidden", !tempoBlocked || applied);
    $("build-no-tempo").disabled = state.busy;
    $("choose-another").classList.toggle("hidden", !applied);
    $("choose-another").disabled = state.busy;
    $("choose-set").disabled = state.busy;
    const error = $("action-error");
    const tempoError = tempoBlocked ? p.tempo_automation.error : "";
    const errorText = state.error || tempoError;
    if (errorText) {
      error.classList.remove("hidden");
      error.textContent = errorText;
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
      <button class="btn primary" type="button" data-result-action="open-set" data-path="${esc(report.path)}">Open set</button>
    </div>
`;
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
    state.warpOverrides = {};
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
        state.warpOverrides = {};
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

  async function prepare(ignoreTempo = false) {
    if (!state.path || state.busy) return;
    state.busy = true;
    state.error = null;
    render();
    try {
      const response = await window.pywebview.api.prepare(
        state.path,
        state.addNext,
        state.warpOverrides,
        ignoreTempo
      );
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
  $("choose-another").addEventListener("click", chooseSet);
  $("follow-scene-link").addEventListener("click", (event) => {
    event.preventDefault();
    event.stopPropagation();
    if (apiAvailable() && typeof window.pywebview.api.open_url === "function") {
      window.pywebview.api.open_url("https://maxforlive.com/library/device/18335/follow-scene");
    }
  });
  $("track-table-wrap").addEventListener("click", (event) => {
    const trigger = event.target.closest(".warp-trigger");
    if (trigger) {
      const dropdown = trigger.closest(".recent-dropdown");
      const menu = dropdown.querySelector(".recent-menu");
      const willOpen = menu.hidden;
      document.querySelectorAll(".recent-menu").forEach((m) => {
        if (m !== menu) m.hidden = true;
      });
      document.querySelectorAll(".recent-trigger").forEach((t) => {
        if (t !== trigger) t.setAttribute("aria-expanded", "false");
      });
      menu.hidden = !willOpen;
      trigger.setAttribute("aria-expanded", String(willOpen));
      return;
    }
    const option = event.target.closest(".recent-option[data-warp-option]");
    if (option) {
      const dropdown = option.closest(".recent-dropdown");
      const trackName = dropdown.dataset.trackName;
      const value = option.dataset.warpOption;
      state.warpOverrides[trackName] = value;
      dropdown.querySelector(".warp-trigger span").textContent = value;
      const menu = dropdown.querySelector(".recent-menu");
      menu.hidden = true;
      dropdown.querySelector(".warp-trigger").setAttribute("aria-expanded", "false");
    }
  });
  $("set-slot").addEventListener("click", async (event) => {
    const button = event.target.closest("button[data-set-action]");
    if (!button) return;
    if (button.dataset.setAction === "choose") {
      chooseSet();
    } else if (button.dataset.setAction === "reveal") {
      if (!state.path || !apiAvailable()) return;
      const response = await window.pywebview.api.reveal(state.path);
      if (response && !response.ok) toast(response.error || "The folder could not be opened.", "error");
    }
  });
  $("prepare-btn").addEventListener("click", () => prepare(false));
  $("build-no-tempo").addEventListener("click", () => prepare(true));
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
    const remove = event.target.closest(".recent-remove");
    if (remove) {
      const path = remove.dataset.recentRemove;
      if (apiAvailable() && typeof window.pywebview.api.remove_recent === "function") {
        window.pywebview.api.remove_recent(path).then(async () => {
          await syncRecents();
          const dropdown = $("recent-row").querySelector(".recent-dropdown");
          if (dropdown) {
            dropdown.querySelector(".recent-menu").hidden = false;
            dropdown.querySelector(".recent-trigger").setAttribute("aria-expanded", "true");
          }
        });
      }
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
    } else if (action === "open-set") {
      if (apiAvailable() && typeof window.pywebview.api.open_path === "function") {
        const response = await window.pywebview.api.open_path(button.dataset.path);
        if (response && !response.ok) toast(response.error || "The set could not be opened.", "error");
      }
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
