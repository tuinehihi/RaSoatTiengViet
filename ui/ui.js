"use strict";

// Truy c?p ph?n t? DOM v? c?u n?i Python do WebView2 cung c?p.
const byId = id => document.getElementById(id);
const api = () => window.pywebview.api;
const kindName = { chinh_ta: "Chính tả", thieu_tu: "Thiếu từ", thua_tu: "Thừa từ", trinh_bay: "Trình bày" };
// Gi? phi?n b?n tr?ng th?i v? kh?a ?? tr?nh v? l?i giao di?n khi d? li?u ch?a ??i.
let latest = null;
let revision = -1;
let rowsKey = "";
let modelsKey = "";
let connected = false;
let navigationBusy = false;
let selectedIssue = null;
let applying = false;

function canApply(row) {
  return canNavigate(row) && !!row.issue_id && (row.kind === "trinh_bay" || row.original !== row.suggestion);
}

async function applySuggestions(scope, rows, bulk) {
  if (applying || !rows.length) return;
  const ids = rows.map(row => row.issue_id);
  if (bulk && !window.confirm(`Áp dụng ${ids.length} đề xuất Word đang hiển thị? Bạn có thể hoàn tác hoặc lưu trong Word.`)) return;
  applying = true;
  byId("apply-all").disabled = true;
  document.querySelectorAll(".apply-issue").forEach(button => button.disabled = true);
  assignText("apply-feedback", "Đang sửa trong Word…");
  try {
    const result = await api().apply_suggestions(scope, ids);
    assignText("apply-feedback", result.message);
  } catch {
    assignText("apply-feedback", "Không nhận được kết quả. Hãy kiểm tra văn bản trong Word.");
  } finally {
    applying = false;
    byId("apply-all").disabled = false;
    document.querySelectorAll(".apply-issue").forEach(button => button.disabled = false);
  }
}

// Only Word sources with verified offsets can be opened.
function canNavigate(row) {
  return !!row && Number.isInteger(row.anchor) && row.anchor >= 0 &&
    !!row.paragraph && (latest?.mode === "word" ||
      (latest?.mode === "file" && /\.doc[xm]?$/i.test(row.filepath || ""))) &&
    row.can_navigate !== false;
}

function showNavigation(message, status) {
  const node = byId("word-feedback");
  node.dataset.status = status;
  assignText("word-feedback", message);
}


// T?o ph?n t? DOM, g?n l?p v? n?i dung v?n b?n an to?n.
function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// C?p nh?t l? do, ng? c?nh v? ph?n t? v?ng khi d? li?u c?a h?ng thay ??i.
function updateIssueText(item, row) {
  item.querySelector(".issue-position").textContent = row.position || row.location;
  const changes = item.querySelector(".changes");
  const canJump = canNavigate(row);
  item.querySelector(".jump-issue").hidden = !canJump;
  const apply = item.querySelector(".apply-issue");
  apply.hidden = !canApply(row);
  apply.disabled = applying;
  apply.setAttribute("aria-label", `Áp dụng sửa “${row.original}” thành “${row.suggestion}” trong Word`);
  item.classList.toggle("issue-selected", !!selectedIssue && selectedIssue === row.issue_id);
  changes.title = canJump ? "Chọn vị trí lỗi trong Word" : "";
  changes.tabIndex = canJump ? 0 : -1;
  if (canJump) changes.setAttribute("role", "button");
  else changes.removeAttribute("role");
  if (item.issueRow && item.issueRow.reason === row.reason
      && item.issueRow.excerpt === row.excerpt
      && JSON.stringify(item.issueRow.preview) === JSON.stringify(row.preview)) {
    item.issueRow = row;
    return;
  }
  item.issueRow = row;
  const details = item.querySelector("details");
  details.querySelector("p").textContent = row.reason;
  details.querySelector("blockquote").textContent = row.excerpt;
  const sentence = item.querySelector(".proposed-sentence");
  sentence.hidden = !row.preview?.length;
  sentence.replaceChildren(...(row.preview || []).map(([text, marked]) => marked
    ? element("mark", row.kind === "thua_tu" ? "changed-word removed-word" : "changed-word", text)
    : document.createTextNode(text)));
}

// D?ng m?t h?ng ?? xu?t v? g?n thao t?c sao ch?p, b? qua ho?c x?c nh?n.
function issueItem(row, scope) {
  const item = element("li", "issue");
  item.issueScope = scope;
  const top = element("div", "issue-top");
  const meta = element("div", "issue-meta");
  meta.append(
    element("span", row.kind === "chinh_ta" ? "kind" : row.kind === "trinh_bay" ? "kind layout" : "kind missing", kindName[row.kind]),
    element("span", "issue-position", row.position || row.location)
  );
  const copy = element("button", "button text", "Sao chép");
  copy.type = "button";
  copy.setAttribute("aria-label", "Sao chép đề xuất " + row.suggestion);
  copy.onclick = async () => {
    const success = await api().copy(row.suggestion).catch(() => false);
    copy.textContent = success ? "Đã chép" : "Thử lại";
    byId("feedback").textContent = success ? "Đã sao chép đề xuất." : "Chưa sao chép được đề xuất.";
  };
  const dismiss = element("button", "button text dismiss-issue", "×");
  const key = () => {
    const r = item.issueRow;
    return [r.location, r.kind, r.original, r.suggestion, r.excerpt, r.anchor];
  };
  dismiss.type = "button";
  dismiss.title = "Bỏ đề xuất";
  dismiss.setAttribute("aria-label", "Bỏ đề xuất " + row.suggestion);
  dismiss.onclick = async () => {
    dismiss.disabled = true;
    const success = await api().dismiss(item.issueScope, key())
      .catch(() => false);
    if (!success) dismiss.disabled = false;
    byId("feedback").textContent = success ? "Đã bỏ đề xuất." : "Chưa bỏ được đề xuất.";
  };
  const confirm = element("button", "button text confirm-issue", "Xác nhận đúng");
  confirm.type = "button";
  confirm.title = "Giữ từ gốc trong từ điển cá nhân";
  confirm.setAttribute("aria-label", "Xác nhận đúng: " + row.original);
  confirm.onclick = async () => {
    confirm.disabled = true;
    const success = await api().confirm_correct(item.issueScope, key()).catch(() => false);
    if (!success) {
      confirm.disabled = false;
      confirm.textContent = "Thử lại";
    }
    byId("feedback").textContent = success ? "Đã lưu từ gốc và bỏ đề xuất." : "Chưa lưu được từ gốc.";
  };
  const actions = element("div", "issue-actions");
  const jump = element("button", "button outline jump-issue", "Đến lỗi");
  jump.type = "button";
  jump.title = "Chọn vùng lỗi trong Microsoft Word";
  jump.onclick = () => showInWord();
  // Lỗi trình bày không phải từ nên không lưu vào từ điển / Layout issues are not dictionary words.
  actions.append(jump, copy, ...(row.kind === "trinh_bay" ? [] : [confirm]), dismiss);
  top.append(meta, actions);
  const changes = element("div", "changes");
  // Send the stable issue ID and show the structured backend result.
  async function showInWord() {
    const r = item.issueRow;
    if (!canNavigate(r) || navigationBusy) return;
    navigationBusy = true;
    jump.disabled = true;
    const requestScope = item.issueScope;
    showNavigation("Đang định vị trong Word…", "pending");
    try {
      const result = await api().navigate_detail(requestScope, r.issue_id || key());
      if (latest?.dismiss_scope !== requestScope &&
          !latest?.rows.some(x => x.issue_id && x.issue_id === r.issue_id)) return;
      const code = result?.code || "UNKNOWN";
      const message = result?.message || "Không nhận được kết quả định vị.";
      showNavigation(`${message} [${code}]`, result?.success ?
        (code === "OK_BACKGROUND" ? "warning" : "success") : "error");
      selectedIssue = result?.success ? r.issue_id : null;
      for (const entry of byId("issue-list").children) {
        entry.classList.toggle("issue-selected", !!selectedIssue && entry.issueRow.issue_id === selectedIssue);
      }
    } catch {
      showNavigation("Không kết nối được API định vị. Hãy kiểm tra bản vá backend.", "error");
    } finally {
      navigationBusy = false;
      jump.disabled = false;
    }
  }
  item.addEventListener("click", event => {
    if (!event.target.closest("button, details")) showInWord();
  });
  changes.addEventListener("keydown", event => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      showInWord();
    }
  });
  changes.append(
    // Hiện dấu cách thừa vì hai vế trông giống nhau / Make the extra space visible.
    element("span", "original", row.original === row.suggestion ? row.original.replace(" ", "␣␣") : row.original),
    element("span", "arrow", "→"),
    element("span", "suggestion", row.suggestion)
  );
  const details = element("details");
  details.append(element("summary", "", "Xem ngữ cảnh"), element("p"), element("blockquote"));
  const apply = element("button", "button primary apply-issue", "Áp dụng");
  apply.type = "button";
  apply.title = "Sửa trực tiếp trong Word";
  apply.onclick = () => applySuggestions(item.issueScope, [item.issueRow], false);
  const bottom = element("div", "issue-bottom");
  bottom.append(apply, details);
  item.append(top, changes, element("p", "proposed-sentence"), bottom);
  updateIssueText(item, row);
  return item;
}

// L?c danh s?ch v? d?ng l?i c?c h?ng c? ?? gi? tr?ng th?i m? v? v? tr? b?n ph?m.
function renderRows() {
  if (!latest) return;
  const all = latest.rows;
  const filter = byId("filter").value;
  const rows = filter ? all.filter(row => row.kind === filter) : all;
  // Thẻ thể thức nằm cùng mục Đề xuất / Formatting cards share this section.
  const formatCards = window.formatCards?.() ?? 0;
  const formatShown = !filter || filter === "the_thuc" ? formatCards : 0;
  const count = all.length + formatCards;
  byId("format-list").hidden = !formatShown;
  const editable = rows.filter(canApply);
  const applyAll = byId("apply-all");
  const scope = latest.dismiss_scope;
  applyAll.hidden = !editable.length;
  applyAll.title = `Áp dụng ${editable.length} đề xuất Word đang hiển thị`;
  applyAll.onclick = () => applySuggestions(scope, editable, true);
  byId("total").hidden = !count;
  byId("total").textContent = count;
  byId("filter").disabled = !count && !filter;
  byId("empty").hidden = !!(rows.length + formatShown);
  if (!rows.length) {
    byId("empty-text").textContent = count ? "Không có đề xuất thuộc loại này."
      : latest.has_dismissed && (latest.ai_complete || latest.phase === "stopped")
        ? "Không còn đề xuất đang hiển thị."
      : latest.phase === "active" ? (latest.ai_complete
        ? "Mô hình chưa phát hiện lỗi."
        : "Đề xuất sẽ hiện khi mô hình trả kết quả.")
      : latest.phase === "loading" ? "Đang đọc văn bản…"
      : latest.phase === "empty" ? "Chưa đọc được chữ trong tài liệu."
      : "Đề xuất sửa sẽ xuất hiện ở đây.";
  }
  const key = JSON.stringify([latest.dismiss_scope, latest.mode, rows]);
  if (key === rowsKey) return;
  rowsKey = key;
  const list = byId("issue-list");
  // Nh?m c?c h?ng hi?n c? ?? gh?p v?i k?t qu? m?i theo kh?a.
  const existing = new Map();
  for (const item of list.children) {
    const group = existing.get(item.dataset.key) || [];
    group.push(item);
    existing.set(item.dataset.key, group);
  }
  const next = rows.map(row => {
    const rowKey = JSON.stringify(row.issue_id ? [row.issue_id] : [latest.dismiss_scope, row.location, row.original, row.suggestion, row.kind, row.anchor]);
    const group = existing.get(rowKey);
    if (group?.length) {
      const match = group.findIndex(item => item.issueRow.excerpt === row.excerpt && item.issueRow.anchor === row.anchor);
      const [item] = group.splice(Math.max(0, match), 1);
      item.issueScope = latest.dismiss_scope;
      updateIssueText(item, row);
      return item;
    }
    const item = issueItem(row, latest.dismiss_scope);
    item.dataset.key = rowKey;
    return item;
  });
  for (const group of existing.values()) for (const item of group) item.remove();
  let position = list.firstElementChild;
  for (const item of next) {
    if (item === position) position = position.nextElementSibling;
    else list.insertBefore(item, position);
  }
}

// G?n n?i dung v? ?n ph?n t? n?u kh?ng c? ch? ?? hi?n th?.
function assignText(id, text) {
  byId(id).textContent = text;
  byId(id).hidden = !text;
}

// Mở từ điển ngay trong vùng cài đặt và chỉnh từng từ tại chỗ.
async function loadDictionary(message = "") {
  const entries = byId("dictionary-entries");
  assignText("dictionary-feedback", message || "Đang đọc từ điển…");
  try {
    const data = await api().dictionary();
    if (!byId("dictionary-panel").open) return;
    entries.replaceChildren();
    for (const [table, label] of [["accepted", "Từ đã xác nhận"], ["corrections", "Cặp từ đã sửa"]]) {
      const values = data[table];
      if (!values.length) continue;
      entries.append(element("h3", "dictionary-heading", label));
      for (const value of values) {
        const words = table === "accepted" ? [value] : value;
        const row = element("div", "dictionary-entry");
        for (const [index, word] of words.entries()) {
          if (index) row.append(element("span", "arrow", "→"));
          const text = element("button", "dictionary-word", word);
          text.type = "button";
          text.onclick = () => editDictionaryWord(row, text, table, words, index);
          row.append(text);
        }
        const remove = element("button", "button text", "×");
        remove.type = "button";
        remove.setAttribute("aria-label", "Xóa " + words.join(" → "));
        remove.onclick = () => commitDictionary(row, table, words, null);
        row.append(remove);
        entries.append(row);
      }
    }
    if (!entries.childElementCount) entries.append(element("p", "notes", "Từ điển chưa có mục nào."));
    assignText("dictionary-feedback", message);
  } catch {
    assignText("dictionary-feedback", "Chưa đọc được từ điển.");
  }
}

function editDictionaryWord(row, text, table, words, index) {
  const input = element("input", "dictionary-input");
  input.type = "text";
  input.value = words[index];
  input.setAttribute("aria-label", "Từ cần sửa");
  text.replaceWith(input);
  input.focus();
  input.select();
  let finished = false;
  const finish = save => {
    if (finished) return;
    finished = true;
    const value = input.value.trim();
    if (!save || value === words[index]) {
      input.replaceWith(text);
      if (!save) text.focus();
      return;
    }
    const next = [...words];
    next[index] = value;
    commitDictionary(row, table, words, next);
  };
  input.onblur = () => finish(true);
  input.onkeydown = event => {
    if (event.key === "Enter" || event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      finish(event.key === "Enter");
    }
  };
}

async function commitDictionary(row, table, old, next) {
  for (const control of row.querySelectorAll("button, input")) control.disabled = true;
  const saved = await api().change_dictionary(table, old, next).catch(() => false);
  await loadDictionary(saved ? "" : "Chưa lưu được. Kiểm tra mục trống hoặc trùng rồi thử lại.");
}

// ??ng b? tr?ng th?i ngu?n, ti?n ??, c?i ??t v? danh s?ch ?? xu?t.
function render(state) {
  if (!applying && (latest?.source !== state.source || latest?.mode !== state.mode)) {
    assignText("apply-feedback", "");
  }
  if (latest?.dismiss_scope !== state.dismiss_scope && !state.rows.some(r => r.issue_id === selectedIssue)) {
    selectedIssue = null;
    showNavigation("", "");
  }
  latest = state;
  byId("status").textContent = state.phase === "idle" ? "Chọn nguồn để bắt đầu rà soát." : state.status;
  byId("status-dot").className = "status-dot " + state.phase;
  assignText("source", state.source);
  assignText("notes", state.notes.join(" "));
  assignText("ai-status", state.ai_message);
  byId("source-controls").hidden = !state.mode;
  byId("follow").disabled = state.mode === "word";
  document.documentElement.dataset.theme = state.settings.dark_mode ? "dark" : "light";
  for (const setting of ["pin", "ocr", "dark_mode", "dictionary_rules", "layout_check"]) byId(setting).checked = !!state.settings[setting];
  // Ch? d?ng l?i c?c l?a ch?n Ollama khi danh s?ch m? h?nh ??i.
  const key = JSON.stringify(state.settings.models);
  if (key !== modelsKey) {
    modelsKey = key;
    byId("model").replaceChildren(...state.settings.models.map(model => {
      const option = element("option", "", model);
      option.value = model;
      return option;
    }));
  }
  byId("model").value = state.settings.model;
  byId("spell_model").value = state.settings.spell_model;
  byId("missing_model").value = state.settings.missing_model;
  byId("standard").value = state.settings.standard;
  byId("ollama-setting").hidden = state.settings.missing_model === "vit5"
    && state.settings.spell_model !== "ollama";
  assignText("model-message", state.settings.model_message);
  const {dictionary_count: corrected, accepted_count: accepted} = state.settings;
  byId("dictionary-status").textContent = state.settings.dictionary_message
    || (corrected || accepted
      ? `Đã lưu ${corrected} cặp sửa và ${accepted} từ hoặc cụm từ đúng.`
      : "Tự lưu các cặp sửa và các từ bạn xác nhận đúng.");
  renderRows();
  window.loadFormat?.(state.format_version);
}

// H?i Python theo phi?n b?n tr?ng th?i ?? tr?nh t?i l?i d? li?u kh?ng ??i.
async function poll() {
  try {
    const next = await api().state(revision);
    if (next) {
      render(next);
      revision = next.revision;
    }
  } catch {
    byId("status").textContent = "Đang kết nối lại với ứng dụng…";
    revision = -1;
  } finally {
    window.setTimeout(poll, 130);
  }
}

// G?n n?t v? t?y ch?n sau khi WebView2 s?n s?ng.
function attach() {
  if (connected || !window.pywebview?.api) return;
  connected = true;
  const actions = {
    follow: "follow_word", pick: "pick_file", "pick-folder": "pick_folder", retry: "retry",
    stop: "stop", "refresh-models": "refresh_models",
  };
  for (const [id, action] of Object.entries(actions)) {
    byId(id).onclick = async () => {
      const button = byId(id);
      button.disabled = true;
      try {
        await api()[action]();
      } catch {
        byId("feedback").textContent = "Không thực hiện được thao tác. Hãy thử lại.";
      } finally {
        button.disabled = id === "follow" && latest?.mode === "word";
      }
    };
  }
  // G?i thay ??i c?i ??t sang Python v? tr? giao di?n v? tr?ng th?i c? khi c? l?i.
  for (const key of ["ocr", "pin", "model", "spell_model", "missing_model", "dark_mode", "dictionary_rules", "layout_check", "standard"]) {
    byId(key).onchange = async event => {
      try {
        await api().options({ [key]: event.target.type === "checkbox" ? event.target.checked : event.target.value });
      } catch {
        if (latest) render(latest);
        byId("feedback").textContent = "Chưa đổi được cài đặt.";
      }
    };
  }
  byId("settings").onclick = () => byId("preferences").showModal();
  const info = byId("app-info");
  const infoToggle = byId("app-info-toggle");
  function showInfo(open) {
    info.hidden = !open;
    infoToggle.setAttribute("aria-expanded", String(open));
  }
  infoToggle.onclick = () => showInfo(info.hidden);
  byId("dictionary-panel").ontoggle = event => {
    if (event.target.open) loadDictionary();
  };
  byId("preferences").addEventListener("close", () => {
    byId("dictionary-panel").open = false;
    showInfo(false);
  });
  byId("filter").onchange = renderRows;
  poll();
}

// H? tr? c? tr??ng h?p c?u n?i s?n s?ng ngay v? tr??ng h?p xu?t hi?n sau.
window.addEventListener("pywebviewready", attach);
attach();
