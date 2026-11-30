from django.urls import path

from . import hr_views, views

app_name = "accounts"

urlpatterns = [
    path("login/", views.EmployeeLoginView.as_view(), name="login"),
    path("logout/", views.EmployeeLogoutView.as_view(), name="logout"),
    path("password/", views.OwnPasswordChangeView.as_view(), name="password_change"),
    path("profile/", views.profile, name="profile"),
    path("employees/", views.employee_list, name="employee_list"),
    path("employees/new/", views.employee_create, name="employee_create"),
    path("employees/<int:pk>/", views.employee_detail, name="employee_detail"),
    path("employees/<int:pk>/edit/", views.employee_update, name="employee_update"),
    path("employees/<int:pk>/status/", views.employee_set_active, name="employee_set_active"),
    path("employees/<int:pk>/reset-password/", views.employee_reset_password, name="employee_reset_password"),
    # HR records (Phase 2)
    path("directory/", hr_views.directory, name="directory"),
    path("hr/employees/", hr_views.hr_employee_list, name="hr_employee_list"),
    path("hr/employees/new/", hr_views.hr_employee_create, name="hr_employee_create"),
    path("hr/employees/<int:pk>/", hr_views.hr_employee_detail, name="hr_employee_detail"),
    path("hr/employees/<int:pk>/edit/", hr_views.hr_employee_update, name="hr_employee_update"),
    path("hr/employees/<int:pk>/status/", hr_views.hr_employee_status, name="hr_employee_status"),
    path("hr/departments/", hr_views.department_list, name="department_list"),
    path("hr/departments/new/", hr_views.department_create, name="department_create"),
    path("hr/departments/<int:pk>/edit/", hr_views.department_update, name="department_update"),
    path("hr/departments/<int:pk>/status/", hr_views.department_set_active, name="department_set_active"),
    path("hr/designations/", hr_views.designation_list, name="designation_list"),
    path("hr/designations/new/", hr_views.designation_create, name="designation_create"),
    path("hr/designations/<int:pk>/edit/", hr_views.designation_update, name="designation_update"),
    path("hr/designations/<int:pk>/status/", hr_views.designation_set_active, name="designation_set_active"),
    path("roles/", hr_views.role_list, name="role_list"),
    path("permissions/", hr_views.permission_list, name="permission_list"),
]
