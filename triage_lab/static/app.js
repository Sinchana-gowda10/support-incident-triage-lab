// MobilityTrack UI (vanilla JS). Talks to the same API as Postman/newman.
"use strict";

let accessToken = null;

function setText(id, text, cls) {
  const el = document.getElementById(id);
  el.textContent = text;
  el.className = cls || "muted";
}

async function login() {
  const res = await fetch("/auth/token", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      client_id: document.getElementById("client-id").value,
      client_secret: document.getElementById("client-secret").value,
    }),
  });
  const body = await res.json();
  if (!res.ok) {
    setText("login-status", "Sign-in failed: " + body.error.code, "error");
    return;
  }
  accessToken = body.access_token;
  setText("login-status", "Signed in: firm " + body.firm_id + ", role " + body.role, "ok");
}

async function submitTravel() {
  if (!accessToken) await login();
  const payload = {
    employee_id: document.getElementById("employee-id").value,
    country: document.getElementById("country").value,
    start_date: document.getElementById("start-date").value,
    end_date: document.getElementById("end-date").value,
    purpose: document.getElementById("purpose").value,
  };
  const res = await fetch("/travel", {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: "Bearer " + accessToken },
    body: JSON.stringify(payload),
  });
  const body = await res.json();
  if (res.status === 201) {
    setText("submit-status", "Saved " + body.record_id + " (" + body.country + " " + body.start_date + " to " + body.end_date + ")", "ok");
  } else {
    setText("submit-status", "Error " + res.status + ": " + body.error.code + " - " + body.error.message, "error");
  }
}

async function showDays() {
  if (!accessToken) await login();
  const id = document.getElementById("lookup-id").value;
  const res = await fetch("/employees/" + encodeURIComponent(id) + "/travel", {
    headers: { Authorization: "Bearer " + accessToken },
  });
  const body = await res.json();
  const tbody = document.querySelector("#days-table tbody");
  tbody.innerHTML = "";
  if (!res.ok) {
    tbody.innerHTML = "<tr><td colspan=3>Error " + res.status + ": " + body.error.code + "</td></tr>";
    return;
  }
  for (const [country, days] of Object.entries(body.days_by_country)) {
    const tr = document.createElement("tr");
    const flag = days >= 183 ? "FLAG" : "";
    tr.innerHTML = "<td>" + country + "</td><td>" + days + "</td><td class='flag'>" + flag + "</td>";
    tbody.appendChild(tr);
  }
}

document.getElementById("login-btn").addEventListener("click", login);
document.getElementById("lookup-btn").addEventListener("click", showDays);
document.getElementById("submit-btn").addEventListener("click", submitTravel);
