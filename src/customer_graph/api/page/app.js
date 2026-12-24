// Chooses the view from the part of the address after "#".
import { customerList, customerPage } from "./customers.js";
import { h, shown } from "./dom.js";
import { askPage } from "./questions.js";
import { finishSignIn, get, isSignedIn, myName, signIn, signOut } from "./session.js";

const main = document.getElementById("main");
let status = null;

async function view() {
  const [path, query] = location.hash.slice(1).split("?");
  const [tab, id] = path.split("/");
  document.querySelectorAll("#tabs a").forEach((a) => {
    a.toggleAttribute("aria-current", a.hash === `#${tab || "ask"}`);
  });
  if (tab === "customers") return id ? customerPage(decodeURIComponent(id)) : customerList();
  return askPage(new URLSearchParams(query).get("q"), status.can_answer);
}

const failed = (problem) => h("p", { class: "problem", role: "alert" }, problem.message);

async function render() {
  try {
    main.replaceChildren(await view());
    window.scrollTo(0, 0);
  } catch (problem) {
    main.replaceChildren(failed(problem));
  }
}

async function start() {
  try {
    await finishSignIn();
    if (!isSignedIn()) {
      main.replaceChildren(
        h("section", { class: "welcome" }, h("h1", {}, "What do we know about our customers?"),
          h("p", {}, "Contracts, promises, cases and defects from five systems, with the source of every fact. You see what you may see in those systems."),
          h("button", { type: "button", onclick: signIn }, "Sign in")),
      );
      return;
    }
    status = await get("/v1/status");
    document.getElementById("tabs").hidden = false;
    document.getElementById("age").textContent = `Data of ${shown("as_of", status.as_of)} UTC`;
    document.getElementById("who").replaceChildren(myName(), " ", h("button", { type: "button", onclick: signOut }, "Sign out"));
    window.addEventListener("hashchange", render);
    await render();
  } catch (problem) {
    main.replaceChildren(failed(problem));
  }
}

await start();
