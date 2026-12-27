const $ = (id) => document.getElementById(id);
const status = (msg, cls) => { $("status").textContent = msg; $("status").className = cls || ""; };

fetch("/api/health").then(r => r.json()).then(h => {
  $("mock").hidden = !h.mock_mode;
  if (h.mock_mode) ROWS[0][1] = "Labels found to translate (demo: only marked, not translated)";
  $("meta").textContent = `v${h.version} · engine: ${h.engine_tag} · max upload ${h.limits.max_upload_mb} MB`;
}).catch(() => { $("meta").textContent = "API not reachable."; });

var ROWS = [
  ["X-Translated-Count", "Labels written by the translator"],
  ["X-Labels-Total", "Labels found in the drawing"],
  ["X-Labels-Translated", "Translated"],
  ["X-Reused-Approvals", "Taken from your reviewed sheet"],
  ["X-Labels-Preserved", "Kept on purpose (numbers, codes, scales)"],
  ["X-Labels-Needs-Review", "To review (short labels, *U blocks, tolerances, safety text)", true],
  ["X-Labels-Unsupported", "Not translated: unsupported (tables, dimension blocks, proxies)", true],
  ["X-Labels-Failed", "Not translated: failed", true],
  ["X-Gdt-Lossy-Count", "GD&T stacks to verify by hand", true],
  ["X-Proxy-Entity-Count", "Proxy entities (text not readable)", true],
  ["X-Coverage", "Coverage"],
  ["X-Validation", "Checks before delivery (passed_unverified: some entities could not be compared)"],
  ["X-Unverified-Entities", "Entities the checks could not compare", true],
];

$("form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = $("file").files[0];
  if (!f) return;
  const fd = new FormData();
  fd.append("file", f);
  fd.append("target_lang", $("target").value);
  const strict = $("strict").checked;
  if (strict) fd.append("require_complete", "true");
  const reviewed = $("review").files[0];
  if (reviewed) fd.append("review", reviewed);
  const pack = $("sheet").checked ? "review" : (strict ? "zip" : "");
  $("go").disabled = true; $("report").hidden = true;
  status("Translating… large drawings can take a minute.");
  try {
    const r = await fetch("/api/translate" + (pack ? "?manifest=" + pack : ""), { method: "POST", body: fd });
    // Delivered but not complete: the answer is a 409 that still carries the drawing and its manifest.
    const notMet = r.headers.get("X-Require-Complete") === "not_met";
    if (!r.ok && !notMet) {
      let detail = r.statusText;
      try { const j = await r.json(); detail = j.detail || j.error || JSON.stringify(j); } catch (_) {}
      throw new Error(`${r.status}: ${detail}`);
    }
    const blob = await r.blob();
    const name = (f.name.replace(/\.dxf$/i, "")) + "_" + $("target").value + (pack ? ".zip" : ".dxf");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = name; a.click();
    URL.revokeObjectURL(a.href);
    $("rows").innerHTML = "";
    for (const [h, label, risky] of ROWS) {
      const v = r.headers.get(h);
      if (v === null) continue;
      const tr = document.createElement("tr");
      const bad = (risky && Number(v) > 0) || (h === "X-Validation" && v !== "passed");
      tr.innerHTML = `<td>${label}</td><td class="${bad ? "risk" : ""}">${v}</td>`;
      $("rows").appendChild(tr);
    }
    $("report").hidden = false;
    if (notMet) status(`NOT COMPLETE: ${name} downloaded, but some labels or checks are still open. See the report below and the manifest in the ZIP.`, "err");
    else status(`Done: ${name} downloaded.`, "ok");
  } catch (e) {
    status(e.message, "err");
  } finally {
    $("go").disabled = false;
  }
});
