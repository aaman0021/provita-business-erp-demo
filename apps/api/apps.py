from django.apps import AppConfig


class ApiConfig(AppConfig):
    name = "apps.api"
    label = "api"
    verbose_name = "REST API"

    def ready(self):
        from . import signals  # noqa: F401  (revoke tokens on deactivation / password change)
