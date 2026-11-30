"""Sorting helper for list pages. Only columns in an allow-list can be sorted (SEC-10)."""


def apply_sort(request, queryset, allowed: dict[str, str], default: str):
    """Order `queryset` by ?sort=<key> or ?sort=-<key>; unknown keys fall back to `default`.

    `allowed` maps the public key used in the URL to the model field (or lookup) to order by.
    Returns (queryset, active_sort_key).
    """
    key = request.GET.get("sort") or default
    descending = key.startswith("-")
    name = key[1:] if descending else key  # strip ONE leading "-" only ("--name" is invalid)
    if name not in allowed:
        key, descending, name = default, default.startswith("-"), default.lstrip("-")
    prefix = "-" if descending else ""
    return queryset.order_by(f"{prefix}{allowed[name]}", "pk"), key
