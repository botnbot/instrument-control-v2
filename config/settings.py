from pathlib import Path
from django.core.exceptions import ImproperlyConfigured
import os
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / '.env')

DEBUG = os.environ.get('DEBUG', 'False').lower() in ('1', 'true', 'yes', 'on')

SECRET_KEY = os.environ.get('SECRET_KEY')
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = 'dev-only-insecure-key'
    else:
        raise ImproperlyConfigured('SECRET_KEY environment variable is required in production')

    # Переменные для синхронизации с TimeControl #
TIMECONTROL_URL = os.environ.get('TIMECONTROL_URL', 'http://127.0.0.1:5053/api')
TIMECONTROL_USER = os.environ.get('TIMECONTROL_USER', '')
TIMECONTROL_PASSWORD = os.environ.get('TIMECONTROL_PASSWORD', '')

RFID_CARD_LENGTH = int(os.environ.get('RFID_CARD_LENGTH', 10))

# ALLOWED_HOSTS = os.environ.get(
#     'ALLOWED_HOSTS',
#     'localhost,127.0.0.1'
# ).split(',')
ALLOWED_HOSTS = ['*']


CSRF_TRUSTED_ORIGINS = [
    'http://192.168.88.6',
    'http://127.0.0.1:8000',
    'http://localhost:8000',
    'http://192.168.10.6:8000',
    'http://192.168.88.6:8000',
    'http://127.0.0.1:8001',
    'http://localhost:8001',
    'http://192.168.10.6:8001',
    'http://192.168.88.6:8001',
]

# Чтобы Django доверял заголовкам от Nginx
USE_X_FORWARDED_HOST = True

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",

    'core.apps.CoreConfig',
    'user',
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / 'templates'],  # папка для общих шаблонов
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Database
DATABASES = {
    "default": {
        "ENGINE": os.environ.get("DB_ENGINE", "django.db.backends.postgresql"),
        "NAME": os.environ.get("DB_NAME", "instrument_db"),
        "USER": os.environ.get("DB_USER", "postgres"),
        "PASSWORD": os.environ.get("DB_PASSWORD", ""),
        "HOST": os.environ.get("DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("DB_PORT", "5433")
    }
}

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Internationalization
LANGUAGE_CODE = "ru-ru"          # Русский язык
TIME_ZONE = "Europe/Moscow"     # Московское время
USE_I18N = True
USE_TZ = True

# Static files (CSS, JavaScript, Images)
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']  # Папка для CSS/JS (Bootstrap)
STATIC_ROOT = BASE_DIR / 'staticfiles'

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

AUTH_USER_MODEL = 'user.User'

AUTHENTICATION_BACKENDS = [
    'user.backends.RFIDBackend',
    'django.contrib.auth.backends.ModelBackend',
]

LOGIN_URL = '/login/'
LOGIN_REDIRECT_URL = 'core:instrument_list'
LOGOUT_REDIRECT_URL = 'core:instrument_list'

# FORCE_SCRIPT_NAME = '/instruments'

# Email
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# Папка для хранения резервных копий
BACKUP_ROOT = BASE_DIR / 'backups'
if not os.path.exists(BACKUP_ROOT):
    os.makedirs(BACKUP_ROOT)
