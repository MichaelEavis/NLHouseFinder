"use strict";
const $ = (id) => document.getElementById(id);
const KINDS = { room: "Room", studio: "Studio", apartment: "Apartment", house: "House" };
const INTERIORS = { shell: "Unfurnished shell", upholstered: "With flooring (gestoffeerd)", furnished: "Furnished" };
const TABS = { "": "Matches", interested: "Interested", responded: "Responded", viewing: "Viewing", hidden: "Hidden" };
let S = null, tab = "", limit = 60, editing = null, lastDraw = "";

function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value" || k === "checked") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false));
  return el;
}
const link = (url, props, ...kids) => h("a", { href: url.startsWith("https://") ? url : "#", target: "_blank", rel: "noopener noreferrer", ...props }, ...kids);
const money = (n) => "€" + n.toLocaleString("nl-NL");
function ago(t) {
  const m = Math.max(0, Math.round((S.now - t) / 60));
  if (m < 1) return "just now";
  if (m < 60) return `${m} min ago`;
  return m < 2880 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`;
}
function toast(msg) {
  $("toast").textContent = msg; $("toast").classList.add("on");
  clearTimeout(toast.t); toast.t = setTimeout(() => $("toast").classList.remove("on"), 5000);
}
async function post(path, data) {
  const r = await fetch("/api/" + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
  const d = await r.json();
  if (!r.ok) throw new Error(d.error);
}
async function load(force) {
  try {
    const r = await fetch("/api/state");
    if (!r.ok) throw new Error();
    S = await r.json();
  } catch {
    $("scan").textContent = "NLHouseFinder is not running. Start it again from its folder.";
    return;
  }
  status();
  const { now, next_scan, scanning, ...rest } = { ...S, listings: S.listings.map(({ contact, ...l }) => l) };
  const sig = JSON.stringify(rest);
  if (force || (sig !== lastDraw && !document.activeElement?.matches("#list input, #list select"))) { lastDraw = sig; draw(); }
  else for (const l of S.listings) {  // contact details arrive one by one: update just that line
    const el = $("contact-" + l.id);
    if (el && el.dataset.v !== JSON.stringify(l.contact)) el.replaceWith(contact(l));
  }
}
function status() {
  const active = S.searches.some((s) => s.active);
  const next = Math.max(1, Math.round((S.next_scan - S.now) / 60));
  $("scan").textContent = S.scanning ? "Checking sites…" : !active ? "" : S.scanned_at ? `Checked ${ago(S.scanned_at)}, next in ${next} min` : "Starting…";
  $("scanNow").disabled = S.scanning || !active;
}
async function showSite(id, on) {
  S.settings.hidden = S.settings.hidden.filter((x) => x !== id).concat(on ? [] : [id]);
  limit = 60;
  try { await post("settings", { hidden: S.settings.hidden }); } catch (e) { toast(e.message); }
  await load(true);
  $("show-" + id)?.focus();
}
function describe(s) {
  const b = [s.name !== s.cities.join(", ") && s.cities.join(", ")];
  if (s.min_price || s.max_price) b.push(s.max_price ? (s.min_price ? `${money(s.min_price)} to ${money(s.max_price)}` : `up to ${money(s.max_price)}`) : `from ${money(s.min_price)}`);
  if (s.min_area) b.push(`${s.min_area} m² or more`);
  if (s.min_bedrooms) b.push(`${s.min_bedrooms}+ bedrooms`);
  if (s.kinds.length) b.push(s.kinds.map((k) => KINDS[k].toLowerCase()).join(" or "));
  if (s.interiors.length) b.push(s.interiors.map((k) => INTERIORS[k].toLowerCase()).join(" or "));
  return b.filter(Boolean).join(", ") || "Any home";
}
function draw() {
  $("banner").hidden = !S.alert_error; $("banner").textContent = S.alert_error || "";
  $("searches").replaceChildren(...S.searches.map((s) => h("div", { class: "search" + (s.active ? "" : " off") }, h("b", {}, s.name), h("p", {}, describe(s)),
    h("div", {}, h("button", { class: "small", onclick: () => editSearch(s) }, "Edit"),
      h("button", { class: "small", onclick: () => saveSearches(S.searches.map((x) => x.id === s.id ? { ...x, active: !x.active } : x)) }, s.active ? "Pause" : "Resume")))));
  $("sources").replaceChildren(...S.sources.map((s) => {
    const off = S.settings.disabled.includes(s.id);
    let note = null;
    if (!off && s.error) note = s.pause_until > S.now ? `Paused until ${new Date(s.pause_until * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}: ${s.error}` : s.error;
    else if (!off && s.ok_at && !s.found && s.ever && !s.national) note = "Found homes before, now none. The site may have changed.";
    const shown = !S.settings.hidden.includes(s.id);
    return h("li", { class: shown ? null : "off" }, h("div", { class: "r" }, h("input", { type: "checkbox", id: "show-" + s.id, checked: shown, "aria-label": `Show homes from ${s.name}`, onchange: (e) => showSite(s.id, e.target.checked) }), link(s.home, {}, s.name), h("span", {}, off ? "off" : s.ok_at || s.error ? `${s.known} ${s.known === 1 ? "home" : "homes"}` : "not checked yet")), note && h("div", { class: "warn" }, note));
  }));
  const active = S.searches.filter((s) => s.active);
  $("manual").hidden = !active.length;
  $("manualLinks").replaceChildren(...[...new Map(active.flatMap((s) => s.cities.map((c) => [c.toLowerCase(), [c, s]]))).values()].flatMap(([c, s]) => {
    const slug = c.toLowerCase().normalize("NFD").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
    const range = s.min_price || s.max_price ? `${s.min_price || 0}-${s.max_price || 60000}` : "";
    return [link(`https://www.pararius.nl/huurwoningen/${slug}${range && "/" + range}`, {}, `Pararius ${c}`),
      link(`https://www.funda.nl/zoeken/huur?selected_area=${encodeURIComponent(JSON.stringify([slug]))}` + (range ? `&price=${encodeURIComponent(JSON.stringify(range))}` : ""), {}, `Funda ${c}`)];
  }));
  drawList();
}
function drawList() {
  const free = $("free").checked, paid = new Set(S.sources.filter((s) => s.paid).map((s) => s.id));
  const pool = S.listings.filter((l) => !free || !paid.has(l.source) || l.also.some((a) => !paid.has(a.source)));
  $("tabs").replaceChildren(...Object.entries(TABS).map(([k, v]) => h("button", { "aria-pressed": String(k === tab), onclick: () => { tab = k; limit = 60; drawList(); } }, `${v} ${pool.filter((l) => (l.stage || "") === k).length}`)));
  const rows = pool.filter((l) => (l.stage || "") === tab);
  const by = $("sort").value;
  if (by === "price") rows.sort((a, b) => (a.price ?? 1e9) - (b.price ?? 1e9));
  if (by === "area") rows.sort((a, b) => (b.area ?? 0) - (a.area ?? 0));
  if (!rows.length) return $("list").replaceChildren(empty());
  $("list").replaceChildren(...rows.slice(0, limit).map(item), ...(rows.length > limit ? [h("button", { onclick: () => { limit += 60; drawList(); } }, `Show more (${rows.length - limit})`)] : []));
}
function empty() {
  if (!S.searches.length) return h("div", { class: "empty" }, h("b", {}, "Where do you want to live?"), h("p", {}, "Add a search and NLHouseFinder starts checking right away."), h("button", { class: "primary", onclick: () => editSearch(null) }, "Add search"));
  if (tab) return h("div", { class: "empty" }, h("b", {}, `Nothing under ${TABS[tab]}`), h("p", {}, "Set a home's status in the Matches list to keep it here."));
  if (S.settings.hidden.length && S.scanned_at) return h("div", { class: "empty" }, h("b", {}, "No matches from the sites you show"), h("p", {}, "Tick more sites on the left to see their homes."));
  return h("div", { class: "empty" }, h("b", {}, S.scanning || !S.scanned_at ? "First check is running" : "No matches right now"), h("p", {}, S.scanning || !S.scanned_at ? "This can take a minute or two, because the sites are visited slowly on purpose." : "You get an alert when one appears. A higher rent or an extra city gives more results."));
}
// Huurportaal and Kamer.nl show resized copies of photos, which fail for some. Then try the original photo.
function original(url) {
  const k = /^(https:\/\/cdn\.kamer\.nl\/)[^/]+\/\d+x\d+\/(objectimage\/.+)$/.exec(url);
  if (k) return k[1] + k[2];
  const m = /^https:\/\/img\d*\.rentola\.com\/.*?\/(https%3A%2F%2F.+)$/i.exec(url);
  try { return m && decodeURIComponent(m[1]); } catch { return null; }
}
function photo(url) {
  return h("img", { src: url, alt: "", loading: "lazy", referrerpolicy: "no-referrer", onerror: (e) => {
    const next = original(e.target.src);
    if (next) e.target.src = next; else e.target.remove();
  } });
}
function item(l) {
  const src = (id) => S.sources.find((s) => s.id === id) || { name: id };
  const s = src(l.source);
  const isNew = !!l.fresh && S.now - l.first_seen < 86400;
  const save = (stage, note) => post("mark", { id: l.id, stage, note }).then(() => load(true)).catch((e) => toast(e.message));
  const facts = [KINDS[l.kind], l.area && `${l.area} m²`, l.bedrooms && `${l.bedrooms} bedroom${l.bedrooms > 1 ? "s" : ""}`, INTERIORS[l.interior], l.available && `available ${/^\d{4}-/.test(l.available) ? new Date(l.available).toLocaleDateString("nl-NL") : l.available.toLowerCase()}`];
  const seen = l.posted_days !== null ? (l.posted_days ? `posted ${l.posted_days} day${l.posted_days > 1 ? "s" : ""} ago` : "posted today") : `found ${ago(l.first_seen)}`;
  return h("article", { class: "item" },
    h("div", { class: "pic" }, "No photo", l.image && photo(l.image)),
    h("div", { class: "body" },
      h("div", { class: "top" }, h("h3", {}, link(l.url, {}, `${l.title}, ${l.city}`), isNew && h("span", { class: "tag" }, "New")),
        h("div", { class: "price" }, l.price ? money(l.price) : "Rent not stated", l.price_note && h("small", {}, l.price_note))),
      h("p", { class: "facts" }, facts.filter(Boolean).join(" · ")),
      h("p", { class: "meta" }, `${s.name}, ${seen}` + (s.paid ? ". Replying may need a paid account" : ""), ...l.also.flatMap((a) => [". Also on ", link(a.url, {}, src(a.source).name)])),
      contact(l),
      h("div", { class: "do" }, link(l.url, { class: "btn primary" }, "Open"), h("button", { onclick: () => copyLetter(l, s.name) }, "Copy letter"),
        h("select", { "aria-label": "Status", onchange: (e) => save(e.target.value, l.note || "") }, ...Object.entries(TABS).map(([k, v]) => { const o = h("option", { value: k }, k ? v : "No status"); o.selected = k === (l.stage || ""); return o; })),
        l.stage ? h("input", { value: l.note || "", placeholder: "Note, saved when you leave the field", "aria-label": "Note", maxlength: 2000, onchange: (e) => save(l.stage, e.target.value) }) : h("button", { onclick: () => save("hidden", "") }, "Hide"))));
}
function letterFor(l, site) {
  const v = { adres: l.title, plaats: l.city, prijs: l.price ? money(l.price) : "de gevraagde huur", site };
  return S.settings.letter.replace(/\{(adres|plaats|prijs|site)\}/g, (_, k) => v[k]);
}
function contact(l) {
  const c = l.contact || {}, site = S.sources.find((s) => s.id === l.source)?.name || "";
  const kids = [];
  if (c.phone) kids.push(h("a", { href: "tel:" + c.phone.replace(/[^+\d]/g, "") }, c.phone));
  if (c.email) {
    const letter = letterFor(l, site), ready = !/\[[^\]]+\]/.test(letter);  // only a finished letter goes in the mail
    const mail = `mailto:${encodeURIComponent(c.email).replace("%40", "@")}?subject=${encodeURIComponent(`Interesse in ${l.title}, ${l.city}`)}`;
    const full = `${mail}&body=${encodeURIComponent(letter.replace(/\r?\n/g, "\r\n"))}`;
    kids.push(h("a", { href: ready && full.length < 2000 ? full : mail }, c.email));  // some mail apps fail on longer links
  }
  const line = kids.flatMap((k, i) => (i ? [" · ", k] : [k]));
  if (line.length && c.name) line.push(` (${c.name})`);
  return h("p", { class: "contact", id: "contact-" + l.id, "data-v": JSON.stringify(l.contact) }, h("b", {}, "Contact "), ...line,
    c.how && [line.length ? h("br") : null, link(c.reply || l.url, {}, c.how)]);
}
async function copyLetter(l, site) {
  const out = letterFor(l, site);
  try { await navigator.clipboard.writeText(out); } catch { return toast("The browser did not allow copying."); }
  toast(/\[[^\]]+\]/.test(out) ? "Copied, but it still has [brackets]. Fill those in under Letter." : "Letter copied");
}
function boxes(el, opts, on) { el.replaceChildren(...Object.entries(opts).map(([k, v]) => h("label", {}, h("input", { type: "checkbox", value: k, checked: on.includes(k) }), v))); }
const picked = (el) => [...el.querySelectorAll("input:checked")].map((i) => i.value);
async function saveSearches(list) { try { await post("searches", { searches: list }); await load(true); } catch (e) { toast(e.message); } }

function editSearch(s) {
  editing = s;
  const f = $("searchForm").elements, v = s || { unknown: true, kinds: [], interiors: [], cities: [] };
  for (const k of ["name", "min_price", "max_price", "min_area", "min_bedrooms"]) f[k].value = v[k] ?? "";
  f.cities.value = v.cities.join(", "); f.unknown.checked = v.unknown;
  boxes($("kinds"), KINDS, v.kinds); boxes($("interiors"), INTERIORS, v.interiors);
  $("delSearch").hidden = !s; $("searchForm").querySelector(".error").textContent = "";
  $("searchDlg").showModal();
}
function onSave(form, dlg, fn) {
  $(form).addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = $(form).querySelector(".error"); err.textContent = "";
    try { await fn($(form).elements); $(dlg).close(); await load(true); } catch (x) { err.textContent = x.message; }
  });
}
onSave("searchForm", "searchDlg", (f) => {
  const s = { id: editing?.id, active: editing?.active ?? true, cities: f.cities.value.split(","), unknown: f.unknown.checked, kinds: picked($("kinds")), interiors: picked($("interiors")) };
  for (const k of ["name", "min_price", "max_price", "min_area", "min_bedrooms"]) s[k] = f[k].value;
  if (editing && editing.name === editing.cities.join(", ").slice(0, 60) && s.name === editing.name) s.name = "";
  return post("searches", { searches: editing ? S.searches.map((x) => x.id === editing.id ? s : x) : [...S.searches, s] });
});
$("delSearch").onclick = async () => {
  if (!confirm(`Delete the search "${editing.name}"?`)) return;
  await saveSearches(S.searches.filter((x) => x.id !== editing.id)); $("searchDlg").close();
};
const saveSettings = (f) => post("settings", { interval: f.interval.value, desktop: f.desktop.checked, ntfy: f.ntfy.checked, ntfy_topic: f.ntfy_topic.value,
  disabled: S.sources.map((s) => s.id).filter((id) => !picked($("srcChecks")).includes(id)) });
onSave("setForm", "setDlg", saveSettings);
onSave("letterForm", "letterDlg", (f) => post("settings", { letter: f.letter.value }));
$("testAlert").onclick = async () => {
  const f = $("setForm").elements, err = $("setForm").querySelector(".error"); err.textContent = "";
  if (!f.desktop.checked && !f.ntfy.checked) { err.textContent = "Tick at least one kind of alert first."; return; }
  try { await saveSettings(f); await post("test", {}); toast("Test sent"); await load(true); } catch (e) { err.textContent = e.message; }
};
$("openSettings").onclick = () => {
  const f = $("setForm").elements, c = S.settings;
  f.interval.value = c.interval; f.desktop.checked = c.desktop; f.ntfy.checked = c.ntfy;
  f.ntfy_topic.value = c.ntfy_topic || "homes-" + [...crypto.getRandomValues(new Uint8Array(8))].map((b) => b.toString(16).padStart(2, "0")).join("");
  boxes($("srcChecks"), Object.fromEntries(S.sources.map((s) => [s.id, s.name])), S.sources.map((s) => s.id).filter((id) => !c.disabled.includes(id)));
  $("setForm").querySelector(".error").textContent = ""; $("setDlg").showModal();
};
$("openLetter").onclick = () => { $("letterForm").elements.letter.value = S.settings.letter; $("letterDlg").showModal(); };
$("addSearch").onclick = () => editSearch(null);
$("scanNow").onclick = async () => { try { await post("scan", {}); setTimeout(load, 400); } catch (e) { toast(e.message); } };
$("sort").onchange = $("free").onchange = () => drawList();
document.querySelectorAll("[data-close]").forEach((b) => { b.onclick = () => b.closest("dialog").close(); });
load(true); setInterval(() => { if (!document.hidden) load(); }, 5000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
