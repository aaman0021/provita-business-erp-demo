from django.core.paginator import Paginator

PAGE_SIZE = 25
PAGE_SIZES = (10, 25, 50, 100)


def paginate(request, queryset, per_page: int | None = None):
    """Return the requested page. `?per_page=` may choose one of PAGE_SIZES; anything else falls back
    to the default. Invalid or out-of-range page numbers fall back safely."""
    if per_page is None:
        requested = request.GET.get("per_page", "")
        per_page = int(requested) if requested.isdigit() and int(requested) in PAGE_SIZES else PAGE_SIZE
    return Paginator(queryset, per_page).get_page(request.GET.get("page"))
