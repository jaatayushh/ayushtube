// AyushTube Client Application (by Ayush / @jaatayushh)
document.addEventListener("DOMContentLoaded", () => {
  const urlForm = document.getElementById("urlForm");
  const urlInput = document.getElementById("urlInput");
  const modeLinkBtn = document.getElementById("modeLinkBtn");
  const modeProfileBtn = document.getElementById("modeProfileBtn");
  const igSubmodeBar = document.getElementById("igSubmodeBar");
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

  // Playlist / Collection Elements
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

  // History Elements
  const historyToggleBtn = document.getElementById("historyToggleBtn");
  const historyDrawer = document.getElementById("historyDrawer");
  const clearHistoryBtn = document.getElementById("clearHistoryBtn");
  const historyList = document.getElementById("historyList");
  const historyBadge = document.getElementById("historyBadge");

  const HISTORY_KEY = "ayushtube_download_history";

  let currentMediaData = null;
  let activeEventSource = null;
  let activeInputMode = "url"; // "url" | "profile"
  let activeIgProfileMode = "ig_posts"; // "ig_posts" | "ig_stories"

  function setInputMode(mode) {
    activeInputMode = mode === "profile" ? "profile" : "url";
    const isProfile = activeInputMode === "profile";
    modeLinkBtn.classList.toggle("active", !isProfile);
    modeProfileBtn.classList.toggle("active", isProfile);
    igSubmodeBar.classList.toggle("hidden", !isProfile);
    urlInput.type = isProfile ? "text" : "url";
    urlInput.placeholder = isProfile
      ? "Enter Instagram @username..."
      : "Paste media URL...";
    urlInput.focus();
  }

  modeLinkBtn.addEventListener("click", () => setInputMode("url"));
  modeProfileBtn.addEventListener("click", () => setInputMode("profile"));

  document.querySelectorAll(".btn-submode").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".btn-submode").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      activeIgProfileMode = btn.getAttribute("data-ig-mode") || "ig_posts";
      const currentVal = urlInput.value.trim();
      if (currentVal) {
        fetchMediaMetadata(currentVal);
      }
    });
  });

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[ch]));
  }

  // Fallback for <dialog closedby="any"> on browsers lacking closedBy (e.g. Safari)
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

  downloadModal.addEventListener("close", () => {
    downloadModal.returnValue = "";
    if (activeEventSource) {
      activeEventSource.close();
      activeEventSource = null;
    }
  });
  historyDrawer.addEventListener("close", () => {
    historyDrawer.returnValue = "";
  });

  updateHistoryBadge();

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
        fetchMediaMetadata(text.trim());
      }
    } catch {
      showToast("Clipboard permission denied. Paste manually.", "error");
    }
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

    const requestMode = activeInputMode === "profile" ? activeIgProfileMode : "auto";
    loadingTitle.textContent = requestMode === "ig_stories"
      ? "Fetching Instagram Stories"
      : requestMode === "ig_posts"
        ? "Fetching Instagram Posts"
        : url.includes("list=")
          ? "Fetching collection"
          : "Fetching media info";
    loadingSubtitle.textContent = "Inspecting available formats and streams...";
    loadingState.classList.remove("hidden");
    fetchBtn.disabled = true;

    try {
      const res = await fetch("/api/info", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url, mode: requestMode }),
      });
      const json = await res.json();
      if (!res.ok || !json.success) {
        throw new Error(json.detail || "Failed to fetch media info.");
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
      errorTitle.textContent = "Request failed";
      errorMessage.textContent = err.message || "Failed to fetch media info.";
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

    const videoTabBtn = document.querySelector('.tab-btn[data-tab="video"]');
    const audioTabBtn = document.querySelector('.tab-btn[data-tab="audio"]');
    const isPhoto = Boolean(data.is_photo) || ((data.audio_options || []).length === 0);

    if (videoTabBtn) {
      videoTabBtn.textContent = isPhoto ? "Photo (Original)" : "Video (MP4)";
      videoTabBtn.click();
    }
    if (audioTabBtn) {
      audioTabBtn.classList.toggle("hidden", isPhoto);
    }

    videoOptionsGrid.innerHTML = "";
    (data.video_options || []).forEach((opt) => {
      const card = document.createElement("div");
      card.className = `option-card ${opt.recommended ? "recommended" : ""}`;
      let tagClass = "res-tag";
      if (opt.height >= 2160) tagClass += " tag-4k";

      const isImageOpt = opt.type === "image";
      const metaText = isImageOpt
        ? `${escapeHtml((opt.format || "jpg").toUpperCase())} / ${escapeHtml(opt.size_estimate || "Original")}`
        : `MP4 / ${escapeHtml(opt.fps)} FPS / ${escapeHtml(opt.size_estimate)}`;
      const descText = isImageOpt
        ? "Full-resolution original photo"
        : "Merged video and audio stream";
      const dlLabel = isImageOpt ? `${(opt.format || "JPG").toUpperCase()} Photo` : `${opt.resolution} MP4`;

      card.innerHTML = `
        ${opt.recommended ? '<span class="recommended-ribbon">Best</span>' : ""}
        <div class="option-header">
          <span class="${tagClass}">${escapeHtml(opt.resolution)}</span>
          <div class="option-info">
            <div class="option-title">${escapeHtml(opt.label)}</div>
            <div class="option-meta">${metaText}</div>
          </div>
        </div>
        <p class="option-details">${descText}</p>
        <button type="button" class="btn-download-opt" data-qid="${escapeHtml(opt.quality_id)}" data-type="${escapeHtml(opt.type || "video")}" data-label="${escapeHtml(dlLabel)}">
          Download ${escapeHtml(opt.resolution)}
        </button>
      `;
      videoOptionsGrid.appendChild(card);
    });

    audioOptionsGrid.innerHTML = "";
    (data.audio_options || []).forEach((opt) => {
      const card = document.createElement("div");
      card.className = `option-card ${opt.recommended ? "recommended" : ""}`;
      card.innerHTML = `
        ${opt.recommended ? '<span class="recommended-ribbon">Best</span>' : ""}
        <div class="option-header">
          <span class="res-tag">${escapeHtml(opt.format.toUpperCase())}</span>
          <div class="option-info">
            <div class="option-title">${escapeHtml(opt.label)}</div>
            <div class="option-meta">${escapeHtml(opt.format.toUpperCase())} / ${escapeHtml(opt.quality)}</div>
          </div>
        </div>
        <p class="option-details">${escapeHtml(opt.description)}</p>
        <button type="button" class="btn-download-opt" data-qid="${escapeHtml(opt.quality_id)}" data-type="audio" data-label="${escapeHtml(opt.format.toUpperCase())} (${escapeHtml(opt.quality)})">
          Download ${escapeHtml(opt.format.toUpperCase())}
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
    playlistUploader.textContent = data.uploader || "Creator";
    playlistItemCount.textContent = data.total_count || 0;
    const kindWord = data.all_images ? "PHOTOS" : data.has_images ? "MIXED" : "COLLECTION";
    playlistPlatformLabel.textContent = `${(data.platform || "media").toUpperCase()} ${kindWord}`;

    if (data.all_images) {
      playlistFormatSelect.innerHTML = '<option value="image_original|image">Original Photos (JPG)</option>';
    } else if (data.has_images) {
      playlistFormatSelect.innerHTML = [
        '<option value="video_best|auto">Original Quality (Photos + Videos)</option>',
        '<option value="video_1080|auto">1080p MP4 + Photos</option>',
        '<option value="video_720|auto">720p MP4 + Photos</option>',
        '<option value="audio_mp3_320|audio">MP3 Audio (320 kbps, videos only)</option>',
      ].join("");
    } else {
      playlistFormatSelect.innerHTML = [
        '<option value="video_best|video">Best Quality Video (MP4)</option>',
        '<option value="video_1080|video">1080p MP4</option>',
        '<option value="video_720|video">720p MP4</option>',
        '<option value="audio_mp3_320|audio">MP3 (320 kbps)</option>',
        '<option value="audio_mp3_192|audio">MP3 (192 kbps)</option>',
      ].join("");
    }

    playlistItemsList.innerHTML = "";
    (data.items || []).forEach((item, idx) => {
      const isImg = item.media_type === "image";
      const kindBadge = isImg ? "PHOTO" : "VIDEO";
      const btnText = isImg ? "Download Photo" : "Download Video";
      const row = document.createElement("div");
      row.className = "playlist-item-row";
      row.innerHTML = `
        <div class="playlist-item-check">
          <label>
            <input type="checkbox" class="playlist-checkbox visually-fallback-checkbox" data-index="${idx}" checked />
            <span></span>
          </label>
        </div>
        <span class="playlist-item-index">${escapeHtml(item.index)}</span>
        <img class="playlist-item-thumb" src="${escapeHtml(item.thumbnail || "")}" alt="" loading="lazy" />
        <div class="playlist-item-info">
          <div class="playlist-item-title-row">
            <span class="item-kind-badge ${isImg ? "badge-photo" : "badge-video"}">${kindBadge}</span>
            <span class="playlist-item-title" title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</span>
          </div>
          <div class="playlist-item-duration">${escapeHtml(isImg ? "Original JPG" : (item.duration_str || "--:--"))}</div>
        </div>
        <button type="button" class="btn-item-dl" data-index="${idx}">${btnText}</button>
      `;
      playlistItemsList.appendChild(row);
    });

    updateSelectedCount();

    document.querySelectorAll(".btn-item-dl").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = parseInt(btn.getAttribute("data-index"), 10);
        const item = (currentMediaData.items || [])[idx];
        if (!item) return;
        const isImg = item.media_type === "image";
        startItemDownload(item, isImg ? "image_original" : "video_best", isImg ? "image" : "video", isImg ? "JPG Photo" : "Best MP4");
      });
    });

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
    const label = `ZIP (${selectedItems.length} items)`;

    modalTitle.textContent = currentMediaData.title;
    modalQualityTag.textContent = label;
    stageBadge.className = "stage-badge downloading";
    stageBadge.textContent = "Processing";
    progressPercent.textContent = "0%";
    setProgressIndeterminate();
    metricDownloadedLabel.textContent = "Items";
    metricDownloaded.textContent = `0 / ${selectedItems.length}`;
    metricSpeed.textContent = "Starting...";
    metricEta.textContent = "--:--";
    modalStatusMsg.textContent = `Preparing queue for ${selectedItems.length} items...`;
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
        }),
      });
      const json = await res.json();
      if (!res.ok || !json.success) {
        throw new Error(json.detail || "Could not start download.");
      }
      listenToProgress(json.task_id, label, true);
    } catch (err) {
      stageBadge.className = "stage-badge error";
      stageBadge.textContent = "Failed";
      setProgressDeterminate(0);
      modalStatusMsg.textContent = err.message || "Failed to start download.";
      showToast(err.message || "Download failed", "error");
    }
  });

  async function startItemDownload(item, qualityId, formatType, label) {
    if (!item) return;
    if (activeEventSource) {
      activeEventSource.close();
      activeEventSource = null;
    }

    modalTitle.textContent = item.title || "Media Item";
    modalQualityTag.textContent = label;
    stageBadge.className = "stage-badge downloading";
    stageBadge.textContent = "Connecting";
    progressPercent.textContent = "0%";
    setProgressIndeterminate();
    metricDownloadedLabel.textContent = "Downloaded";
    metricDownloaded.textContent = "0 MB / --";
    metricSpeed.textContent = "Connecting...";
    metricEta.textContent = "--:--";
    modalStatusMsg.textContent = "Starting download...";
    directSaveBtn.classList.add("hidden");
    downloadModal.showModal();

    try {
      const res = await fetch("/api/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: item.url || currentMediaData.webpage_url,
          quality_id: qualityId,
          format_type: formatType,
          title: item.title || currentMediaData.title,
          direct_media_url: item.direct_media_url || "",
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
    modalStatusMsg.textContent = "Starting download...";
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
          direct_media_url: currentMediaData.direct_media_url || "",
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
            modalStatusMsg.textContent = `Downloading from ${String(data.platform || "source").toUpperCase()}...`;
          }
        }

        metricSpeed.textContent = data.speed || "--";
        metricEta.textContent = data.eta || "--:--";

        if (data.status === "downloading") {
          stageBadge.className = "stage-badge downloading";
          stageBadge.textContent = "Downloading";
          if (percent > 0) {
            setProgressDeterminate(percent);
            progressPercent.textContent = `${percent.toFixed(1)}%`;
          } else {
            setProgressIndeterminate();
            progressPercent.textContent = "...";
          }
        } else if (data.status === "converting" || data.status === "compressing") {
          stageBadge.className = "stage-badge converting";
          stageBadge.textContent = data.status === "compressing" ? "Packaging ZIP" : "Muxing";
          setProgressIndeterminate();
          progressPercent.textContent = "99%";
          modalStatusMsg.textContent =
            data.status === "compressing"
              ? "Creating ZIP archive..."
              : "Merging audio and video with FFmpeg...";
        } else if (data.status === "completed" || data.ready_for_download) {
          stageBadge.className = "stage-badge completed";
          stageBadge.textContent = "Complete";
          setProgressDeterminate(100);
          progressPercent.textContent = "100%";
          modalStatusMsg.textContent = "File ready.";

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

          showToast("Download ready.", "success");
          sse.close();
        } else if (data.status === "error") {
          stageBadge.className = "stage-badge error";
          stageBadge.textContent = "Error";
          setProgressDeterminate(0);
          modalStatusMsg.textContent = data.error || "Download failed.";
          showToast(data.error || "Download failed", "error");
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
      historyList.innerHTML = '<div class="history-empty">No downloads yet.</div>';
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
    toast.innerHTML = `<span class="toast-dot" aria-hidden="true"></span><span>${escapeHtml(message)}</span>`;
    document.getElementById("toastContainer").appendChild(toast);

    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transform = "translateX(24px)";
      toast.style.transition = "all 0.2s ease";
      setTimeout(() => toast.remove(), 220);
    }, 3500);
  }
});
