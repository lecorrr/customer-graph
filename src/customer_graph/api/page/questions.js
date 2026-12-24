// The conversation: questions, what is being looked up, and answers whose every claim shows its evidence.
import { h, link, shown, words } from "./dom.js";
import { ask } from "./session.js";

const EXAMPLES = [
  "Which renewals that close by the end of March are at risk, and why?",
  "What have we promised in writing that will not be delivered in time?",
  "Which customers are hit by defects that are not fixed yet?",
  "By when would each customer have to give notice in the next 90 days?",
];
const REMEMBERED = 3;
const turns = [];

function evidenceCard(item, number, quotes) {
  const where = [item.date, item.page && `page ${item.page}`].filter(Boolean).join(", ");
  const body = item.row
    ? h("dl", {}, Object.entries(item.row).map(([k, v]) => h("div", {}, h("dt", {}, words(k)), h("dd", {}, shown(k, v)))))
    : item.title
      ? [
          quotes.map((quote) => h("blockquote", {}, quote)),
          h("details", {}, h("summary", {}, "The whole passage"), h("p", { class: "passage" }, item.text)),
        ]
      : h("p", {}, item.text);
  return h(
    "li",
    { id: `evidence-${number}`, tabindex: "-1" },
    h("h3", {}, `${number}. ${item.title ?? (item.row ? "From the graph" : "Calculated")}`),
    where && h("p", { class: "note" }, where),
    body,
    h("p", { class: "sources" }, item.sources.filter((s) => s.url).map((s) => link(s.url, `${words(s.label)} ${s.title}`))),
    item.query && h("details", {}, h("summary", {}, "How it was asked"), h("code", {}, item.query)),
  );
}

function answerView({ answer, seconds, usd }) {
  const number = new Map(answer.evidence.map((item, i) => [item.id, i + 1]));
  const go = (n) => () => document.getElementById(`evidence-${n}`)?.focus();
  const quotes = (id) =>
    answer.claims.flatMap((claim) => claim.citations.filter((c) => c.evidence === id && c.quote).map((c) => c.quote));
  const chip = (id) => {
    const n = number.get(id);
    return h("button", { class: "chip", type: "button", "aria-label": `Evidence ${n}`, onclick: go(n) }, String(n));
  };
  return [
    answer.claims.map((claim) =>
      h("p", { class: "claim" }, claim.text, " ", [...new Set(claim.citations.map((c) => c.evidence))].map(chip)),
    ),
    answer.not_found && h("p", { class: "missing" }, answer.not_found),
    answer.dropped > 0 &&
      h("p", { class: "note" }, `${answer.dropped === 1 ? "1 statement was" : `${answer.dropped} statements were`} left out, because the evidence did not support it.`),
    answer.evidence.length > 0 && h("h2", {}, "Evidence"),
    h("ol", { class: "evidence" }, answer.evidence.map((item, i) => evidenceCard(item, i + 1, [...new Set(quotes(item.id))]))),
    h("p", { class: "note" }, `${seconds.toFixed(0)} s, $${usd.toFixed(3)}. Written by a language model, compared with its sources by code. Check it before you act on it.`),
  ];
}

const asText = ({ answer }) => [...answer.claims.map((claim) => claim.text), answer.not_found ?? ""].join(" ").trim();

export function askPage(question, canAnswer) {
  const talk = h("div", { class: "talk" }, turns.map((turn) => turn.view));
  const field = h("textarea", { rows: 2, maxlength: 2000, required: true, "aria-label": "Your question", placeholder: "Ask about your customers" });
  field.value = question ?? "";
  const button = h("button", { type: "submit" }, "Ask");
  const examples = h("ul", { class: "examples" }, EXAMPLES.map((text) => h("li", {}, h("button", { type: "button", onclick: () => run(text) }, text))));

  async function run(text) {
    const steps = h("ul", { class: "steps" });
    const result = h("div", {}, steps);
    const view = h("article", {}, h("h1", {}, text), result);
    examples.remove();
    talk.append(view);
    button.disabled = true;
    try {
      const earlier = turns.slice(-REMEMBERED).map((turn) => ({ question: turn.question, answer: turn.answer }));
      for await (const [name, data] of ask(text, earlier)) {
        if (name === "step") steps.append(h("li", {}, data.text));
        if (name === "error") throw new Error(data.message);
        if (name === "answer") {
          result.replaceChildren(...answerView(data).flat(2).filter(Boolean));
          turns.push({ question: text, answer: asText(data), view });
          field.value = "";
        }
      }
    } catch (problem) {
      result.append(h("p", { class: "problem", role: "alert" }, problem.message));
    } finally {
      button.disabled = false;
    }
  }

  const submit = (event) => {
    event.preventDefault();
    run(field.value.trim());
  };
  const enter = (event) => {
    if (event.key === "Enter" && !event.shiftKey && field.value.trim() && !button.disabled) submit(event);
  };
  field.addEventListener("keydown", enter);
  if (!canAnswer) {
    return h("section", {}, h("h1", {}, "Questions are switched off"), h("p", {}, "No language model is configured. The customers, their briefs and the MCP tools work without one."));
  }
  return h("section", {}, talk, turns.length === 0 && examples, h("form", { onsubmit: submit }, field, button));
}
