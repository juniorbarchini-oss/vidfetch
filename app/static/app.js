const $ = (id) => document.getElementById(id);
const url = $("url");
const quality = $("quality");
const notice = $("notice");

// --- server ---

async function ask(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-VidFetch": "1" },
    body: JSON.stringify(body),
  };
  let res;
  try {
    res = await fetch(path, options);
  } catch {
    throw new Error("The server is not responding. Try again.");
  }
  if (res.status === 401) {
    location.assign("/login");
    throw new Error("Log in with your password");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(typeof data.detail === "string" ? data.detail : "Something went wrong on the server.");
  }
  return data;
}

// --- pieces ---

function make(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

const button = (text, onclick, className = "secondary") => make("button", { type: "button", textContent: text, onclick, className });

function say(text, { bad = false, good = false, busy = false, buttons = [] } = {}) {
  notice.replaceChildren();
  notice.hidden = !text;
  notice.classList.toggle("bad", bad);
  notice.classList.toggle("good", good);
  notice.classList.toggle("busy", busy);
  if (text) notice.append(make("p", { textContent: text }), ...buttons);
}

const videos = (n) => (n === 1 ? "1 video" : n + " videos");

// --- add ---

const CUT = " The list is very long, so only its first videos are counted.";

let sending = false;

async function add(extra = {}) {
  // A shared link may come with text around it.
  const link = (url.value.match(/https?:\/\/\S+/) || [url.value.trim()])[0];
  if (!link) {
    say("Paste a link first.", { bad: true });
    url.focus();
    return;
  }
  if (sending) return;
  sending = true;
  $("send").disabled = true;
  const body = { url: link, quality: quality.value, ...extra };
  say(body.scope === "playlist" || /[?&]list=|\/@|\/channel\//.test(link) 
    ? "Asking YouTube which videos there are. This can take a while..." : "Adding...", { busy: true });
  try {
    answer(await ask("/api/add", body), extra);
  } catch (error) {
    say(error.message, { bad: true });
  } finally {
    sending = false;
    $("send").disabled = false;
  }
}

function answer(data, extra) {
  const no = button("No", () => say(""), "quiet");
  if (data.ask === "scope") {
    say("This video is inside a playlist. What do you want to download?", {
      buttons: [
        button("Only this video", () => add({ scope: "video" }), ""),
        button("The whole playlist", () => add({ scope: "playlist" })),
      ],
    });
  } else if (data.ask === "confirm" && data.new === 0) {
    say(`"${data.title}": you already have or have queued all its videos (${data.count}).` + (data.cut ? CUT : ""));
  } else if (data.ask === "confirm") {
    const some = data.new < data.count ? `, ${data.new} of them new` : "";
    say(`"${data.title}" has ${videos(data.count)}${some}.` + (data.cut ? CUT : ""), {
      buttons: [button("Download " + videos(data.new), () => add({ ...extra, confirmed: true }), ""), no],
    });
  } else if (data.ask === "again") {
    say("You already have this video.", {
      buttons: [button("Download again", () => add({ ...extra, again: true })), no],
    });
  } else {
    const skipped = data.skipped ? ` Skipped ${data.skipped} that you already had.` : "";
    say((data.added === 1 ? "Added to the queue." : videos(data.added) + " added to the queue.") + skipped, { good: true });
    url.value = "";
    url.focus({ preventScroll: true });
    refresh();
  }
}

$("add").addEventListener("submit", (event) => {
  event.preventDefault();
  add();
});
url.addEventListener("input", () => say(""));

quality.value = localStorage.getItem("quality") || "1080";
if (!quality.value) quality.value = "1080";
const hint = () => { $("quality-hint").hidden = quality.value !== "max"; };
quality.addEventListener("change", () => {
  localStorage.setItem("quality", quality.value);
  hint();
});
hint();

function fill(text) {
  url.value = text.trim();
  say("");
  $("send").focus();
}

// Browsers only allow reading the clipboard over HTTPS or on localhost.
if (navigator.clipboard?.readText) {
  $("paste").hidden = false;
  $("paste").addEventListener("click", async () => {
    try {
      fill(await navigator.clipboard.readText());
    } catch {
      say("The browser did not allow reading the clipboard. Paste the link by hand.", { bad: true });
    }
  });
}

document.addEventListener("dragover", (event) => event.preventDefault());
document.addEventListener("drop", (event) => {
  event.preventDefault();
  const text = event.dataTransfer.getData("text/uri-list") || event.dataTransfer.getData("text/plain");
  if (text) fill(text.split("\n")[0]);
});

// Arrival from the bookmark or the shortcut. Removed from the address so that reloading does not repeat it.
const shared = new URLSearchParams(location.search).get("url");
if (shared) {
  history.replaceState(null, "", "/");
  fill(shared);
} else if (matchMedia("(hover: hover)").matches) {
  url.focus();
}

const here = location.origin + "/?url=";
$("bookmarklet").href = `javascript:void(open(${JSON.stringify(here)}+encodeURIComponent(location.href)))`;
$("bookmarklet").addEventListener("click", (event) => {
  event.preventDefault();
  say("That button does not work here: drag it to the bookmarks bar.");
});
$("shortcut-url").textContent = here;

// --- queue ---

const speed = (bytes) => (bytes ? (bytes / 1e6).toFixed(1) + " MB/s" : "");
function size(bytes) {
  if (!bytes) return "";
  if (bytes >= 1e9) return (bytes / 1e9).toFixed(1) + " GB";
  return bytes >= 1e6 ? Math.round(bytes / 1e6) + " MB" : Math.ceil(bytes / 1e3) + " KB";
}
function timeLeft(seconds) {
  if (seconds == null) return "";
  const minutes = Math.ceil(seconds / 60);
  if (minutes <= 1) return "less than a minute left";
  return (minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`) + " left";
}
const qualityName = (name) => (name === "max" ? "Best available" : name + "p");

async function order(path) {
  try {
    await ask(path, {});
  } catch (error) {
    say(error.message, { bad: true });
  }
  refresh();
}

function card(job, status, ...extra) {
  const title = job.title || "Video " + job.video_id;
  const image = make("img", {
    src: `https://i.ytimg.com/vi/${job.video_id}/mqdefault.jpg`, alt: "", loading: "lazy", referrerPolicy: "no-referrer",
  });
  image.addEventListener("error", () => { image.style.visibility = "hidden"; });
  const about = [job.channel, job.picture || qualityName(job.quality)].filter(Boolean).join(" · ");
  return make("li", {},
    image,
    make("div", { className: "info" },
      make("p", { className: "title", textContent: title, title }),
      make("p", { className: "about", textContent: about }),
      ...status),
    ...extra);
}

function cancelButton(job) {
  const node = button("✕", () => order(`/api/jobs/${job.id}/cancel`), "icon");
  node.setAttribute("aria-label", "Cancel " + (job.title || job.video_id));
  node.title = "Cancel";
  return node;
}

// Each list is redrawn only when it changed, so as not to lose the focus or the open details.
const drawn = {};
function draw(id, data, cards, empty) {
  const now = JSON.stringify(data);
  if (drawn[id] === now) return;
  drawn[id] = now;
  const nodes = cards();
  $(id).replaceChildren(...(nodes.length ? nodes : [make("li", { className: "empty", textContent: empty })]));
}

let bar, barText;
function drawActive(job, waiting) {
  const { percent, speed: rate, downloaded, left, ...fixed } = job || {};
  draw("active", job ? fixed : waiting, () => {
    if (!job) return [];
    bar = make("progress", { max: 100 });
    bar.setAttribute("aria-label", "Progress");
    barText = make("p", { className: "about" });
    return [card(job, [bar, barText], ...(job.cancelling ? [] : [cancelButton(job)]))];
  }, waiting ? "Waiting a little before the next video, so that YouTube does not limit the connection." : "Nothing right now.");
  if (!job) return;
  bar.value = percent;
  barText.textContent = job.cancelling ? "Cancelling..."
    : percent >= 99 ? "Finishing..." : [percent + "%", size(downloaded), speed(rate), timeLeft(left)].filter(Boolean).join(" · ");
}

function recentCard(job) {
  if (job.status === "done") {
    const jellyfin = { sent: " · Sent to Jellyfin", pending: " · Jellyfin will be told soon" }[job.library] || "";
    const status = [make("p", { className: "good", textContent: "✓ Done" + jellyfin })];
    if (!job.copies?.length) return card(job, status);
    const names = job.copies.join("\n");
    status.push(make("p", { className: "about", textContent: "There is an old copy: " + job.copies.join(", ") }), button("Delete old copy", () => {
      if (confirm("Delete this for good?\n\n" + names)) order(`/api/jobs/${job.id}/delete-copies`);
    }));
    return card(job, status);
  }
  const failed = job.status === "error";
  const status = [make("p", { className: failed ? "bad" : "about", textContent: failed ? "✗ " + job.error : "Cancelled" })];
  if (failed && job.detail) {
    status.push(make("details", {}, make("summary", { textContent: "Details" }), make("pre", { textContent: job.detail })));
  }
  return card(job, status, button("Retry", () => order(`/api/jobs/${job.id}/retry`)));
}

const REASONS = {
  youtube: "YouTube is limiting this connection, because of too many requests in a short time.",
  network: "There is no connection to YouTube.",
  disk: "There is not enough space on the disk.",
  folder: "The downloads folder cannot be written. Check its permissions.",
};

function drawPaused({ paused, free }) {
  $("paused").hidden = !paused;
  draw("paused", paused && [paused, paused.kind === "disk" && size(free)], () => {
    if (!paused) return [];
    const when = paused.until && new Date(paused.until * 1000).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" });
    const next = `It will try again on ${when}` + (paused.kind === "disk"
      ? `, or as soon as there is ${size(paused.need)} free. Now there is ${size(free) || "nothing"}.` : ".");
    const early = paused.kind === "youtube" ? " Trying too soon can make it last longer." : "";
    return [
      make("p", { textContent: `The queue is paused. ${REASONS[paused.kind]} Nothing was lost. ${next}${early}` }),
      button("Resume now", () => order("/api/resume")),
    ];
  }, "");
}

function show(data) {
  drawActive(data.active, data.waiting && !data.paused && data.queued_total > 0);
  drawPaused(data);
  $("retry-all").hidden = data.failed < 2;
  $("retry-all").textContent = `Retry all (${data.failed})`;
  $("server").textContent = [data.free === null ? "" : (size(data.free) || "0 GB") + " free", data.ytdlp && "yt-dlp " + data.ytdlp]
    .filter(Boolean).join(" · ");
  const total = data.queued_total;
  $("queue-title").textContent = total ? `Queue (${total})` : "Queue";
  $("cancel-all").hidden = total === 0;
  draw("queue", [data.queued, total], () => {
    const cards = data.queued.map((job) => card(job, [], cancelButton(job)));
    const more = total - data.queued.length;
    if (more > 0) cards.push(make("li", { className: "empty", textContent: `And ${more} more.` }));
    return cards;
  }, "The queue is empty.");
  $("jellyfin").hidden = !data.jellyfin_error;
  $("jellyfin").textContent = data.jellyfin_error + " The videos are saved, and it will be tried again.";
  draw("recent", data.recent, () => data.recent.map(recentCard), "Your downloads will appear here.");
  document.title = data.active ? `${data.active.percent}% · VidFetch` : "VidFetch";
}

$("cancel-all").addEventListener("click", () => {
  if (confirm("Cancel the current download and everything in the queue?")) order("/api/jobs/cancel-all");
});

$("retry-all").addEventListener("click", () => order("/api/jobs/retry-failed"));

async function drawLog() {
  if (!$("log-panel").open) return;
  const log = $("log");
  const text = (await ask("/api/log")).lines.join("\n") || "No activity since it started.";
  if (text === log.textContent) return;
  const atEnd = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
  log.textContent = text;
  if (atEnd) log.scrollTop = log.scrollHeight;
}
$("log-panel").addEventListener("toggle", () => drawLog().catch(() => {}));

let timer;
let offline = false;
async function refresh() {
  clearTimeout(timer);
  let wait = 5000;
  try {
    const data = await ask("/api/jobs");
    show(data);
    await drawLog();
    if (data.active || data.queued_total) wait = 1500;
    if (offline) say("");
    offline = false;
  } catch (error) {
    // For example, while the container is being updated.
    if (!offline) say(error.message, { bad: true });
    offline = true;
  }
  clearTimeout(timer);
  if (!document.hidden) timer = setTimeout(refresh, wait);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
refresh();

// --- version and session ---

function showVersion(data) {
  const news = data.available
    ? `A new version is available: ${data.latest}. Update the container to install it.`
    : data.checked_at ? "You have the latest version." : "Not checked yet.";
  const when = data.checked_at ? ` Checked: ${new Date(data.checked_at).toLocaleString()}.` : "";
  $("version-box").textContent = (data.error ? data.error + " " : "") + news + when;
  $("version-link").hidden = !data.available;
  if (data.available) $("version-link").href = data.url;
}

async function loadVersion(manual) {
  if (manual) {
    $("version-btn").disabled = true;
    $("version-box").textContent = "Checking...";
  }
  try {
    showVersion(await (manual ? ask("/api/version/check", {}) : ask("/api/version")));
  } catch (error) {
    if (manual) $("version-box").textContent = error.message;
  } finally {
    $("version-btn").disabled = false;
  }
}
$("version-btn").addEventListener("click", () => loadVersion(true));
loadVersion(false);
setInterval(() => loadVersion(false), 10 * 60 * 1000);

$("logout")?.addEventListener("click", async () => {
  await ask("/logout", {}).catch(() => {});
  location.assign("/login");
});
