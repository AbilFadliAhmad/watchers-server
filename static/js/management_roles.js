const ACCESS_LIST = [
    { key: "pesan", label: "Pesan", icon: "message-square" },
    { key: "kunci", label: "Kunci", icon: "lock" },
    { key: "kunjungi", label: "Kunjungi", icon: "external-link" },
    { key: "update", label: "Update", icon: "refresh-cw" },
    { key: "matikan", label: "Matikan", icon: "power" },
    { key: "log_aktifitas", label: "Log Aktifitas", icon: "activity" },
    { key: "kesehatan_client", label: "Kesehatan Client", icon: "heart-pulse" },
    { key: "file_explorer", label: "File Explorer", icon: "folder" },
    { key: "edit_nama", label: "Edit Nama", icon: "pencil" }
];

const expandedRoleEditors = new Set();

function escapeHtmlRole(str) {
    return String(str)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

function parseRoleAccess(rawAccess) {
    if (!rawAccess) return {};
    if (typeof rawAccess === "object") return rawAccess;
    try {
        const parsed = JSON.parse(rawAccess);
        return typeof parsed === "object" && parsed !== null ? parsed : {};
    } catch {
        return {};
    }
}

document.addEventListener("DOMContentLoaded", () => {
    if (!document.getElementById("role-modal")) {
        const modalElement = document.createElement("div");
        modalElement.id = "role-modal";
        modalElement.className = "fixed inset-0 bg-black/80 z-50 hidden items-center justify-center p-4";

        const accessTogglesHTML = ACCESS_LIST.map(item => `
            <label class="flex items-center justify-between bg-gray-950 border border-gray-800 hover:border-purple-500/50 rounded-xl px-3 py-2 cursor-pointer transition">
                <div class="flex items-center gap-2 min-w-0">
                    <i data-lucide="${item.icon}" class="w-3.5 h-3.5 text-gray-400 shrink-0"></i>
                    <span class="text-[11px] font-medium text-gray-300 truncate">${item.label}</span>
                </div>
                <div class="relative inline-flex items-center shrink-0 ml-2">
                    <input type="checkbox" name="access_${item.key}" value="${item.key}" class="sr-only peer access-checkbox">
                    <div class="w-7 h-4 bg-gray-800 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-gray-400 peer-checked:after:bg-white after:rounded-full after:h-3 after:w-3 after:transition-all peer-checked:bg-purple-600"></div>
                </div>
            </label>
        `).join("");

        modalElement.innerHTML = `
            <div class="bg-gray-900 border border-gray-800 w-full max-w-xl rounded-2xl p-6 shadow-2xl relative flex flex-col max-h-[90vh]">
                <!-- Header Modal -->
                <div class="flex items-center justify-between pb-3 border-b border-gray-800">
                    <div class="flex items-center gap-2.5">
                        <div class="w-9 h-9 rounded-xl bg-purple-600/20 border border-purple-500/30 text-purple-400 flex items-center justify-center">
                            <i data-lucide="shield" class="w-5 h-5"></i>
                        </div>
                        <div>
                            <h3 class="text-sm font-bold text-gray-100">Managemen Jabatan</h3>
                            <p class="text-[11px] text-gray-400">Tambah dan atur template hak akses fitur per jabatan</p>
                        </div>
                    </div>
                    <button onclick="closeRoleModal()" class="text-gray-400 hover:text-white p-1 rounded-lg hover:bg-gray-800 transition">
                        <i data-lucide="x" class="w-5 h-5"></i>
                    </button>
                </div>

                <!-- Form Tambah Role Baru -->
                <form onsubmit="submitCreateRole(event)" class="mt-4 space-y-3">
                    <div>
                        <label for="role-name-input" class="block text-xs font-semibold text-gray-300 mb-1">Jabatan Baru</label>
                        <div class="flex gap-2">
                            <input type="text" id="role-name-input" required placeholder="Contoh: asisten_lab"
                                class="flex-1 bg-gray-950 border border-gray-800 focus:border-purple-500 rounded-xl px-3.5 py-2 text-xs text-gray-100 placeholder-gray-600 focus:outline-none transition">
                            <button type="submit" class="px-4 py-2 bg-purple-600 hover:bg-purple-500 text-white text-xs font-semibold rounded-xl flex items-center gap-1.5 shadow-lg shadow-purple-600/20 transition cursor-pointer">
                                <i data-lucide="plus" class="w-4 h-4"></i> Tambah
                            </button>
                        </div>
                    </div>

                    <!-- Grid Pengaturan Hak Akses Role Baru -->
                    <div>
                        <div class="flex items-center justify-between mb-1.5">
                            <span class="text-[11px] font-semibold text-gray-400">Hak Akses Default</span>
                            <button type="button" onclick="toggleAllAccess()" class="text-[10px] text-purple-400 hover:text-purple-300 transition cursor-pointer">Pilih Semua / Reset</button>
                        </div>
                        <div class="grid grid-cols-2 sm:grid-cols-3 gap-2">
                            ${accessTogglesHTML}
                        </div>
                    </div>
                </form>

                <!-- List Role Terdaftar -->
                <div class="mt-4 pt-3 border-t border-gray-800 flex-1 overflow-hidden flex flex-col">
                    <div class="flex justify-between items-center mb-2">
                        <p class="text-xs font-semibold text-gray-400">Daftar Jabatan</p>
                        <span id="role-count-badge" class="text-[10px] font-mono text-purple-400 bg-purple-950/60 border border-purple-800/50 px-2 py-0.5 rounded-full">0 Jabatan</span>
                    </div>
                    <div id="role-list-container" class="overflow-y-auto space-y-2 pr-1 custom-scrollbar flex-1">
                        <p class="text-xs text-gray-500 text-center py-4">Memuat data jabatan...</p>
                    </div>
                </div>
            </div>
        `;

        document.body.appendChild(modalElement);
        if (typeof lucide !== "undefined") lucide.createIcons();
    }
});

function toggleAllAccess() {
    const checkboxes = document.querySelectorAll(".access-checkbox");
    const allChecked = Array.from(checkboxes).every(cb => cb.checked);
    checkboxes.forEach(cb => { cb.checked = !allChecked; });
}

function openRoleModal() {
    const modal = document.getElementById("role-modal");
    if (modal) {
        modal.classList.remove("hidden");
        modal.classList.add("flex");
    }
    const dropdown = document.getElementById("profile-dropdown");
    if (dropdown) dropdown.classList.add("hidden");

    loadRolesFromGlobal();
}

function closeRoleModal() {
    const modal = document.getElementById("role-modal");
    if (modal) {
        modal.classList.add("hidden");
        modal.classList.remove("flex");
    }
}

function loadRolesFromGlobal() {
    const badge = document.getElementById("role-count-badge");
    if (badge) badge.innerText = `${(roles || []).length} Jabatan`;
    renderRoleList();
}

function toggleRoleEditor(encodedRoleName) {
    const roleName = decodeURIComponent(encodedRoleName);
    if (expandedRoleEditors.has(roleName)) {
        expandedRoleEditors.delete(roleName);
    } else {
        expandedRoleEditors.add(roleName);
    }
    renderRoleList();
}

function renderRoleList() {
    const container = document.getElementById("role-list-container");
    if (!container) return;

    if (!roles || roles.length === 0) {
        container.innerHTML = `<p class="text-xs text-gray-500 text-center py-4">Belum ada role terdaftar.</p>`;
        return;
    }

    container.innerHTML = roles.map(r => {
        const roleName = typeof r === "string" ? r : r.name;
        const safeRoleName = escapeHtmlRole(roleName);
        const encodedRoleName = encodeURIComponent(roleName);
        const isAdmin = roleName.toLowerCase() === "admin";
        const roleAccess = typeof r === "object" ? parseRoleAccess(r.access) : {};
        const isExpanded = expandedRoleEditors.has(roleName);

        const activeBadges = isAdmin
            ? `<span class="text-[9px] px-1.5 py-0.5 rounded bg-purple-950 text-purple-300 border border-purple-800/50">SEMUA AKSES</span>`
            : ACCESS_LIST.filter(item => roleAccess[item.key])
                .map(item => `<span class="text-[9px] px-1.5 py-0.5 rounded bg-gray-900 text-gray-300 border border-gray-700">${item.label}</span>`)
                .join("");

        const editorGridHTML = !isAdmin && isExpanded
            ? `<div class="grid grid-cols-2 sm:grid-cols-3 gap-1.5 pt-2 mt-1 border-t border-gray-800/80" data-role-editor="${encodedRoleName}">
                ${ACCESS_LIST.map(item => `
                    <label class="flex items-center justify-between bg-gray-900/70 border border-gray-800 hover:border-purple-500/40 rounded-lg px-2.5 py-1.5 cursor-pointer transition">
                        <span class="text-[10px] text-gray-300 truncate">${item.label}</span>
                        <div class="relative inline-flex items-center shrink-0 ml-1.5">
                            <input type="checkbox"
                                value="${item.key}"
                                ${roleAccess[item.key] ? "checked" : ""}
                                onchange="updateExistingRoleAccess('${encodedRoleName}', this)"
                                class="sr-only peer role-edit-checkbox">
                            <div class="w-6 h-3.5 bg-gray-800 rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-gray-400 peer-checked:after:bg-white after:rounded-full after:h-2.5 after:w-2.5 after:transition-all peer-checked:bg-purple-600"></div>
                        </div>
                    </label>
                `).join("")}
            </div>`
            : "";

        return `
            <div class="bg-gray-950 border border-gray-800 p-2.5 rounded-xl space-y-2">
                <div class="flex items-center justify-between gap-2">
                    <div class="flex items-center gap-2.5 min-w-0">
                        <i data-lucide="shield-check" class="w-4 h-4 text-purple-400 shrink-0"></i>
                        <span class="text-xs font-semibold text-gray-200 uppercase truncate">${safeRoleName}</span>
                    </div>
                    <div class="flex items-center gap-1 shrink-0">
                        ${
                            isAdmin
                            ? `<span class="text-[10px] text-gray-500 font-mono">SYSTEM</span>`
                            : `<button type="button" onclick="toggleRoleEditor('${encodedRoleName}')" class="px-2 py-1 text-[10px] font-medium ${isExpanded ? "text-purple-300 bg-purple-950/60" : "text-gray-400 hover:text-purple-300 hover:bg-purple-950/40"} rounded-lg transition cursor-pointer" title="Atur Hak Akses">
                                   ${isExpanded ? "Tutup" : "Atur Akses"}
                               </button>
                               <button type="button" onclick="deleteRole('${encodedRoleName}')" class="p-1 text-gray-500 hover:text-rose-400 hover:bg-rose-950/40 rounded-lg transition cursor-pointer" title="Hapus Jabatan">
                                   <i data-lucide="trash-2" class="w-3.5 h-3.5"></i>
                               </button>`
                        }
                    </div>
                </div>
                ${activeBadges ? `<div class="flex flex-wrap gap-1">${activeBadges}</div>` : `<p class="text-[10px] text-gray-600 italic">Tidak ada akses khusus aktif</p>`}
                ${editorGridHTML}
            </div>
        `;
    }).join("");

    if (typeof lucide !== "undefined") lucide.createIcons();
}

async function updateExistingRoleAccess(encodedRoleName, changedCheckbox) {
    const roleName = decodeURIComponent(encodedRoleName);
    const editorContainer = document.querySelector(`[data-role-editor="${encodedRoleName}"]`);
    if (!editorContainer) return;

    const accessPayload = {};
    editorContainer.querySelectorAll(".role-edit-checkbox").forEach(cb => {
        accessPayload[cb.value] = cb.checked;
    });

    try {
        const response = await fetch(`/api/roles/${encodedRoleName}/access`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ access: accessPayload })
        });
        const result = await response.json();

        if (response.ok) {
            if (typeof roles !== "undefined" && Array.isArray(roles)) {
                const target = roles.find(r => (typeof r === "string" ? r : r.name) === roleName);
                if (target && typeof target === "object") {
                    target.access = result.data?.access || accessPayload;
                }
            }
            if (typeof showToast === "function") showToast(`Akses role '${roleName}' diperbarui!`);
            renderRoleList();
        } else {
            changedCheckbox.checked = !changedCheckbox.checked;
            if (typeof showToast === "function") showToast(result.detail || "Gagal memperbarui akses", "error");
        }
    } catch {
        changedCheckbox.checked = !changedCheckbox.checked;
        if (typeof showToast === "function") showToast("Terjadi kesalahan jaringan", "error");
    }
}

async function submitCreateRole(e) {
    e.preventDefault();
    const input = document.getElementById("role-name-input");
    const roleName = input.value.trim().toLowerCase();
    if (!roleName) return;

    const accessPayload = {};
    document.querySelectorAll(".access-checkbox").forEach(cb => {
        accessPayload[cb.value] = cb.checked;
    });

    try {
        const response = await fetch("/api/roles", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name: roleName, access: accessPayload })
        });
        const result = await response.json();

        if (response.ok) {
            if (typeof showToast === "function") showToast(`Role '${roleName}' berhasil ditambahkan!`);
            const newRoleObj = result.data || { id: Date.now(), name: roleName, access: accessPayload };
            if (typeof roles !== "undefined" && Array.isArray(roles)) {
                roles.push(newRoleObj);
            }
            input.value = "";
            document.querySelectorAll(".access-checkbox").forEach(cb => { cb.checked = false; });
            window.location.reload();
        } else {
            if (typeof showToast === "function") showToast(result.detail || "Gagal menambah role", "error");
        }
    } catch {
        if (typeof showToast === "function") showToast("Terjadi kesalahan jaringan", "error");
    }
}

async function deleteRole(encodedRoleName) {
    const roleName = decodeURIComponent(encodedRoleName);
    if (typeof showConfirmToast === "function") {
        const isConfirmed = await showConfirmToast(`Apakah Anda yakin ingin menghapus role '${roleName}'?`, "warning");
        if (!isConfirmed) return;
    }

    try {
        const response = await fetch(`/api/roles/${encodedRoleName}`, {
            method: "DELETE"
        });
        const result = await response.json();

        if (response.ok) {
            if (typeof showToast === "function") showToast(`Role '${roleName}' berhasil dihapus!`);
            if (typeof roles !== "undefined" && Array.isArray(roles)) {
                const index = roles.findIndex(r => (typeof r === "string" ? r : r.name) === roleName);
                if (index !== -1) roles.splice(index, 1);
            }
            window.location.reload();
        } else {
            if (typeof showToast === "function") showToast(result.detail || "Gagal menghapus role", "error");
        }
    } catch {
        if (typeof showToast === "function") showToast("Terjadi kesalahan jaringan", "error");
    }
}