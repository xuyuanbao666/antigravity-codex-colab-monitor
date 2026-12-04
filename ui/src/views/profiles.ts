import { escapeHtml, state } from "../store.js";

export function renderProfilesPanel(): string {
  const { current, names, draft, pending, confirmRemove, feedback } = state.profiles;
  const blocked = pending !== null || confirmRemove !== null;
  return `
    <section class="card profiles-panel" id="profiles-panel" aria-labelledby="profiles-title">
      <h2 class="card-title" id="profiles-title">账号配置</h2>
      ${names.length ? `
        <ul class="profile-list" aria-label="已配置的账号名称">
          ${names.map((name) => `
            <li>
              <div class="profile-row">
                <code>${escapeHtml(name)}</code>
                ${name === current ? `<span class="tiny-label">当前面板</span>` : current ? `
                  <button class="btn btn-outline-danger btn-sm" type="button"
                    data-remove-profile="${escapeHtml(name)}" aria-label="移除 ${escapeHtml(name)} 的入口"
                    ${blocked ? "disabled" : ""}>移除入口</button>
                ` : ""}
              </div>
              ${name === confirmRemove ? `
                <div class="profile-confirmation" role="group" aria-labelledby="remove-profile-title">
                  <div id="remove-profile-title">移除 <strong>${escapeHtml(name)}</strong> 的面板入口？</div>
                  <div class="tiny-label">Google 授权和本地数据会保留。</div>
                  <div class="profile-confirmation-actions">
                    <button id="btn-cancel-remove-profile" class="btn btn-secondary btn-sm" type="button"
                      ${pending ? "disabled" : ""}>取消</button>
                    <button id="btn-confirm-remove-profile" class="btn btn-danger btn-sm" type="button"
                      ${pending ? "disabled" : ""}>${pending === "remove" ? "移除中…" : "确认移除入口"}</button>
                  </div>
                </div>
              ` : ""}
            </li>
          `).join("")}
        </ul>
      ` : ""}
      ${current && names.includes(current) ? `
        <div class="tiny-label">如需移除当前入口，请先打开另一个账号面板。</div>
      ` : ""}
      <form id="profile-add-form" aria-busy="${pending === "add"}" novalidate>
        <label for="profile-name-input">本地配置名</label>
        <div class="create-row">
          <input id="profile-name-input" class="code-input" type="text" value="${escapeHtml(draft)}"
            placeholder="例如 work-2" autocomplete="off" autocapitalize="none" spellcheck="false"
            maxlength="32" required aria-describedby="profile-name-help"
            ${blocked ? "disabled" : ""} />
          <button class="btn btn-primary" type="submit" ${blocked ? "disabled" : ""}>
            ${pending === "add" ? "添加中…" : "添加"}
          </button>
        </div>
        <div class="tiny-label" id="profile-name-help">
          用 1–32 个字符命名，以小写字母或数字开头，可包含短横线和下划线。Google 账号在授权时选取。
        </div>
      </form>
      ${feedback ? `<div class="${feedback.type === "error" ? "inline-error" : "small"}"
        role="${feedback.type === "error" ? "alert" : "status"}">${escapeHtml(feedback.text)}</div>` : ""}
    </section>
  `;
}
