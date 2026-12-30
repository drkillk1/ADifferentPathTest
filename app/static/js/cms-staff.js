"use strict";
const staffConfig = JSON.parse(document.getElementById("cms-staff-state").textContent);
const staffMessage = document.getElementById("cms-staff-message");
const form = document.getElementById("cms-add-staff");
form.addEventListener("submit", async event => {
  event.preventDefault();
  const submit = form.querySelector("button");
  submit.disabled = true;
  try {
    await ADPCMS.api(staffConfig.addUrl, {email: document.getElementById("cms-email").value});
    location.reload();
  } catch (error) {
    ADPCMS.status(staffMessage, error.message, "error");
    submit.disabled = false;
  }
});
document.querySelectorAll(".cms-remove").forEach(button => button.addEventListener("click", async () => {
  if (!confirm("Remove editing access for " + button.dataset.email + "?")) return;
  button.disabled = true;
  try {
    await ADPCMS.api(staffConfig.removeUrl, {email: button.dataset.email});
    location.reload();
  } catch (error) {
    ADPCMS.status(staffMessage, error.message, "error");
    button.disabled = false;
  }
}));
