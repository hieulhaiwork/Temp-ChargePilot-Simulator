// Drive the real local Launcher and product UI. Record outcomes without response bodies or credentials.
import assert from "node:assert/strict";
import { readFile, writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [toolkit, launcher, output, mode, executablePath] = process.argv.slice(2);
const { chromium } = await import(pathToFileURL(resolve(toolkit, "node_modules/playwright/index.mjs")).href);
const users = ["resident", "operator"].map(role => ({role, email: `${role}@example.demo.invalid`}));
const marker = process.env.CP_LAUNCHER_MARKER;
const retiredPasswords = [];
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
  if (!response.url().startsWith(launcher) || !response.ok() || response.url() === launcher + "/api/credential") return;
  try {
    const body = await response.text();
    if ([marker, ...users.map(user => user.password), ...retiredPasswords].filter(Boolean).some(value => body.includes(value) || body.includes(encodeURIComponent(value)))) {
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
    if (secretLeaked || state.logs.some(line => [marker, ...users.map(user => user.password), ...retiredPasswords].filter(Boolean).some(value => line.includes(value)))) {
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

async function exerciseKiosk(run, {queue = false} = {}) {
  const kioskStage = stage;
  const product = await context.newPage();
  product.on("pageerror", () => errors.push("showcase"));
  await product.addInitScript(() => {
    const getContext = HTMLCanvasElement.prototype.getContext;
    window.kioskSmokeWebglContexts = 0;
    HTMLCanvasElement.prototype.getContext = function (type, ...args) {
      const value = getContext.call(this, type, ...args);
      if (type === "webgl2" && value) window.kioskSmokeWebglContexts++;
      return value;
    };
  });
  const observation = () => context.request.get(`${api}/api/v1/demo/observation`, {
    headers: {"X-Expected-Run-ID": run.run_id},
  }).then(r => r.json());
  const kiosk = product.getByRole("complementary", {name: "Charging Kiosk"});
  const open = product.getByRole("button", {name: "Đến trực tiếp", exact: true});
  const close = kiosk.getByRole("button", {name: "Đóng Charging Kiosk"});
  const camera = product.getByRole("group", {name: "Góc nhìn camera"});
  const operatorPanel = product.getByRole("complementary", {name: "Bảng điều khiển Ban quản lý"});
  const freeze = run.interaction_mode === "freeze";
  try {
    await product.goto(website, {waitUntil: "domcontentloaded"});
    await product.waitForFunction(() => window.kioskSmokeWebglContexts > 0, undefined, {timeout: 45000});
    await open.waitFor();
    assert.equal(await kiosk.count(), 0);
    await open.click();
    await kiosk.locator('option[value="VINFAST_VF3_P001"]').waitFor({state: "attached", timeout: 45000});
    stage = `${kioskStage}-desktop-layout`;
    let box = await kiosk.boundingBox();
    let cameraBox = await camera.boundingBox();
    const clockBox = await product.getByTestId("workspace-clock-status").boundingBox();
    const desktopDrawer = await operatorPanel.boundingBox();
    assert.ok(box && cameraBox && clockBox && desktopDrawer);
    assert.ok(box.y >= clockBox.y + clockBox.height && box.y + box.height < cameraBox.y);
    assert.ok(box.x + box.width < desktopDrawer.x);
    if (freeze) await product.waitForFunction(() => document.querySelector('[data-testid="workspace-clock-status"]').textContent.includes("1 hold"));
    assert.equal((await observation()).clock.active_hold_count, freeze ? 1 : 0);
    await close.click();
    await open.waitFor();
    for (let i = 0; i < 20 && (await observation()).clock.active_hold_count; i++) await product.waitForTimeout(150);
    assert.equal((await observation()).clock.active_hold_count, 0);

    const contexts = await product.evaluate(() => window.kioskSmokeWebglContexts);
    await camera.getByRole("button", {name: "Toàn cảnh"}).click();
    await product.mouse.move(590, 435);
    await product.mouse.down();
    await product.mouse.move(970, 440, {steps: 20});
    await product.mouse.up();
    await product.waitForResponse(r => r.url() === `${api}/api/v1/demo/observation` && r.ok());
    assert.equal(await product.evaluate(() => window.kioskSmokeWebglContexts), contexts);

    await product.setViewportSize({width: 390, height: 780});
    stage = `${kioskStage}-mobile-layout`;
    await open.click();
    await kiosk.locator('option[value="VINFAST_VF3_P001"]').waitFor({state: "attached"});
    box = await kiosk.boundingBox();
    cameraBox = await camera.boundingBox();
    assert.ok(box && cameraBox && box.width <= 390 && box.y + box.height < cameraBox.y);
    assert.equal(await operatorPanel.count(), 0);

    async function arrive(index) {
      if (index) await kiosk.getByRole("button", {name: "Tạo lượt thử mới"}).click();
      const models = kiosk.getByLabel("Mẫu xe", {exact: true});
      await models.selectOption("VINFAST_VF3_P001");
      await kiosk.getByLabel("Vùng sạc", {exact: true}).selectOption("AC");
      await kiosk.getByRole("checkbox").check();
      const [reply] = await Promise.all([
        product.waitForResponse(r => r.url() === `${api}/api/v1/demo/guest/arrivals` && r.request().method() === "POST"),
        kiosk.getByRole("button", {name: "Đưa xe vào trạm"}).click(),
      ]);
      assert.equal(reply.status(), 200);
      assert.equal((await reply.request().allHeaders()).authorization, undefined);
      await kiosk.getByRole("button", {name: "Tạo lượt thử mới"}).waitFor();
      return reply.json();
    }

    stage = `${kioskStage}-arrival`;
    const first = await arrive(0);
    assert.ok(["connected", "charging"].includes(first.status));
    assert.equal(first.visit.declared_departure_at, null);
    assert.ok(first.guest_ticket && !first.access_token && !first.visit.booking_id);
    await kiosk.getByText("Không khai báo giờ rời", {exact: true}).waitFor();
    if (queue) {
      stage = `${kioskStage}-queue`;
      for (let i = 1; i <= 5; i++) {
        const result = await arrive(i);
        if (i >= 3) assert.equal(result.status, "queued");
      }
      const projected = await observation();
      assert.equal(projected.queue_counts.AC, 3);
      assert.ok(projected.bays.some(b => b.zone === "AC" && b.occupied));
      const full = await arrive(6);
      assert.equal(full.status, "rejected");
      assert.match(full.reason, /đã đầy/);
    }
    await close.click();
    await product.setViewportSize({width: 1440, height: 900});
    await operatorPanel.waitFor();

    if (queue) {
      for (const [role, label] of [["operator", "Operator"], ["resident", "Cư dân"]]) {
        stage = `${kioskStage}-${role}`;
        const user = users.find(user => user.role === role);
        if (role === "resident") await product.getByRole("button", {name: "1. Cư dân", exact: true}).click();
        await product.getByLabel(`Email ${label}`, {exact: true}).fill(user.email);
        const password = product.getByLabel("Mật khẩu", {exact: true});
        await password.fill(user.password);
        const [reply] = await Promise.all([
          product.waitForResponse(r => r.url() === `${api}/api/v1/auth/login` && r.request().method() === "POST"),
          password.press("Enter"),
        ]);
        await verifyLoggedIn(role, reply, run);
        if (role === "operator") {
          await product.getByRole("tab", {name: "Phiên & Lịch"}).click();
          await product.getByText("Best effort – không cam kết", {exact: true}).first().waitFor();
          await product.getByRole("button", {name: "Đăng xuất Operator"}).click();
          assert.equal((await observation()).scenario.status, "running");
        } else {
          await product.getByRole("tab", {name: "Đặt lịch"}).click();
          // A decision boundary can temporarily reject a Freeze lease. Retry the
          // actual UI action, never bypass the gate or fake the clock.
          const earliest = product.getByRole("button", {name: "Chọn giờ sớm nhất"});
          const retryFreeze = product.getByTestId("live-freeze-banner").getByRole("button", {name: "Thử lại", exact: true});
          for (let i = 0; i < 80 && !(await earliest.isVisible()); i++) {
            if (await retryFreeze.isVisible() && await retryFreeze.isEnabled()) await retryFreeze.click();
            await product.waitForTimeout(250);
          }
          await earliest.click();
          assert.equal(await product.getByRole("button", {name: "Tại bãi", exact: true}).count(), 0);
          for (let i = 0; i < 6; i++) await product.getByRole("button", {name: "Giảm Pin mục tiêu"}).click();
          const [quote] = await Promise.all([
            product.waitForResponse(r => r.url() === `${api}/api/v1/resident/quotes` && r.request().method() === "POST"),
            product.getByRole("button", {name: "Xem phương án sạc"}).click(),
          ]);
          assert.equal(quote.request().postDataJSON().mode, "reservation");
          assert.equal((await quote.json()).feasible, true);
          const [booking] = await Promise.all([
            product.waitForResponse(r => r.url() === `${api}/api/v1/resident/bookings` && r.request().method() === "POST"),
            product.getByRole("button", {name: "Xác nhận đặt lịch"}).click(),
          ]);
          assert.equal(booking.status(), 201);
          assert.equal((await booking.json()).source, "resident_app");
        }
      }
    }
    return first.guest_ticket;
  } finally {
    await product.close();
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
  // M3a cannot meet the VF3 short DC reservation fixture even on the
  // unchanged G8.3 baseline. Use M3b for the Kiosk + reservation smoke.
  const initialPolicy = mode === "restart-only" ? "M3b" : "M3a";
  await page.locator("#policy").selectOption(initialPolicy);
  await page.locator("#speed").selectOption("60");
  if (mode !== "reuse") {
    stage = "create-dedicated";
    await page.locator("#database").selectOption("dedicated");
    assert.equal(await page.locator("#inspect").isVisible(), false);
    assert.equal(await page.locator("#demo-panel").isVisible(), false);
    await page.getByRole("button", {name: "Tạo Database", exact: true}).click();
    await page.locator("#port").fill(process.env.CP_LAUNCHER_PG_PORT);
    await submitAction(page.getByRole("button", {name: "Xác nhận", exact: true}), "create");
    await waitForPhase("idle", 180000);
    const selected = JSON.parse(await readFile(".local/launcher/dedicated.json", "utf8"));
    installation = JSON.parse(await readFile(`.local/launcher/${selected.project}.json`, "utf8"));
    const prepared = await waitForPhase("idle");
    assert.equal(prepared.effective, null);
    assert.equal(prepared.database.used, false);
    assert.equal(prepared.database.revision, "0011");
    assert.equal(prepared.database.catalog, true);
    assert.deepEqual(prepared.database.counts, {resident: 1, operator: 1});
    await page.waitForFunction(() => !document.querySelector("#start").disabled && document.querySelector("#demo-panel").hidden);
  } else {
    stage = "inspect-existing";
    await page.locator("#database").selectOption("existing");
    await submitAction(page.getByRole("button", {name: "Kiểm tra DB", exact: true}), "inspect");
    await page.waitForFunction(() => document.querySelector("#db-result").textContent.includes("Resident 1 · Operator 1"));
    await page.locator("#start-compose").check();
  }
  stage = "demo-credentials";
  await page.locator("#tab-accounts").click();
  for (const user of users) {
    const row = page.locator("#accounts tr").filter({hasText: user.email});
    await row.getByText("Đã lưu cục bộ", {exact: true}).waitFor();
    assert.equal(await row.locator("input").inputValue(), "");
    await row.getByRole("button", {name: "Hiện", exact: true}).click();
    await row.getByRole("button", {name: "Ẩn", exact: true}).waitFor();
    user.password = await row.locator("input").inputValue();
    assert.ok(user.password.length >= 16);
    await row.getByRole("button", {name: "Ẩn", exact: true}).click();
    assert.equal(await row.locator("input").inputValue(), "");
  }
  await page.locator("#account-search").fill("resident");
  assert.equal(await page.locator("#accounts tr").count(), 1);
  await page.locator("#account-search").fill("");
  await page.locator("#tab-launch").click();
  stage = "start";
  await submitAction(page.getByRole("button", {name: "Start", exact: true}), "start");
  const first = await requireRun(60, initialPolicy);
  await page.locator("#tab-accounts").click();
  assert.equal(await page.getByRole("button", {name: "Reset Password", exact: true}).first().isDisabled(), true);
  await page.locator("#tab-launch").click();
  if (mode === "restart-only") {
    stage = "guest-kiosk-freeze";
    const formerGuest = await exerciseKiosk(first, {queue: true});
    await page.locator("#tab-accounts").click();
    assert.equal(await page.locator("#accounts tr").count(), 2);
    await page.locator("#tab-launch").click();
    stage = "reject-checkpoint-switch";
    await page.locator("#restart-database-note").waitFor({state: "visible"});
    for (const id of ["database", "compose-project", "start-compose", "interaction-mode"]) {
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
    const wrongMode = await context.request.post(`${launcher}/api/restart`, {
      headers: {Origin: launcher, "X-Launcher-CSRF": meta.csrf},
      data: {choices: {...meta.choices, interaction_mode: "continuous"}, confirm_new_run: true},
    });
    assert.equal(wrongMode.status(), 409);
    assert.equal((await status()).effective.run_id, first.run_id);
    stage = "restart-same-checkpoint";
    await page.locator("#speed").selectOption("30");
    await page.getByRole("button", {name: "Restart", exact: true}).click();
    await submitAction(page.getByRole("button", {name: "Xác nhận", exact: true}), "restart");
    const restarted = await requireRun(30, initialPolicy);
    await checkRetainedAccounts(restarted);
    const oldTicket = await context.request.get(`${api}/api/v1/demo/guest/status`, {headers: {
      Origin: website, "X-Expected-Run-ID": restarted.run_id, "X-Guest-Ticket": formerGuest,
    }});
    assert.equal(oldTicket.status(), 404);
    await stop();
    await page.waitForFunction(() => !document.querySelector("#database").disabled);
    stage = "continuous-start";
    await page.locator("#interaction-mode").selectOption("continuous");
    await submitAction(page.getByRole("button", {name: "Start", exact: true}), "start");
    const continuous = await requireRun(30, initialPolicy);
    assert.equal(continuous.interaction_mode, "continuous");
    await checkRetainedAccounts(continuous);
    const user = users.find(u => u.role === "resident");
    const login = await (await context.request.post(`${api}/api/v1/auth/login`, {data: {email: user.email, password: user.password}})).json();
    const headers = {Authorization: `Bearer ${login.access_token}`, "X-Expected-Run-ID": continuous.run_id};
    const clock = () => context.request.get(`${api}/api/v1/demo/clock`, {headers}).then(r => r.json());
    const before = await clock();
    const forbiddenHold = await context.request.post(`${api}/api/v1/demo/clock/holds`, {headers, data: {reason: "resident_interaction"}});
    assert.ok(!forbiddenHold.ok());
    await page.waitForTimeout(2500);
    const after = await clock();
    assert.equal(after.active_hold_count, 0);
    assert.ok(Date.parse(after.station_now) > Date.parse(before.station_now));
    stage = "guest-kiosk-continuous";
    await exerciseKiosk(continuous);
    await stop();
  } else if (mode === "fresh") {
    stage = "login-both";
    await loginBoth(first);
    stage = "stop-reset-start";
    const resident = users.find(u => u.role === "resident");
    const oldPassword = resident.password;
    const oldLogin = await (await context.request.post(`${api}/api/v1/auth/login`, {data: {email: resident.email, password: oldPassword}})).json();
    await stop();
    await page.locator("#tab-accounts").click();
    const row = page.locator("#accounts tr").filter({hasText: resident.email});
    await row.getByRole("button", {name: "Reset Password", exact: true}).click();
    await Promise.all([
      page.waitForResponse(response => response.url() === launcher + "/api/credential" && response.status() === 200),
      page.getByRole("button", {name: "Xác nhận", exact: true}).click(),
    ]);
    await page.waitForFunction(() => document.querySelector("#account-notice").textContent.includes("Đã reset và lưu mật khẩu mới."));
    await row.getByRole("button", {name: "Hiện", exact: true}).click();
    await row.getByRole("button", {name: "Ẩn", exact: true}).waitFor();
    resident.password = await row.locator("input").inputValue();
    retiredPasswords.push(oldPassword);
    assert.ok(resident.password !== oldPassword && resident.password.length >= 16);
    await page.locator("#tab-launch").click();
    await page.locator("#speed").selectOption("30");
    await submitAction(page.getByRole("button", {name: "Start", exact: true}), "start");
    const second = await requireRun(30, "M3a");
    await checkRetainedAccounts(second);
    assert.equal((await context.request.post(`${api}/api/v1/auth/login`, {data: {email: resident.email, password: oldPassword}})).status(), 401);
    assert.equal((await context.request.get(`${api}/api/v1/demo/clock`, {
      headers: {Authorization: `Bearer ${oldLogin.access_token}`, "X-Expected-Run-ID": second.run_id},
    })).status(), 401);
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
    const values = [marker, ...users.map(user => user.password), ...retiredPasswords, installation?.admin_password, installation?.app_password].filter(Boolean);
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
