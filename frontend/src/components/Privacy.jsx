import React, { useEffect } from 'react';

// Accounts v1 (A04): the plain-language privacy page of ruling §6 (design/accounts/README.md @ 8f4f2cc).
// Google's branding page needs this URL (owner task 4). Update UPDATED when the text changes.
const UPDATED = 'December 27, 2026';
const CONTACT = 'jbeck22@gmail.com'; // owner decision, 2026-12-27 (ruling §7.3)

export default function Privacy() {
  useEffect(() => { document.title = 'Privacy · Serpe'; }, []);
  return <main className="privacy-page" aria-labelledby="privacy-title">
    <style>{`
      .privacy-page { min-height:100dvh; background:#FAF9F6; color:#111114; font:16px/24px -apple-system,"SF Pro Text",system-ui,sans-serif;
        padding:calc(24px + env(safe-area-inset-top)) 16px calc(40px + env(safe-area-inset-bottom)); }
      .privacy-page article { max-width:640px; margin:0 auto; }
      .privacy-page h1 { font:700 32px/36px "Barlow Semi Condensed",system-ui,sans-serif; margin:12px 0 4px; }
      .privacy-page h2 { font:600 20px/26px "Barlow Semi Condensed",system-ui,sans-serif; margin:28px 0 6px; }
      .privacy-page p, .privacy-page li { color:#2B2E33; margin:0 0 10px; }
      .privacy-page ul { padding-left:20px; margin:0 0 10px; }
      .privacy-page a { color:#14532D; }
      .privacy-back { display:inline-flex; align-items:center; min-height:44px; font-weight:600; text-decoration:none; }
      .privacy-updated { color:#62666B; font-size:14px; }
    `}</style>
    <article>
      <a className="privacy-back" href="/">← Back to Serpe</a>
      <h1 id="privacy-title">Privacy</h1>
      <p className="privacy-updated">Last updated {UPDATED}</p>

      <h2>What Serpe is</h2>
      <p>Serpe is a map of twisty roads for drivers. This page explains what we keep about you, and why.</p>

      <h2>Without an account</h2>
      <p>Nothing about you is stored on our servers. Roads you save stay in your browser on this device.</p>
      <p>Map tiles and searches go to our servers and to map providers, as they would for any website.</p>
      <p>To load roads, the app sends Serpe the area of the map you're looking at. When Serpe finds your location ("Locate me", which also runs when Serpe opens), it centres the map on a point rounded to about 1 km, not your exact position. When you use the "Drive time" filter, that rounded position is sent too. Serpe doesn't save any of this or link it to your account. Our hosting provider's request logs may briefly keep it.</p>

      <h2>With Google sign-in: what we store</h2>
      <ul>
        <li>Your Google account ID, name, email address and a link to your profile picture</li>
        <li>The roads you save, and when you saved them</li>
        <li>When you signed up and when you last signed in</li>
      </ul>

      <h2>What we don't do</h2>
      <p>We don't show ads, and we don't sell or share your data. We have no access to your Gmail, your contacts or anything else in your Google account. We ask Google only for basic profile information.</p>

      <h2>Cookies</h2>
      <p>One sign-in cookie keeps you signed in. Serpe uses no tracking or advertising cookies.</p>

      <h2>Deleting your data</h2>
      <p><b>Account → Delete account</b> removes everything listed above, immediately. Signing out removes the copy on that device. You can also remove Serpe from your Google account's <a href="https://myaccount.google.com/connections">connected apps</a>.</p>

      <h2>Where it's stored</h2>
      <p>Your data is stored with our database host, Render, in the United States. Deleted data can remain in Render's encrypted backups for a limited time before it ages out.</p>

      <h2>Contact</h2>
      <p>For privacy questions, email <a href={`mailto:${CONTACT}`}>{CONTACT}</a>.</p>

      <h2>Changes</h2>
      <p>If this page changes, the date at the top changes with it.</p>
    </article>
  </main>;
}
