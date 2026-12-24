// Builds elements. Text only ever becomes text, so nothing a document or a model says can run here.
const SVG = "http://www.w3.org/2000/svg";

function fill(element, attributes, children) {
  for (const [name, value] of Object.entries(attributes ?? {})) {
    if (value === null || value === undefined || value === false) continue;
    if (name.startsWith("on")) element.addEventListener(name.slice(2), value);
    else element.setAttribute(name, value === true ? "" : value);
  }
  element.append(...children.flat(3).filter((child) => child !== null && child !== undefined && child !== false));
  return element;
}

export const h = (tag, attributes, ...children) => fill(document.createElement(tag), attributes, children);
export const svg = (tag, attributes, ...children) => fill(document.createElementNS(SVG, tag), attributes, children);

// Only addresses that open a page. The server checks the same.
export function link(url, text) {
  if (!/^https?:\/\//.test(url ?? "")) return document.createTextNode(text);
  return h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, text);
}

// Columns whose own name does not read well.
const HEADINGS = {
  uplift_cap_pct: "Fee may rise by at most, %",
  p1_response_hours: "P1 answered within, hours",
  points: "Risk points",
};

export function words(name) {
  const text = HEADINGS[name] ?? name.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function shown(column, value) {
  if (value === null || value === undefined) return "–";
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (typeof value === "number") return value.toLocaleString("en-GB");
  if (Array.isArray(value)) return value.map((item) => shown(column, item)).join(", ");
  // "2026-12-04T09:12:00Z" is easier to read as "2026-12-04 09:12".
  return String(value).replace(/^(\d{4}-\d\d-\d\d)T(\d\d:\d\d).*$/, "$1 $2");
}
