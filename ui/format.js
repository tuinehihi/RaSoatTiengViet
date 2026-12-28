"use strict";

// Thẻ thể thức trong mục Đề xuất; dùng chung hàm của ui.js / Formatting cards among the suggestions, reusing ui.js helpers.
let formatVersion = -1;
let formatData = null;
let formatBusy = false;

window.formatCards = () => formatData?.groups.length ?? 0;

window.loadFormat = async version => {
  if (version === undefined || version === formatVersion || formatBusy) return;
  const previous = formatVersion;
  formatVersion = version;
  try {
    formatData = await api().format_state();
    formatVersion = formatData.version;
    renderFormat();
  } catch {
    formatVersion = previous; // lần hỏi trạng thái sau sẽ thử lại / the next state poll retries
  }
};

function renderFormat() {
  const { groups, message, notes, can_undo } = formatData;
  const status = [message, ...notes].filter(Boolean).join(" ");
  assignText("format-status", status && `Thể thức: ${status}`);
  byId("format-all").hidden = !groups.some(group => group.fixable);
  byId("format-undo").hidden = !can_undo;
  // Giữ các thẻ đang mở khi danh sách được dựng lại / Keep opened cards open across rebuilds.
  const opened = new Set([...document.querySelectorAll("#format-list details[open]")].map(node => node.dataset.key));
  byId("format-list").replaceChildren(...groups.map((group, index) => formatItem(group, index, opened)));
  renderRows();
}

function formatButton(className, label, action) {
  const button = element("button", `button ${className}`, label);
  button.type = "button";
  button.onclick = action;
  return button;
}

function formatItem(group, index, opened) {
  const version = formatData.version;
  const item = element("li", "issue");
  const top = element("div", "issue-top");
  const meta = element("div", "issue-meta");
  const state = !group.verified ? " · chưa xác minh" : group.status === "review" ? " · cần xem lại" : "";
  meta.append(element("span", "kind layout", "Thể thức"), element("span", "issue-position", `${group.count} chỗ${state}`));
  const actions = element("div", "issue-actions");
  const targets = group.places.filter(place => place.block);
  if (targets.length) {
    let next = 0; // bấm nhiều lần để đi lần lượt qua các chỗ / repeated clicks walk through the places
    const jump = formatButton("outline jump-issue", "Đến lỗi", () => jumpToFormat(version, index, targets[next++ % targets.length].id, jump));
    jump.title = "Chọn đoạn có lỗi trong Microsoft Word";
    actions.append(jump);
  }
  const dismiss = formatButton("text dismiss-issue", "×", () => runFormat("", () => api().format_dismiss(version, index)));
  dismiss.title = "Bỏ đề xuất";
  dismiss.setAttribute("aria-label", `Bỏ đề xuất ${group.title}: ${group.property}`);
  actions.append(dismiss);
  top.append(meta, actions);

  const changes = element("div", "changes");
  changes.append(element("span", "original", group.observed), element("span", "arrow", "→"),
    element("span", "suggestion", group.suggested || group.required));

  const details = element("details");
  details.dataset.key = [group.file, group.title, group.property, group.observed, group.status].join("|");
  details.open = opened.has(details.dataset.key);
  const places = element("ul", "format-places");
  for (const place of group.places) {
    const line = element("li", "", place.text + " ");
    if (group.fixable && group.count > 1) line.append(formatButton("text", "Sửa chỗ này", () => applyFormat(version, index, place.id)));
    places.append(line);
  }
  if (group.count > group.places.length) places.append(element("li", "", `… và ${group.count - group.places.length} chỗ khác`));
  details.append(element("summary", "", "Xem ngữ cảnh"),
    element("p", "", [group.message, `Yêu cầu: ${group.required}.`, `Căn cứ: ${group.source}.`].filter(Boolean).join(" ")), places);

  const bottom = element("div", "issue-bottom");
  if (group.fixable) {
    const apply = formatButton("primary apply-issue", "Áp dụng", () => applyFormat(version, index, null));
    apply.title = "Sửa trên bản sao, tệp gốc giữ nguyên";
    apply.disabled = applying;
    bottom.append(apply);
  }
  bottom.append(details);
  item.append(top, element("p", "proposed-sentence", `${group.title}: ${group.property}`), changes, bottom);
  return item;
}

// Mọi thao tác đi qua đây để khóa nút và báo kết quả / Every action locks the buttons and reports its result here.
async function runFormat(waiting, action) {
  if (formatBusy) return null;
  formatBusy = true;
  const buttons = [...document.querySelectorAll("#format-list button, .format-actions button")];
  buttons.forEach(button => { button.disabled = true; });
  assignText("format-feedback", waiting);
  let result = null;
  try {
    result = await action();
    assignText("format-feedback", result.message);
  } catch {
    assignText("format-feedback", "Không nhận được kết quả thể thức. Hãy thử lại.");
  } finally {
    formatBusy = false;
    buttons.forEach(button => { button.disabled = false; });
    window.loadFormat(latest?.format_version); // bản cập nhật đến trong lúc bận / an update that arrived meanwhile
  }
  return result;
}

// Xem trước, hỏi lại rồi mới lưu bản sao / Preview, ask, then save the copy.
async function applyFormat(version, group, issueId) {
  const preview = await runFormat("Đang xem trước…", () => api().format_preview(version, group, issueId));
  if (!preview?.ok) return;
  if (!window.confirm(`${preview.message} Lưu bản sao đã sửa?`)) {
    assignText("format-feedback", "");
    return;
  }
  await runFormat("Đang lưu bản sao…", () => api().format_save(version, group, issueId));
}

async function jumpToFormat(version, group, issueId, button) {
  button.disabled = true;
  showNavigation("Đang định vị trong Word…", "pending");
  try {
    const result = await api().format_navigate(version, group, issueId);
    showNavigation(result.message, result.success ? "success" : "error");
  } catch {
    showNavigation("Không định vị được trong Word. Hãy thử lại.", "error");
  } finally {
    button.disabled = false;
  }
}

byId("format-all").onclick = () => applyFormat(formatData.version, null, null);
byId("format-undo").onclick = () => runFormat("Đang hoàn tác…", () => api().format_undo());
