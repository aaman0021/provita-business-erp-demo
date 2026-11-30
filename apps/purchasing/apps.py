from django.apps import AppConfig


class PurchasingConfig(AppConfig):
    name = "apps.purchasing"
    label = "purchasing"
    verbose_name = "Procurement"

    def ready(self):
        from . import overview  # noqa: F401  (registers overview sections and sidebar badges)
