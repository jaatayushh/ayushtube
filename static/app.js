// AyushTube Studio Client Application (by Ayush / @jaatayushh)
document.addEventListener("DOMContentLoaded", () => {
  const urlForm = document.getElementById("urlForm");
  const urlInput = document.getElementById("urlInput");
  const pasteBtn = document.getElementById("pasteBtn");
  const clearBtn = document.getElementById("clearBtn");
  const fetchBtn = document.getElementById("fetchBtn");
  const loadingState = document.getElementById("loadingState");
  const loadingTitle = document.getElementById("loadingTitle");
  const loadingSubtitle = document.getElementById("loadingSubtitle");
  const errorState = document.getElementById("errorState");
  const errorTitle = document.getElementById("errorTitle");
  const errorMessage = document.getElementById("errorMessage");
  const dismissErrorBtn = document.getElementById("dismissErrorBtn");
  const errorOpenCookiesBtn = document.getElementById("errorOpenCookiesBtn");
  const runtimeCapabilityNote = document.getElementById("runtimeCapabilityNote");

  // Single Video Elements
  const resultSection = document.getElementById("resultSection");
  const videoThumb = document.getElementById("videoThumb");
  const videoDuration = document.getElementById("videoDuration");
  const platformBadge = document.getElementById("platformBadge");
  const videoTitle = document.getElementById("videoTitle");
  const videoAuthor = document.getElementById("videoAuthor");
  const videoViews = document.getElementById("videoViews");
  const videoDesc = document.getElementById("videoDesc");
  const externalMediaLink = document.getElementById("externalMediaLink");
  const videoOptionsGrid = document.getElementById("videoOptionsGrid");
  const audioOptionsGrid = document.getElementById("audioOptionsGrid");

  // Playlist / Carousel Elements
  const playlistSection = document.getElementById("playlistSection");
  const playlistThumb = document.getElementById("playlistThumb");
  const playlistTitle = document.getElementById("playlistTitle");
  const playlistUploader = document.getElementById("playlistUploader");
  const playlistItemCount = document.getElementById("playlistItemCount");
  const playlistPlatformLabel = document.getElementById("playlistPlatformLabel");
  const playlistFormatSelect = document.getElementById("playlistFormatSelect");
  const downloadPlaylistBtn = document.getElementById("downloadPlaylistBtn");
  const batchDownloadBtnText = document.getElementById("batchDownloadBtnText");
  const selectAllCheckbox = document.getElementById("selectAllCheckbox");
  const selectedCount = document.getElementById("selectedCount");
  const playlistItemsList = document.getElementById("playlistItemsList");

  // Native <dialog> Modals
  const downloadModal = document.getElementById("downloadModal");
  const modalTitle = document.getElementById("modalTitle");
  const modalQualityTag = document.getElementById("modalQualityTag");
  const stageBadge = document.getElementById("stageBadge");
  const progressPercent = document.getElementById("progressPercent");
  const downloadProgress = document.getElementById("downloadProgress");
  const metricDownloaded = document.getElementById("metricDownloaded");
  const metricDownloadedLabel = document.getElementById("metricDownloadedLabel");
  const metricSpeed = document.getElementById("metricSpeed");
  const metricEta = document.getElementById("metricEta");
  const modalStatusMsg = document.getElementById("modalStatusMsg");
  const directSaveBtn = document.getElementById("directSaveBtn");

  // Cookies Vault Elements
  const cookiesToggleBtn = document.getElementById("cookiesToggleBtn");
  const inlineCookiesBtn = document.getElementById("inlineCookiesBtn");
  const cookiesStatusDot = document.getElementById("cookiesStatusDot");
  const cookiesBadge = document.getElementById("cookiesBadge");
  const cookiesModal = document.getElementById("cookiesModal");
  const cookiesFileInput = document.getElementById("cookiesFileInput");
  const cookiesTextarea = document.getElementById("cookiesTextarea");
  const cookiesAnalysisSummary = document.getElementById("cookiesAnalysisSummary");
  const saveCookiesBtn = document.getElementById("saveCookiesBtn");
  const clearCookiesBtn = document.getElementById("clearCookiesBtn");

  // History Elements
  const historyToggleBtn = document.getElementById("historyToggleBtn");
  const historyDrawer = document.getElementById("historyDrawer");
  const clearHistoryBtn = document.getElementById("clearHistoryBtn");
  const historyList = document.getElementById("historyList");
  const historyBadge = document.getElementById("historyBadge");

  const HISTORY_KEY = "ayushtube_download_history";
  const COOKIES_KEY = "ayushtube_user_cookies";
  const COOKIES_META_KEY = "ayushtube_user_cookies_meta";

  let currentMediaData = null;
  let activeEventSource = null;

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[ch]));
  }

  // Mandatory progressive fallback for <dialog closedby="any"> on browsers lacking closedBy (Safari)
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    const isOutside = (e, dialog) => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    for (const dialog of document.querySelectorAll('dialog[closedby="any"]')) {
      let pressedOutside = false;
      dialog.addEventListener("pointerdown", (e) => {
        pressedOutside = isOutside(e, dialog);
      });
      dialog.addEventListener("pointerup", (e) => {
        if (pressedOutside && isOutside(e, dialog)) dialog.close();
      });
    }
  }

  // Clean returnValue + SSE teardown on dialog close
  downloadModal.addEventListener("close", () => {
    downloadModal.returnValue = "";
    if (activeEventSource) {
      activeEventSource.close();
      activeEventSource = null;
    }
  });
  cookiesModal.addEventListener("close", () => {
    cookiesModal.returnValue = "";
  });
  historyDrawer.addEventListener("close", () => {
    historyDrawer.returnValue = "";
  });

  function getSavedCookiesText() {
    try {
      return localStorage.getItem(COOKIES_KEY) || "";
    } catch {
      return "";
    }
  }

  function updateCookiesBadge() {
    const raw = getSavedCookiesText().trim();
    if (!raw) {
      cookiesStatusDot.className = "status-dot off";
      cookiesBadge.textContent = "Off";
      cookiesAnalysisSummary.textContent = "No cookies saved yet.";
      return;
    }
    let meta = null;
    try {
      meta = JSON.parse(localStorage.getItem(COOKIES_META_KEY) || "null");
    } catch {
      meta = null;
    }
    cookiesStatusDot.className = "status-dot on";
    if (meta && meta.cookie_count) {
      cookiesBadge.textContent = String(meta.cookie_count);
      const flags = [
        meta.youtube_ready ? "YouTube ✓" : "",
        meta.instagram_ready ? "Instagram ✓" : "",
      ].filter(Boolean).join(" • ");
      cookiesAnalysisSummary.textContent = `${meta.cookie_count} cookies loaded (${meta.domains?.length || 0} domains)${flags ? " • " + flags : ""}`;
    } else {
      cookiesBadge.textContent = "On";
      cookiesAnalysisSummary.textContent = "Cookies loaded and attached to extraction requests.";
    }
  }

  function openCookiesModal() {
    cookiesTextarea.value = getSavedCookiesText();
    updateCookiesBadge();
    cookiesModal.showModal();
  }

  cookiesToggleBtn.addEventListener("click", openCookiesModal);
  inlineCookiesBtn.addEventListener("click", openCookiesModal);
  errorOpenCookiesBtn.addEventListener("click", openCookiesModal);

  cookiesFileInput.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const content = await file.text();
      cookiesTextarea.value = content;
      showToast(`Loaded ${file.name} — click Verify & Save Cookies.`, "info");
    } catch {
      showToast("Failed to read cookies file.", "error");
    } finally {
      e.target.value = "";
    }
  });

  saveCookiesBtn.addEventListener("click", async () => {
    const raw = cookiesTextarea.value.trim();
    if (!raw) {
      localStorage.removeItem(COOKIES_KEY);
      localStorage.removeItem(COOKIES_META_KEY);
      updateCookiesBadge();
      cookiesModal.close();
      showToast("Cookies cleared.", "success");
      return;
    }

    saveCookiesBtn.disabled = true;
    try {
      const res = await fetch("/api/cookies/validate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cookies_text: raw }),
      });
      const json = await res.json();
      if (!res.ok || !json.success) {
        throw new Error(json.detail || "Invalid cookies format.");
      }
      localStorage.setItem(COOKIES_KEY, json.normalized_netscape);
      localStorage.setItem(COOKIES_META_KEY, JSON.stringify(json.stats));
      cookiesTextarea.value = json.normalized_netscape;
      updateCookiesBadge();
      cookiesModal.close();
      showToast(`Saved ${json.stats.cookie_count} cookies!`, "success");
    } catch (err) {
      showToast(err.message || "Invalid cookies format.", "error");
    } finally {
      saveCookiesBtn.disabled = false;
    }
  });

  clearCookiesBtn.addEventListener("click", () => {
    cookiesTextarea.value = "";
    localStorage.removeItem(COOKIES_KEY);
    localStorage.removeItem(COOKIES_META_KEY);
    updateCookiesBadge();
    showToast("Saved cookies cleared.", "success");
  });

  async function loadCapabilities() {
    try {
      const res = await fetch("/api/capabilities");
      const data = await res.json();
      if (res.ok && data.success) {
        const parts = [];
        parts.push(data.js_runtime_available ? "JS Solver ✓" : "JS Solver ✕");
        parts.push(data.curl_cffi_available ? "Browser TLS ✓" : "Browser TLS ✕");
        if (data.server_cookies_configured) parts.push("Server Cookies ✓");
        runtimeCapabilityNote.textContent = parts.join(" • ");
      }
    } catch {
      runtimeCapabilityNote.textContent = "yt-dlp Engine Ready";
    }
  }

  updateCookiesBadge();
  updateHistoryBadge();
  loadCapabilities();

  urlInput.addEventListener("input", () => {
    clearBtn.classList.toggle("hidden", urlInput.value.trim().length === 0);
  });

  clearBtn.addEventListener("click", () => {
    urlInput.value = "";
    clearBtn.classList.add("hidden");
    urlInput.focus();
  });

  pasteBtn.addEventListener("click", async () => {
    try {
      const text = await navigator.clipboard.readText();
      if (text) {
        urlInput.value = text.trim();
        clearBtn.classList.remove("hidden");
        showToast("Pasted link from clipboard!", "success");
        fetchMediaMetadata(text.trim());
      }
    } catch {
      showToast("Clipboard permission denied. Paste manually.", "error");
    }
  });

  document.querySelectorAll(".sample-chip[data-url]").forEach((chip) => {
    chip.addEventListener("click", () => {
      const sampleUrl = chip.getAttribute("data-url");
      urlInput.value = sampleUrl;
      clearBtn.classList.remove("hidden");
      fetchMediaMetadata(sampleUrl);
    });
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => {
        b.classList.remove("active");
        b.setAttribute("aria-selected", "false");
      });
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));

      btn.classList.add("active");
      btn.setAttribute("aria-selected", "true");
      const tabType = btn.getAttribute("data-tab");
      document.getElementById(tabType === "video" ? "tabVideo" : "tabAudio").classList.add("active");
    });
  });

  urlForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const url = urlInput.value.trim();
    if (!url) return;
    fetchMediaMetadata(url);
  });

  dismissErrorBtn.addEventListener("click", () => {
    errorState.classList.add("hidden");
  });

  function setProgressIndeterminate() {
    downloadProgress.removeAttribute("value");
  }

  function setProgressDeterminate(percent) {
    downloadProgress.value = Math.min(Math.max(Number(percent) || 0, 0), 100);
  }

  async function fetchMediaMetadata(url) {
    errorState.classList.add("hidden");
    resultSection.classList.add("hidden");
    playlistSection.classList.add("hidden");

    loadingTitle.textContent = url.includes("list=") ? "Analyzing Collection Manifest" : "Analyzing Media Stream";
    loadingSubtitle.textContent = "Inspecting available video resolutions, audio streams, and metadata...";
    loadingState.classList.remove("hidden");
    fetchBtn.disabled = true;

    try {
      const res = await fetch("/api/info", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url, cookies_text: getSavedCookiesText() }),
      });
      const json = await res.json();
      if (!res.ok || !json.success) {
        throw new Error(json.detail || "Failed to analyze media.");
      }

      currentMediaData = json.data;
      loadingState.classList.add("hidden");

      if (currentMediaData.is_playlist) {
        renderPlaylistDetails(currentMediaData);
        playlistSection.classList.remove("hidden");
        playlistSection.scrollIntoView({ behavior: "smooth", block: "start" });
      } else {
        renderVideoDetails(currentMediaData);
        resultSection.classList.remove("hidden");
        resultSection.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    } catch (err) {
      loadingState.classList.add("hidden");
      errorTitle.textContent = "Extraction Error";
      errorMessage.textContent = err.message || "Failed to extract media details.";
      errorState.classList.remove("hidden");
      showToast(err.message || "Error extracting media", "error");
    } finally {
      fetchBtn.disabled = false;
    }
  }

  function renderVideoDetails(data) {
    videoThumb.src = data.thumbnail || "";
    videoDuration.textContent = data.duration_str || "00:00";
    platformBadge.textContent = (data.platform || "media").toUpperCase();
    videoTitle.textContent = data.title || "Untitled Media";
    videoAuthor.textContent = data.uploader || "Creator";
    videoViews.textContent = data.view_count || "N/A";
    videoDesc.textContent = data.description || "No description provided.";
    externalMediaLink.href = data.webpage_url || "#";

    videoOptionsGrid.innerHTML = "";
    (data.video_options || []).forEach((opt) => {
      const card = document.createElement("div");
      card.className = `option-card ${opt.recommended ? "recommended" : ""}`;
      let tagClass = "res-tag";
      if (opt.height >= 2160) tagClass += " tag-4k";
      else if (opt.height >= 1080) tagClass += " tag-1080p";

      card.innerHTML = `
        ${opt.recommended ? '<span class="recommended-ribbon">Recommended</span>' : ""}
        <div class="option-header">
          <span class="${tagClass}">${escapeHtml(opt.resolution)}</span>
          <div class="option-info">
            <div class="option-title">${escapeHtml(opt.label)}</div>
            <div class="option-meta">MP4 • ${escapeHtml(opt.fps)} FPS • ${escapeHtml(opt.size_estimate)}</div>
          </div>
        </div>
        <p class="option-details">Video + Audio merged cleanly via FFmpeg</p>
        <button type="button" class="btn-download-opt" data-qid="${escapeHtml(opt.quality_id)}" data-type="video" data-label="${escapeHtml(opt.resolution)} MP4">
          <span>Download ${escapeHtml(opt.resolution)}</span>
        </button>
      `;
      videoOptionsGrid.appendChild(card);
    });

    audioOptionsGrid.innerHTML = "";
    (data.audio_options || []).forEach((opt) => {
      const card = document.createElement("div");
      card.className = `option-card ${opt.recommended ? "recommended" : ""}`;
      card.innerHTML = `
        ${opt.recommended ? '<span class="recommended-ribbon">Best Quality</span>' : ""}
        <div class="option-header">
          <span class="res-tag tag-audio">${escapeHtml(opt.format.toUpperCase())}</span>
          <div class="option-info">
            <div class="option-title">${escapeHtml(opt.label)}</div>
            <div class="option-meta">${escapeHtml(opt.format.toUpperCase())} • ${escapeHtml(opt.quality)}</div>
          </div>
        </div>
        <p class="option-details">${escapeHtml(opt.description)}</p>
        <button type="button" class="btn-download-opt" data-qid="${escapeHtml(opt.quality_id)}" data-type="audio" data-label="${escapeHtml(opt.format.toUpperCase())} (${escapeHtml(opt.quality)})">
          <span>Extract ${escapeHtml(opt.format.toUpperCase())}</span>
        </button>
      `;
      audioOptionsGrid.appendChild(card);
    });

    document.querySelectorAll(".btn-download-opt").forEach((btn) => {
      btn.addEventListener("click", () => {
        startDownload(
          btn.getAttribute("data-qid"),
          btn.getAttribute("data-type"),
          btn.getAttribute("data-label")
        );
      });
    });
  }

  function renderPlaylistDetails(data) {
    playlistThumb.src = data.thumbnail || "";
    playlistTitle.textContent = data.title || "Media Collection";
    playlistUploader.textContent = `By ${data.uploader || "Creator"}`;
    playlistItemCount.textContent = data.total_count || 0;
    playlistPlatformLabel.textContent = `📁 ${(data.platform || "media").toUpperCase()} Collection`;

    playlistItemsList.innerHTML = "";
    (data.items || []).forEach((item, idx) => {
      const row = document.createElement("div");
      row.className = "playlist-item-row";
      row.innerHTML = `
        <div class="playlist-item-check">
          <label>
            <input type="checkbox" class="playlist-checkbox visually-fallback-checkbox" data-index="${idx}" checked />
            <span class="sr-label"></span>
          </label>
        </div>
        <span class="playlist-item-index">${escapeHtml(item.index)}</span>
        <img class="playlist-item-thumb" src="${escapeHtml(item.thumbnail || "")}" alt="" loading="lazy" />
        <div class="playlist-item-info">
          <div class="playlist-item-title" title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</div>
          <div class="playlist-item-duration">${escapeHtml(item.duration_str || "--:--")}</div>
        </div>
      `;
      playlistItemsList.appendChild(row);
    });

    updateSelectedCount();

    selectAllCheckbox.checked = true;
    selectAllCheckbox.onchange = () => {
      const checked = selectAllCheckbox.checked;
      document.querySelectorAll(".playlist-checkbox").forEach((cb) => (cb.checked = checked));
      updateSelectedCount();
    };

    document.querySelectorAll(".playlist-checkbox").forEach((cb) => {
      cb.onchange = () => updateSelectedCount();
    });
  }

  function updateSelectedCount() {
    const checked = document.querySelectorAll(".playlist-checkbox:checked").length;
    selectedCount.textContent = checked;
    batchDownloadBtnText.textContent = `Download Selected (${checked}) as ZIP`;
    downloadPlaylistBtn.disabled = checked === 0;
  }

  downloadPlaylistBtn.addEventListener("click", async () => {
    if (!currentMediaData || !currentMediaData.items) return;
    const checkedBoxes = Array.from(document.querySelectorAll(".playlist-checkbox:checked"));
    if (checkedBoxes.length === 0) {
      showToast("Select at least 1 item to download.", "error");
      return;
    }

    const selectedItems = checkedBoxes.map((cb) => currentMediaData.items[parseInt(cb.getAttribute("data-index"), 10)]);
    const [qualityId, formatType] = playlistFormatSelect.value.split("|");
    const label = `Batch ZIP (${selectedItems.length} items)`;

    modalTitle.textContent = currentMediaData.title;
    modalQualityTag.textContent = label;
    stageBadge.className = "stage-badge downloading";
    stageBadge.textContent = "Batch Processing";
    progressPercent.textContent = "0%";
    setProgressIndeterminate();
    metricDownloadedLabel.textContent = "Items";
    metricDownloaded.textContent = `0 / ${selectedItems.length}`;
    metricSpeed.textContent = "Initializing...";
    metricEta.textContent = "--:--";
    modalStatusMsg.textContent = `Preparing download queue for ${selectedItems.length} items...`;
    directSaveBtn.classList.add("hidden");
    downloadModal.showModal();

    try {
      const res = await fetch("/api/playlist/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          playlist_title: currentMediaData.title,
          items: selectedItems,
          quality_id: qualityId,
          format_type: formatType,
          cookies_text: getSavedCookiesText(),
        }),
      });
      const json = await res.json();
      if (!res.ok || !json.success) {
        throw new Error(json.detail || "Could not start batch download.");
      }
      listenToProgress(json.task_id, label, true);
    } catch (err) {
      stageBadge.className = "stage-badge error";
      stageBadge.textContent = "Failed";
      setProgressDeterminate(0);
      modalStatusMsg.textContent = err.message || "Failed to start batch download.";
      showToast(err.message || "Download failed", "error");
    }
  });

  async function startDownload(qualityId, formatType, label) {
    if (!currentMediaData) return;
    if (activeEventSource) {
      activeEventSource.close();
      activeEventSource = null;
    }

    modalTitle.textContent = currentMediaData.title;
    modalQualityTag.textContent = label;
    stageBadge.className = "stage-badge downloading";
    stageBadge.textContent = "Connecting";
    progressPercent.textContent = "0%";
    setProgressIndeterminate();
    metricDownloadedLabel.textContent = "Downloaded";
    metricDownloaded.textContent = "0 MB / --";
    metricSpeed.textContent = "Connecting...";
    metricEta.textContent = "--:--";
    modalStatusMsg.textContent = "Establishing stream pipeline...";
    directSaveBtn.classList.add("hidden");
    downloadModal.showModal();

    try {
      const res = await fetch("/api/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: currentMediaData.webpage_url,
          quality_id: qualityId,
          format_type: formatType,
          title: currentMediaData.title,
          cookies_text: getSavedCookiesText(),
        }),
      });
      const json = await res.json();
      if (!res.ok || !json.success) {
        throw new Error(json.detail || "Could not initialize download.");
      }
      listenToProgress(json.task_id, label, false);
    } catch (err) {
      stageBadge.className = "stage-badge error";
      stageBadge.textContent = "Failed";
      setProgressDeterminate(0);
      modalStatusMsg.textContent = err.message || "Failed to start download.";
      showToast(err.message || "Download failed", "error");
    }
  }

  function listenToProgress(taskId, label, isPlaylist = false) {
    const sse = new EventSource(`/api/progress/${taskId}`);
    activeEventSource = sse;

    sse.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        const percent = Math.min(Math.max(data.percent || 0, 0), 100);

        if (isPlaylist || data.is_playlist) {
          metricDownloadedLabel.textContent = "Queue";
          metricDownloaded.textContent = `${data.current_item || 0} / ${data.total_items || "--"}`;
          if (data.current_title) {
            modalStatusMsg.textContent = `Downloading [${data.current_item}/${data.total_items}]: ${data.current_title}`;
          }
        } else {
          metricDownloadedLabel.textContent = "Downloaded";
          metricDownloaded.textContent = `${data.downloaded || "0 MB"} / ${data.total || "--"}`;
          if (data.status === "downloading") {
            modalStatusMsg.textContent = `Streaming from ${String(data.platform || "source").toUpperCase()}...`;
          }
        }

        metricSpeed.textContent = data.speed || "Calculating...";
        metricEta.textContent = data.eta || "--:--";

        if (data.status === "downloading") {
          stageBadge.className = "stage-badge downloading";
          stageBadge.textContent = isPlaylist ? "Batch Downloading" : "Downloading";
          if (percent > 0) {
            setProgressDeterminate(percent);
            progressPercent.textContent = `${percent.toFixed(1)}%`;
          } else {
            setProgressIndeterminate();
            progressPercent.textContent = "...";
          }
        } else if (data.status === "converting" || data.status === "compressing") {
          stageBadge.className = "stage-badge converting";
          stageBadge.textContent = data.status === "compressing" ? "Packaging ZIP" : "Muxing / Converting";
          setProgressIndeterminate();
          progressPercent.textContent = "99%";
          modalStatusMsg.textContent =
            data.status === "compressing"
              ? "Compressing downloaded items into a single ZIP archive..."
              : "Merging audio & video streams with FFmpeg...";
        } else if (data.status === "completed" || data.ready_for_download) {
          stageBadge.className = "stage-badge completed";
          stageBadge.textContent = "Ready!";
          setProgressDeterminate(100);
          progressPercent.textContent = "100%";
          modalStatusMsg.textContent = "Success! Your file is ready.";

          const fileUrl = `/api/file/${taskId}`;
          directSaveBtn.href = fileUrl;
          directSaveBtn.classList.remove("hidden");

          const autoDownloadLink = document.createElement("a");
          autoDownloadLink.href = fileUrl;
          autoDownloadLink.setAttribute("download", data.filename || (isPlaylist ? "ayushtube_batch.zip" : "media.mp4"));
          document.body.appendChild(autoDownloadLink);
          autoDownloadLink.click();
          document.body.removeChild(autoDownloadLink);

          saveToHistory({
            title: data.title || currentMediaData.title,
            quality: label,
            filename: data.filename,
            date: new Date().toLocaleDateString(),
            time: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
            fileUrl,
          });

          showToast("Download ready! Saved to your device.", "success");
          sse.close();
        } else if (data.status === "error") {
          stageBadge.className = "stage-badge error";
          stageBadge.textContent = "Error";
          setProgressDeterminate(0);
          modalStatusMsg.textContent = data.error || "Download failed. Try adding valid cookies if the site requires login.";
          showToast(data.error || "Download error", "error");
          sse.close();
        }
      } catch (e) {
        console.error("SSE parse error:", e);
      }
    };

    sse.onerror = () => {
      sse.close();
    };
  }

  function getHistory() {
    try {
      const raw = localStorage.getItem(HISTORY_KEY);
      return raw ? JSON.parse(raw) : [];
    } catch {
      return [];
    }
  }

  function saveToHistory(item) {
    const list = getHistory();
    list.unshift(item);
    if (list.length > 25) list.pop();
    localStorage.setItem(HISTORY_KEY, JSON.stringify(list));
    updateHistoryBadge();
    renderHistoryDrawer();
  }

  function updateHistoryBadge() {
    historyBadge.textContent = getHistory().length;
  }

  function renderHistoryDrawer() {
    const list = getHistory();
    historyList.innerHTML = "";
    if (list.length === 0) {
      historyList.innerHTML = '<div class="history-empty">No downloads yet. Download your first video!</div>';
      return;
    }
    list.forEach((item) => {
      const el = document.createElement("div");
      el.className = "history-item";
      el.innerHTML = `
        <div class="history-item-title">${escapeHtml(item.title)}</div>
        <div class="history-item-meta">
          <span class="quality-pill">${escapeHtml(item.quality)}</span>
          <span>${escapeHtml(item.date)} ${escapeHtml(item.time)}</span>
        </div>
      `;
      historyList.appendChild(el);
    });
  }

  historyToggleBtn.addEventListener("click", () => {
    renderHistoryDrawer();
    historyDrawer.showModal();
  });

  clearHistoryBtn.addEventListener("click", () => {
    localStorage.removeItem(HISTORY_KEY);
    updateHistoryBadge();
    renderHistoryDrawer();
    showToast("History cleared.", "success");
  });

  function showToast(message, type = "info") {
    const toast = document.createElement("div");
    toast.className = `toast toast-${type}`;
    const icon = type === "success" ? "✅" : type === "error" ? "❌" : "ℹ️";
    toast.innerHTML = `<span>${icon}</span><span>${escapeHtml(message)}</span>`;
    document.getElementById("toastContainer").appendChild(toast);

    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transform = "translateX(40px)";
      toast.style.transition = "all 0.25s ease";
      setTimeout(() => toast.remove(), 260);
    }, 3800);
  }
});
