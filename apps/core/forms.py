"""Form helpers shared by every module (kernel level: no business-app imports)."""

from django import forms


class BootstrapFormMixin:
    """Adds Bootstrap CSS classes to every widget and marks invalid inputs (NFR-USE-02)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            css = "form-select" if isinstance(widget, forms.Select) else "form-control"
            if isinstance(widget, forms.CheckboxInput):
                css = "form-check-input"
            widget.attrs.setdefault("class", css)

    def full_clean(self):
        super().full_clean()
        for name in self.errors:
            if name in self.fields:
                widget = self.fields[name].widget
                widget.attrs["class"] = (widget.attrs.get("class", "") + " is-invalid").strip()


class ReasonForm(BootstrapFormMixin, forms.Form):
    """A required reason, used by reject / cancel / close actions in every workflow."""

    reason = forms.CharField(max_length=500, widget=forms.Textarea(attrs={"rows": 2}))
