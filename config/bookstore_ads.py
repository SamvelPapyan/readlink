from django.utils.translation import gettext_lazy as _

# Replace these sample books with the bookstore's approved weekly selections.
CAMPAIGN = {
    "demo": True,
    "store": _("Զանգակ գրատուն"),
    "homepage": "https://zangakbookstore.am/",
    "slides": (
        {
            "category": _("Նոր հրատարակություն"),
            "title": "Atomic Habits",
            "author": "James Clear",
            "cover": "books/atomic.webp",
        },
        {
            "category": _("Շաբաթվա ամենաընթերցվող գիրքը"),
            "title": "Deep Work",
            "author": "Cal Newport",
            "cover": "books/deep.webp",
        },
        {
            "category": _("Շաբաթվա առաջարկը"),
            "title": "Thinking, Fast and Slow",
            "author": "Daniel Kahneman",
            "cover": "books/thinking.webp",
        },
    ),
}
