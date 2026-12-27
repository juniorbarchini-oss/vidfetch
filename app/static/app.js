console.log("VidFetch app.js loaded");

window.addEventListener("DOMContentLoaded", () => {
  const urlInput = document.getElementById("url-input");
  const scanBtn = document.getElementById("scan-btn");
  const pasteBtn = document.getElementById("paste-btn");
  const downloadBtn = document.getElementById("download-btn");
  const cancelBtn = document.getElementById("cancel-btn");

  const titleBox = document.getElementById("title-box");
  const resolutionSelect = document.getElementById("resolution-select");
  const modeSelect = document.getElementById("mode-select");
  const destinationInput = document.getElementById("destination-input");

  const statusBox = document.getElementById("status-box");
  const progressBox = document.getElementById("progress-box");
  const speedBox = document.getElementById("speed-box");
  const sizeBox = document.getElementById("size-box");
  const queueBox = document.getElementById("queue-box");
  const logBox = document.getElementById("log-box");

  let lastLogText = "";
  let statusInterval = null;

  function appendLog(message) {
    const now = new Date().toLocaleTimeString();
    logBox.textContent += "\n[" + now + "] " + message;
    logBox.scrollTop = logBox.scrollHeight;
  }

  function setResolutions(resolutions) {
    resolutionSelect.innerHTML = "";

    const items = resolutions || ["best"];
    items.forEach((item) => {
      const option = document.createElement("option");
      option.value = item;
      option.textContent = item === "best" ? "Best available" : item + "p";
      resolutionSelect.appendChild(option);
    });
  }

  function startStatusPolling() {
    if (statusInterval) return;
    statusInterval = setInterval(refreshStatus, 1500);
  }

  function stopStatusPolling() {
    if (statusInterval) {
      clearInterval(statusInterval);
      statusInterval = null;
    }
  }

  function updateLogContent(text) {
    const wasNearBottom =
      logBox.scrollHeight - logBox.scrollTop - logBox.clientHeight < 40;

    logBox.textContent = text;

    if (wasNearBottom) {
      logBox.scrollTop = logBox.scrollHeight;
    }
  }

  // A new link does not inherit "Full playlist" from the previous one.
  function resetMode() {
    modeSelect.value = "single";
  }

  async function pasteClipboard() {
    appendLog("Paste clicked.");
    try {
      const text = await navigator.clipboard.readText();
      if (text) {
        urlInput.value = text;
        resetMode();
        appendLog("Link pasted from the clipboard.");
      } else {
        appendLog("The clipboard is empty.");
      }
    } catch (err) {
      appendLog("Could not read the clipboard.");
      console.error(err);
    }
  }

  async function scanVideo() {
    appendLog("Analyze clicked.");

    const url = (urlInput.value || "").trim();
    if (!url) {
      appendLog("The link is missing.");
      statusBox.textContent = "Link missing";
      return;
    }

    statusBox.textContent = "Analyzing...";
    titleBox.textContent = "Analyzing...";
    queueBox.textContent = "-";
    appendLog("Analyzing link: " + url);

    try {
      const res = await fetch("/api/scan", {
        method: "POST",
        headers: {
          "Content-Type": "application/json"
        },
        body: JSON.stringify({ url: url })
      });

      const data = await res.json();

      if (!res.ok) {
        throw new Error(data.detail || "Unknown error");
      }

      titleBox.textContent = data.title || "Untitled";
      setResolutions(data.resolutions || ["best"]);

      if (data.is_playlist) {
        queueBox.textContent = String(data.playlist_count || 0) + " items";
        modeSelect.value = "playlist";
        appendLog("Playlist detected: " + data.title);
      } else {
        queueBox.textContent = "-";
        modeSelect.value = "single";
        appendLog("Video detected: " + data.title);
      }

      appendLog("Resolutions: " + (data.resolutions || []).join(", "));
      statusBox.textContent = "Analysis completed";
    } catch (err) {
      statusBox.textContent = "Error";
      titleBox.textContent = "Analysis failed";
      appendLog("ERROR: " + err.message);
      console.error(err);
    }
  }

  async function startDownload() {
    const url = (urlInput.value || "").trim();
    const resolution = resolutionSelect.value || "best";
    const mode = modeSelect.value || "single";

    if (!url) {
      appendLog("There is no link to download.");
      statusBox.textContent = "Link missing";
      return;
    }

    appendLog("Requesting download at resolution: " + resolution);
    appendLog("Download mode: " + mode);
    appendLog("Folder on the server: " + destinationInput.value);
    statusBox.textContent = "Starting download...";

    try {
      const res = await fetch("/api/download", {
        method: "POST",
        headers: {
          "Content-Type": "application/json"
        },
        body: JSON.stringify({
          url: url,
          resolution: resolution,
          mode: mode
        })
      });

      const data = await res.json();

      if (!res.ok) {
        throw new Error(data.detail || "Could not start the download");
      }

      appendLog(data.message || "Download started");
      startStatusPolling();
    } catch (err) {
      statusBox.textContent = "Error";
      appendLog("ERROR: " + err.message);
      console.error(err);
    }
  }

  async function cancelDownload() {
    appendLog("Requesting cancellation...");

    try {
      const res = await fetch("/api/cancel", {
        method: "POST"
      });

      const data = await res.json();

      if (!res.ok) {
        throw new Error(data.detail || "Could not cancel");
      }

      if (data.cancelled) {
        appendLog("Cancellation sent.");
      } else {
        appendLog("There was no active download to cancel.");
      }
    } catch (err) {
      appendLog("ERROR while cancelling: " + err.message);
      console.error(err);
    }
  }

  async function refreshStatus() {
    try {
      const res = await fetch("/api/status");
      const data = await res.json();

      statusBox.textContent = data.status || "-";
      progressBox.textContent = String(Math.round(data.progress || 0)) + "%";
      speedBox.textContent = data.speed || "-";
      sizeBox.textContent = data.size || "-";
      queueBox.textContent = data.queue || "-";

      if (data.destination && destinationInput.value !== data.destination) {
        destinationInput.value = data.destination;
      }

      if (data.title) {
        titleBox.textContent = data.title;
      }

      // The server keeps only the last lines: their number stops changing, their text does not.
      const logText = (data.logs || []).join("\n");
      if (logText !== lastLogText) {
        updateLogContent(logText);
        lastLogText = logText;
      }

      if (data.running) {
        startStatusPolling();
      }

      if (!data.running && ["completed", "error", "idle", "cancelled"].includes(data.status)) {
        stopStatusPolling();
      }
    } catch (err) {
      console.error("Status refresh failed:", err);
    }
  }

  if (pasteBtn) {
    // Browsers only allow reading the clipboard over HTTPS or on localhost.
    if (navigator.clipboard?.readText) {
      pasteBtn.addEventListener("click", pasteClipboard);
    } else {
      pasteBtn.hidden = true;
    }
  }
  urlInput.addEventListener("input", resetMode);
  if (scanBtn) scanBtn.addEventListener("click", scanVideo);
  if (downloadBtn) downloadBtn.addEventListener("click", startDownload);
  if (cancelBtn) cancelBtn.addEventListener("click", cancelDownload);

  const versionBox = document.getElementById("version-box");
  const versionLink = document.getElementById("version-link");
  const versionBtn = document.getElementById("version-btn");

  function showVersion(data) {
    const when = data.checked_at
      ? " Checked: " + new Date(data.checked_at).toLocaleString() + "."
      : "";
    const news = data.available
      ? "A new version is available: " + data.latest + ". Update the container to install it."
      : data.checked_at ? "You have the latest version." : "Not checked yet.";
    versionBox.textContent = (data.error ? data.error + " " : "") + news + when;
    versionLink.hidden = !data.available;
    if (data.available) versionLink.href = data.url;
  }

  async function loadVersion(manual) {
    versionBtn.disabled = manual;
    if (manual) versionBox.textContent = "Checking...";
    try {
      const res = manual
        ? await fetch("/api/version/check", { method: "POST" })
        : await fetch("/api/version");
      if (!res.ok) throw new Error(res.status);
      showVersion(await res.json());
    } catch (err) {
      versionBox.textContent = "Could not check. Try again.";
      console.error(err);
    } finally {
      versionBtn.disabled = false;
    }
  }

  versionBtn.addEventListener("click", () => loadVersion(true));
  loadVersion(false);
  setInterval(() => loadVersion(false), 10 * 60 * 1000);

  appendLog("Page ready.");
  refreshStatus();
});
