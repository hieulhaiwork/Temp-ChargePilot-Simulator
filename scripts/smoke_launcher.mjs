// Drive the real local Launcher and product UI. Record outcomes without response bodies or credentials.
import assert from "node:assert/strict";
import { readFile, writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [toolkit, launcher, output, mode, executablePath] = process.argv.slice(2);
const { chromium } = await import(pathToFileURL(resolve(toolkit, "node_modules/playwright/index.mjs")).href);
const users = JSON.parse(process.env.CP_LAUNCHER_USERS);
const marker = process.env.CP_LAUNCHER_MARKER;
const website = "http://localhost:3000";
const api = "http://127.0.0.1:8000";
const browser = await chromium.launch({headless: true, executablePath,
  args: ["--disable-dev-shm-usage", "--enable-unsafe-swiftshader", "--use-gl=angle", "--use-angle=swiftshader"]});
const context = await browser.newContext({viewport: {width: 1440, height: 900}});
const page = await context.newPage();
const errors = [];
let secretLeaked = false;
let stage = "open-launcher";
const runs = [];
const verifiedAccounts = new Map();
let log = [];
let installation;
let result = "FAIL";
let diagnostic;
page.on("pageerror", () => errors.push("launcher"));
page.on("response", async response => {
  if (!response.url().startsWith(launcher) || !response.ok()) return;
  try {
    const body = await response.text();
    if ([marker, ...users.map(user => user.password)].some(value => body.includes(value) || body.includes(encodeURIComponent(value)))) {
      secretLeaked = true;
    }
  } catch { /* The page may close as a response finishes. */ }
});

async function status() {
  return (await context.request.get(launcher + "/api/status")).json();
}
async function submitAction(locator, action) {
  const [response] = await Promise.all([
    page.waitForResponse(r => r.url() === `${launcher}/api/${action}` && r.request().method() === "POST"),
    locator.click(),
  ]);
  assert.equal(response.status(), 202);
}
async function waitForPhase(phase, timeout = 150000) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    const state = await status();
    if (secretLeaked || state.logs.some(line => [marker, ...users.map(user => user.password)].some(value => line.includes(value)))) {
      throw new Error("Secret in Launcher response");
    }
    const protectedValues = [installation?.admin_password, installation?.app_password].filter(Boolean);
    assert.ok(protectedValues.every(value => !JSON.stringify(state).includes(value)));
    log = state.logs;
    if (state.phase === phase) return state;
    if (state.phase === "error") throw new Error("Launcher phase error");
    await page.waitForTimeout(300);
  }
  throw new Error("Launcher phase timed out");
}
async function requireRun(scale, policy) {
  const state = await waitForPhase("ready");
  const effective = state.effective;
  assert.match(effective.run_id, /^[a-f0-9]{32}$/);
  assert.ok(runs.every(run => run.run_id !== effective.run_id));
  assert.equal(effective.profile, "hybrid_9port");
  assert.equal(effective.scenario, "typical_day");
  assert.equal(effective.policy, policy);
  assert.equal(effective.scale, scale);
  assert.equal(effective.provider, "mock");
  assert.equal(state.database.revision, "0011");
  assert.equal(state.database.catalog, true);
  assert.deepEqual(state.database.counts, {resident: 1, operator: 1});
  assert.equal((await context.request.get(`${api}/ready`)).status(), 200);
  runs.push(effective);
  return effective;
}
async function verifyLoggedIn(role, response, run) {
  assert.ok(response.ok());
  const login = await response.json();
  assert.equal(login.role, role);
  const headers = {"Authorization": `Bearer ${login.access_token}`, "X-Expected-Run-ID": run.run_id};
  const clock = await context.request.get(`${api}/api/v1/demo/clock`, {headers});
  assert.ok(clock.ok());
  assert.equal((await clock.json()).time_scale, run.scale);
  let vehicleId;
  if (role === "resident") {
    const owned = await context.request.get(`${api}/api/v1/resident/vehicles`, {headers});
    assert.ok(owned.ok());
    const vehicles = await owned.json();
    assert.equal(vehicles.length, 1);
    vehicleId = vehicles[0].vehicle_id;
    assert.ok(vehicleId);
  } else {
    const station = await context.request.get(`${api}/api/v1/operator/station`, {headers});
    assert.ok(station.ok());
    const scenario = (await station.json()).interactive_scenario;
    assert.equal(scenario.scenario_id, run.scenario);
    assert.equal(scenario.station_profile_id, run.profile);
    assert.equal(scenario.policy_id, run.policy);
  }
  const account = {id: login.user_id, vehicleId};
  if (verifiedAccounts.has(role)) assert.deepEqual(account, verifiedAccounts.get(role));
  verifiedAccounts.set(role, account);
}

async function loginBoth(run) {
  const product = await context.newPage();
  product.on("pageerror", () => errors.push("showcase"));
  try {
    await Promise.all([
      product.waitForResponse(r => r.url() === `${api}/api/v1/demo/capability` && r.ok(), {timeout: 60000}),
      product.goto(website, {waitUntil: "domcontentloaded"}),
    ]);
    for (const [role, label] of [["operator", "Operator"], ["resident", "Cư dân"]]) {
      stage = `login-${role}`;
      if (role === "resident") await product.getByRole("button", {name: "1. Cư dân", exact: true}).press("Enter");
      const user = users.find(user => user.role === role);
      await product.getByLabel(`Email ${label}`, {exact: true}).fill(user.email);
      const password = product.getByLabel("Mật khẩu", {exact: true});
      await password.fill(user.password);
      const [reply] = await Promise.all([
        product.waitForResponse(r => r.url() === `${api}/api/v1/auth/login` && r.request().method() === "POST", {timeout: 45000}),
        password.press("Enter"),
      ]);
      await verifyLoggedIn(role, reply, run);
    }
  } finally {
    await product.close();
  }
}
async function checkRetainedAccounts(run) {
  for (const {role, email, password} of users) {
    const response = await context.request.post(`${api}/api/v1/auth/login`, {data: {email, password}});
    await verifyLoggedIn(role, response, run);
  }
}
async function stop() {
  await submitAction(page.getByRole("button", {name: "Stop", exact: true}), "stop");
  await waitForPhase("stopped", 20000);
}

try {
  await page.goto(launcher);
  await page.waitForFunction(() => document.querySelector("#phase").textContent === "Sẵn sàng");
  stage = "reject-public-mode";
  await page.locator("#mode").selectOption("public");
  assert.equal(await page.getByRole("button", {name: "Start", exact: true}).isDisabled(), true);
  await page.locator("#mode").selectOption("presentation");
  stage = "choose-presentation";
  await page.locator("#provider").selectOption("mock");
  await page.locator("#policy").selectOption("M3a");
  await page.locator("#speed").selectOption("60");
  if (mode !== "reuse") {
    stage = "create-dedicated";
    await page.getByRole("button", {name: "Tạo checkpoint riêng", exact: true}).click();
    await page.locator("#port").fill(process.env.CP_LAUNCHER_PG_PORT);
    await submitAction(page.getByRole("button", {name: "Xác nhận", exact: true}), "create");
    await waitForPhase("idle", 180000);
    const selected = JSON.parse(await readFile(".local/launcher/dedicated.json", "utf8"));
    installation = JSON.parse(await readFile(`.local/launcher/${selected.project}.json`, "utf8"));
    for (const user of users) {
      await page.locator(`#${user.role}-enabled`).check();
      for (const [field, value] of [["email", user.email], ["name", user.name], ["password", user.password], ["confirm", user.password]]) {
        await page.locator(`#${user.role}-${field}`).fill(value);
      }
    }
    await page.locator("#resident-model").selectOption("VINFAST_VF3_P001");
  } else {
    stage = "inspect-existing";
    await page.locator("#database").selectOption("existing");
    await submitAction(page.getByRole("button", {name: "Kiểm tra DB", exact: true}), "inspect");
    await page.waitForFunction(() => document.querySelector("#db-result").textContent.includes("Resident 1 · Operator 1"));
    await page.locator("#start-compose").check();
  }
  stage = "start";
  await submitAction(page.getByRole("button", {name: "Start", exact: true}), "start");
  const first = await requireRun(60, "M3a");
  if (mode === "restart-only") {
    stage = "reject-checkpoint-switch";
    await page.locator("#restart-database-note").waitFor({state: "visible"});
    for (const id of ["database", "compose-project", "start-compose"]) {
      assert.equal(await page.locator(`#${id}`).isDisabled(), true);
    }
    await checkRetainedAccounts(first);
    const meta = await (await context.request.get(`${launcher}/api/bootstrap`)).json();
    const response = await context.request.post(`${launcher}/api/restart`, {
      headers: {Origin: launcher, "X-Launcher-CSRF": meta.csrf},
      data: {choices: {...meta.choices, database: "existing"}, confirm_new_run: true},
    });
    assert.equal(response.status(), 409);
    const unchanged = await status();
    assert.equal(unchanged.phase, "ready");
    assert.equal(unchanged.effective.run_id, first.run_id);
    assert.equal((await context.request.get(`${api}/ready`)).status(), 200);
    stage = "restart-same-checkpoint";
    await page.locator("#speed").selectOption("30");
    await page.getByRole("button", {name: "Restart", exact: true}).click();
    await submitAction(page.getByRole("button", {name: "Xác nhận", exact: true}), "restart");
    await checkRetainedAccounts(await requireRun(30, "M3a"));
    await stop();
    await page.waitForFunction(() => !document.querySelector("#database").disabled);
  } else if (mode === "fresh") {
    stage = "login-both";
    await loginBoth(first);
    stage = "stop-start";
    await stop();
    await page.locator("#speed").selectOption("30");
    await submitAction(page.getByRole("button", {name: "Start", exact: true}), "start");
    const second = await requireRun(30, "M3a");
    await checkRetainedAccounts(second);
    stage = "restart";
    await page.locator("#policy").selectOption("M3b");
    await page.getByRole("button", {name: "Restart", exact: true}).click();
    await submitAction(page.getByRole("button", {name: "Xác nhận", exact: true}), "restart");
    const third = await requireRun(30, "M3b");
    await checkRetainedAccounts(third);
    stage = "stop-final";
    await stop();
  } else {
    stage = "existing-credentials";
    await checkRetainedAccounts(first);
    assert.ok(log.every(line => !line.includes("Alembic upgrade head") && !line.includes("Seed catalog") && !line.includes("Seed tài khoản")));
  }
  assert.deepEqual(errors, []);
  assert.equal(secretLeaked, false);
  result = "PASS";
} catch (error) {
  diagnostic = {type: error.name, source: error.stack?.match(/smoke_launcher\.mjs:\d+:\d+/)?.[0]};
  try {
    const data = await status();
    const values = [marker, ...users.map(user => user.password), installation?.admin_password, installation?.app_password].filter(Boolean);
    log = data.logs.map(line => values.reduce((text, secret) => {
      for (const representation of [secret, encodeURIComponent(secret), JSON.stringify(secret).slice(1, -1)]) {
        if (text.includes(representation)) secretLeaked = true;
        text = text.replaceAll(representation, "[ẩn]");
      }
      return text;
    }, line));
    diagnostic.phase = data.phase;
    diagnostic.stages = Object.fromEntries(Object.entries(data.stages).map(([key, value]) => [key, value.status]));
  } catch { /* Launcher may have exited before serving a response. */ }
  console.error(`G8.1 browser smoke FAIL at ${stage}. See sanitized evidence.`);
  process.exitCode = 1;
} finally {
  await browser.close();
  await writeFile(resolve(output, `${mode}.json`), JSON.stringify({result, stage, diagnostic, runs, errors, secretLeaked, logs: log}, null, 2) + "\n");
}
