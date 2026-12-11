"use strict";

const banner = document.querySelector("[data-bookstore-banner]");
const controls = banner?.querySelector("[data-bookstore-controls]");

if (controls) {
    const slides = [...banner.querySelectorAll("[data-bookstore-slide]")];
    const dots = [...controls.querySelectorAll("[data-bookstore-select]")];
    const playback = controls.querySelector("[data-bookstore-playback]");
    const playIcon = playback.querySelector("[data-bookstore-play-icon]");
    const pauseIcon = playback.querySelector("[data-bookstore-pause-icon]");
    const slideDuration = 12000;
    let current = 0;
    let timer;
    let paused = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    function showSlide(index) {
        slides[current].hidden = true;
        dots[current].removeAttribute("aria-current");
        current = index;
        slides[current].hidden = false;
        dots[current].setAttribute("aria-current", "true");
    }

    function scheduleSlide() {
        window.clearTimeout(timer);
        if (paused || document.hidden || document.activeElement?.matches("[data-bookstore-slide]")) return;
        timer = window.setTimeout(() => {
            showSlide((current + 1) % slides.length);
            scheduleSlide();
        }, slideDuration);
    }

    function updatePlaybackButton() {
        playback.setAttribute("aria-label", paused ? playback.dataset.playLabel : playback.dataset.pauseLabel);
        playIcon.hidden = !paused;
        pauseIcon.hidden = paused;
    }

    dots.forEach((dot, index) => {
        dot.addEventListener("click", () => {
            showSlide(index);
            scheduleSlide();
        });
    });
    playback.addEventListener("click", () => {
        paused = !paused;
        updatePlaybackButton();
        scheduleSlide();
    });
    banner.addEventListener("focusin", scheduleSlide);
    banner.addEventListener("focusout", (event) => {
        if (event.target.matches("[data-bookstore-slide]")) window.setTimeout(scheduleSlide, 0);
    });
    document.addEventListener("visibilitychange", scheduleSlide);
    updatePlaybackButton();
    controls.hidden = false;
    scheduleSlide();
}
