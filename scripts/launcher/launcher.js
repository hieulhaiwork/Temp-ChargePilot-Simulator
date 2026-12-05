"use strict";

const $ = id => document.getElementById(id);
const phases = {idle: "Sẵn sàng", working: "Đang xử lý", ready: "Showcase đang chạy", stopping: "Đang dừng", stopped: "Đã dừng", error: "Có lỗi"};
const statuses = {pending: "Chờ", running: "Đang chạy", success: "Đạt", error: "Lỗi", stopped: "Đã dừng"};
const scales = ["1", "30", "60", "120"];
let metadata;
let snapshot;
let posting = false;
let existingProject = "";
let actionError = "";
let pendingDependencyCheck = false;
let projectSignature = "";
let projectSelectionTouched = false;
let accountSignature = "";
let credentialBusy = false;
const badges = {missing: "Not configured", untested: "Not tested", checking: "Checking", connected: "Connected", failed: "Failed", offline: "Offline"};

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function options(id, entries, value) {
  $(id).replaceChildren(...entries.map(([key, label]) => new Option(label, key)));
  if (entries.some(([key]) => key === value)) $(id).value = value;
}

function infoGrid(id, rows) {
  $(id).replaceChildren(...rows.flatMap(([label, value]) => [element("dt", label), element("dd", String(value))]));
}
function badge(id, state) {
  $(id).dataset.state = state;
  $(id).textContent = badges[state];
}
function renderScenarioDetail() {
  const profile = metadata.profiles[$("profile").value];
  const scenario = profile.scenarios[$("scenario").value];
  $("scenario-detail").textContent = scenario
    ? `Profile: ${$("profile").value} · ${scenario.vehicles} xe · ${scenario.incidents ? scenario.incidents + " sự cố theo kịch bản" : "Không có sự cố cài đặt trước"}`
    : "";
}
function updateProfile(scenario = $("scenario").value, policy = $("policy").value) {
  const profile = metadata.profiles[$("profile").value];
  options("scenario", Object.entries(profile.scenarios).map(([key, item]) => [key, `${item.name.replace(/ · S\d+$/, "")} · ${profile.station_id} · ${item.time} · ${item.hours}h`]), scenario);
  options("policy", Object.entries(metadata.policies).map(([key, version]) => [key, `${key} · ${metadata.policy_labels?.[key] || key} · v${version}`]), profile.policy || policy);
  renderScenarioDetail();
  $("policy-note").hidden = false;
  $("policy-note").textContent = profile.policy ? `Profile trạm cố định policy ${profile.policy}.` : "Chỉ liệt kê policy đủ điều kiện Live. LAB2-BBF dành cho Battle Mode.";
}

function renderProjects() {
  const dedicated = $("database").value === "dedicated";
  const projects = snapshot?.projects;
  const search = $("project-search").value.trim().toLowerCase();
  const signature = JSON.stringify([dedicated, projects, search, existingProject, metadata.dedicated.project]);
  if (signature !== projectSignature) {
    projectSignature = signature;
    if (dedicated) {
      options("compose-project", [[metadata.dedicated.project || "", metadata.dedicated.project || "Chưa tạo"]], metadata.dedicated.project || "");
    } else {
      if (projects !== null && projects !== undefined && !projects.some(p => p.name === existingProject)) {
        existingProject = projects.length === 1 && !projectSelectionTouched ? projects[0].name : "";
      }
      const matches = (projects || []).filter(p => p.name.toLowerCase().includes(search) || p.name === existingProject);
      const entries = [["", "Không dùng Compose"], ...matches.map(p => [p.name, `${p.name} · ${p.status === "running" ? (p.healthy ? "Running / healthy" : "Running") : "Stopped"}`])];
      if (projects == null && existingProject) entries.push([existingProject, existingProject + " · Chưa xác minh"]);
      options("compose-project", entries, existingProject);
      if (!existingProject) $("start-compose").checked = false;
    }
  }
  $("project-message").textContent = snapshot?.project_message || "";
  $("project-message").hidden = dedicated || !snapshot?.project_message;
}
function showDatabaseTarget() {
  const dedicated = $("database").value === "dedicated";
  const target = metadata[dedicated ? "dedicated" : "existing"];
  $("compose-field").hidden = dedicated;
  $("project-search").hidden = dedicated;
  $("refresh-projects").hidden = dedicated;
  projectSignature = "";
  renderProjects();
  infoGrid("database-note", target.configured
    ? [["Host", target.host], ["Port", target.port], ["Database", target.name]]
    : [["Database", target.invalid ? "DATABASE_URL không hợp lệ" : dedicated ? "Chưa tạo Database mới" : "Chưa cấu hình DATABASE_URL"]]);
}
function choices() {
  const dedicated = $("database").value === "dedicated";
  return {mode: $("mode").value, profile: $("profile").value, scenario: $("scenario").value,
    policy: $("policy").value, interaction_mode: $("interaction-mode").value, scale: Number($("speed").value === "custom" ? $("scale").value : $("speed").value),
    provider: $("provider").value, negotiation: $("negotiation").value, database: $("database").value,
    compose_project: dedicated ? metadata.dedicated.project || "" : $("compose-project").value.trim(), start_compose: !dedicated && Boolean($("compose-project").value) && $("start-compose").checked};
}

function accountMessage(message) {
  $("account-notice").textContent = message;
  $("account-notice").hidden = !message;
}

async function credential(account, operation, password) {
  if (credentialBusy || posting) return null;
  credentialBusy = true;
  const body = {choices: choices(), role: account.role, email: account.email, operation};
  if (password !== undefined) body.password = password;
  if (operation === "reset") body.confirm_reset = true;
  accountMessage("Đang xử lý…");
  try {
    return await read("/api/credential", {method: "POST", headers: {"Content-Type": "application/json", "X-Launcher-CSRF": metadata.csrf}, body: JSON.stringify(body)});
  } catch (error) {
    accountMessage(error.message);
    return null;
  } finally {
    credentialBusy = false;
  }
}
function accountButton(label, handler, disabled) {
  const button = element("button", label);
  button.type = "button";
  button.disabled = disabled;
  button.addEventListener("click", handler);
  return button;
}
function selectTab(accounts) {
  $("launch-config").hidden = accounts;
  $("demo-panel").hidden = !accounts;
  $("tab-launch").setAttribute("aria-pressed", String(!accounts));
  $("tab-accounts").setAttribute("aria-pressed", String(accounts));
  // Destroy any revealed values on tab switch.
  accountSignature = "";
  render();
}
function renderDemoAccounts(db, busy, ready, canProvision) {
  const target = metadata[$("database").value === "dedicated" ? "dedicated" : "existing"];
  infoGrid("demo-db", [["Database", target.name || "Chưa cấu hình"], ["Kết nối", db ? "Connected" : "Chưa kiểm tra"], ["Demo Accounts", db?.accounts.length ?? "—"]]);
  $("refresh-accounts").disabled = busy || !db;
  $("initialize-demo").hidden = !canProvision || ready;
  $("initialize-demo").disabled = busy || ready;
  $("create-operator").disabled = busy || ready || !db || db.in_use || db.revision !== "0011";
  $("demo-note").textContent = !db ? "Kiểm tra hoặc tạo Database trong Launch Config trước."
    : canProvision ? "DB chưa có run và thiếu vai trò. Khởi tạo tự động các vai trò còn thiếu (không sửa tài khoản hiện có)."
    : ready ? "Showcase đang chạy. Có thể sao chép mật khẩu; Stop trước khi Reset Password."
    : "Reset Password chỉ cấp mật khẩu mới cho tài khoản demo được chọn; không thay đổi email hoặc dữ liệu.";
  const query = $("account-search").value.trim().toLowerCase();
  const role = $("account-role").value;
  const accounts = (db?.accounts || []).filter(a => a.email.toLowerCase().includes(query) && (!role || a.role === role));
  const signature = JSON.stringify([accounts, $("database").value, target.name, busy, ready, db?.in_use]);
  if (signature === accountSignature) return;
  accountSignature = signature;
  $("accounts").replaceChildren(...accounts.map(account => {
    const row = element("tr");
    const roleCell = element("td", account.role === "resident" ? "Resident" : "Operator");
    const emailCell = element("td", account.email);
    if (account.kind === "legacy") emailCell.append(element("small", "Legacy Demo", "legacy-label"));
    const passCell = element("td");
    const saved = account.credential_saved === true;
    const status = element("small", saved ? "Đã lưu cục bộ" : account.credential_saved === null ? "Kho lưu không truy cập được" : "Chưa biết mật khẩu");
    const password = element("input");
    password.type = "password";
    password.readOnly = true;
    password.placeholder = saved ? "••••••••" : "—";
    password.setAttribute("aria-label", "Mật khẩu demo " + account.email);
    password.autocomplete = "off";
    passCell.append(password, status);
    const actions = element("td");
    const buttons = element("div", null, "account-actions");
    let timer;
    const hide = () => { clearTimeout(timer); password.value = ""; password.type = "password"; show.textContent = "Hiện"; };
    const display = value => {
      if (!row.isConnected || $("demo-panel").hidden) return;
      password.value = value;
      password.type = "text";
      show.textContent = "Ẩn";
      clearTimeout(timer);
      timer = setTimeout(hide, 20000);
    };
    const copy = async value => {
      try { await navigator.clipboard.writeText(value); return true; }
      catch { return false; }
    };
    const reveal = async copying => {
      const result = await credential(account, "reveal");
      if (!result) return;
      if (copying && await copy(result.password)) { accountMessage("Đã sao chép mật khẩu demo."); return; }
      display(result.password);
      accountMessage(copying ? "Clipboard không khả dụng; sao chép trực tiếp từ ô mật khẩu." : "Mật khẩu tự ẩn sau 20 giây.");
    };
    const show = accountButton("Hiện", () => password.type === "text" ? hide() : void reveal(false), busy || !saved);
    buttons.append(
      accountButton("Copy email", async () => accountMessage(await copy(account.email) ? "Đã sao chép email." : "Clipboard không khả dụng; chọn email để sao chép."), busy),
      show,
      accountButton("Copy password", () => void reveal(true), busy || !saved)
    );
    if (!saved) buttons.append(accountButton("Lưu mật khẩu đã biết", () => {
      confirmDialog("Lưu mật khẩu hiện tại?", "Chỉ lưu sau khi xác minh với database. Không đổi mật khẩu tài khoản.", async value => {
        if (!value) { accountMessage("Chưa nhập mật khẩu hiện tại."); return; }
        const result = await credential(account, "store", value);
        if (result) { await refresh(); accountMessage("Đã lưu mật khẩu demo."); }
      }, false, true);
    }, busy || account.credential_saved === null));
    else buttons.append(accountButton("Xóa bản lưu", () => confirmDialog("Xóa bản lưu cục bộ?", "Không thay đổi database.", async () => {
      if (await credential(account, "remove")) { hide(); await refresh(); accountMessage("Đã xóa bản lưu demo."); }
    }), busy));
    buttons.append(accountButton("Reset Password", () => confirmDialog("Reset mật khẩu demo?",
      `Cấp mật khẩu ngẫu nhiên mới cho ${account.email}. Mật khẩu và token cũ sẽ hết hiệu lực; tài khoản, xe và lịch sử được giữ nguyên.`, async () => {
        const result = await credential(account, "reset");
        if (!result) return;
        if (result.stored) { hide(); await refresh(); accountMessage("Đã reset và lưu mật khẩu mới. Bấm Hiện hoặc Copy password."); }
        else {
          // A DB reset may commit even if the local file is unwritable. Make the new secret
          // available immediately via a dedicated, explicit copy/reveal dialog, not status/logs.
          showRecoveryPassword(result.password);
          await refresh();
          accountMessage("Đã reset trong DB nhưng chưa lưu được cục bộ. Hãy copy mật khẩu mới trong hộp thoại.");
        }
      }), busy || ready || Boolean(db?.in_use)));
    actions.append(buttons);
    row.append(roleCell, emailCell, passCell, actions);
    return row;
  }));
  if (!accounts.length) {
    const cell = element("td", db ? "Không có tài khoản demo phù hợp." : "Chưa kiểm tra Database.");
    cell.colSpan = 4;
    const row = element("tr"); row.append(cell); $("accounts").append(row);
  }
}
function showRecoveryPassword(value) {
  const dialog = $("recovery-dialog");
  $("recovery-password").value = value;
  dialog.addEventListener("close", () => { $("recovery-password").value = ""; }, {once: true});
  dialog.showModal();
}

function render() {
  if (!metadata) return;
  const state = snapshot || {phase: "idle", message: "Chọn cấu hình rồi bấm Start.", stages: {}, logs: []};
  const busy = posting || ["working", "stopping"].includes(state.phase);
  const ready = state.phase === "ready";
  const publicMode = $("mode").value !== "presentation";
  $("phase").textContent = phases[state.phase];
  $("phase").dataset.phase = state.phase;
  $("notice").textContent = actionError || state.message;
  $("website").hidden = !ready;
  $("start").disabled = true; // enabled below only after the selected DB has both roles
  $("stop").disabled = !["working", "ready"].includes(state.phase);
  $("restart").disabled = busy || !ready || publicMode;
  for (const id of ["inspect", "create", "install", "test-ai"]) $(id).disabled = busy || ready;
  $("test-ai").disabled ||= $("provider").value === "mock" || publicMode;
  $("inspect").disabled ||= publicMode;
  $("save").disabled = busy || publicMode;
  $("policy").disabled = busy || Boolean(metadata.profiles[$("profile").value].policy);
  $("compose-project").disabled = busy || ready || $("database").value === "dedicated";
  for (const id of ["database", "start-compose"]) $(id).disabled = busy || ready;
  for (const id of ["mode", "profile", "scenario", "speed", "scale", "provider", "negotiation"]) $(id).disabled = busy;
  $("restart-database-note").hidden = !ready;
  $("interaction-mode").disabled = busy || ready;
  if (ready && state.effective) $("interaction-mode").value = state.effective.interaction_mode || "freeze";
  renderProjects();
  $("refresh-projects").disabled = busy || ready || $("database").value === "dedicated";
  $("project-search").disabled = busy || ready || $("database").value === "dedicated";
  $("start-compose").disabled = busy || ready || !$("compose-project").value;
  $("mode-note").hidden = !publicMode;
  $("mode-note").textContent = "Public Live chưa hỗ trợ ở bản này. Chọn Presentation để Start.";
  $("custom-field").hidden = $("speed").value !== "custom";
  const provider = $("provider").value;
  const aiState = state.ai_results?.[provider] || (provider === "mock" ? "offline" : metadata.ai_configured[provider] ? "untested" : "missing");
  badge("ai-status", aiState);
  $("ai-note").textContent = provider === "mock" ? "Mock" : $("provider").selectedOptions[0].text;
  $("test-ai").disabled ||= aiState === "missing";
  const asr = metadata.asr[provider];
  const asrState = state.asr_results?.[asr.primary] || asr.status;
  $("asr").textContent = asr.provider;
  badge("asr-status", asrState);
  $("test-asr").disabled = busy || ready || publicMode || ["missing", "offline"].includes(asrState);
  const dedicated = $("database").value === "dedicated";
  const created = dedicated && metadata.dedicated.configured;
  const configured = dedicated ? created : metadata.existing.configured;
  $("create").hidden = !dedicated;
  $("create").textContent = created ? "Tạo Database khác" : "Tạo Database";
  $("create").disabled ||= publicMode;
  $("inspect").hidden = dedicated && !created;
  $("inspect").disabled ||= !configured;
  const db = configured && state.database?.target === $("database").value ? state.database : null;
  const bothRoles = Boolean(db?.counts.resident && db?.counts.operator);
  const canProvision = Boolean(db && !db.used && !db.in_use && !bothRoles);
  $("start").disabled = busy || ready || publicMode || !db || !bothRoles || db.in_use || (db.used && !db.catalog);
  $("db-workflow-note").textContent = ready ? "Database và tài khoản đang dùng cho run hiện tại."
    : !configured ? (dedicated ? "Tạo Database riêng và tự khởi tạo Resident + Operator. Không xóa DB hiện có." : "Cần cấu hình DATABASE_URL trong .env.")
    : !db ? "Bấm Kiểm tra DB để xác minh kết nối và tài khoản."
    : db.in_use ? "Database đang có runtime sở hữu. Dừng runtime đó trước."
    : db.used && !bothRoles ? "Database đã có run nhưng thiếu tài khoản. Chọn New Database; không seed lại DB cũ."
    : db.used && !db.catalog ? "Database đã có run nhưng thiếu catalog. Chọn New Database; không seed lại DB cũ."
    : canProvision ? "Mở tab Demo Accounts để khởi tạo các vai trò còn thiếu."
    : "Đã đủ tài khoản Resident và Operator. Có thể Start.";
  $("db-result").hidden = !db;
  if (db) {
    infoGrid("db-result", [["Connection", "Connected"], ["Schema revision", db.revision], ["Catalog", db.catalog ? "Ready" : "Chưa đủ"],
      ["Accounts", `Resident ${db.counts.resident} · Operator ${db.counts.operator}`],
      ["Runtime owner", db.in_use ? "Đang có runtime sở hữu" : "Không có"],
      ...(db.used && (!db.counts.resident || !db.counts.operator) ? [["Cần xử lý", "Thiếu tài khoản, tạo Database mới."]] : [])]);
  }
  renderDemoAccounts(db, busy, ready, canProvision && !publicMode);
  for (const [key] of Object.entries(metadata.stages)) {
    const stage = state.stages[key] || {status: "pending", message: ""};
    const tag = $(`state-${key}`);
    tag.dataset.status = stage.status;
    tag.textContent = statuses[stage.status];
    $(`detail-${key}`).textContent = stage.message;
    $(`detail-${key}`).hidden = !stage.message;
  }
  $("effective").hidden = !state.effective;
  if (state.effective) {
    const effective = state.effective;
    $("effective").replaceChildren(...[["Run", effective.run_id], ["Trạng thái run", effective.run_status === "completed" ? "Hoàn tất" : "Đang chạy"], ["Trạm", effective.profile], ["Kịch bản", effective.scenario],
      ["Policy", effective.policy], ["Interaction Mode", effective.interaction_mode === "continuous" ? "Continuous" : "Freeze"], ["Tốc độ", `${effective.scale}×`], ["Chat", effective.provider],
      ["Thương lượng", effective.negotiation]].flatMap(([label, value]) => [element("dt", label), element("dd", value)]));
  }
  const log = state.logs.join("\n") || "Chưa có thao tác.";
  if ($("logs").textContent !== log) {
    const atBottom = $("logs").scrollHeight - $("logs").scrollTop - $("logs").clientHeight < 20;
    $("logs").textContent = log;
    if (atBottom) $("logs").scrollTop = $("logs").scrollHeight;
  }
}

async function read(url, options) {
  const response = await fetch(url, {...options, cache: "no-store"});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Launcher chưa trả lời. Kiểm tra cửa sổ terminal.");
  return data;
}

async function refresh() {
  snapshot = await read("/api/status");
  if (snapshot.dedicated && JSON.stringify(snapshot.dedicated) !== JSON.stringify(metadata.dedicated)) {
    if ($("database").value === "dedicated" && metadata.dedicated.project !== snapshot.dedicated.project) { accountSignature = ""; accountMessage(""); }
    metadata.dedicated = snapshot.dedicated;
    showDatabaseTarget();
  }
  render();
}

async function poll() {
  try {
    await refresh();
    if (pendingDependencyCheck && snapshot.dependency_report && !["working", "stopping"].includes(snapshot.phase)) {
      pendingDependencyCheck = false;
      const {missing, blockers} = snapshot.dependency_report;
      if (missing.length && !blockers.length) {
        confirmDialog("Cài dependency còn thiếu?", missing.join(" · ") + ". Launcher chỉ đồng bộ các nhóm chưa đạt theo manifest.", () => post("install", {}));
      } else if (blockers.length) {
        actionError = "Cần xử lý " + blockers.join(", ") + " trước. Xem bảng kiểm tra.";
        render();
      }
    }
    if (pendingDependencyCheck && ["error", "stopped"].includes(snapshot.phase)) pendingDependencyCheck = false;
  } catch {
    $("notice").textContent = "Mất kết nối với Launcher. Kiểm tra cửa sổ terminal.";
  } finally {
    setTimeout(poll, 850);
  }
}

async function post(action, payload, onAccepted) {
  posting = true;
  actionError = "";
  render();
  try {
    await read(`/api/${action}`, {method: "POST", headers: {"Content-Type": "application/json", "X-Launcher-CSRF": metadata.csrf}, body: JSON.stringify(payload)});
    if (onAccepted) onAccepted();
    await refresh();
    if (action === "preset") actionError = "Đã lưu cấu hình cục bộ.";
  } catch (error) {
    actionError = error.message;
  } finally {
    posting = false;
    render();
  }
}

function confirmDialog(title, message, onAccept, showPort = false, showSecret = false) {
  if ($("dialog").open) return;
  $("dialog-title").textContent = title;
  $("dialog-message").textContent = message;
  $("port-field").hidden = !showPort;
  $("port").disabled = !showPort;
  $("secret-field").hidden = !showSecret;
  $("known-password").disabled = !showSecret;
  $("known-password").value = "";
  $("known-password").maxLength = metadata.password_policy.max;
  $("dialog").returnValue = "";
  $("dialog").addEventListener("close", () => {
    const value = $("known-password").value;
    $("known-password").value = "";
    if ($("dialog").returnValue === "accept") onAccept(value);
  }, {once: true});
  $("dialog").showModal();
}

async function main() {
  metadata = await read("/api/bootstrap");
  const selected = metadata.choices;
  options("profile", Object.entries(metadata.profiles).filter(([, values]) => Object.keys(values.scenarios).length)
    .map(([key, values]) => [key, `${values.name} · ${values.station_id} · ${values.ac_ports} AC + ${values.dc_ports} DC · ${key}`]), selected.profile);
  updateProfile(selected.scenario, selected.policy);
  for (const key of ["mode", "provider", "negotiation", "database"]) $(key).value = selected[key];
  $("interaction-mode").value = selected.interaction_mode || "freeze";
  $("provider").querySelector('option[value="openai"]').textContent = metadata.openai_label;
  infoGrid("environment", [["Python", metadata.environment.python], ["Virtual environment", metadata.environment.venv]]);
  existingProject = (selected.database === "existing" ? selected.compose_project : "") || metadata.existing.project || "";
  $("start-compose").checked = selected.start_compose;
  $("speed").value = scales.includes(String(selected.scale)) ? String(selected.scale) : "custom";
  $("scale").value = selected.scale;
  $("website").href = metadata.website;
  showDatabaseTarget();
  $("create-operator").addEventListener("click", () => {
    const dialog = $("operator-dialog");
    $("operator-email").value = "";
    $("operator-name").value = "";
    $("operator-error").textContent = "";
    dialog.returnValue = "";
    dialog.showModal();
  });
  $("operator-dialog").addEventListener("close", async () => {
    if ($("operator-dialog").returnValue !== "accept") return;
    const email = $("operator-email").value.trim().toLowerCase();
    const name = $("operator-name").value.trim();
    if (!/^[^\s@]+@example\.demo\.invalid$/.test(email) || !name) {
      $("operator-error").textContent = "Dùng email @example.demo.invalid và tên hiển thị hợp lệ.";
      $("operator-dialog").showModal();
      return;
    }
    if (posting || credentialBusy) return;
    posting = true;
    render();
    try {
      const result = await read("/api/create-operator", {
        method: "POST", headers: {"Content-Type": "application/json", "X-Launcher-CSRF": metadata.csrf},
        body: JSON.stringify({choices: choices(), email, name, confirm: true})
      });
      if (!result.stored) showRecoveryPassword(result.password);
      await refresh();
      accountMessage(result.stored ? "Đã tạo Operator demo. Bấm Hiện hoặc Copy password." : "Đã tạo Operator, chưa lưu được mật khẩu. Copy trong hộp thoại.");
    } catch (error) {
      accountMessage(error.message);
    } finally {
      posting = false;
      render();
    }
  });
  $("tab-launch").addEventListener("click", () => selectTab(false));
  $("tab-accounts").addEventListener("click", () => selectTab(true));
  $("account-search").addEventListener("input", render);
  $("account-role").addEventListener("change", render);
  $("refresh-accounts").addEventListener("click", async () => {
    await post("refresh-accounts", choices());
    accountMessage(actionError || "Đã làm mới tài khoản từ DB.");
  });
  $("recovery-copy").addEventListener("click", async () => {
    const value = $("recovery-password").value;
    try { await navigator.clipboard.writeText(value); accountMessage("Đã sao chép mật khẩu mới."); }
    catch { $("recovery-password").select(); }
  });
  $("checklist").replaceChildren(...Object.entries(metadata.stages).map(([key, label]) => {
    const row = element("li");
    const tag = element("span", "Chờ", "tag");
    tag.id = `state-${key}`;
    const detail = element("small");
    detail.id = `detail-${key}`;
    row.append(element("span", label), tag, detail);
    return row;
  }));
  $("profile").addEventListener("change", () => { updateProfile(); render(); });
  $("scenario").addEventListener("change", renderScenarioDetail);
  for (const id of ["mode", "speed", "provider"]) $(id).addEventListener("change", render);
  $("database").addEventListener("change", () => { accountSignature = ""; accountMessage(""); showDatabaseTarget(); render(); if ($("database").value === "existing" && snapshot?.projects == null) post("discover-projects", {}); });
  $("compose-project").addEventListener("change", () => { projectSelectionTouched = true; existingProject = $("compose-project").value; render(); });
  $("project-search").addEventListener("input", renderProjects);
  $("refresh-projects").addEventListener("click", () => post("discover-projects", {}));
  $("configuration").addEventListener("submit", event => {
    event.preventDefault();
    if ($("demo-panel").hidden === false && event.submitter !== $("start")) return;
    if ($("start").disabled) return;
    post("start", {choices: choices()});
  });
  $("initialize-demo").addEventListener("click", () => confirmDialog("Khởi tạo tài khoản demo?",
    "Tự tạo các vai trò còn thiếu với mật khẩu ngẫu nhiên. Không thay đổi tài khoản đã có.",
    () => post("initialize-demo", choices())));
  $("stop").addEventListener("click", () => post("stop", {}));
  $("restart").addEventListener("click", () => confirmDialog("Mở run mới?", "Restart giữ tài khoản, xe và lịch sử. Booking và phiên sạc đang hoạt động thuộc run cũ.",
    () => post("restart", {choices: choices(), confirm_new_run: true})));
  $("inspect").addEventListener("click", () => post("inspect", choices()));
  $("save").addEventListener("click", () => post("preset", choices()));
  $("install").addEventListener("click", () => post("check-dependencies", {}, () => { pendingDependencyCheck = true; }));
  $("test-ai").addEventListener("click", () => confirmDialog("Kiểm tra chat AI?", "Gửi một yêu cầu ngắn cho mỗi model classify và generate. Provider có thể tính phí.", () => post("test-ai", choices())));
  $("test-asr").addEventListener("click", () => $("asr-sample").click());
  $("asr-sample").addEventListener("change", () => {
    const file = $("asr-sample").files[0];
    $("asr-sample").value = "";
    if (!file) return;
    if (file.size > 256 * 1024 || !file.type.startsWith("audio/")) {
      actionError = "Chọn file âm thanh ngắn (audio/*), tối đa 256 KiB.";
      render();
      return;
    }
    confirmDialog("Kiểm tra ASR?", "Gửi đoạn âm thanh bạn chọn đến ASR chính. Provider có thể tính phí. Không lưu đoạn ghi âm.", () => {
      const reader = new FileReader();
      reader.onload = () => post("test-asr", {choices: choices(), audio_base64: String(reader.result).split(",")[1], mime_type: file.type});
      reader.onerror = () => { actionError = "Không đọc được file âm thanh."; render(); };
      reader.readAsDataURL(file);
    });
  });
  $("create").addEventListener("click", () => {
    if ($("create").disabled || $("database").value !== "dedicated") return;
    if (metadata.dedicated.configured) {
      $("port").value = metadata.dedicated.port < 65535 ? metadata.dedicated.port + 1 : 55434;
    }
    confirmDialog(metadata.dedicated.configured ? "Tạo Database khác?" : "Tạo Database?", "Launcher tạo Compose project, migrate schema, seed catalog và tự tạo Resident + Operator demo. Không xóa installation hay dữ liệu cũ.", () => {
      post("create", {port: Number($("port").value)}, () => {
        accountSignature = ""; accountMessage("");
        if (snapshot) snapshot.database = null;
      });
    }, true);
  });
  if ($("database").value === "existing") await post("discover-projects", {});
  await poll();
}

main().catch(error => { $("notice").textContent = error.message; });
