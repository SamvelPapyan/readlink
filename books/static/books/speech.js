"use strict";

(() => {
    const button = document.querySelector("[data-read-aloud]");
    const speed = document.querySelector("[data-speech-speed]");
    const feedback = document.querySelector(".reader-feedback");
    const synthesis = window.speechSynthesis;
    const readingArea = document.querySelector(".reader-main");
    const highlightName = "readlink-spoken-word";
    const speedKey = "readlink-speech-speed";
    let playback;

    synthesis?.getVoices();
    try {
        const saved = localStorage.getItem(speedKey);
        if (Array.from(speed.options).some((option) => option.value === saved)) speed.value = saved;
    } catch {
        // The selector still works when browser storage is unavailable.
    }
    speed.addEventListener("change", () => {
        try {
            localStorage.setItem(speedKey, speed.value);
        } catch {
            // Keep the selected speed for this page.
        }
    });

    function clearHighlight() {
        window.CSS?.highlights?.delete(highlightName);
    }

    function textHighlighter(element) {
        const nodes = [];
        let offset = 0;
        const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
        while (walker.nextNode()) {
            const node = walker.currentNode;
            nodes.push({node, start: offset, end: offset + node.length});
            offset += node.length;
        }
        return (start, end) => {
            if (!window.CSS?.highlights || typeof Highlight !== "function") return;
            const first = nodes.find((entry) => entry.end > start);
            const last = nodes.find((entry) => entry.end >= end);
            if (!first || !last) return;
            const range = document.createRange();
            range.setStart(first.node, start - first.start);
            range.setEnd(last.node, end - last.start);
            CSS.highlights.set(highlightName, new Highlight(range));

            const word = range.getBoundingClientRect();
            const viewport = readingArea.getBoundingClientRect();
            if (word.top < viewport.top + 12 || word.bottom > viewport.bottom - 64) {
                readingArea.scrollTop += word.top - viewport.top - readingArea.clientHeight / 3;
            }
        };
    }

    const message = (key) => readlinkMessages[key];

    const scripts = [
        ["hy", /\p{Script=Armenian}/gu],
        ["ru", /\p{Script=Cyrillic}/gu],
        ["en", /\p{Script=Latin}/gu],
    ];

    function languageOf(text, fallback) {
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

    const wordPattern = /[\p{L}\p{N}\p{M}]+(?:['’‐-][\p{L}\p{N}\p{M}]+)*/gu;
    const locales = {hy: "hy-am", ru: "ru-ru"};

    function languageRuns(line, fallback) {
        const runs = [];
        let start = 0;
        let language;
        for (const word of line.matchAll(wordPattern)) {
            const detected = languageOf(word[0]);
            if (!detected) continue;
            if (language && detected !== language) {
                runs.push({start, language, text: line.slice(start, word.index)});
                start = word.index;
            }
            language = detected;
        }
        runs.push({start, language: language || fallback, text: line.slice(start)});
        return runs;
    }

    function spokenParts(element, pageLanguage) {
        const text = element.textContent;
        const highlight = textHighlighter(element);
        let fallback = languageOf(text, pageLanguage);
        const parts = [];
        for (const line of text.matchAll(/[^\n]+/gu)) {
            for (const run of languageRuns(line[0], fallback)) {
                fallback = run.language;
                for (const chunk of run.text.matchAll(/.{1,300}(?:\s+|$)|.{1,300}/gu)) {
                    const text = chunk[0].trim();
                    const offset = line.index + run.start + chunk.index + chunk[0].length - chunk[0].trimStart().length;
                    const words = Array.from(text.matchAll(wordPattern));
                    if (!words.length) continue;
                    parts.push({
                        language: run.language,
                        text,
                        highlightAt(position) {
                            const word = words.find((item) => position >= item.index && position < item.index + item[0].length);
                            if (word) highlight(offset + word.index, offset + word.index + word[0].length);
                        },
                    });
                }
            }
        }
        return parts;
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
            let current;
            let position = 0;

            function playFrom(start) {
                const utterance = new SpeechSynthesisUtterance(part.text.slice(start));
                current = utterance;
                utterance.lang = voice.lang;
                utterance.voice = voice;
                utterance.rate = Number(speed.value);
                utterance.onboundary = (event) => {
                    if (current !== utterance || (event.name && event.name !== "word")) return;
                    position = start + event.charIndex;
                    part.highlightAt(position);
                };
                utterance.onend = () => {
                    if (current === utterance) settle(resolve);
                };
                utterance.onerror = () => {
                    if (current === utterance) settle(reject, new Error(message("Ձայնային ընթերցումը չհաջողվեց։")));
                };
                synthesis.speak(utterance);
            }

            function changeSpeed() {
                // A browser voice reads the rate when it starts an utterance.
                current = null;
                synthesis.cancel();
                playFrom(position);
            }

            function stop() {
                settle(reject, signal.reason);
                synthesis.cancel();
            }
            function settle(callback, result) {
                current = null;
                signal.removeEventListener("abort", stop);
                speed.removeEventListener("change", changeSpeed);
                callback(result);
            }
            signal.addEventListener("abort", stop, {once: true});
            speed.addEventListener("change", changeSpeed);
            playFrom(0);
        });
    }

    async function playTimedAudio(part, signal) {
        const response = await requestSpeech({text: part.text, language: part.language, timings: "1"}, signal);
        const {audio: encoded, words} = await response.json();
        signal.throwIfAborted();
        const bytes = Uint8Array.from(atob(encoded), (char) => char.charCodeAt(0));
        const source = URL.createObjectURL(new Blob([bytes], {type: "audio/wav"}));
        const audio = new Audio(source);
        let frame;
        let nextWord = 0;
        function changeSpeed() {
            audio.playbackRate = Number(speed.value);
        }
        function trackWord() {
            const currentTime = audio.currentTime * 1000;
            let position;
            while (nextWord < words.length && words[nextWord][0] <= currentTime) {
                position = words[nextWord++][1];
            }
            if (position !== undefined) part.highlightAt(position);
            frame = requestAnimationFrame(trackWord);
        }
        try {
            changeSpeed();
            speed.addEventListener("change", changeSpeed);
            await new Promise((resolve, reject) => {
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
                audio.play().then(() => {
                    if (!signal.aborted) frame = requestAnimationFrame(trackWord);
                }, (error) => settle(reject, error));
            });
        } finally {
            speed.removeEventListener("change", changeSpeed);
            cancelAnimationFrame(frame);
            URL.revokeObjectURL(source);
        }
    }

    async function speak(part, signal) {
        signal.throwIfAborted();
        clearHighlight();
        if (part.language === "en") {
            const voice = synthesis?.getVoices().find((item) => item.localService &&
                item.lang.toLowerCase().split(/[-_]/)[0] === "en");
            if (voice) {
                try {
                    await speakWithBrowser(part, voice, signal);
                    return;
                } catch (error) {
                    signal.throwIfAborted();
                    clearHighlight();
                }
            }
            await playTimedAudio(part, signal);
            return;
        }
        try {
            await playTimedAudio(part, signal);
        } catch (error) {
            signal.throwIfAborted();
            const voices = synthesis?.getVoices().filter((item) => item.localService &&
                item.lang.toLowerCase().split(/[-_]/)[0] === part.language) || [];
            const voice = voices.find((item) => item.lang.toLowerCase().replaceAll("_", "-") === locales[part.language])
                || voices[0];
            if (!voice) throw error;
            await speakWithBrowser(part, voice, signal);
        }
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
            const textView = page.querySelector("[data-text-view], [data-speech-transcript]");
            if (textView.hasAttribute("data-speech-transcript") && !textView.textContent) {
                feedback.textContent = message("Տեքստի ճանաչում…");
                const response = await requestSpeech({mode: "ocr", page: page.dataset.page}, controller.signal);
                textView.textContent = (await response.json()).text;
                textView.hidden = !textView.textContent.trim();
                feedback.textContent = "";
            }
            const heading = page.querySelector(".paper-heading");
            const pageLanguage = languageOf(textView.textContent, "en");
            const parts = [heading, textView].filter(Boolean).flatMap((element) => spokenParts(element, pageLanguage));
            if (!parts.length) feedback.textContent = message("Այս էջում ընթերցվող տեքստ չկա։");
            for (const part of parts) await speak(part, controller.signal);
        } catch (error) {
            if (!controller.signal.aborted) feedback.textContent = error.message || message("Ձայնային ընթերցումը չհաջողվեց։");
        } finally {
            if (playback === controller) {
                clearHighlight();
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
