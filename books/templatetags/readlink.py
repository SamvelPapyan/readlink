from django import template
from django.conf import settings
from django.contrib.staticfiles.storage import staticfiles_storage
from django.utils.translation import gettext
from django.utils.html import format_html

register = template.Library()
ICONS = {
    "book": '<path d="M12 7v14m0-14C9 4 5 4 2 5v14c3-1 7-1 10 2 3-3 7-3 10-2V5c-3-1-7-1-10 2Z"/>',
    "note": '<path d="M6 3h12v18l-6-4-6 4z"/>',
    "chart": '<path d="M3 21h18M5 21v-6h4v6m2 0V9h4v12m2 0V3h4v18"/>',
    "compass": '<circle cx="12" cy="12" r="9"/><path d="m16 8-2 6-6 2 2-6z"/>',
    "camera": '<path d="M3 7h4l2-3h6l2 3h4v13H3z"/><circle cx="12" cy="13" r="4"/>',
    "search": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
    "settings": '<path d="m9 3-.6 3-2 .9-2.5-1.5-2 3.5 2.2 2v2.2l-2.2 2 2 3.5 2.5-1.5 2 .9.6 3h4l.6-3 2-.9 2.5 1.5 2-3.5-2.2-2v-2.2l2.2-2-2-3.5-2.5 1.5-2-.9-.6-3Z"/><circle cx="11" cy="12" r="3"/>',
    "arrow": '<path d="M3 12h17m-7-7 7 7-7 7"/>',
    "plus": '<path d="M12 4v16M4 12h16"/>',
    "file": '<path d="M5 2h9l5 5v15H5zM14 2v6h5m-11 5h8m-8 4h8"/>',
}


@register.simple_tag
def icon(name):
    from django.utils.safestring import mark_safe
    return format_html(
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" '
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{}</svg>',
        mark_safe(ICONS.get(name, "")),
    )


@register.simple_tag
def asset(name, extension="webp"):
    return staticfiles_storage.url(f"books/{name}.{extension}")


@register.simple_tag
def language_options():
    return settings.LANGUAGES


JS_MESSAGES = (
    'Գիրքն ավելացվում է…',
    'Էջ ',
    'Էջանիշը չթարմացվեց։',
    'Էջանիշներ դեռ չկան։',
    'Ընթերցման կարգավորումները չպահպանվեցին։',
    'Նախ ընտրիր ընդգծվող տեքստը ընթերցիչում։',
    'Նոր ընդգծում',
    'Նոր նշում',
    'Չհաջողվեց ճանաչել տեքստը։',
    'Ստուգիր և անհրաժեշտության դեպքում խմբագրիր տեքստը։',
    'Տեսախցիկը հասանելի չէ։ Կարող ես ընտրել լուսանկար։',
    'Տեքստի ճանաչում…',
    'Ցուցադրական հատված։',
)


@register.simple_tag
def javascript_strings():
    return {message: gettext(message) for message in JS_MESSAGES}
