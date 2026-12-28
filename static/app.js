"use strict";
const $ = (id) => document.getElementById(id);
const KINDS = { room: "Room", studio: "Studio", apartment: "Apartment", house: "House" };
const INTERIORS = { shell: "Unfurnished shell", upholstered: "With flooring", furnished: "Furnished" };
const TABS = { "": "Matches", interested: "Interested", responded: "Responded", viewing: "Viewing", hidden: "Hidden" };
const MONTHS = ["jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec"];
const NO_ADDRESS = "Address not given";
let S = null, NL = {}, tab = "", limit = 60, editing = null, lastDraw = "";

// Text is written in English here and in index.html. nl.json has the Dutch, and {0} marks a value.
const T = (text, ...v) => ((dutch() && NL[text]) || text).replace(/\{(\d)\}/g, (_, i) => v[i]);
// Messages from the app itself: translate each part, numbers aside. Technical parts stay as they are.
const TM = (msg) => (msg || "").replace(/ValueError: /g, "").split(/(: )/).map((p) => {
  const whole = (t) => { const n = []; const key = t.replace(/\d+/g, (d) => `{${n.push(d) - 1}}`); return [key, n]; };
  const [key, n] = whole(p);
  return NL[key] ? T(key, ...n) : p.split("; ").map((q) => { const [k, m] = whole(q); return NL[k] ? T(k, ...m) : q; }).join("; ");
}).join("");
const words = fetch("/nl.json").then((r) => r.json()).then((d) => { NL = d; }).catch(() => {});
const fixed = [];  // the text in index.html
for (const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT); w.nextNode();) {
  const n = w.currentNode, text = n.data.trim();
  if (text) fixed.push(() => { n.data = n.data.replace(n.data.trim(), () => T(text)); });
}
for (const a of ["placeholder", "aria-label"]) for (const el of document.querySelectorAll(`[${a}]`)) {
  const text = el.getAttribute(a);
  fixed.push(() => el.setAttribute(a, T(text)));
}
function translatePage() {
  const lang = S.settings.lang;
  if (document.documentElement.lang === lang) return;
  document.documentElement.lang = $("lang").value = lang;
  fixed.forEach((f) => f());
}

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
const dutch = () => S?.settings.lang === "nl";
const money = (n) => "€" + n.toLocaleString(dutch() ? "nl-NL" : "en-GB");
const day = (d) => dutch() ? d.toLocaleDateString("nl-NL") : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
function ago(t) {
  const m = Math.max(0, Math.round((S.now - t) / 60));
  if (m < 1) return T("just now");
  if (m < 60) return T("{0} min ago", m);
  return m < 2880 ? T("{0} h ago", Math.round(m / 60)) : T("{0} days ago", Math.round(m / 1440));
}
// Sites write dates in their own way ("Per direct", "Jan 9, 2027", "9 januari 2027"): show them all alike.
function available(v) {
  if (/^(per direct|direct|immediately|now)$/i.test(v)) return T("available immediately");
  if (/overleg/i.test(v)) return T("available by arrangement");
  const t = v.replace(/^(vanaf|from) /i, ""), month = (w) => MONTHS.indexOf({ mar: "mrt", maa: "mrt", may: "mei", oct: "okt" }[w.slice(0, 3).toLowerCase()] || w.slice(0, 3).toLowerCase());
  const nl = /^(\d{1,2}) ([a-z]+)\.? (\d{4})$/i.exec(t), en = /^([a-z]+)\.? (\d{1,2}), (\d{4})$/i.exec(t), dmy = /^(\d{1,2})-(\d{1,2})-(\d{4})$/.exec(t), iso = /^(\d{4})-(\d{2})-(\d{2})/.exec(t);
  const d = nl ? [nl[3], month(nl[2]), nl[1]] : en ? [en[3], month(en[1]), en[2]] : iso ? [iso[1], iso[2] - 1, iso[3]] : dmy ? [dmy[3], dmy[2] - 1, dmy[1]] : null;
  if (d && d[1] >= 0) return T("available {0}", day(new Date(...d)));
  return dutch() ? T("available {0}", t.toLowerCase()) : T("available date on the home's page");  // the site's own Dutch words
}
function toast(msg) {
  $("toast").textContent = msg; $("toast").classList.add("on");
  clearTimeout(toast.t); toast.t = setTimeout(() => $("toast").classList.remove("on"), 5000);
}
async function post(path, data) {
  const r = await fetch("/api/" + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
  const d = await r.json();
  if (!r.ok) throw new Error(TM(d.error));
}
async function load(force) {
  try {
    const r = await fetch("/api/state");
    if (!r.ok) throw new Error();
    await words;
    S = await r.json();
  } catch {
    $("scan").textContent = T("NLHouseFinder is not running. Start it again from its folder.");
    return;
  }
  translatePage(); status();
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
  $("scan").textContent = S.scanning ? T("Checking sites…") : !active ? "" : S.scanned_at ? T("Checked {0}, next in {1} min", ago(S.scanned_at), next) : T("Starting…");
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
  if (s.min_price || s.max_price) b.push(s.max_price ? (s.min_price ? T("{0} to {1}", money(s.min_price), money(s.max_price)) : T("up to {0}", money(s.max_price))) : T("from {0}", money(s.min_price)));
  if (s.min_area) b.push(T("{0} m² or more", s.min_area));
  if (s.min_bedrooms) b.push(T("{0}+ bedrooms", s.min_bedrooms));
  if (s.kinds.length) b.push(s.kinds.map((k) => T(KINDS[k]).toLowerCase()).join(` ${T("or")} `));
  if (s.interiors.length) b.push(s.interiors.map((k) => T(INTERIORS[k]).toLowerCase()).join(` ${T("or")} `));
  return b.filter(Boolean).join(", ") || T("Any home");
}
function draw() {
  $("banner").hidden = !S.alert_error; $("banner").textContent = TM(S.alert_error);
  $("searches").replaceChildren(...S.searches.map((s) => h("div", { class: "search" + (s.active ? "" : " off") }, h("b", {}, s.name), h("p", {}, describe(s)),
    h("div", {}, h("button", { class: "small", onclick: () => editSearch(s) }, T("Edit")),
      h("button", { class: "small", onclick: () => saveSearches(S.searches.map((x) => x.id === s.id ? { ...x, active: !x.active } : x)) }, s.active ? T("Pause") : T("Resume"))))));
  $("sources").replaceChildren(...S.sources.map((s) => {
    const off = S.settings.disabled.includes(s.id);
    let note = null;
    if (!off && s.error) note = s.pause_until > S.now ? T("Paused until {0}", new Date(s.pause_until * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })) + ": " + TM(s.error) : TM(s.error);
    else if (!off && s.ok_at && !s.found && s.ever && !s.national) note = T("Found homes before, now none. The site may have changed.");
    const shown = !S.settings.hidden.includes(s.id);
    return h("li", { class: shown ? null : "off" }, h("div", { class: "r" }, h("input", { type: "checkbox", id: "show-" + s.id, checked: shown, "aria-label": T("Show homes from {0}", s.name), onchange: (e) => showSite(s.id, e.target.checked) }), link(s.home, {}, s.name), h("span", {}, off ? T("off") : s.ok_at || s.error ? (s.known === 1 ? T("{0} home", 1) : T("{0} homes", s.known)) : T("not checked yet"))), note && h("div", { class: "warn" }, note));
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
  $("tabs").replaceChildren(...Object.entries(TABS).map(([k, v]) => h("button", { "aria-pressed": String(k === tab), onclick: () => { tab = k; limit = 60; drawList(); } }, `${T(v)} ${pool.filter((l) => (l.stage || "") === k).length}`)));
  const rows = pool.filter((l) => (l.stage || "") === tab);
  const by = $("sort").value;
  if (by === "price") rows.sort((a, b) => (a.price ?? 1e9) - (b.price ?? 1e9));
  if (by === "area") rows.sort((a, b) => (b.area ?? 0) - (a.area ?? 0));
  if (!rows.length) return $("list").replaceChildren(empty());
  $("list").replaceChildren(...rows.slice(0, limit).map(item), ...(rows.length > limit ? [h("button", { onclick: () => { limit += 60; drawList(); } }, T("Show more ({0})", rows.length - limit))] : []));
}
function empty() {
  if (!S.searches.length) return h("div", { class: "empty" }, h("b", {}, T("Where do you want to live?")), h("p", {}, T("Add a search and NLHouseFinder starts checking right away.")), h("button", { class: "primary", onclick: () => editSearch(null) }, T("Add search")));
  if (tab) return h("div", { class: "empty" }, h("b", {}, T("Nothing under {0}", T(TABS[tab]))), h("p", {}, T("Set a home's status in the Matches list to keep it here.")));
  if (S.settings.hidden.length && S.scanned_at) return h("div", { class: "empty" }, h("b", {}, T("No matches from the sites you show")), h("p", {}, T("Tick more sites on the left to see their homes.")));
  return h("div", { class: "empty" }, h("b", {}, S.scanning || !S.scanned_at ? T("First check is running") : T("No matches right now")), h("p", {}, S.scanning || !S.scanned_at ? T("This can take a minute or two, because the sites are visited slowly on purpose.") : T("You get an alert when one appears. A higher rent or an extra city gives more results.")));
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
  const facts = [KINDS[l.kind] && T(KINDS[l.kind]), l.area && `${l.area} m²`, l.bedrooms && (l.bedrooms > 1 ? T("{0} bedrooms", l.bedrooms) : T("{0} bedroom", 1)), INTERIORS[l.interior] && T(INTERIORS[l.interior]), l.available && available(l.available)];
  const seen = l.posted_days !== null ? (l.posted_days > 1 ? T("posted {0} days ago", l.posted_days) : l.posted_days ? T("posted {0} day ago", 1) : T("posted today")) : T("found {0}", ago(l.first_seen));
  return h("article", { class: "item" },
    h("div", { class: "pic" }, T("No photo"), l.image && photo(l.image)),
    h("div", { class: "body" },
      h("div", { class: "top" }, h("h3", {}, link(l.url, {}, `${l.title === NO_ADDRESS ? T("Address not given") : l.title}, ${l.city}`), isNew && h("span", { class: "tag" }, T("New"))),
        h("div", { class: "price" }, l.price ? money(l.price) : T("Rent not stated"), l.price_note && h("small", {}, TM(l.price_note)))),
      h("p", { class: "facts" }, facts.filter(Boolean).join(" · ")),
      h("p", { class: "meta" }, `${s.name}, ${seen}` + (s.paid ? ". " + T("Replying may need a paid account") : ""), ...l.also.flatMap((a) => [`. ${T("Also on")} `, link(a.url, {}, src(a.source).name)])),
      contact(l),
      h("div", { class: "do" }, link(l.url, { class: "btn primary" }, T("Open")), h("button", { onclick: () => copyLetter(l, s.name) }, T("Copy letter")),
        h("select", { "aria-label": T("Status"), onchange: (e) => save(e.target.value, l.note || "") }, ...Object.entries(TABS).map(([k, v]) => { const o = h("option", { value: k }, k ? T(v) : T("No status")); o.selected = k === (l.stage || ""); return o; })),
        l.stage ? h("input", { value: l.note || "", placeholder: T("Note, saved when you leave the field"), "aria-label": T("Note"), maxlength: 2000, onchange: (e) => save(l.stage, e.target.value) }) : h("button", { onclick: () => save("hidden", "") }, T("Hide")))));
}
const letterKey = () => dutch() ? "letter" : "letter_en";  // each language has its own letter
function letterFor(l, site) {
  const address = l.title === NO_ADDRESS ? "" : l.title, rent = l.price ? money(l.price) : T("the asking rent");
  const v = { address, city: l.city, rent, site, adres: address, plaats: l.city, prijs: rent };
  return S.settings[letterKey()].replace(address ? /$^/ : / \{(adres|address)\}/g, "").replace(/\{(\w+)\}/g, (all, k) => v[k] ?? all);
}
function contact(l) {
  const c = l.contact || {}, site = S.sources.find((s) => s.id === l.source)?.name || "";
  const kids = [];
  if (c.phone) kids.push(h("a", { href: "tel:" + c.phone.replace(/[^+\d]/g, "") }, c.phone));
  if (c.email) {
    const letter = letterFor(l, site), ready = !/\[[^\]]+\]/.test(letter);  // only a finished letter goes in the mail
    const mail = `mailto:${encodeURIComponent(c.email).replace("%40", "@")}?subject=${encodeURIComponent(T("Interested in {0}", l.title === NO_ADDRESS ? l.city : `${l.title}, ${l.city}`))}`;
    const full = `${mail}&body=${encodeURIComponent(letter.replace(/\r?\n/g, "\r\n"))}`;
    kids.push(h("a", { href: ready && full.length < 2000 ? full : mail }, c.email));  // some mail apps fail on longer links
  }
  const line = kids.flatMap((k, i) => (i ? [" · ", k] : [k]));
  if (line.length && c.name) line.push(` (${T(c.name.replace(" Verhuurmakelaars", ""))})`);
  return h("p", { class: "contact", id: "contact-" + l.id, "data-v": JSON.stringify(l.contact) }, h("b", {}, T("Contact") + " "), ...line,
    c.how && [line.length ? h("br") : null, link(c.reply || l.url, {}, T(c.how))]);
}
async function copyLetter(l, site) {
  const out = letterFor(l, site);
  try { await navigator.clipboard.writeText(out); } catch { return toast(T("The browser did not allow copying.")); }
  toast(/\[[^\]]+\]/.test(out) ? T("Copied, but it still has [brackets]. Fill those in under Letter.") : T("Letter copied"));
}
function boxes(el, opts, on) { el.replaceChildren(...Object.entries(opts).map(([k, v]) => h("label", {}, h("input", { type: "checkbox", value: k, checked: on.includes(k) }), T(v)))); }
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
  if (!confirm(T('Delete the search "{0}"?', editing.name))) return;
  await saveSearches(S.searches.filter((x) => x.id !== editing.id)); $("searchDlg").close();
};
const saveSettings = (f) => post("settings", { interval: f.interval.value || S.settings.interval, desktop: f.desktop.checked, ntfy: f.ntfy.checked, ntfy_topic: f.ntfy_topic.value,
  disabled: S.sources.map((s) => s.id).filter((id) => !picked($("srcChecks")).includes(id)) });
onSave("setForm", "setDlg", saveSettings);
onSave("letterForm", "letterDlg", (f) => post("settings", { [letterKey()]: f.letter.value }));
$("testAlert").onclick = async () => {
  const f = $("setForm").elements, err = $("setForm").querySelector(".error"); err.textContent = "";
  if (!f.desktop.checked && !f.ntfy.checked) { err.textContent = T("Tick at least one kind of alert first."); return; }
  try { await saveSettings(f); await post("test", {}); toast(T("Test sent")); await load(true); } catch (e) { err.textContent = e.message; }
};
$("openSettings").onclick = () => {
  const f = $("setForm").elements, c = S.settings;
  f.interval.value = c.interval; f.desktop.checked = c.desktop; f.ntfy.checked = c.ntfy;
  f.ntfy_topic.value = c.ntfy_topic || "homes-" + [...crypto.getRandomValues(new Uint8Array(8))].map((b) => b.toString(16).padStart(2, "0")).join("");
  boxes($("srcChecks"), Object.fromEntries(S.sources.map((s) => [s.id, s.name])), S.sources.map((s) => s.id).filter((id) => !c.disabled.includes(id)));
  $("setForm").querySelector(".error").textContent = ""; $("setDlg").showModal();
};
$("lang").onchange = async (e) => { try { await post("settings", { lang: e.target.value }); } catch (x) { toast(x.message); } await load(true); };
$("openLetter").onclick = () => { $("letterForm").elements.letter.value = S.settings[letterKey()]; $("letterDlg").showModal(); };
$("addSearch").onclick = () => editSearch(null);
$("scanNow").onclick = async () => { try { await post("scan", {}); setTimeout(load, 400); } catch (e) { toast(e.message); } };
$("sort").onchange = $("free").onchange = () => drawList();
document.querySelectorAll("[data-close]").forEach((b) => { b.onclick = () => b.closest("dialog").close(); });
load(true); setInterval(() => { if (!document.hidden) load(); }, 5000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
