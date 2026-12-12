from smtplib import SMTPException

from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.mail import EmailMessage
from django.core.validators import RegexValidator
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as lazy
from django.views.decorators.http import require_safe, require_http_methods

from .views import library_context


TEAM = (
    (lazy("Արամ Սարգսյան"), lazy("Արտադրանքի ղեկավար"), "books/team/aram.webp"),
    (lazy("Մարիամ Գրիգորյան"), lazy("Միջերեսի դիզայներ"), "books/team/mariam.webp"),
    (lazy("Դավիթ Մկրտչյան"), lazy("Ծրագրային ինժեներ"), "books/team/davit.webp"),
)


class ContactForm(forms.Form):
    email = forms.EmailField(
        label=lazy("Էլ. փոստի հասցե"), max_length=254,
        widget=forms.EmailInput(attrs={"autocomplete": "email"}),
    )
    phone = forms.CharField(
        label=lazy("Հեռախոսահամար"), max_length=32,
        widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"}),
        validators=[RegexValidator(
            regex=r"^(?=(?:\D*\d){7,15}\D*$)\+?[\d(). -]*\d[\d(). -]*$",
            message=lazy("Մուտքագրիր վավեր հեռախոսահամար։"),
        )],
    )
    message = forms.CharField(
        label=lazy("Հաղորդագրություն"), max_length=4000,
        widget=forms.Textarea(attrs={"rows": 7}),
    )


def company_context(request, section):
    authenticated = request.user.is_authenticated
    context = library_context(request) if authenticated else {}
    return {
        **context,
        "nav": section,
        "company_nav": section,
        "company_layout": "books/base.html" if authenticated else "books/company_base.html",
    }


@require_safe
def about(request):
    return render(request, "books/about.html", {**company_context(request, "about"), "team": TEAM})


@require_http_methods(["GET", "HEAD", "POST"])
def contact(request):
    form = ContactForm(request.POST if request.method == "POST" else None)
    if form.is_bound and form.is_valid():
        if not settings.CONTACT_EMAIL or (
            settings.EMAIL_BACKEND == "django.core.mail.backends.smtp.EmailBackend" and not settings.EMAIL_HOST
        ):
            form.add_error(None, _("Հաղորդագրությունների ընդունումը դեռ կարգավորված չէ։"))
        else:
            email = form.cleaned_data["email"]
            body = "{email_label}: {email}\n{phone_label}: {phone}\n\n{message}".format(
                email_label=_("Էլ. փոստի հասցե"),
                phone_label=_("Հեռախոսահամար"),
                **form.cleaned_data,
            )
            try:
                delivered = EmailMessage(
                    subject=_("ReadLink · Կապի ձևից նոր հաղորդագրություն"),
                    body=body,
                    to=[settings.CONTACT_EMAIL],
                    reply_to=[email],
                ).send()
            except (OSError, SMTPException):
                delivered = 0
            if delivered:
                messages.success(request, _("Հաղորդագրությունդ ուղարկվեց։"))
                return redirect("contact")
            form.add_error(None, _("Չհաջողվեց ուղարկել հաղորդագրությունը։ Փորձիր կրկին։"))

    return render(request, "books/contact.html", {
        **company_context(request, "contact"),
        "form": form,
        "contact_email": settings.CONTACT_EMAIL,
        "contact_phone": settings.CONTACT_PHONE,
        "contact_phone_link": "".join(char for char in settings.CONTACT_PHONE if char.isdigit() or char == "+"),
        "contact_address": settings.CONTACT_ADDRESS,
        "social_links": settings.CONTACT_SOCIAL_LINKS,
    })
