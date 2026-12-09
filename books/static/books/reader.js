"use strict";

const toolbar = document.querySelector("[data-reader-action]");
const spread = document.querySelector(".reader-spread");
const theme = document.querySelector("[data-theme]");
const font = document.querySelector("[data-font]");
const bookmark = document.querySelector("[data-bookmark]");
const feedback = document.querySelector(".reader-feedback");
const noteDialog = document.getElementById("reader-note");
const note = noteDialog.querySelector("form");
const csrf = note.elements.csrfmiddlewaretoken.value;
let size = Number(toolbar.dataset.fontSize);
let preferences = Promise.resolve();
let selectedText = "";
let selectedPage = toolbar.dataset.current;

function action(values, keepalive = false) {
    const body = new URLSearchParams({...values, csrfmiddlewaretoken: csrf});
    return fetch(toolbar.dataset.readerAction, {method: "POST", body, keepalive}).then(async (response) => {
        const value = await response.json();
        if (!response.ok) throw new Error(value.error);
        return value;
    });
}

function updatePreferences() {
    spread.style.setProperty("--font-size", size + "px");
    document.body.classList.remove("theme-sepia", "theme-night", "theme-day", "font-serif", "font-sans");
    document.body.classList.add("theme-" + theme.value, "font-" + font.value);
    const values = {action: "preferences", theme: theme.value, font: font.value, size};
    preferences = preferences.catch(() => {}).then(() => action(values, true)).catch(() => {
        feedback.textContent = "Ընթերցման կարգավորումները չպահպանվեցին։";
    });
}

for (const button of toolbar.querySelectorAll("[data-size]")) {
    button.addEventListener("click", () => {
        size = Math.min(36, Math.max(14, size + Number(button.dataset.size)));
        updatePreferences();
    });
}
theme.addEventListener("change", updatePreferences);
font.addEventListener("change", updatePreferences);

for (const tab of document.querySelectorAll("[data-tab]")) {
    tab.addEventListener("click", () => {
        for (const other of document.querySelectorAll("[data-tab]")) other.classList.toggle("selected", other === tab);
        for (const panel of document.querySelectorAll("[data-tab-panel]")) {
            panel.hidden = panel.dataset.tabPanel !== tab.dataset.tab;
        }
    });
}

bookmark.addEventListener("click", async () => {
    bookmark.disabled = true;
    const page = toolbar.dataset.current;
    try {
        const result = await action({action: "bookmark", page});
        bookmark.setAttribute("aria-pressed", result.bookmarked);
        const list = document.querySelector("[data-tab-panel=bookmarks]");
        list.querySelector("[data-no-bookmarks]")?.remove();
        if (result.bookmarked) {
            const link = document.createElement("a");
            link.href = "?p=" + page;
            link.dataset.markPage = page;
            link.textContent = "Էջ " + page;
            list.append(link);
        } else {
            list.querySelector('[data-mark-page="' + page + '"]')?.remove();
            if (!list.querySelector("a")) {
                const empty = document.createElement("p");
                empty.dataset.noBookmarks = "";
                empty.textContent = "Էջանիշներ դեռ չկան։";
                list.append(empty);
            }
        }
        feedback.textContent = "";
    } catch {
        feedback.textContent = "Էջանիշը չթարմացվեց։";
    } finally {
        bookmark.disabled = false;
    }
});

function captureSelection() {
    const selection = window.getSelection();
    if (!selection || selection.isCollapsed) return;
    const start = selection.anchorNode?.parentElement?.closest(".page-text");
    const end = selection.focusNode?.parentElement?.closest(".page-text");
    if (start && start === end) {
        selectedText = selection.toString().trim().slice(0, 15000);
        selectedPage = start.closest(".reader-paper").dataset.page;
    } else {
        selectedText = "";
        selectedPage = toolbar.dataset.current;
    }
}

document.addEventListener("selectionchange", captureSelection);
for (const button of document.querySelectorAll("[data-reader-note]")) {
    button.addEventListener("pointerdown", captureSelection);
    button.addEventListener("click", () => {
        const kind = button.dataset.readerNote;
        if (kind === "highlight" && !selectedText) {
            feedback.textContent = "Նախ ընտրիր ընդգծվող տեքստը ընթերցիչում։";
            return;
        }
        feedback.textContent = "";
        note.elements.kind.value = kind;
        note.elements.quote.value = selectedText;
        note.elements.page.value = selectedPage;
        noteDialog.querySelector("[data-note-title]").textContent = kind === "highlight" ? "Նոր ընդգծում" : "Նոր նշում";
        openDialog("reader-note");
    });
}

let activeSince = document.hidden ? null : performance.now();
function recordReadingTime() {
    if (activeSince === null) return;
    const now = performance.now();
    const seconds = Math.min(30, Math.floor((now - activeSince) / 1000));
    if (seconds < 1) return;
    activeSince = now;
    action({action: "time", seconds}, true).catch(() => {});
}
setInterval(recordReadingTime, 15000);
document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
        recordReadingTime();
        activeSince = null;
    } else {
        activeSince = performance.now();
    }
});
window.addEventListener("pagehide", () => {
    recordReadingTime();
    activeSince = null;
});
