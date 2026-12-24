// Opens the page as one of Larkmoor's people, walks through it and takes the pictures for the README.
// node scripts/page.mjs <address of the page> <e-mail> <folder for the pictures> [question]
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)("playwright");

const [address, email, folder, question] = process.argv.slice(2);
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 2 });
const problems = [];
page.on("console", (message) => message.type() === "error" && problems.push(message.text()));
page.on("pageerror", (error) => problems.push(String(error)));

await page.goto(address);
await page.getByRole("button", { name: "Sign in" }).click();
await page.locator(`a[href*="${encodeURIComponent(email)}"]`).click();
await page.waitForURL(`${address}/`);
await page.locator("nav a", { hasText: "Customers" }).click();
await page.locator("tbody tr").first().waitFor();
await page.screenshot({ path: `${folder}/customers.png` });
await page.locator("tbody a").first().click();
await page.locator(".picture svg").waitFor();
await page.screenshot({ path: `${folder}/customer.png` });
await page.screenshot({ path: `${folder}/customer-long.png`, fullPage: true });
await page.locator("nav a", { hasText: "Ask" }).click();
await page.locator(".picture").waitFor({ state: "detached" });
if (question) {
  await page.locator("textarea").fill(question);
  await page.keyboard.press("Enter");
  await page.locator(".evidence li, .problem").first().waitFor({ timeout: 160_000 });
  if (await page.locator(".problem").count()) problems.push(await page.locator(".problem").first().innerText());
}
// Without a question this shows the empty box, or that questions are switched off.
await page.setViewportSize({ width: 1280, height: 1160 });
await page.evaluate(() => {
  document.activeElement.blur();
  window.scrollTo(0, 0);
});
await page.screenshot({ path: `${folder}/ask.png` });
await browser.close();
if (problems.length) {
  console.error(problems.join("\n"));
  process.exit(1);
}
