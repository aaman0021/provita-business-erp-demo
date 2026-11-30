from django import forms

from apps.core.forms import BootstrapFormMixin

from .models import Supplier


class SupplierForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ["code", "name", "contact_person", "phone", "email", "address", "notes"]
        widgets = {
            "address": forms.Textarea(attrs={"rows": 2}),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }

    def clean_code(self):
        return (self.cleaned_data.get("code") or "").strip().upper()

    def clean_email(self):
        return (self.cleaned_data.get("email") or "").strip().lower()


class SupplierFilterForm(forms.Form):
    q = forms.CharField(required=False, max_length=100)
    status = forms.ChoiceField(
        required=False, choices=[("", "All statuses"), ("active", "Active"), ("inactive", "Inactive")]
    )
