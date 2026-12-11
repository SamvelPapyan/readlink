from django.conf import settings
from django.utils.translation import gettext_lazy as _


CATEGORIES = (
    _("Նոր հրատարակություն"),
    _("Շաբաթվա ամենաընթերցվող գիրքը"),
    _("Շաբաթվա առաջարկը"),
)

# Books are sample selections until the bookstores supply approved advertisements.
CAMPAIGNS = {
    "AM": (
        {
            "id": "zangak",
            "store": _("Զանգակ գրատուն"),
            "homepage": "https://zangakbookstore.am/",
            "demo": True,
            "slides": (
                ("atomic", "Atomic Habits", "James Clear"),
                ("thinking", "Thinking, Fast and Slow", "Daniel Kahneman"),
                ("deep", "Deep Work", "Cal Newport"),
            ),
        },
        {
            "id": "bookinist",
            "store": _("Բուկինիստ"),
            "homepage": "https://books.am/",
            "demo": True,
            "slides": (
                ("time", "Make Time", "Jake Knapp · John Zeratsky"),
                ("atomic", "Atomic Habits", "James Clear"),
                ("friends", _("Ինչպես ձեռք բերել ընկերներ և ազդել մարդկանց վրա"), _("Դեյլ Քարնեգի")),
            ),
        },
        {
            "id": "newmag",
            "store": _("Newmag գրախանութ"),
            "homepage": "https://newmag.am/am/",
            "demo": True,
            "slides": (
                ("deep", "Deep Work", "Cal Newport"),
                ("friends", _("Ինչպես ձեռք բերել ընկերներ և ազդել մարդկանց վրա"), _("Դեյլ Քարնեգի")),
                ("time", "Make Time", "Jake Knapp · John Zeratsky"),
            ),
        },
    ),
}


def bookstore_campaigns(language):
    campaigns = []
    for campaign in CAMPAIGNS.get(settings.BOOKSTORE_REGION, ()):
        slides = []
        for index, (category, (_, title, author)) in enumerate(zip(CATEGORIES, campaign["slides"]), start=1):
            path = f"books/ads/{campaign['id']}/{language}/{index}"
            slides.append({
                "category": category,
                "title": title,
                "author": author,
                "image": f"{path}.webp",
                "mobile_image": f"{path}-mobile.webp",
            })
        if slides:
            campaigns.append({**campaign, "slides": slides})
    return campaigns
