"""Answers grounded in the authenticated reader's notes."""
import calendar
import re
from collections import Counter
from unicodedata import name, normalize
from datetime import timedelta

from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.text import Truncator
from django.utils.translation import gettext as _

from .models import Note


UNITS = {
    "hour": r"hours?|hrs?|ժամ(?:ը|վա|եր\w*|ում)?|час(?:а|ов|ы|у)?",
    "day": r"days?|օրվ\w*|օր(?:ը|ում|եր\w*)?|дн\w*|день|сут\w*",
    "week": r"weeks?|շաբաթ\w*|недел\w*",
    "month": r"months?|ամս\w*|ամիս\w*|месяц\w*",
    "year": r"years?|տար(?:ի\w*|վա|ում|ին)|год\w*|лет",
}
NUMBER_WORDS = {
    word: number
    for number, words in enumerate((
        "one մեկ один одну", "two երկու два две", "three երեք три", "four չորս четыре",
        "five հինգ пять", "six վեց шесть", "seven յոթ семь", "eight ութ восемь",
        "nine ինը девять", "ten տասը десять",
    ), start=1)
    for word in words.split()
}
PERIOD = re.compile(
    r"\b(?:(?P<number>\d{1,4}|" + "|".join(NUMBER_WORDS) + r")\s*[-–]?\s*)?(?:"
    + "|".join(f"(?P<{unit}>{terms})" for unit, terms in UNITS.items())
    + r")\b"
)
PREVIOUS = re.compile(r"\b(?:previous|prior|նախորդ\w*|անցած|прошл\w*|предыдущ\w*)\b")
NOTES = re.compile(r"նշում|գրառ|ընդգծ|էջանիշ|ցուցակ|\b(?:notes?|highlights?|bookmarks?|list|latest|recent|show)\b|замет|запис|выдел|заклад|спис")
COUNT = re.compile(r"քանի|քանակ|\b(?:how many|count|total)\b|сколько|количеств")
GROUP = re.compile(r"ըստ գրքի|ըստ գրքերի|\b(?:by book|group by books?)\b|по книг")
SEARCH = re.compile(r"(?:որոնիր|որոնել|գտիր|մասին\s*[:«]|\b(?:search for|find|about)\b|найди|поиск)\s*[:«]?\s*(.+)", re.DOTALL)
KIND_FILTERS = (
    (re.compile(r"ընդգծ|\bhighlights?\b|выдел"), Note.Kind.HIGHLIGHT),
    (re.compile(r"էջանիշ|\bbookmarks?\b|заклад"), Note.Kind.BOOKMARK),
)
SMALL_TALK = (
    ({"բարև", "բարեւ", "բարև ձեզ", "բարեւ ձեզ", "ողջույն", "hello", "hi", "hey", "привет", "здравствуйте"},
     "Բարև։ Ես ReadLink-ի նշումների օգնականն եմ։"),
    ({"ոնց ես", "ինչպես ես", "ինչպե՞ս ես", "ինչպես եք", "how are you", "how are you doing", "как дела", "как ты"},
     "Լավ եմ, շնորհակալություն։ Պատրաստ եմ օգնել գտնել նշումներդ։"),
    ({"շնորհակալություն", "շնորհակալ եմ", "մերսի", "thanks", "thank you", "спасибо", "благодарю"},
     "Խնդրեմ։ Կարող ես նաև հարցնել մեկ այլ ժամանակահատվածի մասին։"),
)



def question_language(question, fallback):
    # A book title or a quoted search term can be in a different language from the question.
    question = question.casefold()
    keyword = SEARCH.search(question)
    if keyword:
        question = question[:keyword.start(1)]
    scripts = {"ARMENIAN": "hy", "CYRILLIC": "ru", "LATIN": "en"}
    counts = Counter(
        language for char in normalize("NFKC", question) if char.isalpha()
        if (language := scripts.get(name(char, "").split(" ", 1)[0]))
    )
    if not counts:
        return fallback
    highest = max(counts.values())
    if counts.get(fallback) == highest:
        return fallback
    return counts.most_common(1)[0][0]

def suggestions():
    return [_("Այսօրվա նշումները"), _("Վերջին 7 օրվա նշումները"), _("Նշումների ընդհանուր քանակը")]


def shift_month(now, months):
    year, month = divmod(now.year * 12 + now.month - 1 - months, 12)
    return now.replace(year=year, month=month + 1, day=min(now.day, calendar.monthrange(year, month + 1)[1]))


def date_range(question, now):
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if re.search(r"այսօր\w*|\btoday\b|сегодня", question):
        return midnight, now
    if re.search(r"երեկ\w*|\byesterday\b|вчера", question):
        return midnight - timedelta(days=1), midnight

    period = PERIOD.search(question)
    if not period:
        return None, None
    unit = next(unit for unit in UNITS if period[unit])
    number = period["number"] or "1"
    count = int(number) if number.isdecimal() else NUMBER_WORDS[number]
    count = max(1, min(count, {"hour": 744, "day": 3660, "week": 520, "month": 120, "year": 25}[unit]))
    previous = PREVIOUS.search(question) and not period["number"]
    end = now
    if previous:
        end = {
            "hour": now.replace(minute=0, second=0, microsecond=0),
            "day": midnight,
            "week": midnight - timedelta(days=midnight.weekday()),
            "month": midnight.replace(day=1),
            "year": midnight.replace(month=1, day=1),
        }[unit]
    if unit in ("month", "year"):
        return shift_month(end, count * (12 if unit == "year" else 1)), end
    return end - timedelta(**{unit + "s": count}), end


def reply(summary, *, rows=(), actions=(), prompts=None):
    return {
        "role": "assistant",
        "text": summary,
        "rows": list(rows),
        "actions": list(actions),
        "suggestions": suggestions() if prompts is None else prompts,
    }


def answer_notes(user_id, question, *, now=None):
    query = " ".join(re.sub(r"[՞՜]", "", question.casefold()).strip(" .!?։…").split())
    for phrases, response in SMALL_TALK:
        if query in phrases:
            return reply(_(response))

    keyword_match = SEARCH.search(query)
    keyword = keyword_match[1].strip(' "\'«»').removesuffix(" notes").strip() if keyword_match else ""
    start, end = date_range(query, now or timezone.localtime()) if not keyword else (None, None)
    kind = next((kind for pattern, kind in KIND_FILTERS if pattern.search(query)), None)
    group = GROUP.search(query)
    count_only = COUNT.search(query)
    if not (NOTES.search(query) or keyword or start or group or count_only):
        return reply(_("Կարող եմ գտնել նշումներդ ըստ ժամանակահատվածի կամ բառի և ցույց տալ դրանց քանակը։"))

    notes = Note.objects.filter(book__owner_id=user_id)
    if kind:
        notes = notes.filter(kind=kind)
    if keyword:
        notes = notes.filter(Q(search_text__contains=keyword) | Q(book__search_text__contains=keyword))
    if start:
        notes = notes.filter(created__gte=start, created__lt=end)

    total = notes.count()
    summary = _("Գտնվել է %(count)s գրառում։") % {"count": total}
    if start:
        summary += " " + _("Ժամանակահատվածը՝ %(start)s – %(end)s։") % {
            "start": date_format(timezone.localtime(start), "SHORT_DATETIME_FORMAT"),
            "end": date_format(timezone.localtime(end), "SHORT_DATETIME_FORMAT"),
        }
    actions = [{"label": _("Բացել նշումների էջը"), "url": reverse("notes")}]
    if not total:
        return reply(summary + " " + _("Փորձիր մեկ այլ ժամանակահատված կամ որոնման բառ։"), actions=actions)

    if group:
        rows = [
            {"title": row["book__title"], "detail": _("%(count)s գրառում") % {"count": row["count"]}}
            for row in notes.order_by().values("book__title").annotate(count=Count("pk")).order_by("-count", "book__title")[:8]
        ]
    elif count_only:
        rows = []
    else:
        rows = [{
            "title": note.book.title,
            "detail": _("%(kind)s · էջ %(page)s · %(date)s") % {
                "kind": note.get_kind_display(), "page": note.page,
                "date": date_format(timezone.localtime(note.created), "SHORT_DATETIME_FORMAT"),
            },
            "preview": Truncator(note.quote or note.body or note.tags).chars(220),
            "url": reverse("notes", query={"entry": note.pk, "open": note.pk}),
        } for note in notes.select_related("book").order_by("-created", "-pk")[:8]]
        if total > len(rows):
            summary += " " + _("Ցուցադրված է վերջին %(count)s գրառումը։") % {"count": len(rows)}
    return reply(summary, rows=rows, actions=actions)
