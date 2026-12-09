from django.contrib.staticfiles.storage import staticfiles_storage

from .models import Book, Note

CATALOG = {
    "atomic": ("Atomic Habits", "James Clear", "Ինքնազարգացում", "print", 288,
               "Փոքր, հետևողական քայլերով ձևավորիր լավ սովորություններ։ Գործնական ուղեցույց՝ առօրյայում մնայուն փոփոխություններ կատարելու համար։"),
    "deep": ("Deep Work", "Cal Newport", "Արտադրողականություն", "print", 304,
             "Կենտրոնացած աշխատանքի և ուշադրության կառավարման մասին։"),
    "thinking": ("Thinking, Fast and Slow", "Daniel Kahneman", "Հոգեբանություն", "pdf", 8,
                 "Մտածողության և որոշումների մասին։ Ընթերցիչում հասանելի է ցուցադրական նյութ։"),
    "time": ("Make Time", "Jake Knapp, John Zeratsky", "Արտադրողականություն", "pdf", 8,
             "Ինչպես ժամանակ հատկացնել ամենակարևոր գործերին։ Ընթերցիչում հասանելի է ցուցադրական նյութ։"),
    "friends": ("Ինչպես ձեռք բերել ընկերներ և ազդել մարդկանց վրա", "Դեյլ Քարնեգի", "Հաղորդակցություն", "print", 256,
                "Շփման և միջանձնային հարաբերությունների մասին։"),
}
GENRES = tuple(dict.fromkeys(item[2] for item in CATALOG.values()))
EXAMPLE_QUOTE = "A useful note captures one idea clearly and gives you a reason to return to it."


def items():
    return [
        {"key": key, "title": title, "author": author, "genre": genre, "format": kind,
         "total_pages": pages, "description": description, "cover": staticfiles_storage.url(f"books/{key}.webp")}
        for key, (title, author, genre, kind, pages, description) in CATALOG.items()
    ]


def add_catalog(owner, key):
    title, author, genre, kind, pages, description = CATALOG[key]
    return Book.objects.get_or_create(owner=owner, catalog_key=key, defaults={
        "title": title, "author": author, "genre": genre, "format": kind,
        "total_pages": pages, "description": description,
    })[0]


def seed_demo(owner):
    for key in CATALOG:
        book = add_catalog(owner, key)
        position = {"atomic": 201, "deep": 88, "thinking": 3}.get(key, 0)
        if position:
            book.position = book.furthest = position
            book.status = Book.Status.READING
            book.save()
        if key in {"atomic", "deep"}:
            page = 34 if key == "atomic" else 88
            quote = ("Փոքր քայլերը ժամանակի ընթացքում վերածվում են մեծ փոփոխությունների։"
                     if key == "atomic" else "Ամբողջ ուշադրությունդ կենտրոնացրու մեկ կարևոր գործի վրա։")
            Note.objects.create(book=book, page=page, kind=Note.Kind.NOTE, quote=quote)
