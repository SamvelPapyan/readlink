"use strict";

const bookstoreBanner = document.querySelector("[data-bookstore-banner]");

if (bookstoreBanner) {
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    const campaigns = [...bookstoreBanner.querySelectorAll("[data-bookstore-campaign]")]
        .map((campaign) => ({
            slides: [...campaign.querySelectorAll("[data-bookstore-slide]")],
            current: 0,
        }))
        .filter(({slides}) => slides.length > 1);
    const transition = {duration: 520, easing: "ease-in-out", fill: "both"};
    let rotating = false;

    async function changeSlide(campaign) {
        const outgoing = campaign.slides[campaign.current];
        campaign.current = (campaign.current + 1) % campaign.slides.length;
        const incoming = campaign.slides[campaign.current];
        incoming.hidden = false;

        if (reducedMotion.matches) {
            outgoing.hidden = true;
            return;
        }

        outgoing.inert = true;
        const animations = [
            outgoing.animate([{transform: "translateY(0)"}, {transform: "translateY(-100%)"}], transition),
            incoming.animate([{transform: "translateY(100%)"}, {transform: "translateY(0)"}], transition),
        ];
        await Promise.allSettled(animations.map((animation) => animation.finished));
        outgoing.hidden = true;
        outgoing.inert = false;
        for (const animation of animations) animation.cancel();
    }

    if (campaigns.length) {
        window.setInterval(async () => {
            if (rotating || document.hidden || bookstoreBanner.querySelector(":focus-visible")) return;
            rotating = true;
            try {
                await Promise.all(campaigns.map(changeSlide));
            } finally {
                rotating = false;
            }
        }, 12000);
    }
}
