"use strict";

(() => {
    const button = document.querySelector("[data-read-aloud]");
    const feedback = document.querySelector(".reader-feedback");
    const synthesis = window.speechSynthesis;
    let playback;

    const message = (key) => readlinkMessages[key];

    function languageOf(text, fallback) {
        const scripts = [
            ["hy", /\p{Script=Armenian}/gu],
            ["ru", /\p{Script=Cyrillic}/gu],
            ["en", /\p{Script=Latin}/gu],
        ];
        let language = fallback;
        let best = 0;
        for (const [code, pattern] of scripts) {
            const count = (text.match(pattern) || []).length;
            if (count > best) {
                best = count;
                language = code;
            }
        }
        return language;
    }

    function spokenParts(text) {
        const sentences = text.match(/[^.!?։\n]+[.!?։]*|[.!?։]+/gu) || [];
        let language = languageOf(text, "en");
        return sentences.flatMap((sentence) => {
            language = languageOf(sentence, language);
            const chunks = sentence.trim().match(/.{1,300}(?:\s+|$)|.{1,300}/gu) || [];
            return chunks.map((chunk) => ({language, text: chunk.trim()})).filter((chunk) => chunk.text);
        });
    }

    async function requestSpeech(data, signal) {
        const csrf = document.querySelector("#reader-note [name=csrfmiddlewaretoken]").value;
        const response = await fetch(button.dataset.speechUrl, {
            method: "POST",
            body: new URLSearchParams({...data, csrfmiddlewaretoken: csrf}),
            signal,
        });
        if (!response.ok) {
            const error = await response.json().catch(() => ({}));
            throw new Error(error.error || message("Ձայնային ընթերցումը չհաջողվեց։"));
        }
        return response;
    }

    function speakWithBrowser(part, voice, signal) {
        return new Promise((resolve, reject) => {
            const utterance = new SpeechSynthesisUtterance(part.text);
            utterance.lang = voice.lang;
            utterance.voice = voice;
            function stop() {
                synthesis.cancel();
                settle(reject, signal.reason);
            }
            function settle(callback, result) {
                signal.removeEventListener("abort", stop);
                callback(result);
            }
            utterance.onend = () => settle(resolve);
            utterance.onerror = () => settle(reject, new Error(message("Ձայնային ընթերցումը չհաջողվեց։")));
            signal.addEventListener("abort", stop, {once: true});
            synthesis.speak(utterance);
        });
    }

    async function playAudio(part, signal) {
        const response = await requestSpeech(part, signal);
        const source = URL.createObjectURL(await response.blob());
        const audio = new Audio(source);
        try {
            await new Promise((resolve, reject) => {
                signal.throwIfAborted();
                function stop() {
                    audio.pause();
                    settle(reject, signal.reason);
                }
                function settle(callback, value) {
                    signal.removeEventListener("abort", stop);
                    callback(value);
                }
                signal.addEventListener("abort", stop, {once: true});
                audio.addEventListener("ended", () => settle(resolve), {once: true});
                audio.addEventListener("error", () => settle(reject, new Error(message("Ձայնային ընթերցումը չհաջողվեց։"))), {once: true});
                audio.play().catch((error) => settle(reject, error));
            });
        } finally {
            URL.revokeObjectURL(source);
        }
    }

    async function speak(part, signal) {
        signal.throwIfAborted();
        const voice = synthesis?.getVoices().find((item) => item.localService &&
            item.lang.toLowerCase().split(/[-_]/)[0] === part.language);
        if (voice) {
            try {
                await speakWithBrowser(part, voice, signal);
                return;
            } catch (error) {
                signal.throwIfAborted();
            }
        }
        await playAudio(part, signal);
    }

    function setPlaying(playing) {
        button.setAttribute("aria-pressed", String(playing));
        button.setAttribute("aria-label", message(playing ? "Դադարեցնել ձայնային ընթերցումը" : "Կարդալ բարձրաձայն"));
    }

    async function readPage() {
        const controller = new AbortController();
        playback = controller;
        setPlaying(true);
        feedback.textContent = "";
        try {
            const page = document.querySelector(".reader-paper");
            const textView = page.querySelector("[data-text-view]");
            let text = textView?.textContent.trim();
            if (text) {
                text = [page.querySelector(".paper-heading")?.textContent, text].filter(Boolean).join("\n");
            } else {
                feedback.textContent = message("Տեքստի ճանաչում…");
                const response = await requestSpeech({mode: "ocr", page: page.dataset.page}, controller.signal);
                text = (await response.json()).text;
                feedback.textContent = "";
            }
            const parts = spokenParts(text);
            if (!parts.length) feedback.textContent = message("Այս էջում ընթերցվող տեքստ չկա։");
            for (const part of parts) await speak(part, controller.signal);
        } catch (error) {
            if (!controller.signal.aborted) feedback.textContent = error.message || message("Ձայնային ընթերցումը չհաջողվեց։");
        } finally {
            if (playback === controller) {
                playback = null;
                setPlaying(false);
            }
        }
    }

    button.addEventListener("click", () => {
        if (playback) playback.abort();
        else readPage();
    });
    window.addEventListener("pagehide", () => playback?.abort());
})();
