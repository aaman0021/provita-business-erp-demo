"""API tokens die with the access they represent (SEC-18): when an account is deactivated or its
password changes (own change or admin reset), its API token is deleted. A deactivated account's token
is also refused by DRF itself; deleting it means it cannot come back to life on reactivation."""

from django.contrib.auth import get_user_model
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from rest_framework.authtoken.models import Token

User = get_user_model()


@receiver(pre_save, sender=User, dispatch_uid="api_remember_access_state")
def remember_access_state(sender, instance, **kwargs):
    if instance.pk:
        old = sender.objects.filter(pk=instance.pk).values("password", "is_active").first()
        instance._api_previous_access = old


@receiver(post_save, sender=User, dispatch_uid="api_revoke_tokens")
def revoke_tokens(sender, instance, created, **kwargs):
    old = getattr(instance, "_api_previous_access", None)
    if created or not old:
        return
    if (old["is_active"] and not instance.is_active) or old["password"] != instance.password:
        Token.objects.filter(user=instance).delete()
