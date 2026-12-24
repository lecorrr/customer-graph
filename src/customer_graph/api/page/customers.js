// The list of customers and the brief about one of them. No model is involved.
import { h, link, shown, words } from "./dom.js";
import { picture } from "./picture.js";
import { get } from "./session.js";

export async function customerList() {
  const customers = await get("/v1/customers");
  const most = Math.max(1, ...customers.map((customer) => customer.risk_points));
  const row = (customer) => {
    const bar = h("span", { class: "bar" });
    bar.style.width = `${(customer.risk_points / most) * 100}%`;
    return h(
      "tr",
      {},
      h("td", {}, h("a", { href: `#customers/${encodeURIComponent(customer.id)}` }, customer.name)),
      h("td", {}, customer.country ?? "–"),
      h("td", { class: "number" }, shown("tier", customer.tier)),
      h("td", { class: "number" }, String(customer.risk_points)),
      h("td", { class: "bars" }, bar),
      h("td", {}, shown("renewal", customer.renewal)),
      h("td", {}, shown("last_notice_day", customer.last_notice_day)),
    );
  };
  const body = h("tbody", {}, customers.map(row));
  const filter = (event) => {
    const wanted = event.target.value.toLowerCase();
    body.replaceChildren(...customers.filter((customer) => customer.name.toLowerCase().includes(wanted)).map(row));
  };
  const heads = ["Customer", "Country", "Tier", "Risk points", "", "Renewal closes", "Last day for notice"];
  return h(
    "section",
    { class: "wide" },
    h("h1", {}, "Customers"),
    h("p", { class: "note" }, "Risk points add up the signals you may see. A colleague can see other ones."),
    h("input", { type: "search", placeholder: "Filter by name", "aria-label": "Filter by name", oninput: filter }),
    h("div", { class: "scroll" }, h("table", {}, h("thead", {}, h("tr", {}, heads.map((text) => h("th", {}, text)))), body)),
  );
}

// These ids tell a person nothing. The column after them opens the record instead.
const BARE_IDS = new Set(["opportunity", "signal", "promise", "contact", "document"]);

function table(section, links) {
  const from = BARE_IDS.has(section.columns[0]) ? 1 : 0;
  const cells = (row) =>
    row.slice(from).map((value, n) => {
      const text = shown(section.columns[n + from], value);
      const key = n === 0 ? 0 : n + from;
      const url = section.labels[key] && links[`${section.labels[key]}/${row[key]}`];
      const kind = typeof value === "number" ? "number" : text.length <= 24 ? "short" : null;
      return h("td", { class: kind }, url ? link(url, text) : text);
    });
  return h(
    "div",
    { class: "scroll" },
    h(
      "table",
      {},
      h("thead", {}, h("tr", {}, section.columns.slice(from).map((name) => h("th", {}, words(name))))),
      h("tbody", {}, section.rows.map((row) => h("tr", {}, cells(row)))),
    ),
  );
}

function facts(section, without = []) {
  const pairs = section.columns
    .map((name, i) => [name, section.rows[0][i]])
    .filter(([name, value]) => value !== null && !without.includes(name));
  return h("dl", {}, pairs.map(([name, value]) => h("div", {}, h("dt", {}, words(name)), h("dd", {}, shown(name, value)))));
}

export async function customerPage(id) {
  const path = `/v1/customers/${encodeURIComponent(id)}`;
  const [brief, surroundings] = await Promise.all([get(path), get(`${path}/graph`)]);
  const [about, ...sections] = brief.sections;
  const name = about.rows[0][about.columns.indexOf("name")];
  const question = `How is ${name} doing, and what should I prepare for the next meeting?`;
  return h(
    "section",
    { class: "wide" },
    h("p", {}, h("a", { href: "#customers" }, "← All customers")),
    h("h1", {}, name),
    facts(about, ["name"]),
    h("p", {}, h("a", { class: "button", href: `#ask?q=${encodeURIComponent(question)}` }, "Ask about this customer")),
    h("h2", {}, "What is connected"),
    h("div", { class: "scroll picture" }, picture(surroundings, brief.links)),
    sections.map((section) => [
      h("h2", {}, words(section.name)),
      section.rows.length === 0
        ? h("p", { class: "note" }, "Nothing, or nothing you may see.")
        : section.name === "contract" && section.rows.length === 1
          ? facts(section)
          : table(section, brief.links),
      section.is_cut_off && h("p", { class: "note" }, "There are more than these."),
    ]),
  );
}
