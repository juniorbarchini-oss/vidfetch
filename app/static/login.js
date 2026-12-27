const form = document.getElementById("login");
const error = document.getElementById("error");

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  error.textContent = "";
  try {
    const res = await fetch("/login", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-VidFetch": "1" },
      body: JSON.stringify({ password: document.getElementById("password").value }),
    });
    if (!res.ok) {
      error.textContent = (await res.json()).detail;
      return;
    }
    // Only goes back to a page of this same site.
    const next = new URL(new URLSearchParams(location.search).get("next") || "/", location.origin);
    location.replace(next.origin === location.origin ? next.pathname + next.search : "/");
  } catch {
    error.textContent = "The server is not responding. Try again.";
  }
});
