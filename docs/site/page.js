/* No telemetry, third-party scripts or automatic media playback. */
(() => {
  "use strict";
  const all = selector => [...document.querySelectorAll(selector)];
  const el = id => document.getElementById(id);
  const docs = "https://github.com/adrianweidig/sky_use/blob/main/docs/";
  const select = el("lang");
  const languages = window.SKY_LANG || {};
  const supports = key => Object.hasOwn(languages, key);
  const query = new URL(location.href);
  let locale = "en";

  function translate() {
    const t = key => languages[locale]?.[key] ?? languages.en?.[key];
    for (const node of all("[data-t]")) {
      const value = t(node.dataset.t);
      if (value) node.textContent = value;
    }
    for (const node of all("[data-label]")) {
      const value = t(node.dataset.label);
      if (value) node.setAttribute("aria-label", value);
    }
    for (const link of all('a[data-doc], a[data-t="docs"]')) {
      let file = link.dataset.doc || "getting-started.md";
      if (locale === "de" && ["studio.md","memory.md"].includes(file)) file = file.replace(".md",".de.md");
      if (locale === "it") file = link.dataset.docIt || (file === "getting-started.md" ? "studio.it.md" : file);
      link.href = docs + file;
    }
    for (const link of all('a[data-page]')) {
      if (link.dataset.page === "benchmarks/") {
        link.href = locale === "de" ? "benchmarks/de.html" : "benchmarks/";
        continue;
      }
      const url = new URL(link.dataset.page, location.href);
      url.searchParams.set("lang", locale);
      link.href = url.href;
    }
  }

  function showLanguage(value, persist) {
    locale = supports(value) ? value : "en";
    select.value = locale;
    document.documentElement.lang = locale === "zh" ? "zh-Hans" : locale;
    translate();
    const source = el("timing-source");
    if (source) source.href = docs + (locale === "de"
      ? "performance.md#acht-entscheidungen-auf-einmal" : "benchmark-issues.md#eight-text-decisions");
    if (persist) {
      const url = new URL(location.href);
      url.searchParams.set("lang", locale);
      history.replaceState(null, "", url);
    }
    document.dispatchEvent(new CustomEvent("sky-language", { detail: locale }));
  }
  select.addEventListener("change", () => showLanguage(select.value, true));
  const options = (navigator.languages || []).map(s => s.toLowerCase().split("-")[0]);
  showLanguage(query.searchParams.get("lang") || options.find(supports) || "en", false);
  if (!el("film")) return;

  const media = [
    ["skyuse-live.mp4", "skyuse-live.png", "liveNote", "live-evidence.md"],
    ["skyuse-studio.mp4", "skyuse-studio.png", "studioNote", "studio.md", "studio.it.md#tutorial"],
    ["skyuse-demo.mp4", "skyuse-poster.jpg", "gameNote", "video.md"],
    ["skyuse-listening.mp4", "skyuse-listening-poster.png", "voiceNote", "studio.md", "studio.it.md#ascolto"]
  ];
  const clipNames = ["live", "tutorial", "game", "voice"];
  const film = el("film");
  const start = el("start");
  const videos = all("[data-video]");
  let current = 0;
  let generation = 0;
  function showPoster() {
    if (!film.canPlayType("video/mp4")) return;
    film.controls = false;
    start.hidden = false;
  }
  function showControls() {
    start.hidden = true;
    film.controls = true;
  }
  function chooseClip(index) {
    if (index === current || !media[index]) return;
    current = index;
    generation++;
    const [file, poster, description, notes, notesIt] = media[index];
    const path = "media/" + file;
    film.pause();
    film.poster = "media/" + poster;
    film.src = path;
    film.load();
    el("mp4").href = path;
    el("notes").dataset.doc = notes;
    el("notes").dataset.docIt = notesIt || notes;
    el("caption").dataset.t = description;
    for (const button of videos) button.setAttribute("aria-pressed", String(+button.dataset.video === index));
    translate();
    showPoster();
  }
  for (const button of videos) button.addEventListener("click", () => {
    const index = +button.dataset.video;
    chooseClip(index);
    const url = new URL(location.href);
    if (index === 0) url.searchParams.delete("video");
    else url.searchParams.set("video", clipNames[index]);
    history.replaceState(null, "", url);
  });
  start.addEventListener("click", async () => {
    const own = generation;
    showControls();
    film.focus({preventScroll: true});
    try {
      await film.play();
    } catch {
      if (generation === own && !film.error) showPoster();
    }
  });
  film.addEventListener("error", showControls);
  film.addEventListener("play", showControls);
  showPoster();
  const clip = query.searchParams.get("video");
  chooseClip(clipNames.indexOf(clip));

  const systems = all("[data-os]");
  const command = el("command");
  const copy = el("copy");
  const label = copy.querySelector("span");
  const primary = el("download-setup");
  const pythonFile = command.textContent.split(" ").at(-1);
  const winFile = pythonFile.replace("SkyUse-", "SkyUse-Setup-").replace(".pyz", ".exe");
  let timer;
  function setCopyText(key) {
    label.dataset.t = key;
    translate();
  }
  function setAgentLink(system) {
    const home = system === "win" ? "${env:LOCALAPPDATA}/SkyUse"
      : system === "mac" ? "${userHome}/Library/Application Support/SkyUse"
      : "${userHome}/.local/share/SkyUse";
    const command = home + (system === "win" ? "/pipeline-venv/Scripts/python.exe" : "/pipeline-venv/bin/python");
    const entry = {name: "skyuse", type: "stdio", command,
      args: ["-I", "-B", "-X", "utf8", home + "/scripts/skytools.py"]};
    el("open-vscode").href = "vscode:mcp/install?" + encodeURIComponent(JSON.stringify(entry));
  }
  function setSystem(system) {
    setAgentLink(system);
    for (const button of systems) button.setAttribute("aria-pressed", String(button.dataset.os === system));
    const windows = system === "win";
    primary.href = el(windows ? "download-win" : "download-pyz").href;
    primary.querySelector("span").dataset.t = primary.hasAttribute("data-preparing")
      ? "release" : windows ? "setupWin" : "download";
    el("setup-requirements").dataset.t = windows ? "reqWin" : "reqLine";
    el("install-lead").dataset.t = windows ? "installWin" : "installLead";
    command.textContent = windows ? ".\\" + winFile : "python3.13 " + pythonFile;
    clearTimeout(timer);
    setCopyText("copy");
  }
  for (const button of systems) button.addEventListener("click", () => setSystem(button.dataset.os));
  const platform = navigator.userAgentData?.platform || navigator.platform;
  if (/mac/i.test(platform)) setSystem("mac");
  else if (/win/i.test(platform)) setSystem("win");
  else setSystem("linux");

  copy.addEventListener("click", async () => {
    const value = command.textContent;
    clearTimeout(timer);
    try {
      await navigator.clipboard.writeText(value);
      if (command.textContent !== value) return;
      setCopyText("copied");
    } catch {
      if (command.textContent !== value) return;
      const range = document.createRange();
      range.selectNodeContents(command);
      const selection = getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      setCopyText("copyFail");
    }
    timer = setTimeout(() => setCopyText("copy"), 2500);
  });
})();
