(() => {
  "use strict";

  const cfg = window.APP_CONFIG;
  const $ = (id) => document.getElementById(id);
  const form = $("form");
  const msg = $("msg");
  const ALLOWED = [".mp4", ".mov", ".mkv"];

  function say(text, kind) {
    msg.textContent = text;
    msg.className = "msg" + (kind ? " " + kind : "");
  }

  if (!cfg) {
    say("This site is not configured yet (config.js is missing).", "error");
    $("submit").disabled = true;
    return;
  }

  $("event-name").textContent = cfg.eventName || "Film festival";
  document.title = "Submit your film - " + (cfg.eventName || "");
  $("limits").textContent = ALLOWED.join(", ") + ", up to " + cfg.maxUploadMb + " MB";
  for (const name of cfg.categories) {
    const option = document.createElement("option");
    option.value = option.textContent = name;
    $("category").appendChild(option);
  }

  function upload(url, fields, file, onProgress) {
    return new Promise((resolve, reject) => {
      const data = new FormData();
      Object.entries(fields).forEach(([k, v]) => data.append(k, v));
      data.append("file", file); // S3 requires the file to be the last field

      const xhr = new XMLHttpRequest();
      xhr.open("POST", url);
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
      xhr.onload = () => (xhr.status >= 200 && xhr.status < 300 ? resolve() : reject(new Error("Upload was rejected (" + xhr.status + ").")));
      xhr.onerror = () => reject(new Error("Network error during upload."));
      xhr.send(data);
    });
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    say("");

    const file = $("video").files[0];
    if (!file) return say("Choose a video file first.", "error");
    if (!ALLOWED.some((ext) => file.name.toLowerCase().endsWith(ext))) {
      return say("Video must be " + ALLOWED.join(", ") + ".", "error");
    }
    if (file.size > cfg.maxUploadMb * 1024 * 1024) {
      return say("That file is over the " + cfg.maxUploadMb + " MB limit.", "error");
    }

    const payload = {
      teamName: $("teamName").value,
      filmTitle: $("filmTitle").value,
      email: $("email").value,
      category: $("category").value,
      teamSize: $("teamSize").value,
      fileName: file.name,
      website: $("website").value,
    };

    const button = $("submit");
    const bar = $("progress");
    button.disabled = true;
    try {
      say("Registering your film...");
      const res = await fetch(cfg.apiUrl + "/submissions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.error || "Could not register your film (" + res.status + ").");

      bar.classList.remove("hidden");
      say("Uploading video...");
      await upload(body.upload.url, body.upload.fields, file, (ratio) => {
        const pct = Math.round(ratio * 100);
        bar.firstElementChild.style.width = pct + "%";
        bar.setAttribute("aria-valuenow", String(pct));
      });

      say("Done. Your film was received. Reference: " + body.submissionId, "ok");
      form.reset();
    } catch (err) {
      say(err.message, "error");
    } finally {
      button.disabled = false;
    }
  });
})();
