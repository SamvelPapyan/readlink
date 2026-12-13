import os
import secrets
from pathlib import Path
from urllib.parse import unquote, urlsplit

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("READLINK_DATA", BASE_DIR / "data")).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
secret_file = DATA_DIR / ".secret"
if not os.getenv("READLINK_SECRET"):
    try:
        with secret_file.open("x") as key:
            key.write(secrets.token_urlsafe(64))
        secret_file.chmod(0o600)
    except FileExistsError:
        pass
SECRET_KEY = os.getenv("READLINK_SECRET") or secret_file.read_text()
DEBUG = os.getenv("READLINK_DEBUG", "0") == "1"
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]", ".app.github.dev"]
if allowed_hosts := os.getenv("READLINK_HOSTS"):
    ALLOWED_HOSTS = [host.strip() for host in allowed_hosts.split(",") if host.strip()]
CSRF_TRUSTED_ORIGINS = [
    "https://*.app.github.dev",
    "https://*.githubpreview.dev",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]
CSRF_TRUSTED_ORIGINS += [
    origin.strip() for origin in os.getenv("READLINK_CSRF_TRUSTED_ORIGINS", "").split(",") if origin.strip()
]
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
codespace_name = os.getenv("CODESPACE_NAME")
codespaces_domain = os.getenv("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN")
readlink_port = os.getenv("READLINK_PORT", "8000")
CODESPACES_FORWARDED_HOST = (
    f"{codespace_name}-{readlink_port}.{codespaces_domain}".lower()
    if codespace_name and codespaces_domain else ""
)
ROOT_URLCONF = "config.urls"
ASGI_APPLICATION = "config.asgi.application"
NOTES_CHAT_REDIS_URL = os.getenv("NOTES_CHAT_REDIS_URL", "redis://127.0.0.1:6379/0")
NOTES_CHAT_TTL = 24 * 60 * 60
INSTALLED_APPS = [
    "django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions",
    "django.contrib.messages", "django.contrib.staticfiles", "books",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request", "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "django.template.context_processors.i18n",
    ]},
}]
postgres = {
    "ENGINE": "django.db.backends.postgresql",
    "NAME": os.getenv("POSTGRES_DB", "readlink"),
    "USER": os.getenv("POSTGRES_USER", "readlink"),
    "PASSWORD": os.getenv("POSTGRES_PASSWORD", ""),
    "HOST": os.getenv("POSTGRES_HOST", "127.0.0.1"),
    "PORT": os.getenv("POSTGRES_PORT", "5432"),
}
if database_url := os.getenv("DATABASE_URL"):
    db = urlsplit(database_url)
    if db.scheme not in {"postgres", "postgresql"}:
        raise ValueError("DATABASE_URL must use postgres:// or postgresql://.")
    postgres.update({
        "NAME": unquote(db.path.lstrip("/")),
        "USER": unquote(db.username or ""),
        "PASSWORD": unquote(db.password or ""),
        "HOST": db.hostname or "",
        "PORT": db.port or 5432,
    })
DATABASES = {"default": postgres}
AUTH_USER_MODEL = "books.Account"
LOGIN_URL = "login"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
BOOKSTORE_REGION = os.getenv("READLINK_BOOKSTORE_REGION", "AM").strip().upper()
LANGUAGE_CODE = "hy"
LANGUAGES = [("hy", "Հայերեն"), ("ru", "Русский"), ("en", "English")]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = os.getenv("READLINK_TIME_ZONE", "Asia/Yerevan")
USE_TZ = True
STATIC_URL = "/static/"
MEDIA_ROOT = DATA_DIR / "uploads"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SECURE_CONTENT_TYPE_NOSNIFF = True
FILE_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024
EMAIL_HOST = os.getenv("SMTP_HOST", "")
EMAIL_HOST_USER = os.getenv("SMTP_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("SMTP_PASSWORD", "")
EMAIL_USE_SSL = os.getenv("SMTP_SSL", "0") == "1"
EMAIL_USE_TLS = (os.getenv("SMTP_TLS") or ("0" if EMAIL_USE_SSL else "1")) == "1"
EMAIL_PORT = int(os.getenv("SMTP_PORT") or (465 if EMAIL_USE_SSL else 587))
EMAIL_TIMEOUT = 10
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
DEFAULT_FROM_EMAIL = os.getenv("SMTP_FROM", "ReadLink <readlink@localhost>")
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
DEMO_ENABLED = os.getenv("READLINK_DEMO", "1") == "1"
OCR_LANGUAGES = os.getenv("OCR_LANGUAGES", "hye+eng+rus")
TESSERACT_CMD = os.getenv("TESSERACT_CMD", "tesseract")
LIBRARY_CONTACT_EMAIL = os.getenv("LIBRARY_CONTACT_EMAIL", "")

CONTACT_EMAIL = os.getenv("READLINK_CONTACT_EMAIL", "").strip()
CONTACT_PHONE = os.getenv("READLINK_CONTACT_PHONE", "").strip()
CONTACT_ADDRESS = os.getenv("READLINK_CONTACT_ADDRESS", "").strip()
CONTACT_MAP_LATITUDE = os.getenv("READLINK_CONTACT_MAP_LATITUDE", "")
CONTACT_MAP_LONGITUDE = os.getenv("READLINK_CONTACT_MAP_LONGITUDE", "")
CONTACT_SOCIAL_LINKS = [
    (name, icon, url if urlsplit(url).scheme == "https" else "")
    for name, icon, url in (
        ("Facebook", "facebook", os.getenv("READLINK_FACEBOOK_URL", "").strip()),
        ("Instagram", "instagram", os.getenv("READLINK_INSTAGRAM_URL", "").strip()),
        ("Telegram", "telegram", os.getenv("READLINK_TELEGRAM_URL", "").strip()),
    )
]
