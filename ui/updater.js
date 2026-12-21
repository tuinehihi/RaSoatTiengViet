"use strict";

// Mục Cập nhật trong Cài đặt; dùng byId, api, assignText của ui.js.
// Update section of Settings; reuses byId, api, assignText from ui.js.
const UPDATE_BUSY = ["checking", "downloading", "applying"];
let updateTimer = 0;
let updateAttached = false;
let deferredVersion = "";

// Hiển thị trạng thái cập nhật từ Python / Render update state from Python.
function renderUpdate(state) {
  const busy = UPDATE_BUSY.includes(state.phase);
  const notice = byId("update-notice");
  notice.hidden = state.phase !== "available" || !state.newer || state.latest === deferredVersion;
  if (!notice.hidden) {
    byId("view-update").textContent = `Có bản ${state.latest} · Xem cập nhật`;
    byId("hide-update").onclick = () => {
      deferredVersion = state.latest;
      notice.hidden = true;
    };
  }
  byId("update-version").textContent = state.latest && state.latest !== state.current
    ? `Đang dùng ${state.current}, bản mới ${state.latest}`
    : `Phiên bản ${state.current}`;
  assignText("update-message", state.message);
  byId("check-update").disabled = busy;
  byId("start-update").hidden = state.phase !== "available";
  const progress = byId("update-progress");
  progress.hidden = state.phase !== "downloading";
  progress.max = state.total || 1;
  progress.value = state.done || 0;
  if (state.phase === "downloading" && state.total) {
    byId("update-message").textContent =
      `Đang tải… ${Math.floor((100 * state.done) / state.total)}%`;
  }
  byId("update-notes").textContent = state.notes || "";
  byId("update-notes-panel").hidden = state.phase !== "available" || !state.notes;
  return busy;
}

// Hỏi trạng thái liên tục khi đang bận / Poll while a check or download runs.
async function pollUpdate() {
  window.clearTimeout(updateTimer);
  try {
    if (renderUpdate(await api().update_state())) updateTimer = window.setTimeout(pollUpdate, 250);
  } catch {
    assignText("update-message", "Không đọc được trạng thái cập nhật.");
  }
}

// Gọi một thao tác rồi theo dõi kết quả / Run an action, then follow its progress.
async function runUpdate(action) {
  try {
    await api()[action]();
  } catch {
    assignText("update-message", "Không thực hiện được thao tác cập nhật.");
  }
  pollUpdate();
}

function attachUpdater() {
  if (updateAttached || !window.pywebview?.api) return;
  updateAttached = true;
  byId("check-update").onclick = () => runUpdate("check_update");
  byId("start-update").onclick = () => {
    if (window.confirm("Ứng dụng sẽ tải bản mới rồi tự đóng và mở lại. Tiếp tục?")) runUpdate("start_update");
  };
  byId("settings").addEventListener("click", pollUpdate);
  byId("view-update").onclick = () => {
    byId("settings").click();
    byId("start-update").focus();
    byId("update-title").scrollIntoView({block: "center"});
  };
  const suggest = () => {
    if (navigator.onLine) runUpdate("suggest_update");
    else pollUpdate();
  };
  window.addEventListener("online", suggest);
  suggest();
}

window.addEventListener("pywebviewready", attachUpdater);
attachUpdater();
