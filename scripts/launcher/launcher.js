"use strict";

const $ = id => document.getElementById(id);
const roles = [["resident", "Resident"], ["operator", "Operator"]];
const phases = {idle: "Sẵn sàng", working: "Đang xử lý", ready: "Showcase đang chạy", stopping: "Đang dừng", stopped: "Đã dừng", error: "Có lỗi"};
const statuses = {pending: "Chờ", running: "Đang chạy", success: "Đạt", error: "Lỗi", stopped: "Đã dừng"};
const scales = ["1", "30", "60", "120"];
let metadata;
let snapshot;
let posting = false;
let existingProject = "";
let actionError = "";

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

function updateProfile(scenario = $("scenario").value, policy = $("policy").value) {
  const profile = metadata.profiles[$("profile").value];
  options("scenario", Object.entries(profile.scenarios).map(([key, item]) => [key, `${item.name} · ${item.time} · ${item.hours} giờ`]), scenario);
  options("policy", Object.entries(metadata.policies).map(([key, version]) => [key, `${key} · v${version}`]), profile.policy || policy);
  $("policy-note").hidden = !profile.policy;
  $("policy-note").textContent = profile.policy ? `Profile trạm cố định policy ${profile.policy}.` : "";
}

function renderAccounts() {
  for (const [role, label] of roles) {
    const group = element("fieldset");
    group.id = `${role}-fields`;
    // All markup here is fixed; no server data is interpolated into HTML.
    group.innerHTML = `<legend>${label}</legend>
      <label class="check"><input id="${role}-enabled" type="checkbox">Tạo ${label}</label>
      <div class="fields" id="${role}-inputs" hidden>
        <label>Email<input type="email" id="${role}-email" maxlength="254" autocomplete="off"></label>
        <label>Tên hiển thị<input id="${role}-name" maxlength="80" autocomplete="off"></label>
        <label>Mật khẩu<input type="password" id="${role}-password" minlength="12" maxlength="256" autocomplete="new-password"></label>
        <label>Xác nhận mật khẩu<input type="password" id="${role}-confirm" minlength="12" maxlength="256" autocomplete="new-password"></label>
        ${role === "resident" ? '<label>Xe mặc định<select id="resident-model"></select></label>' : ''}
      </div>`;
    $("account-forms").append(group);
    $(`${role}-enabled`).addEventListener("change", () => {
      $(`${role}-inputs`).hidden = !$(`${role}-enabled`).checked;
    });
  }
  options("resident-model", [["", "Chọn sau trong Hồ sơ"], ...metadata.models.map(model => [model.id, `${model.name} · ${model.id}`])]);
}

function showDatabaseTarget() {
  const dedicated = $("database").value === "dedicated";
  const target = metadata[dedicated ? "dedicated" : "existing"];
  $("compose-project").value = dedicated ? (target.project || "") : existingProject;
  $("compose-field").hidden = dedicated;
  $("database-note").textContent = target.configured
    ? `${target.host}:${target.port} · DB ${target.name}. ${dedicated ? "Docker Compose giữ volume khi Stop." : "Dùng dịch vụ đang chạy theo mặc định. Tên DB ứng dụng có thể khác POSTGRES_DB."}`
    : target.invalid ? "DATABASE_URL cần trỏ đến một checkpoint PostgreSQL loopback hợp lệ."
    : dedicated ? "Tạo một installation Docker Compose riêng với cổng loopback chưa dùng."
    : "Chưa cấu hình DATABASE_URL trong .env. Có thể chọn Tạo checkpoint riêng.";
}

function choices() {
  const dedicated = $("database").value === "dedicated";
  return {mode: $("mode").value, profile: $("profile").value, scenario: $("scenario").value,
    policy: $("policy").value, scale: Number($("speed").value === "custom" ? $("scale").value : $("speed").value),
    provider: $("provider").value, negotiation: $("negotiation").value, database: $("database").value,
    compose_project: dedicated ? "" : $("compose-project").value.trim(), start_compose: !dedicated && $("start-compose").checked};
}

function enteredAccounts() {
  const accounts = [];
  for (const [role, label] of roles) {
    if (!$(`${role}-enabled`).checked || $(`${role}-fields`).hidden || $("provision").hidden) continue;
    const password = $(`${role}-password`).value;
    const confirm = $(`${role}-confirm`).value;
    const email = $(`${role}-email`).value.trim();
    const name = $(`${role}-name`).value.trim();
    if (![...password].length || [...password].length < 12 || [...password].length > 256 || password !== confirm) {
      throw new Error(`${label} cần mật khẩu 12–256 ký tự và xác nhận trùng khớp.`);
    }
    if (!email || !$(`${role}-email`).checkValidity() || !name) throw new Error(`Nhập email và tên hiển thị hợp lệ cho ${label}.`);
    accounts.push({role, email, name, password, confirm, model: role === "resident" ? $("resident-model").value || null : null});
  }
  return accounts;
}

function blankPasswords() {
  for (const [role] of roles) {
    $(`${role}-password`).value = "";
    $(`${role}-confirm`).value = "";
  }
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
  $("start").disabled = busy || ready || publicMode;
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
  $("mode-note").textContent = publicMode
    ? "Public Live chưa hỗ trợ ở bản này. Chọn Presentation để Start."
    : "Presentation dùng một Shared Run hữu hạn. Hold khi tương tác đang bật theo yêu cầu của luồng ghi. Mỗi Start mở run mới.";
  $("custom-field").hidden = $("speed").value !== "custom";
  $("ai-note").textContent = state.ai_tested?.includes($("provider").value)
    ? "Router classify và generate đã nhận phản hồi trong phiên Launcher này."
    : metadata.ai[$("provider").value];
  const db = state.database?.target === $("database").value ? state.database : null;
  $("db-result").hidden = !db;
  $("accounts").hidden = !db?.accounts.length;
  $("accounts").replaceChildren(...(db?.accounts || []).map(account => element("li", `${account.email} · ${account.role}`)));
  if (db) {
    const provision = db.used && (!db.counts.resident || !db.counts.operator) ? " · Thiếu credential, hãy tạo checkpoint riêng." : "";
    $("db-result").textContent = `Revision ${db.revision} · Catalog ${db.catalog ? "đã seed" : "chưa đủ"} · Resident ${db.counts.resident} · Operator ${db.counts.operator}${db.in_use ? " · Đang có runtime sở hữu" : ""}${provision}`;
  }
  $("provision").hidden = ready || Boolean(db?.used || (db?.counts.resident && db?.counts.operator));
  for (const [role] of roles) {
    $(`${role}-fields`).hidden = Boolean(db?.counts[role]);
    $(`${role}-fields`).disabled = busy;
  }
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
    $("effective").replaceChildren(...[["Run", effective.run_id], ["Trạm", effective.profile], ["Kịch bản", effective.scenario],
      ["Policy", effective.policy], ["Tốc độ", `${effective.scale}×`], ["Chat", effective.provider],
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
  render();
}

async function poll() {
  try {
    await refresh();
    if (snapshot.phase === "idle" && snapshot.database?.target === "dedicated" && !metadata.dedicated.configured) {
      metadata.dedicated = (await read("/api/bootstrap")).dedicated;
      showDatabaseTarget();
    }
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

function confirmDialog(title, message, onAccept, showPort = false) {
  $("dialog-title").textContent = title;
  $("dialog-message").textContent = message;
  $("port-field").hidden = !showPort;
  $("port").disabled = !showPort;
  $("dialog").returnValue = "";
  $("dialog").addEventListener("close", () => {
    if ($("dialog").returnValue === "accept") onAccept();
  }, {once: true});
  $("dialog").showModal();
}

async function main() {
  metadata = await read("/api/bootstrap");
  const selected = metadata.choices;
  options("profile", Object.entries(metadata.profiles).filter(([, values]) => Object.keys(values.scenarios).length)
    .map(([key, values]) => [key, `${values.name} · ${key} · ${values.ports} cổng`]), selected.profile);
  updateProfile(selected.scenario, selected.policy);
  for (const key of ["mode", "provider", "negotiation", "database"]) $(key).value = selected[key];
  existingProject = selected.compose_project || metadata.existing.project || "";
  $("start-compose").checked = selected.start_compose;
  $("speed").value = scales.includes(String(selected.scale)) ? String(selected.scale) : "custom";
  $("scale").value = selected.scale;
  $("asr").textContent = metadata.asr;
  $("website").href = metadata.website;
  showDatabaseTarget();
  renderAccounts();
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
  for (const id of ["mode", "speed", "provider"]) $(id).addEventListener("change", render);
  $("database").addEventListener("change", () => { showDatabaseTarget(); render(); });
  $("compose-project").addEventListener("input", () => { existingProject = $("compose-project").value; });
  $("configuration").addEventListener("submit", event => {
    event.preventDefault();
    if ($("start").disabled) return;
    try {
      const accounts = enteredAccounts();
      post("start", {choices: choices(), accounts}, blankPasswords);
    } catch (error) {
      actionError = error.message;
      render();
    }
  });
  $("stop").addEventListener("click", () => post("stop", {}));
  $("restart").addEventListener("click", () => confirmDialog("Mở run mới?", "Restart giữ tài khoản, xe và lịch sử. Booking và phiên sạc đang hoạt động thuộc run cũ.",
    () => post("restart", {choices: choices(), confirm_new_run: true}, blankPasswords)));
  $("inspect").addEventListener("click", () => post("inspect", choices()));
  $("save").addEventListener("click", () => post("preset", choices()));
  $("install").addEventListener("click", () => confirmDialog("Cài dependency?", "Cài theo manifest backend và chạy npm ci nếu frontend chưa khớp lockfile.", () => post("install", {})));
  $("test-ai").addEventListener("click", () => confirmDialog("Kiểm tra chat AI?", "Gửi một yêu cầu ngắn cho mỗi model classify và generate. Provider có thể tính phí.", () => post("test-ai", choices())));
  $("create").addEventListener("click", () => confirmDialog("Tạo checkpoint PostgreSQL riêng?", "Launcher tạo Compose project, DB và tài khoản hệ thống mới trên cổng đã chọn. Installation cũ vẫn giữ dữ liệu.", () => {
    post("create", {port: Number($("port").value)}, () => {
      metadata.dedicated = {configured: false};
      $("database").value = "dedicated";
      $("provision").open = true;
      showDatabaseTarget();
    });
  }, true));
  await poll();
}

main().catch(error => { $("notice").textContent = error.message; });
