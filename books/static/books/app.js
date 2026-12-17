"use strict";

const readlinkMessages = JSON.parse(document.getElementById("readlink-ui-strings").textContent);

function openDialog(id) {
    const dialog = document.getElementById(id);
    if (!(dialog instanceof HTMLDialogElement)) return;
    for (const other of document.querySelectorAll("dialog[open]")) {
        if (other !== dialog) other.close();
    }
    for (const details of document.querySelectorAll(".settings[open]")) details.open = false;
    if (!dialog.open) dialog.showModal();
}

document.addEventListener("click", (event) => {
    const opener = event.target.closest("[data-open]");
    if (opener) {
        openDialog(opener.dataset.open);
        if (opener.dataset.scanBook) {
            const select = document.querySelector("#scan select[name=book]");
            if (select) select.value = opener.dataset.scanBook;
        }
    }
    const close = event.target.closest("[data-close]");
    if (close) close.closest("dialog").close();
    for (const details of document.querySelectorAll(".settings[open]")) {
        if (!details.contains(event.target)) details.open = false;
    }
});

const deleteConfirmation = document.querySelector("[data-delete-confirmation]");
let pendingDelete;

if (deleteConfirmation) {
    const title = deleteConfirmation.querySelector("[data-delete-title]");
    const description = deleteConfirmation.querySelector("#delete-description");
    const approve = deleteConfirmation.querySelector("[data-delete-label]");
    document.addEventListener("submit", (event) => {
        if (!event.target.matches("[data-delete-note], [data-delete-book]")) return;
        event.preventDefault();
        pendingDelete = event.target;
        title.textContent = pendingDelete.dataset.confirmTitle || title.dataset.deleteTitle;
        description.textContent = pendingDelete.dataset.confirmDescription || "";
        description.hidden = !description.textContent;
        approve.textContent = pendingDelete.dataset.confirmLabel || approve.dataset.deleteLabel;
        deleteConfirmation.returnValue = "";
        deleteConfirmation.showModal();
    });
    deleteConfirmation.addEventListener("close", () => {
        if (deleteConfirmation.returnValue === "delete" && pendingDelete?.isConnected) pendingDelete.submit();
        pendingDelete = null;
    });
}

const busyDialog = document.querySelector("[data-busy-dialog]");
let transferWatcher;
let transferDeadline;

function finishWaiting() {
    clearInterval(transferWatcher);
    clearTimeout(transferDeadline);
    if (busyDialog.open) busyDialog.close();
}

function startWaiting(transfer) {
    if (!busyDialog.open) busyDialog.showModal();
    if (!transfer) return;
    const cookie = `readlink_pdf_${transfer}`;
    transferWatcher = setInterval(() => {
        if (document.cookie.split("; ").includes(`${cookie}=1`)) {
            document.cookie = `${cookie}=; Max-Age=0; Path=/; SameSite=Lax`;
            finishWaiting();
        }
    }, 200);
    transferDeadline = setTimeout(finishWaiting, 600000);
}

function transferToken() {
    return Array.from(crypto.getRandomValues(new Uint8Array(16)),
        (value) => value.toString(16).padStart(2, "0")).join("");
}

document.addEventListener("click", (event) => {
    const link = event.target.closest("a[data-wait], a[data-pdf-download], a[data-open-reader]");
    if (!link || event.defaultPrevented || event.button !== 0 ||
        event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    if (link.hasAttribute("data-open-reader")) {
        link.closest("dialog")?.close();
    } else if (link.hasAttribute("data-pdf-download")) {
        event.preventDefault();
        const transfer = transferToken();
        const url = new URL(link.href);
        url.searchParams.set("transfer", transfer);
        startWaiting(transfer);
        window.location.assign(url);
    } else {
        startWaiting();
    }
});

document.addEventListener("submit", (event) => {
    if (event.defaultPrevented) return;
    if (event.submitter?.hasAttribute("data-pdf-download")) {
        const transfer = transferToken();
        let field = event.target.querySelector('input[name="transfer"]');
        if (!field) {
            field = document.createElement("input");
            field.type = "hidden";
            field.name = "transfer";
            event.target.append(field);
        }
        field.value = transfer;
        startWaiting(transfer);
    } else if (event.target.matches("[data-wait], [data-external-import], [data-discover-page-size-form]")) {
        if (event.submitter?.hasAttribute("data-open-reader")) event.target.closest("dialog")?.close();
        startWaiting();
    }
});

busyDialog.addEventListener("cancel", (event) => event.preventDefault());
window.addEventListener("pageshow", finishWaiting);

const autoDialog = document.querySelector("dialog[data-auto-open]");
if (autoDialog) openDialog(autoDialog.id);

const format = document.querySelector("[data-book-format]");
if (format) {
    const print = document.querySelector("[data-print-pages]");
    const pdf = document.querySelector("[data-pdf-file]");
    const changeFormat = () => {
        const digital = format.value === "pdf";
        print.hidden = digital;
        pdf.hidden = !digital;
        for (const label of [print, pdf]) {
            const input = label.querySelector("input");
            input.disabled = label.hidden;
            input.required = !label.hidden;
        }
    };
    format.addEventListener("change", changeFormat);
    changeFormat();
}

const tourNext = document.querySelector("[data-tour-next]");
if (tourNext) {
    const steps = [...document.querySelectorAll("[data-tour-step]")];
    let index = 0;
    tourNext.addEventListener("click", () => {
        steps[index].hidden = true;
        index += 1;
        steps[index].hidden = false;
        document.querySelector("[data-tour-progress]").value = index + 1;
        tourNext.hidden = index === steps.length - 1;
        document.querySelector("[data-tour-finish]").hidden = !tourNext.hidden;
    });
}

const scanner = document.querySelector("[data-ocr-url]");
if (scanner) {
    const dialog = scanner.closest("dialog");
    const form = scanner.querySelector("[data-scan-form]");
    const fileInput = scanner.querySelector("[data-scan-input]");
    const status = scanner.querySelector("[data-scan-status]");
    const camera = scanner.querySelector("[data-camera]");
    const image = scanner.querySelector("[data-scan-image]");
    const exampleImage = image.src;
    const start = scanner.querySelector("[data-camera-start]");
    const capture = scanner.querySelector("[data-camera-capture]");
    const example = scanner.querySelector("[data-scan-example]");
    const language = scanner.querySelector("[data-scan-language]");
    let previewFile = null;
    let stream;
    let previewUrl;
    let currentRequest;
    let cameraRequest = 0;

    function stopCamera() {
        cameraRequest += 1;
        if (stream) stream.getTracks().forEach((track) => track.stop());
        stream = null;
        camera.srcObject = null;
        camera.hidden = true;
        image.hidden = false;
        capture.hidden = true;
        start.hidden = false;
    }

    function preview(file) {
        previewFile = file;
        if (previewUrl) URL.revokeObjectURL(previewUrl);
        previewUrl = file ? URL.createObjectURL(file) : null;
        image.src = previewUrl || exampleImage;
    }

    async function transcribe(file) {
        if (currentRequest) currentRequest.abort();
        const controller = new AbortController();
        currentRequest = controller;
        const data = new FormData();
        data.set("csrfmiddlewaretoken", form.elements.csrfmiddlewaretoken.value);
        data.set("language", language.value);
        if (file) data.set("image", file, "photo.jpg");
        else data.set("example", "1");
        status.textContent = readlinkMessages["Տեքստի ճանաչում…"];
        try {
            const response = await fetch(scanner.dataset.ocrUrl, {
                method: "POST", body: data, signal: controller.signal,
            });
            const result = await response.json();
            if (!response.ok) throw new Error(result.error);
            form.elements.quote.value = result.text;
            status.textContent = file ? readlinkMessages["Ստուգիր և անհրաժեշտության դեպքում խմբագրիր տեքստը։"] : readlinkMessages["Ցուցադրական հատված։"];
        } catch (error) {
            if (error.name !== "AbortError") {
                status.textContent = error.message || readlinkMessages["Չհաջողվեց ճանաչել տեքստը։"];
            }
        } finally {
            if (currentRequest === controller) currentRequest = null;
        }
    }

    dialog.addEventListener("close", () => {
        stopCamera();
        if (currentRequest) currentRequest.abort();
    });
    fileInput.addEventListener("change", () => {
        const file = fileInput.files[0];
        if (!file) return;
        stopCamera();
        preview(file);
        transcribe(file);
        fileInput.value = "";
    });
    language.addEventListener("change", () => {
        if (previewFile) transcribe(previewFile);
    });
    example.addEventListener("click", () => {
        stopCamera();
        preview(null);
        transcribe(null);
    });
    start.addEventListener("click", async () => {
        const requestId = ++cameraRequest;
        try {
            const next = await navigator.mediaDevices.getUserMedia({
                video: {facingMode: {ideal: "environment"}}, audio: false,
            });
            if (requestId !== cameraRequest || !dialog.open) {
                next.getTracks().forEach((track) => track.stop());
                return;
            }
            stream = next;
            camera.srcObject = stream;
            camera.hidden = false;
            image.hidden = true;
            capture.hidden = false;
            start.hidden = true;
            status.textContent = "";
        } catch {
            if (requestId === cameraRequest) status.textContent = readlinkMessages["Տեսախցիկը հասանելի չէ։ Կարող ես ընտրել լուսանկար։"];
        }
    });
    capture.addEventListener("click", () => {
        if (!camera.videoWidth) return;
        const canvas = document.createElement("canvas");
        const scale = Math.min(1, 1800 / Math.max(camera.videoWidth, camera.videoHeight));
        canvas.width = Math.round(camera.videoWidth * scale);
        canvas.height = Math.round(camera.videoHeight * scale);
        canvas.getContext("2d").drawImage(camera, 0, 0, canvas.width, canvas.height);
        stopCamera();
        canvas.toBlob((file) => {
            if (!file || !dialog.open) return;
            preview(file);
            transcribe(file);
        }, "image/jpeg", 0.92);
    });
}

for (const form of document.querySelectorAll("[data-external-import]")) {
    form.addEventListener("submit", (event) => {
        const button = event.submitter || form.querySelector("button");
        if (button.value === "download") return;
        button.disabled = true;
        button.textContent = readlinkMessages["Գիրքն ավելացվում է…"];
    });
}

for (const select of document.querySelectorAll("[data-discover-page-size]")) {
    select.addEventListener("change", () => select.form.requestSubmit());
}
for (const links of document.querySelectorAll(".discover-page-links")) {
    const current = links.querySelector('[aria-current="page"]');
    if (current && links.scrollWidth > links.clientWidth) {
        const offset = current.getBoundingClientRect().left - links.getBoundingClientRect().left;
        links.scrollLeft = Math.max(0, offset - (links.clientWidth - current.offsetWidth) / 2);
    }
}

const discoverSearch = document.querySelector("[data-discover-search]");
if (discoverSearch) {
    const spinner = document.querySelector("[data-discover-loading]");
    discoverSearch.addEventListener("submit", () => {
        spinner.hidden = false;
        discoverSearch.setAttribute("aria-busy", "true");
    });
    window.addEventListener("pageshow", () => {
        spinner.hidden = true;
        discoverSearch.removeAttribute("aria-busy");
    });
}

const autoFilters = document.querySelector("[data-auto-filters]");
if (autoFilters) {
    const results = document.querySelector("[data-filter-results]");
    const dialogs = document.querySelector("[data-filter-dialogs]");
    const error = document.querySelector("[data-filter-error]");
    const search = autoFilters.querySelector("input[type=search]");
    let timer;
    let request;

    async function refreshResults() {
        const controller = new AbortController();
        request = controller;
        const url = new URL(autoFilters.action);
        url.search = new URLSearchParams(new FormData(autoFilters)).toString();
        results.setAttribute("aria-busy", "true");
        try {
            const response = await fetch(url, {signal: controller.signal});
            if (!response.ok) throw new Error("Filtering request failed");
            const page = new DOMParser().parseFromString(await response.text(), "text/html");
            const incomingResults = page.querySelector("[data-filter-results]");
            const incomingDialogs = page.querySelector("[data-filter-dialogs]");
            if (controller.signal.aborted) return;
            if (!incomingResults || !incomingDialogs) {
                window.location.assign(response.url);
                return;
            }
            results.replaceChildren(...incomingResults.childNodes);
            dialogs.replaceChildren(...incomingDialogs.childNodes);
            history.replaceState(history.state, "", url);
        } catch (failure) {
            if (failure.name !== "AbortError") error.hidden = false;
        } finally {
            if (request === controller) {
                results.removeAttribute("aria-busy");
                request = null;
            }
        }
    }

    function scheduleRefresh(delay) {
        clearTimeout(timer);
        request?.abort();
        error.hidden = true;
        timer = setTimeout(refreshResults, delay);
    }

    autoFilters.addEventListener("submit", (event) => {
        event.preventDefault();
        scheduleRefresh(0);
    });
    autoFilters.addEventListener("change", (event) => {
        if (event.target.matches("select")) scheduleRefresh(0);
    });
    search.addEventListener("input", (event) => {
        if (!event.isComposing) scheduleRefresh(250);
    });
    search.addEventListener("compositionstart", () => {
        clearTimeout(timer);
        request?.abort();
    });
    search.addEventListener("compositionend", () => scheduleRefresh(250));
}

const toastStack = document.querySelector("[data-toast-stack]");
if (toastStack) {
    window.setTimeout(async () => {
        toastStack.classList.add("messages-leaving");
        const animations = toastStack.getAnimations?.() || [];
        await Promise.allSettled(animations.map((animation) => animation.finished));
        toastStack.remove();
    }, 5000);
}

const avatarInput = document.querySelector("[data-avatar-input]");
if (avatarInput) {
    const preview = document.querySelector("[data-avatar-preview]");
    const initials = document.querySelector("[data-avatar-initials]");
    const savedSource = preview.getAttribute("src");
    let previewUrl = null;

    function restoreAvatar() {
        if (previewUrl) URL.revokeObjectURL(previewUrl);
        previewUrl = null;
        if (savedSource) preview.src = savedSource;
        else preview.removeAttribute("src");
        preview.hidden = !savedSource;
        if (initials) initials.hidden = Boolean(savedSource);
    }

    avatarInput.addEventListener("change", async () => {
        restoreAvatar();
        const file = avatarInput.files[0];
        if (!file) return;

        const url = URL.createObjectURL(file);
        previewUrl = url;
        const image = new Image();
        image.src = url;
        try {
            await image.decode();
        } catch {
            if (previewUrl === url) restoreAvatar();
            return;
        }
        if (previewUrl !== url) return;
        preview.src = url;
        preview.hidden = false;
        if (initials) initials.hidden = true;
    });
    avatarInput.form.addEventListener("reset", restoreAvatar);
}
