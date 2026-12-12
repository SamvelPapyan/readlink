"use strict";

(() => {
    const dialog = document.querySelector("#notes-chat");
    const launcher = document.querySelector("[data-chat-launch]");
    const form = dialog.querySelector("[data-chat-compose]");
    const input = form.elements.question;
    const submit = form.querySelector("button");
    const log = dialog.querySelector("[data-chat-log]");
    const status = dialog.querySelector("[data-chat-status]");
    const retry = dialog.querySelector("[data-chat-retry]");
    const suggestions = dialog.querySelector("[data-chat-suggestions]");
    let socket;
    let ready = false;
    let pendingBubble;

    function element(tag, text, className) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        node.textContent = text;
        return node;
    }

    function link(label, target) {
        const url = new URL(target, window.location.origin);
        if (url.origin !== window.location.origin || url.pathname !== "/notes/") return element("strong", label);
        const anchor = element("a", label);
        anchor.href = url.href;
        return anchor;
    }

    function noteTrigger(label, target) {
        const fallback = link(label, target);
        if (!(fallback instanceof HTMLAnchorElement)) return fallback;
        const noteId = new URL(fallback.href).searchParams.get("entry");
        if (!/^[0-9]+$/.test(noteId)) return fallback;

        const button = element("button", label, "notes-chat-note-link");
        button.type = "button";
        button.addEventListener("click", async () => {
            if (button.hasAttribute("aria-busy")) return;
            button.setAttribute("aria-busy", "true");
            status.textContent = "";
            try {
                let note = document.getElementById(`note-${noteId}`);
                if (!note) {
                    const details = new URL(`/notes/${noteId}/dialog/`, window.location.origin);
                    details.search = window.location.search;
                    const response = await fetch(details, {redirect: "error"});
                    if (!response.ok) throw new Error();
                    const fragment = new DOMParser().parseFromString(await response.text(), "text/html");
                    const fetched = fragment.getElementById(`note-${noteId}`);
                    if (!(fetched instanceof HTMLDialogElement)) throw new Error();
                    if (!dialog.open) return;
                    note = document.getElementById(`note-${noteId}`) || fetched;
                    if (note === fetched) {
                        document.body.append(note);
                        note.addEventListener("close", () => note.remove(), {once: true});
                    }
                }
                if (!note.open) note.showModal();
            } catch {
                status.textContent = dialog.dataset.noteError;
                scrollToLatest();
            } finally {
                button.removeAttribute("aria-busy");
            }
        });
        return button;
    }

    function scrollToLatest() {
        const content = log.parentElement;
        content.scrollTop = content.scrollHeight;
    }

    function render(message) {
        const bubble = document.createElement("article");
        bubble.className = "notes-chat-message";
        bubble.dataset.role = message.role;
        if (message.language) bubble.lang = message.language;
        bubble.append(element("p", message.text));
        if (message.rows?.length) {
            const list = document.createElement("ul");
            for (const row of message.rows) {
                const item = document.createElement("li");
                item.append(row.url ? noteTrigger(row.title, row.url) : element("strong", row.title), element("small", row.detail));
                if (row.preview) item.append(element("p", row.preview, "chat-preview"));
                list.append(item);
            }
            bubble.append(list);
        }
        for (const action of message.actions || []) bubble.append(link(action.label, action.url));
        log.append(bubble);
        scrollToLatest();
        return bubble;
    }

    function showSuggestions(prompts, language) {
        suggestions.replaceChildren();
        for (const prompt of prompts || []) {
            const button = element("button", prompt, "secondary");
            button.type = "button";
            if (language) button.lang = language;
            button.addEventListener("click", () => send(prompt));
            suggestions.append(button);
        }
    }

    function send(text) {
        const question = text.trim();
        if (!ready || !question || socket?.readyState !== WebSocket.OPEN) return;
        ready = false;
        submit.disabled = true;
        showSuggestions([]);
        pendingBubble = render({role: "user", text: question});
        input.value = "";
        input.focus();
        status.textContent = dialog.dataset.typing;
        socket.send(JSON.stringify({text: question}));
    }

    function connect() {
        const path = new URL("/ws/notes/", window.location.origin);
        path.protocol = location.protocol === "https:" ? "wss:" : "ws:";
        path.searchParams.set("lang", document.documentElement.lang);
        const connection = new WebSocket(path);
        socket = connection;
        ready = false;
        submit.disabled = true;
        retry.hidden = true;
        status.textContent = dialog.dataset.connecting;
        connection.addEventListener("message", (event) => {
            if (connection !== socket) return;
            const data = JSON.parse(event.data);
            if (data.type === "error") {
                status.textContent = data.text;
                ready = true;
                submit.disabled = false;
                return;
            }
            if (data.type === "history") {
                log.replaceChildren();
                data.messages.forEach(render);
                pendingBubble = null;
                const last = data.messages.at(-1);
                showSuggestions(last?.suggestions, last?.language);
            } else if (data.type === "reply") {
                if (pendingBubble && data.message.language) pendingBubble.lang = data.message.language;
                pendingBubble = null;
                render(data.message);
                showSuggestions(data.message.suggestions, data.message.language);
            }
            ready = true;
            submit.disabled = false;
            status.textContent = "";
        });
        connection.addEventListener("close", () => {
            if (connection !== socket) return;
            ready = false;
            submit.disabled = true;
            if (!status.textContent || status.textContent === dialog.dataset.connecting ||
                status.textContent === dialog.dataset.typing) status.textContent = dialog.dataset.disconnected;
            retry.hidden = false;
        });
    }

    launcher.addEventListener("click", () => {
        dialog.showModal();
        launcher.setAttribute("aria-expanded", "true");
        input.focus();
        connect();
    });
    dialog.addEventListener("close", () => {
        launcher.setAttribute("aria-expanded", "false");
        const previous = socket;
        socket = null;
        ready = false;
        previous?.close();
    });
    retry.addEventListener("click", connect);
    form.addEventListener("submit", (event) => {
        event.preventDefault();
        send(input.value);
    });
})();
