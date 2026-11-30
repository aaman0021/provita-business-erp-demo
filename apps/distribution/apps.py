from django.apps import AppConfig


class DistributionConfig(AppConfig):
    name = "apps.distribution"
    label = "distribution"
    verbose_name = "Distribution"

    def ready(self):
        # Trips book vehicles and crew: make the transport schedule see them (no double booking).
        from apps.transport.services import register_busy_check

        from .services import trip_conflicts

        register_busy_check(trip_conflicts)
