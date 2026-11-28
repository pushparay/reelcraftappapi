from django.apps import AppConfig


def _sqlite_pragmas(sender, connection, **kwargs):
    """WAL lets the API read while the worker writes (single-host SQLite deployments)."""
    if connection.vendor == "sqlite":
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")


class ApiConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "api"

    def ready(self):
        from django.db.backends.signals import connection_created

        connection_created.connect(_sqlite_pragmas)

        # Load and validate the platform formats config once at startup: a broken config
        # should stop the process immediately instead of failing the first request.
        from api.services.v1.platforms.formats_service import FormatsService

        FormatsService.load()
