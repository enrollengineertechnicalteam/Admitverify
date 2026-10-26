/**
 * Google Apps Script web app that sends AdmitVerify's emails from the Google account that owns the script.
 *
 * Set up (about two minutes):
 *   1. Go to https://script.google.com, create a New project and paste this whole file over Code.gs.
 *   2. Project Settings (gear) > Script properties > Add script property:  SECRET = a long random string.
 *      Put the same string in the app's .env as GMAIL_WEBHOOK_SECRET.
 *   3. Deploy > New deployment > type "Web app":  Execute as "Me",  Who has access "Anyone".  Authorise when asked.
 *   4. Copy the Web app URL (ends in /exec) into the app's .env as GMAIL_WEBHOOK_URL, then restart the api.
 *
 * After you edit this script, use Deploy > Manage deployments > Edit > New version, or the old code keeps running.
 *
 * The app POSTs JSON: { secret, to, subject, text, html, from_name } and expects JSON back: { ok: true } or { ok: false, error: "..." }.
 * Gmail limits how many people one account can mail per day (about 100 for a free account, 1500 for Google Workspace).
 */
function doPost(e) {
  try {
    var m = JSON.parse(e.postData.contents);
    var secret = PropertiesService.getScriptProperties().getProperty("SECRET");
    if (!secret || m.secret !== secret) return reply({ ok: false, error: "bad secret" });
    if (!m.to || !m.subject) return reply({ ok: false, error: "missing to or subject" });
    GmailApp.sendEmail(m.to, m.subject, m.text || "", { htmlBody: m.html, name: m.from_name || "EnrollEngineer" });
    return reply({ ok: true });
  } catch (err) {
    return reply({ ok: false, error: String(err) });
  }
}

function reply(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
