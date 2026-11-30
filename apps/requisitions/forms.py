from django import forms
from django.utils import timezone

from apps.catalog.models import MAX_QUANTITY, Product
from apps.core.forms import BootstrapFormMixin

from .models import SRStatus, StoreRequisition


class SRHeaderForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = StoreRequisition
        fields = ["department", "purpose", "required_date"]
        widgets = {
            "required_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "purpose": forms.TextInput(attrs={"placeholder": "e.g. Production batch B-120, workshop repair"}),
        }
        labels = {"required_date": "Needed by"}

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk and user is not None:
            self.initial.setdefault("department", user.department.name if user.department else "")

    def clean_required_date(self):
        value = self.cleaned_data.get("required_date")
        if value and value < timezone.localdate() and not self.instance.pk:
            raise forms.ValidationError("The date needed cannot be in the past.")
        return value


class ItemChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.sku} – {obj.name} (in store: {obj.quantity_on_hand} {obj.unit})"


class SRLineForm(BootstrapFormMixin, forms.Form):
    product = ItemChoice(queryset=Product.objects.none(), empty_label="— Item —")
    quantity = forms.IntegerField(min_value=1, max_value=MAX_QUANTITY)
    remarks = forms.CharField(required=False, max_length=200)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.filter(is_active=True).order_by("sku")
        self.fields["quantity"].widget.attrs.update({"min": "1"})


class BaseSRLineFormSet(forms.BaseFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        seen = set()
        for form in self.forms:
            if not form.cleaned_data or form.cleaned_data.get("DELETE"):
                continue
            product = form.cleaned_data.get("product")
            if product in seen:
                form.add_error("product", "This item is already on the requisition.")
            seen.add(product)

    def line_data(self) -> list[dict]:
        return [
            {
                "product": f.cleaned_data["product"],
                "quantity": f.cleaned_data["quantity"],
                "remarks": f.cleaned_data.get("remarks", ""),
            }
            for f in self.forms
            if f.cleaned_data and not f.cleaned_data.get("DELETE")
        ]


SRLineFormSet = forms.formset_factory(
    SRLineForm, formset=BaseSRLineFormSet, extra=0, min_num=1, validate_min=True, can_delete=True
)


class IssueForm(BootstrapFormMixin, forms.Form):
    issued_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    remarks = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, sr=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.sr = sr
        self.initial.setdefault("issued_date", timezone.localdate())
        self.line_fields = []
        for line in sr.lines.select_related("product"):
            suggested = max(0, min(line.outstanding, line.product.quantity_on_hand))
            name = f"qty_{line.pk}"
            self.fields[name] = forms.IntegerField(
                min_value=0,
                max_value=line.outstanding,
                initial=suggested,
                required=False,
                widget=forms.NumberInput(attrs={"class": "form-control", "min": 0, "max": line.outstanding}),
            )
            self.line_fields.append((line, name))

    def clean_issued_date(self):
        value = self.cleaned_data["issued_date"]
        if value > timezone.localdate():
            raise forms.ValidationError("The issue date cannot be in the future.")
        return value

    def quantities(self) -> dict[int, int]:
        return {line.pk: (self.cleaned_data.get(name) or 0) for line, name in self.line_fields}


class SRFilterForm(forms.Form):
    q = forms.CharField(required=False, max_length=100)
    status = forms.ChoiceField(required=False, choices=[("", "All statuses"), *SRStatus.choices])
    mine = forms.BooleanField(required=False)
