// In-app help: "?" tooltips on every field and action (hover, keyboard focus, Escape to close).
"use strict";

(function () {
  const tip = document.getElementById("help-tip");
  let current = null;

  function show(icon) {
    current = icon;
    tip.textContent = icon.dataset.help;
    tip.hidden = false;
    const r = icon.getBoundingClientRect();
    const left = Math.min(window.scrollX + r.left, window.scrollX + document.documentElement.clientWidth - 300);
    tip.style.left = Math.max(8, left) + "px";
    tip.style.top = window.scrollY + r.bottom + 6 + "px";
    icon.setAttribute("aria-describedby", "help-tip");
  }

  function hide() {
    if (current) current.removeAttribute("aria-describedby");
    current = null;
    tip.hidden = true;
  }

  document.querySelectorAll(".help").forEach(function (icon) {
    icon.setAttribute("tabindex", "0");
    icon.setAttribute("role", "button");
    icon.setAttribute("aria-label", "Help: " + icon.dataset.for);
    icon.addEventListener("mouseenter", function () { show(icon); });
    icon.addEventListener("mouseleave", hide);
    icon.addEventListener("focus", function () { show(icon); });
    icon.addEventListener("blur", hide);
    // Clicking "?" inside a label must not move focus to the input.
    icon.addEventListener("click", function (e) { e.preventDefault(); show(icon); });
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") hide();
  });
})();
