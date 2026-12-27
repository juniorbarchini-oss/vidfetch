console.log("VidFetch app.js cargado correctamente");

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
      option.textContent = item === "best" ? "Máxima disponible" : item + "p";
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

  // Con un enlace nuevo no se hereda "Playlist completa" del anterior.
  function resetMode() {
    modeSelect.value = "single";
  }

  async function pasteClipboard() {
    appendLog("Click en Pegar detectado.");
    try {
      const text = await navigator.clipboard.readText();
      if (text) {
        urlInput.value = text;
        resetMode();
        appendLog("URL pegada desde portapapeles.");
      } else {
        appendLog("El portapapeles está vacío.");
      }
    } catch (err) {
      appendLog("No se pudo leer el portapapeles.");
      console.error(err);
    }
  }

  async function scanVideo() {
    appendLog("Click en Analizar detectado.");

    const url = (urlInput.value || "").trim();
    if (!url) {
      appendLog("Falta el enlace.");
      statusBox.textContent = "Falta URL";
      return;
    }

    statusBox.textContent = "Analizando...";
    titleBox.textContent = "Analizando...";
    queueBox.textContent = "-";
    appendLog("Analizando URL: " + url);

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
        throw new Error(data.detail || "Error desconocido");
      }

      titleBox.textContent = data.title || "Sin título";
      setResolutions(data.resolutions || ["best"]);

      if (data.is_playlist) {
        queueBox.textContent = String(data.playlist_count || 0) + " elementos";
        modeSelect.value = "playlist";
        appendLog("Playlist detectada: " + data.title);
      } else {
        queueBox.textContent = "-";
        modeSelect.value = "single";
        appendLog("Video detectado: " + data.title);
      }

      appendLog("Resoluciones: " + (data.resolutions || []).join(", "));
      statusBox.textContent = "Análisis completado";
    } catch (err) {
      statusBox.textContent = "Error";
      titleBox.textContent = "Error al analizar";
      appendLog("ERROR: " + err.message);
      console.error(err);
    }
  }

  async function startDownload() {
    const url = (urlInput.value || "").trim();
    const resolution = resolutionSelect.value || "best";
    const mode = modeSelect.value || "single";

    if (!url) {
      appendLog("Falta URL para descargar.");
      statusBox.textContent = "Falta URL";
      return;
    }

    appendLog("Solicitando descarga en resolución: " + resolution);
    appendLog("Modo de descarga: " + mode);
    appendLog("Destino fijo del servidor: " + destinationInput.value);
    statusBox.textContent = "Iniciando descarga...";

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
        throw new Error(data.detail || "No se pudo iniciar la descarga");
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
    appendLog("Solicitando cancelación...");

    try {
      const res = await fetch("/api/cancel", {
        method: "POST"
      });

      const data = await res.json();

      if (!res.ok) {
        throw new Error(data.detail || "No se pudo cancelar");
      }

      if (data.cancelled) {
        appendLog("Cancelación enviada.");
      } else {
        appendLog("No había descarga activa para cancelar.");
      }
    } catch (err) {
      appendLog("ERROR al cancelar: " + err.message);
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

      // El servidor guarda solo las últimas líneas: la cantidad deja de cambiar, el texto no.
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
    // El navegador solo permite leer el portapapeles con HTTPS o en localhost.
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

  appendLog("Interfaz lista.");
  refreshStatus();
});
