"use strict";
window.ADPCMS = {
  async api(url, payload, method = "POST") {
    const options = {method, credentials: "same-origin", headers: {"X-ADP-CMS": "1"}};
    if (method !== "GET") {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(payload || {});
    }
    const response = await fetch(url, options);
    let result;
    try { result = await response.json(); }
    catch { throw new Error("The website editor returned an unexpected response. Please try again."); }
    if (!response.ok) {
      const err = new Error(result.error || "Something went wrong. Please try again.");
      err.status = response.status;
      throw err;
    }
    return result;
  },
  status(element, message, kind) {
    element.textContent = message;
    element.classList.toggle("is-error", kind === "error");
    element.classList.toggle("is-success", kind === "success");
  },
};
document.addEventListener("DOMContentLoaded", () => {
  const logout = document.getElementById("cms-logout");
  if (logout) logout.addEventListener("click", async () => {
    logout.disabled = true;
    try {
      const data = await window.ADPCMS.api("/admin/api/logout", {});
      window.location.href = data.redirect;
    } catch (err) {
      alert(err.message);
      logout.disabled = false;
    }
  });
});
