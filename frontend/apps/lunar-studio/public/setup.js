function showStartupError() {
  const startup = document.getElementById("lunar-agent-startup");
  if (!startup) return;
  startup.classList.add("app-startup--error");
  startup.setAttribute("aria-busy", "false");
  startup.querySelector(".app-startup__message").textContent =
    "Unable to load resources. Please reload the page to try again.";
  startup.querySelector(".app-startup__retry").hidden = false;
}

window.addEventListener(
  "error",
  function (event) {
    if (
      event.target instanceof HTMLScriptElement ||
      event instanceof ErrorEvent
    ) {
      showStartupError();
    }
  },
  true,
);
window.addEventListener("vite:preloadError", showStartupError);
