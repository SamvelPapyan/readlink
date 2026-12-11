"use strict";

const bookstoreBanner = document.querySelector("[data-bookstore-banner]");

if (bookstoreBanner) {
    const slides = [...bookstoreBanner.querySelectorAll("[data-bookstore-slide]")];
    let current = 0;

    if (slides.length > 1 && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
        window.setInterval(() => {
            if (document.hidden || bookstoreBanner.contains(document.activeElement)) return;
            slides[current].hidden = true;
            current = (current + 1) % slides.length;
            slides[current].hidden = false;
        }, 12000);
    }
}
