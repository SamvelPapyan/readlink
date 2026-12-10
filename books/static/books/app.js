"use strict";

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

document.addEventListener("submit", (event) => {
    if (event.target.dataset.confirm && !window.confirm(event.target.dataset.confirm)) event.preventDefault();
});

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
        status.textContent = "Տեքստի ճանաչում…";
        try {
            const response = await fetch(scanner.dataset.ocrUrl, {
                method: "POST", body: data, signal: controller.signal,
            });
            const result = await response.json();
            if (!response.ok) throw new Error(result.error);
            form.elements.quote.value = result.text;
            status.textContent = file ? "Ստուգիր և անհրաժեշտության դեպքում խմբագրիր տեքստը։" : "Ցուցադրական հատված։";
        } catch (error) {
            if (error.name !== "AbortError") {
                status.textContent = error.message || "Չհաջողվեց ճանաչել տեքստը։";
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
            if (requestId === cameraRequest) status.textContent = "Տեսախցիկը հասանելի չէ։ Կարող ես ընտրել լուսանկար։";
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

const pinnedHeader = document.querySelector(".top, .reader-top");
if (pinnedHeader) {
    const readerNavigation = document.querySelector(".reader-nav");
    const narrowScreen = window.matchMedia("(max-width: 680px)");
    const updatePinnedPositions = () => {
        const offset = pinnedHeader.getBoundingClientRect().height;
        document.body.style.setProperty("--pinned-header", offset + "px");
        const navigationHeight = narrowScreen.matches && readerNavigation
            ? readerNavigation.getBoundingClientRect().height : 0;
        document.body.style.setProperty("--mobile-reader-nav", navigationHeight + "px");
    };
    const headerObserver = new ResizeObserver(updatePinnedPositions);
    headerObserver.observe(pinnedHeader);
    if (readerNavigation) headerObserver.observe(readerNavigation);
    narrowScreen.addEventListener("change", updatePinnedPositions);
    updatePinnedPositions();
}

for (const form of document.querySelectorAll("[data-external-import]")) {
    form.addEventListener("submit", () => {
        const button = form.querySelector("button");
        button.disabled = true;
        button.textContent = "Գիրքն ավելացվում է…";
    });
}
