import { createClient } from "https://esm.sh/@supabase/supabase-js@2.120.1";

const DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
const $ = (id) => document.getElementById(id);

function setStatus(msg, isError = false) {
  const el = $("status");
  el.textContent = msg;
  el.className = isError ? "error" : "";
}

// Turn a FastAPI `detail` (string, list of validation errors, or object) into plain text.
function detailText(detail) {
  if (detail == null) return "";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => (d && typeof d === "object" && d.msg
        ? `${Array.isArray(d.loc) ? d.loc.join(".") + ": " : ""}${d.msg}`
        : detailText(d)))
      .join("; ");
  }
  try { return JSON.stringify(detail); } catch { return String(detail); }
}

const cfg = window.CVTOOL_CONFIG;
if (!cfg || !cfg.supabaseUrl || !cfg.supabaseKey) {
  setStatus("Missing web/config.js — copy config.example.js", true);
} else {
  init(createClient(cfg.supabaseUrl, cfg.supabaseKey));
}

function init(supabase) {
  function show(session) {
    $("login").hidden = !!session;
    $("app").hidden = !session;
    $("user-email").textContent = session?.user?.email ?? "";
  }

  supabase.auth.getSession().then(({ data }) => show(data.session));
  supabase.auth.onAuthStateChange((_event, session) => show(session));

  $("send-link").addEventListener("click", async () => {
    const email = $("email").value.trim();
    if (!email) return setStatus("Enter your email.", true);
    const { error } = await supabase.auth.signInWithOtp({
      email,
      options: { shouldCreateUser: false, emailRedirectTo: location.origin },
    });
    if (error) setStatus(error.message, true);
    else setStatus("If that email is registered, a magic link is on its way.");
  });

  $("logout").addEventListener("click", async () => {
    await supabase.auth.signOut();
    $("results").replaceChildren();
    setStatus("");
  });

  $("copy-token").addEventListener("click", async () => {
    const { data } = await supabase.auth.getSession();
    if (!data.session) return setStatus("Not logged in.", true);
    try {
      await navigator.clipboard.writeText(data.session.access_token);
      setStatus("Access token copied.");
    } catch {
      setStatus("Could not copy to clipboard.", true);
    }
  });

  async function call(path, fields) {
    const file = $("cv").files[0];
    const jd = $("jd").value.trim();
    if (!file) return setStatus("Choose a CV file (.pdf or .docx).", true);
    if (!jd) return setStatus("Paste a job description.", true);

    const { data } = await supabase.auth.getSession();
    if (!data.session) {
      show(null);
      return setStatus("Session expired — log in again", true);
    }

    const body = new FormData();
    body.append("cv", file);
    body.append("job_description", jd);
    for (const [k, v] of Object.entries(fields || {})) body.append(k, v);

    const buttons = document.querySelectorAll("#app button");
    buttons.forEach((b) => (b.disabled = true));
    setStatus("Working… this can take a minute or two.");
    $("results").replaceChildren();
    try {
      const resp = await fetch(path, {
        method: "POST",
        headers: { Authorization: `Bearer ${data.session.access_token}` },
        body,
      });
      if (resp.status === 401) {
        show(null);
        setStatus("Session expired — log in again", true);
        return null;
      }
      if (resp.status === 429) {
        const secs = resp.headers.get("Retry-After");
        setStatus(secs ? `Rate limit reached. Try again in ${secs} seconds.` : "Rate limit reached. Try again later.", true);
        return null;
      }
      if (resp.status === 413) {
        setStatus("File is larger than 5 MB.", true);
        return null;
      }
      let json = null;
      try { json = await resp.json(); } catch { /* non-JSON body */ }
      if (!resp.ok) {
        setStatus(detailText(json?.detail ?? json?.message) || `Request failed (HTTP ${resp.status}).`, true);
        return null;
      }
      setStatus("");
      return json;
    } catch {
      setStatus("Network error. Is the gateway running?", true);
      return null;
    } finally {
      buttons.forEach((b) => (b.disabled = false));
    }
  }

  function heading(text) {
    const h = document.createElement("h2");
    h.textContent = text;
    $("results").appendChild(h);
  }

  function list(title, items) {
    heading(title);
    const ul = document.createElement("ul");
    for (const it of Array.isArray(items) ? items : []) {
      const li = document.createElement("li");
      li.textContent = typeof it === "string" ? it : detailText(it);
      ul.appendChild(li);
    }
    $("results").appendChild(ul);
  }

  function text(title, value) {
    heading(title);
    const pre = document.createElement("pre");
    pre.textContent = String(value ?? "");
    $("results").appendChild(pre);
  }

  function downloadLink(b64, filename) {
    const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
    const url = URL.createObjectURL(new Blob([bytes], { type: DOCX_MIME }));
    const a = document.createElement("a");
    a.href = url;
    a.download = filename || "download.docx";
    a.textContent = `Download ${a.download}`;
    const p = document.createElement("p");
    p.appendChild(a);
    $("results").appendChild(p);
    a.click();
  }

  $("btn-score").addEventListener("click", async () => {
    const r = await call("/api/score");
    if (!r) return;
    text("Score", `${r.score} / 100`);
    list("Matched keywords", r.matched_keywords);
    list("Missing keywords", r.missing_keywords);
    list("Strengths", r.strengths);
    list("Gaps", r.gaps);
    list("Suggestions", r.suggestions);
  });

  $("btn-rewrite").addEventListener("click", async () => {
    const r = await call("/api/rewrite");
    if (!r) return;
    list("Changes made", r.changes);
    downloadLink(r.docx_base64, r.filename);
  });

  $("btn-cover").addEventListener("click", async () => {
    const r = await call("/api/cover", { tone: $("tone").value });
    if (!r) return;
    text("Cover letter", r.letter);
    downloadLink(r.docx_base64, r.filename);
  });
}
