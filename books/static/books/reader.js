"use strict";

const toolbar = document.querySelector("[data-reader-action]");

function setReaderBackLink() {
    const back = toolbar.querySelector("[data-reader-back]");
    const isReader = (url) => /^\/reader\/\d+\/?$/.test(url.pathname);
    const nav = window.navigation;
    const referrer = document.referrer ? new URL(document.referrer) : null;

    function previousPage() {
        if (!nav?.currentEntry || typeof nav.entries !== "function") return null;
        return nav.entries().slice(0, nav.currentEntry.index).reverse().find((entry) =>
            entry.url && !isReader(new URL(entry.url)));
    }

    const previous = previousPage();
    if (previous) {
        back.href = previous.url;
    } else {
        // Older browsers do not expose the list of history entries.
        const key = "readlink.reader-return";
        try {
            if (referrer?.origin === location.origin) {
                if (isReader(referrer)) {
                    const saved = sessionStorage.getItem(key);
                    if (saved && new URL(saved).origin === location.origin) back.href = saved;
                } else {
                    back.href = referrer.href;
                    sessionStorage.setItem(key, back.href);
                }
            } else {
                sessionStorage.removeItem(key);
            }
        } catch {
            if (referrer?.origin === location.origin && !isReader(referrer)) back.href = referrer.href;
        }
    }

    back.addEventListener("click", (event) => {
        if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey ||
            event.shiftKey || event.altKey) return;
        const entry = previousPage();
        if (entry && typeof nav.traverseTo === "function") {
            event.preventDefault();
            nav.traverseTo(entry.key).finished.catch(() => location.assign(entry.url));
        } else if (referrer?.origin === location.origin && !isReader(referrer) && history.length > 1) {
            event.preventDefault();
            history.back();
        }
    });
}

setReaderBackLink();

const spread = document.querySelector(".reader-spread");
const readingArea = document.querySelector(".reader-main");
const setScrollbarWidth = () => {
    const width = readingArea.offsetWidth - readingArea.clientWidth;
    readingArea.parentElement.style.setProperty("--reader-scrollbar-width", width + "px");
};
const readingAreaObserver = new ResizeObserver(setScrollbarWidth);
readingAreaObserver.observe(readingArea);
setScrollbarWidth();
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
let selectedStart = "";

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
        feedback.textContent = readlinkMessages["Ընթերցման կարգավորումները չպահպանվեցին։"];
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

const readerNav = document.querySelector(".reader-nav");
const readerTabs = [...readerNav.querySelectorAll("[data-tab]")];
const tabPanels = [...readerNav.querySelectorAll("[data-tab-panel]")];
const compactReader = window.matchMedia("(max-width: 680px)");
let desktopTab = "outline";
let mobileTab = "";

function showReaderTab() {
    const active = compactReader.matches ? mobileTab : desktopTab;
    readerNav.toggleAttribute("data-open-tab", Boolean(active));
    for (const tab of readerTabs) {
        const selected = tab.dataset.tab === active;
        tab.classList.toggle("selected", selected);
        tab.setAttribute("aria-expanded", selected);
    }
    for (const panel of tabPanels) panel.hidden = panel.dataset.tabPanel !== active;
}

for (const tab of readerTabs) {
    tab.addEventListener("click", () => {
        const target = tab.dataset.tab;
        if (compactReader.matches) mobileTab = mobileTab === target ? "" : target;
        else desktopTab = target;
        showReaderTab();
    });
}
function closeMobileTab() {
    mobileTab = "";
    showReaderTab();
}

compactReader.addEventListener("change", closeMobileTab);
window.addEventListener("pageshow", (event) => {
    if (event.persisted && compactReader.matches) closeMobileTab();
});
readerNav.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !compactReader.matches || !mobileTab) return;
    event.preventDefault();
    const openButton = readerTabs.find((tab) => tab.dataset.tab === mobileTab);
    closeMobileTab();
    openButton?.focus();
});
showReaderTab();

const focusedNote = document.getElementById("focused-note");
if (focusedNote) {
    const scrollToNote = () => focusedNote.scrollIntoView({block: "center"});
    if (document.readyState === "complete") requestAnimationFrame(scrollToNote);
    else window.addEventListener("load", scrollToNote, {once: true});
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
            link.textContent = readlinkMessages["Էջ "] + page;
            list.append(link);
        } else {
            list.querySelector('[data-mark-page="' + page + '"]')?.remove();
            if (!list.querySelector("a")) {
                const empty = document.createElement("p");
                empty.dataset.noBookmarks = "";
                empty.textContent = readlinkMessages["Էջանիշներ դեռ չկան։"];
                list.append(empty);
            }
        }
        feedback.textContent = "";
    } catch {
        feedback.textContent = readlinkMessages["Էջանիշը չթարմացվեց։"];
    } finally {
        bookmark.disabled = false;
    }
});

function pageTextFor(node) {
    const element = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
    return element?.closest(".page-text");
}

function captureSelection() {
    const selection = window.getSelection();
    if (!selection || selection.isCollapsed || !selection.rangeCount) return;
    const range = selection.getRangeAt(0);
    const start = pageTextFor(range.startContainer);
    const end = pageTextFor(range.endContainer);
    if (start && start === end) {
        const rawText = range.toString();
        const before = range.cloneRange();
        before.selectNodeContents(start);
        before.setEnd(range.startContainer, range.startOffset);
        const leading = rawText.slice(0, rawText.length - rawText.trimStart().length);
        selectedText = Array.from(rawText.trim()).slice(0, 15000).join("");
        selectedStart = String(Array.from(before.toString() + leading).length);
        selectedPage = start.closest(".reader-paper").dataset.page;
    } else if (!noteDialog.open) {
        selectedText = "";
        selectedStart = "";
        selectedPage = toolbar.dataset.current;
    }
}

document.addEventListener("selectionchange", captureSelection);
for (const button of document.querySelectorAll("[data-reader-note]")) {
    button.addEventListener("pointerdown", captureSelection);
    button.addEventListener("click", () => {
        const kind = button.dataset.readerNote;
        if (kind === "highlight" && !selectedText) {
            feedback.textContent = readlinkMessages["Նախ ընտրիր ընդգծվող տեքստը ընթերցիչում։"];
            return;
        }
        feedback.textContent = "";
        note.elements.kind.value = kind;
        note.elements.quote.value = selectedText;
        note.elements.page.value = selectedPage;
        note.elements.quote_start.value = selectedStart;
        noteDialog.querySelector("[data-note-title]").textContent = kind === "highlight" ? readlinkMessages["Նոր ընդգծում"] : readlinkMessages["Նոր նշում"];
        openDialog("reader-note");
        window.getSelection()?.removeAllRanges();
        selectedText = "";
        selectedStart = "";
        selectedPage = toolbar.dataset.current;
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
