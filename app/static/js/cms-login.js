"use strict";
const button = document.getElementById("google-login");
const message = document.getElementById("login-message");
try {
  const [{initializeApp}, {getAuth, GoogleAuthProvider, signInWithPopup, setPersistence, inMemoryPersistence, signOut}] = await Promise.all([
    import("https://www.gstatic.com/firebasejs/12.6.0/firebase-app.js"),
    import("https://www.gstatic.com/firebasejs/12.6.0/firebase-auth.js")
  ]);
  const app = initializeApp(JSON.parse(document.getElementById("cms-firebase-config").textContent));
  const auth = getAuth(app);
  await setPersistence(auth, inMemoryPersistence);
  button.disabled = false;
  message.textContent = "Only approved email addresses can edit website content.";
  button.addEventListener("click", async () => {
    button.disabled = true;
    message.classList.remove("is-error");
    message.textContent = "Opening Google sign-in…";
    try {
      const provider = new GoogleAuthProvider();
      provider.setCustomParameters({prompt: "select_account"});
      const result = await signInWithPopup(auth, provider);
      const token = await result.user.getIdToken(true);
      const response = await fetch("/admin/api/session", {
        method: "POST", credentials: "same-origin",
        headers: {"Content-Type": "application/json", "X-ADP-CMS": "1"},
        body: JSON.stringify({idToken: token})
      });
      const data = await response.json();
      await signOut(auth);
      if (!response.ok) throw new Error(data.error || "Sign-in failed.");
      window.location.href = data.redirect;
    } catch (error) {
      try { await signOut(auth); } catch {}
      message.classList.add("is-error");
      message.textContent = error.code === "auth/popup-blocked" ? "Allow the Google sign-in pop-up in your browser, then try again." :
        error.code === "auth/popup-closed-by-user" ? "Sign-in was cancelled. You can try again." :
        error.code ? "Google sign-in did not complete. Please try again or contact your administrator." : error.message;
      button.disabled = false;
    }
  });
} catch {
  message.classList.add("is-error");
  message.textContent = "Google sign-in is currently unavailable. Please try again or contact the administrator.";
}
