let currentTab = "media";
let allItems = [];
let activeTabUrl = "";

const listEl = document.getElementById("linkList");
const filterInput = document.getElementById("filterInput");
const chkAll = document.getElementById("chkAll");
const countInfo = document.getElementById("countInfo");
const statusMsg = document.getElementById("statusMsg");

function setStatus(msg, color = "#3fb950") {
    statusMsg.style.color = color;
    statusMsg.textContent = msg;
}

function getFilteredItems() {
    const q = (filterInput.value || "").trim().toLowerCase();
    return allItems.filter(it => {
        if (currentTab === "media" && it.category !== "media") return false;
        if (currentTab === "file" && it.category !== "file") return false;
        if (!q) return true;
        return (it.label || "").toLowerCase().includes(q) || (it.url || "").toLowerCase().includes(q);
    });
}

function updateSelectedCount() {
    const boxes = listEl.querySelectorAll("input[type='checkbox']");
    let checked = 0;
    boxes.forEach(b => { if (b.checked) checked++; });
    countInfo.textContent = `${checked} / ${boxes.length} terpilih`;
    chkAll.checked = (boxes.length > 0 && checked === boxes.length);
}

function renderList() {
    const items = getFilteredItems();
    listEl.innerHTML = "";

    if (items.length === 0) {
        listEl.innerHTML = `<div class="empty">Tidak ada tautan pada kategori ini.<br>Putar video terlebih dulu atau coba tab lain.</div>`;
        updateSelectedCount();
        return;
    }

    items.forEach((it, idx) => {
        const row = document.createElement("label");
        row.className = "item";

        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.checked = (currentTab === "media" || currentTab === "file");
        cb.dataset.idx = String(idx);
        cb.addEventListener("change", updateSelectedCount);

        const info = document.createElement("div");
        info.className = "item-info";

        const badge = document.createElement("span");
        badge.className = "badge " + (it.category === "file" ? "file" : (it.category === "media" ? "" : "link"));
        badge.textContent = it.tag || it.category.toUpperCase();

        const nm = document.createElement("div");
        nm.className = "item-name";
        nm.appendChild(badge);
        nm.appendChild(document.createTextNode(it.label || it.url));

        const uDiv = document.createElement("div");
        uDiv.className = "item-url";
        uDiv.textContent = it.url;

        info.appendChild(nm);
        info.appendChild(uDiv);
        row.appendChild(cb);
        row.appendChild(info);
        listEl.appendChild(row);
    });

    updateSelectedCount();
}

function getCheckedItems() {
    const items = getFilteredItems();
    const selected = [];
    listEl.querySelectorAll("input[type='checkbox']").forEach(cb => {
        if (cb.checked) {
            const it = items[parseInt(cb.dataset.idx, 10)];
            if (it) selected.push(it);
        }
    });
    return selected;
}

document.querySelectorAll(".tab-btn").forEach(btn => {
    btn.addEventListener("click", () => {
        document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        currentTab = btn.dataset.tab;
        renderList();
    });
});

filterInput.addEventListener("input", renderList);

chkAll.addEventListener("change", () => {
    const state = chkAll.checked;
    listEl.querySelectorAll("input[type='checkbox']").forEach(cb => { cb.checked = state; });
    updateSelectedCount();
});

document.getElementById("btnSendBatch").addEventListener("click", () => {
    const selected = getCheckedItems();
    if (selected.length === 0) {
        setStatus("Pilih minimal 1 tautan terlebih dulu.", "#f1c40f");
        return;
    }
    chrome.runtime.sendMessage({
        aksi: "kirim_batch_ke_wdb",
        items: selected.map(it => ({
            url: it.url,
            referer: it.referer || activeTabUrl,
            filename: it.filename || "",
            headers: it.headers || null
        }))
    });
    setStatus(`✅ ${selected.length} tautan dikirim ke antrean Batch WDB!`);
});

document.getElementById("btnCopyUrls").addEventListener("click", async () => {
    const selected = getCheckedItems();
    if (selected.length === 0) {
        setStatus("Pilih minimal 1 tautan terlebih dulu.", "#f1c40f");
        return;
    }
    const text = selected.map(it => it.url).join("\n");
    try {
        await navigator.clipboard.writeText(text);
        setStatus(`📋 ${selected.length} URL disalin ke clipboard!`);
    } catch (e) {
        setStatus("Gagal menyalin ke clipboard.", "#ff7b72");
    }
});

// Muat daftar stream dari background.js + tautan berkas dari content.js
chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
    if (!tabs || !tabs[0]) return;
    const tab = tabs[0];
    activeTabUrl = tab.url || "";
    const seen = new Set();

    function gabungItem(list) {
        for (const it of list) {
            if (!it || !it.url || seen.has(it.url)) continue;
            seen.add(it.url);
            allItems.push(it);
        }
    }

    chrome.runtime.sendMessage({ aksi: "ambil_media_tab", tabId: tab.id }, (bgRes) => {
        if (!chrome.runtime.lastError && bgRes && Array.isArray(bgRes.media)) {
            gabungItem(bgRes.media.map(m => ({
                url: m.url,
                referer: m.referer || activeTabUrl,
                filename: m.filename || "",
                headers: m.headers || null,
                label: m.filename || m.url.split("/").pop().split("?")[0] || "Stream Media",
                category: "media",
                tag: m.isM3U8 ? "STREAM" : "MEDIA"
            })));
        }

        chrome.tabs.sendMessage(tab.id, { aksi: "ambil_daftar_link_halaman" }, (pgRes) => {
            if (!chrome.runtime.lastError && pgRes && Array.isArray(pgRes.links)) {
                gabungItem(pgRes.links);
            }
            // Jika kategori media kosong namun ada file, otomatis pindah ke tab File
            if (!allItems.some(i => i.category === "media") && allItems.some(i => i.category === "file")) {
                currentTab = "file";
                document.querySelectorAll(".tab-btn").forEach(b => b.classList.toggle("active", b.dataset.tab === "file"));
            }
            renderList();
        });
    });
});
