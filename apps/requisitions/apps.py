from django.apps import AppConfig


class RequisitionsConfig(AppConfig):
    name = "apps.requisitions"
    label = "requisitions"
    verbose_name = "Store requisitions"

    def ready(self):
        from . import overview  # noqa: F401  (registers overview sections and sidebar badges)
