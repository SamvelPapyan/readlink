import secrets
from datetime import timedelta
from smtplib import SMTPException
from uuid import uuid4

from authlib.integrations.django_client import OAuth
from authlib.integrations.base_client.errors import OAuthError
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.mail import send_mail
from django.core.signing import salted_hmac
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.http import require_POST
from django.utils.translation import gettext as _

from .catalog import seed_demo
from .models import Account, EmailChallenge

oauth = OAuth()
google_enabled = bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)
if google_enabled:
    oauth.register(
        "google", client_id=settings.GOOGLE_CLIENT_ID, client_secret=settings.GOOGLE_CLIENT_SECRET,
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile"},
    )


def create_account(email, **fields):
    account = Account(email=email, username=uuid4().hex, **fields)
    account.set_unusable_password()
    account.save(force_insert=True)
    return account


def code_hash(email, code):
    return salted_hmac("readlink.email-verification", f"{email}:{code}", algorithm="sha256").hexdigest()


def email_account(email, *, required):
    account = Account.objects.filter(email=email).first()
    if account is None and required:
        raise ValidationError(_("Այս էլ. փոստի հասցեով հաշիվ չի գտնվել։"))
    if account is not None and not account.is_active:
        raise ValidationError(_("Այս հաշիվը հասանելի չէ։"))
    return account


def begin_email(request, email, purpose):
    email = email.strip().lower()
    validate_email(email)
    if len(email) > 254:
        raise ValidationError(_("Էլ. փոստի հասցեն չափազանց երկար է։"))
    if purpose == "login":
        email_account(email, required=True)
    if settings.EMAIL_BACKEND == "django.core.mail.backends.smtp.EmailBackend" and not settings.EMAIL_HOST:
        raise ValidationError(_("Էլ. փոստով ուղարկումն այս պահին հասանելի չէ։"))
    uid = request.user.pk if purpose == "change" else None
    now = timezone.now()
    code = f"{secrets.randbelow(1000000):06d}"
    digest = code_hash(email, code)
    with transaction.atomic():
        challenge, created = EmailChallenge.objects.select_for_update().get_or_create(
            email=email, defaults={"digest": digest, "sent": now},
        )
        if not created and now - challenge.sent < timedelta(seconds=45):
            raise ValidationError(_("Նոր կոդ խնդրելուց առաջ սպասիր 45 վայրկյան։"))
        if not created:
            challenge.digest, challenge.sent, challenge.attempts = digest, now, 0
            challenge.save()
    try:
        delivered = send_mail(_("ReadLink · Հաստատման կոդ"),
                              _('ReadLink-ի հաստատման կոդը՝ %(code)s. Այն գործում է 10 րոպե։') % {'code': code},
                              None, [email])
        if not delivered:
            raise SMTPException("The verification message was not accepted.")
    except (OSError, SMTPException) as error:
        EmailChallenge.objects.filter(email=email, digest=digest).delete()
        raise ValidationError(_("Չհաջողվեց ուղարկել հաստատման կոդը։")) from error
    request.session["email_challenge"] = {"email": email, "purpose": purpose, "uid": uid}
    return redirect("verify")


def auth_screen(request, mode="login"):
    if request.user.is_authenticated:
        return redirect("home")
    if request.method == "POST":
        try:
            return begin_email(request, request.POST.get("email", ""), mode)
        except ValidationError as error:
            messages.error(request, error.messages[0])
    return render(request, "books/auth.html", {
        "mode": mode, "demo_enabled": settings.DEMO_ENABLED, "google_enabled": google_enabled,
    })


def verify(request):
    pending = request.session.get("email_challenge")
    if not pending:
        return redirect("login")
    email, purpose = pending["email"], pending["purpose"]
    if purpose == "change" and request.user.pk != pending["uid"]:
        return redirect("login")
    if request.method == "POST":
        if "resend" in request.POST:
            try:
                return begin_email(request, email, purpose)
            except ValidationError as error:
                messages.error(request, error.messages[0])
        else:
            with transaction.atomic():
                challenge = EmailChallenge.objects.select_for_update().filter(email=email).first()
                valid = (challenge and challenge.attempts < 5 and
                         timezone.now() - challenge.sent < timedelta(minutes=10))
                if valid and constant_time_compare(challenge.digest, code_hash(email, request.POST.get("code", ""))):
                    challenge.delete()
                    request.session.pop("email_challenge", None)
                    if purpose == "change":
                        try:
                            with transaction.atomic():
                                request.user.email = email
                                request.user.save(update_fields=["email"])
                        except IntegrityError:
                            messages.error(request, _("Էլ. փոստի հասցեն արդեն օգտագործվում է։"))
                        else:
                            messages.success(request, _("Էլ. փոստի հասցեն հաստատված է։"))
                        return redirect("home")
                    try:
                        account = email_account(email, required=purpose == "login")
                    except ValidationError as error:
                        messages.error(request, error.messages[0])
                        return redirect("login")
                    if account is None:
                        account = create_account(email)
                    login(request, account)
                    return redirect("home")
                if valid:
                    challenge.attempts += 1
                    challenge.save(update_fields=["attempts"])
            messages.error(request, _("Կոդը սխալ է կամ ժամկետանց։ Կարող ես պահանջել նոր կոդ։"))
    return render(request, "books/auth.html", {
        "mode": "verify", "email": email,
        "back_url": reverse(purpose) if purpose in ("login", "signup") else None,
    })


def google_start(request):
    if not google_enabled:
        messages.info(request, _("Google մուտքի համար անհրաժեշտ են OAuth տվյալներ։"))
        return redirect("login")
    return oauth.google.authorize_redirect(request, request.build_absolute_uri(reverse("google_callback")))


def google_callback(request):
    if not google_enabled:
        return redirect("login")
    try:
        info = oauth.google.authorize_access_token(request)["userinfo"]
        email = info["email"].lower()
        subject = info["sub"]
        if info.get("email_verified") is not True:
            raise ValueError
        validate_email(email)
        if len(email) > 254:
            raise ValueError
    except (OAuthError, KeyError, ValueError, ValidationError):
        messages.error(request, _("Google մուտքը չհաջողվեց։"))
        return redirect("login")
    with transaction.atomic():
        account = Account.objects.select_for_update().filter(google_sub=subject).first()
        if not account:
            account = Account.objects.select_for_update().filter(email=email).first()
            if account:
                if account.google_sub and account.google_sub != subject:
                    messages.error(request, _("Այս հաշիվն արդեն կապված է այլ Google հաշվի հետ։"))
                    return redirect("login")
                account.google_sub = subject
                account.save(update_fields=["google_sub"])
            else:
                account = create_account(email, google_sub=subject, first_name=info.get("given_name", "")[:150],
                                         last_name=info.get("family_name", "")[:150])
    if account.is_active:
        login(request, account)
    return redirect("home")


@require_POST
def demo(request):
    if not settings.DEMO_ENABLED or request.user.is_authenticated:
        return redirect("home")
    with transaction.atomic():
        account = create_account(f"demo-{uuid4().hex}@readlink.invalid", first_name="Ընթերցող", onboarding=False)
        seed_demo(account)
    login(request, account)
    return redirect("home")


@require_POST
@login_required
def signout(request):
    logout(request)
    return redirect("login")
