// @ts-check
import { html } from "../html.js";

/**
 * The demonstration sign-in page has one local administrator entry point; role changes happen
 * afterward through explicitly labelled impersonation controls.
 * @param {import("../domain.js").Dataset} data
 * @param {{ error?: string|null, email?: string, signedOut?: boolean }} [opts]
 */
export function renderSignIn(data, { error = null, email = "", signedOut = false } = {}) {
  return html`
<main id="main" class="signin" tabindex="-1">
  <section class="signin-card" aria-labelledby="signin-title">
    <div class="signin-form-panel">
      <img class="logo" src="assets/profit-centres-logo.png" alt="Geidi Profit Centres" width="1916" height="661">
      <p class="signin-kicker">Profit Centres workspace</p>
      <h1 id="signin-title">Sign in to Profit Centres</h1>
      ${signedOut ? html`<p class="notice good" role="status">You have signed out. Simulated actions from that session were discarded.</p>` : ""}
      <p class="sub">Sign in with your demo work account. Once inside, use the impersonation controls to preview each role.</p>
      <form class="login-form" data-form="signin" novalidate>
        ${error ? html`<p class="notice bad" role="alert" id="signin-error">${error}</p>` : ""}
        <label for="signin-email">Work email</label>
        <input id="signin-email" name="email" type="email" inputmode="email" autocomplete="username" spellcheck="false"
          placeholder="name@example.test" value="${email}" ${error ? html`aria-invalid="true" aria-describedby="signin-error"` : ""}>
        <label for="signin-password">Password</label>
        <span class="password-field"><input id="signin-password" name="password" type="password" autocomplete="current-password"
          ${error ? html`aria-invalid="true" aria-describedby="signin-error"` : ""}><button type="button" class="password-toggle" data-action="toggle-password" aria-controls="signin-password" aria-label="Show password" aria-pressed="false" title="Show password"><svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M2.5 12s3.4-6 9.5-6 9.5 6 9.5 6-3.4 6-9.5 6-9.5-6-9.5-6Z M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z"/></svg></button></span>
        <button type="submit">Enter workspace</button>
      </form>
      <p class="signin-note">Demonstration only. Every demo account uses the shared demo password; this local prototype has no third-party login or server authentication.</p>
    </div>
  </section>
</main>
<div id="live" class="sr-only" aria-live="polite"></div>`;
}
