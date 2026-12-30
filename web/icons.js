/* Mindspace — the icon set, and plain words for what each tool does.
   Icons are 20 × 20 line drawings with a 1.5 px stroke, drawn for this app. */
"use strict";

// What things are called on this computer. The server says which one it is (data-os on <html>).
const WINDOWS = document.documentElement.dataset.os === "windows";
const OS = WINDOWS ? { pc: "PC", name: "Windows", trash: "Recycle Bin", keys: "Windows Credential Manager", editor: "Notepad" }
  : { pc: "Mac", name: "macOS", trash: "Trash", keys: "macOS Keychain", editor: "TextEdit" };

const ICONS = {
  mic: '<rect x="7.5" y="2.5" width="5" height="9" rx="2.5"/><path d="M4.5 9.5a5.5 5.5 0 0 0 11 0M10 15v2.5"/>',
  wave: '<path d="M3.5 8.4v3.2M6.8 5.4v9.2M10 3.2v13.6M13.2 6.4v7.2M16.5 8.4v3.2"/>',
  micoff: '<path d="M12.5 8.5V5a2.5 2.5 0 0 0-4.6-1.3M7.5 7.5V9a2.5 2.5 0 0 0 3.9 2.1M4.5 9.5a5.5 5.5 0 0 0 9 4.2M15.5 9.5c0 .7-.1 1.3-.4 1.9M10 15v2.5M3.5 3.5l13 13"/>',
  keyboard: '<rect x="2.5" y="5" width="15" height="10" rx="2"/><path d="M5.5 8h.1M8.5 8h.1M11.5 8h.1M14.5 8h.1M7 12h6"/>',
  panel: '<rect x="2.8" y="4" width="14.4" height="12" rx="2"/><path d="M12 4v12"/>',
  send: '<path d="M10 15.5v-11M5.2 9.3 10 4.5l4.8 4.8"/>',
  sliders: '<path d="M3 6.2h7.2M15.8 6.2H17M3 13.8h1.2M9.8 13.8H17"/><circle cx="13" cy="6.2" r="2.3"/><circle cx="7" cy="13.8" r="2.3"/>',
  gauge: '<path d="M4 15.2a7.5 7.5 0 1 1 12 0"/><path d="m10 11.5 3-4"/><circle cx="10" cy="11.8" r="1.1"/>',
  close: '<path d="m5.5 5.5 9 9M14.5 5.5l-9 9"/>',
  check: '<path d="m4.5 10.6 3.6 3.6 7.4-8.2"/>',
  plus: '<path d="M10 4.5v11M4.5 10h11"/>',
  play: '<path d="M7 4.8v10.4L15.2 10z"/>',
  down: '<path d="m5.5 8 4.5 4.5L14.5 8"/>',
  alert: '<path d="M10 3.4 17.2 16H2.8z"/><path d="M10 8.2v3.4M10 13.7v.1"/>',
  shield: '<path d="M10 2.6 16 5v4.6c0 3.7-2.5 6.4-6 7.8-3.5-1.4-6-4.1-6-7.8V5z"/>',
  chip: '<rect x="5.5" y="5.5" width="9" height="9" rx="2"/><path d="M8 2.8v2.7M12 2.8v2.7M8 14.5v2.7M12 14.5v2.7M2.8 8h2.7M2.8 12h2.7M14.5 8h2.7M14.5 12h2.7"/>',
  team: '<circle cx="7.5" cy="7" r="2.7"/><path d="M2.6 16c.4-2.9 2.3-4.5 4.9-4.5s4.5 1.6 4.9 4.5M12.8 4.6a2.6 2.6 0 0 1 0 4.8M14.4 11.8c1.6.6 2.7 2 3 4.2"/>',
  key: '<circle cx="7" cy="13" r="3.4"/><path d="m9.5 10.5 6.7-6.7M13.2 6.8l2.2 2.2"/>',
  lock: '<rect x="4.5" y="9" width="11" height="7.6" rx="2"/><path d="M7 9V6.4a3 3 0 0 1 6 0V9"/>',
  globe: '<circle cx="10" cy="10" r="7"/><path d="M3 10h14M10 3c2 2 3 4.4 3 7s-1 5-3 7c-2-2-3-4.4-3-7s1-5 3-7z"/>',
  file: '<path d="M5.5 2.8h6L15 6.3v10.9H5.5zM11.3 2.8v3.7H15"/>',
  calendar: '<rect x="3.5" y="4.5" width="13" height="12" rx="2"/><path d="M3.5 8.3h13M7 2.8v3M13 2.8v3"/>',
  window: '<rect x="2.8" y="4" width="14.4" height="12" rx="2"/><path d="M2.8 7.4h14.4"/>',
  terminal: '<rect x="2.8" y="4" width="14.4" height="12" rx="2"/><path d="m6 8 2.4 2.2L6 12.4M10.4 12.6h3.4"/>',
  note: '<path d="M4 5.5h12M4 10h12M4 14.5h7"/>',
};

function ico(name, size = 16) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  for (const [k, v] of Object.entries({ class: "ico", viewBox: "0 0 20 20", width: size, height: size, fill: "none", stroke: "currentColor",
    "stroke-width": 1.5, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" })) s.setAttribute(k, v);
  s.innerHTML = ICONS[name] || "";
  return s;
}

// tool: [while it runs, once it's done, icon]
const TOOL_WORDS = {
  web_search: ["Searching the web", "Searched the web", "globe"], web_open: ["Opening a page", "Opened a page", "globe"],
  web_look: ["Looking over the page", "Looked over the page", "globe"], web_read: ["Reading the page", "Read the page", "globe"],
  web_click: ["Clicking on the page", "Clicked on the page", "globe"], web_type: ["Typing on the page", "Typed on the page", "globe"],
  web_select: ["Choosing an option", "Chose an option", "globe"], web_scroll: ["Scrolling the page", "Scrolled the page", "globe"],
  web_back: ["Going back a page", "Went back a page", "globe"], web_screenshot: ["Viewing the page", "Viewed the page", "globe"],
  look: ["Reading the window", "Read the window", "window"], open_app: ["Opening an app", "Opened an app", "window"],
  click: ["Clicking", "Clicked", "window"], type: ["Typing", "Typed", "window"], keys: ["Pressing keys", "Pressed keys", "window"],
  menu: ["Using the menu", "Used the menu", "window"], scroll: ["Scrolling", "Scrolled", "window"],
  screenshot: ["Taking a screenshot", "Took a screenshot", "window"], apps: ["Checking open apps", "Checked open apps", "window"],
  open_url: ["Opening a link", "Opened a link", "window"], open_file: ["Opening a file", "Opened a file", "file"],
  clipboard: ["Using the clipboard", "Used the clipboard", "note"], wait: ["Waiting", "Waited", "window"],
  find_files: ["Searching your files", "Searched your files", "file"], list_folder: ["Looking in a folder", "Looked in a folder", "file"],
  read_file: ["Reading a file", "Read a file", "file"], write_file: ["Writing a file", "Wrote a file", "file"],
  move_to_trash: [`Moving to the ${OS.trash}`, `Moved to the ${OS.trash}`, "file"],
  calendar_events: ["Checking the calendar", "Checked the calendar", "calendar"], add_event: ["Adding an event", "Added an event", "calendar"],
  reminders: ["Checking reminders", "Checked reminders", "calendar"], add_reminder: ["Adding a reminder", "Added a reminder", "calendar"],
  new_note: ["Writing a note", "Wrote a note", "note"], draft_email: ["Drafting an email", "Drafted an email", "note"],
  shell: ["Running a command", "Ran a command", "terminal"],
};
const toolDoing = (t) => TOOL_WORDS[t]?.[0] || t.replace(/_/g, " ");
const toolDid = (t) => TOOL_WORDS[t]?.[1] || t.replace(/_/g, " ");
const toolIcon = (t) => TOOL_WORDS[t]?.[2] || "window";

const TOOL_ARGS = ["url", "query", "path", "name", "app", "combo", "find", "text", "title", "command", "start", "agent"];
/** The one argument worth showing: the address, the search, the file… */
/** Paths in your own home folder read better as ~/…, and a screenshot then doesn't show your user name. */
let HOME = "";
const tidyPath = (s) => (HOME ? s.split(HOME).map((part, i) => (i ? (/^[\w.-]/.test(part) ? HOME : "~") : "") + part).join("") : s);
function toolArg(args, max = 60) {
  if (!args || typeof args !== "object") return "";
  const key = TOOL_ARGS.find((k) => typeof args[k] === "string" && args[k]) || Object.keys(args).find((k) => typeof args[k] === "string");
  const v = tidyPath(key ? args[key] : "").replace(/^https?:\/\/(www\.)?/, "").replace(/\s+/g, " ");
  return v.length > max ? v.slice(0, max - 1) + "…" : v;
}
const fmtMs = (ms) => (ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`);
