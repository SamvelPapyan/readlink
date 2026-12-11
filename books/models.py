from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.translation import gettext_lazy as _lazy


class Account(AbstractUser):
    email = models.EmailField(unique=True)
    google_sub = models.CharField(max_length=255, null=True, unique=True)
    phone = models.CharField(max_length=32, blank=True)
    avatar = models.ImageField(upload_to="avatars/", blank=True)
    interests = models.JSONField(default=list, blank=True)
    onboarding = models.BooleanField(default=True)
    daily_goal = models.PositiveIntegerField(default=25)
    weekly_goal = models.PositiveIntegerField(default=125)
    discover_columns = models.PositiveSmallIntegerField(default=4)
    theme = models.CharField(max_length=10, default="sepia")
    reader_font = models.CharField(max_length=10, default="serif")
    font_size = models.PositiveSmallIntegerField(default=20)

    @property
    def display_name(self):
        return self.get_full_name() or self.email.split("@")[0]


class Book(models.Model):
    class Format(models.TextChoices):
        PRINT = "print", _lazy("Տպագիր")
        PDF = "pdf", "PDF"

    class Status(models.TextChoices):
        WANT = "want", _lazy("Կարդալու ցանկում")
        READING = "reading", _lazy("Ընթերցվում է")
        COMPLETE = "complete", _lazy("Ավարտված")

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.CharField(max_length=220)
    author = models.CharField(max_length=180, blank=True)
    genre = models.CharField(max_length=80, blank=True)
    description = models.TextField(blank=True)
    format = models.CharField(max_length=8, choices=Format.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.WANT)
    total_pages = models.PositiveIntegerField(default=1)
    position = models.PositiveIntegerField(default=0)
    furthest = models.PositiveIntegerField(default=0)
    cover = models.ImageField(upload_to="covers/", blank=True)
    pdf = models.FileField(upload_to="pdfs/", blank=True)
    catalog_key = models.CharField(max_length=24, blank=True)
    external_id = models.CharField(max_length=110, blank=True)
    external_cover = models.URLField(max_length=320, blank=True)
    updated = models.DateTimeField(auto_now=True)
    search_text = models.TextField(editable=False, blank=True)

    class Meta:
        indexes = [models.Index(fields=["owner", "status", "-updated"])]
        constraints = [models.UniqueConstraint(
            fields=["owner", "catalog_key"], condition=~models.Q(catalog_key=""),
            name="unique_catalog_book_per_owner",
        ), models.UniqueConstraint(
            fields=["owner", "external_id"], condition=~models.Q(external_id=""),
            name="unique_external_book_per_owner",
        )]

    def save(self, *args, **kwargs):
        if kwargs.get("update_fields") is None:
            self.search_text = " ".join((self.title, self.author, self.genre)).casefold()
        super().save(*args, **kwargs)

    @property
    def percent(self):
        return round(100 * self.furthest / max(1, self.total_pages))


class Note(models.Model):
    class Kind(models.TextChoices):
        NOTE = "note", _lazy("Նշում")
        HIGHLIGHT = "highlight", _lazy("Ընդգծում")
        MEMORY = "memory", "Book Memory"
        BOOKMARK = "bookmark", _lazy("Էջանիշ")

    book = models.ForeignKey(Book, on_delete=models.CASCADE)
    page = models.PositiveIntegerField(default=1)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    quote = models.TextField(blank=True)
    quote_start = models.PositiveIntegerField(null=True, blank=True)
    body = models.TextField(blank=True)
    tags = models.CharField(max_length=220, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    search_text = models.TextField(editable=False, blank=True)

    def save(self, *args, **kwargs):
        self.search_text = " ".join((self.quote, self.body, self.tags)).casefold()
        super().save(*args, **kwargs)

    class Meta:
        indexes = [models.Index(fields=["book", "kind", "page"])]
        constraints = [models.UniqueConstraint(
            fields=["book", "page"], condition=models.Q(kind="bookmark"),
            name="unique_bookmark_page",
        )]


class ReadingDay(models.Model):
    book = models.ForeignKey(Book, on_delete=models.CASCADE)
    day = models.DateField(db_index=True)
    pages = models.PositiveIntegerField(default=0)
    seconds = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["book", "day"], name="unique_book_day")]


class EmailChallenge(models.Model):
    email = models.EmailField(primary_key=True)
    digest = models.CharField(max_length=128)
    sent = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
