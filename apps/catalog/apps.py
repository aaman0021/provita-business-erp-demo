from django.apps import AppConfig


class CatalogConfig(AppConfig):
    name = "apps.catalog"
    label = "catalog"
    verbose_name = "Products & categories"

    def ready(self):
        from . import overview  # noqa: F401  (registers overview sections and sidebar badges)
