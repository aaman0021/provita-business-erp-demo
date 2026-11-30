from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.dispatch import receiver

from apps.audit.models import Action
from apps.audit.services import log_activity


@receiver(user_logged_in)
def on_login(sender, request, user, **kwargs):
    log_activity(actor=user, action=Action.LOGIN, entity=user, request=request)


@receiver(user_logged_out)
def on_logout(sender, request, user, **kwargs):
    if user is not None:
        log_activity(actor=user, action=Action.LOGOUT, entity=user, request=request)
