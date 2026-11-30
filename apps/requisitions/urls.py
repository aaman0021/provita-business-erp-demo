from django.urls import path

from . import views

app_name = "requisitions"

urlpatterns = [
    path("", views.sr_list, name="sr_list"),
    path("approvals/", views.sr_approvals, name="sr_approvals"),
    path("to-issue/", views.sr_to_issue, name="sr_to_issue"),
    path("new/", views.sr_create, name="sr_create"),
    path("<int:pk>/", views.sr_detail, name="sr_detail"),
    path("<int:pk>/edit/", views.sr_update, name="sr_update"),
    path("<int:pk>/delete/", views.sr_delete, name="sr_delete"),
    path("<int:pk>/submit/", views.sr_submit, name="sr_submit"),
    path("<int:pk>/approve/", views.sr_approve, name="sr_approve"),
    path("<int:pk>/reject/", views.sr_reject, name="sr_reject"),
    path("<int:pk>/revise/", views.sr_revise, name="sr_revise"),
    path("<int:pk>/cancel/", views.sr_cancel, name="sr_cancel"),
    path("<int:pk>/close/", views.sr_close, name="sr_close"),
    path("<int:pk>/issue/", views.issue_create, name="issue_create"),
    path("issues/", views.issue_list, name="issue_list"),
    path("issues/<int:pk>/", views.issue_detail, name="issue_detail"),
]
