from django.urls import path

from . import views


urlpatterns = [
    path('', views.dashboard),
    path('reports/monthly/export/', views.export_monthly_report),

    path('subjects/', views.subjects_page),
    path('add-subject/', views.add_subject),
    path('edit-subject/<uuid:subject_id>/', views.edit_subject),
    path('delete-subject/<uuid:subject_id>/', views.delete_subject),

    path('groups/', views.groups_page),
    path('groups/<uuid:group_id>/', views.group_detail),
    path('groups/<uuid:group_id>/add-students/', views.add_students_to_group),
    path('groups/<uuid:group_id>/attendance/', views.group_attendance),
    path('groups/<uuid:group_id>/journal/', views.group_journal),
    path('groups/<uuid:group_id>/remove-student/<uuid:student_id>/', views.remove_student_from_group),
    path('groups/<uuid:group_id>/absence-contact/<uuid:student_id>/', views.add_absence_contact),
    path('add-group/', views.add_group),
    path('edit-group/<uuid:group_id>/', views.edit_group),
    path('delete-group/<uuid:group_id>/', views.delete_group),

    path('payments/', views.payments_page),
    path('payments/export/', views.export_payments),
    path('add-payment/', views.add_payment),
    path('edit-payment/<uuid:payment_id>/', views.edit_payment),
    path('delete-payment/<uuid:payment_id>/', views.delete_payment),

    path('expenses/', views.expenses_page),
    path('expenses/<uuid:expense_id>/', views.expense_detail),
    path('add-expense/', views.add_expense),
    path('edit-expense/<uuid:expense_id>/', views.edit_expense),
    path('delete-expense/<uuid:expense_id>/', views.delete_expense),
    
    path('students/', views.students_page),
    path('students/debtors/export/', views.export_debtors),
    path('students/<uuid:student_id>/', views.student_detail),
    path('edit-enrollment/<uuid:enrollment_id>/', views.edit_enrollment),
    path('add-student/', views.add_student),
    path('edit-student/<uuid:student_id>/', views.edit_student),
    path('delete-student/<uuid:student_id>/', views.delete_student),

    path('salaries/', views.salaries_page),
    path('salaries/<uuid:teacher_id>/rate/', views.set_salary_rate),
    path('salaries/<uuid:teacher_id>/pay/', views.pay_salary),

    path('history/', views.history_page),

    path('employees/', views.employees_page),
    path('employees/<uuid:employee_id>/', views.employee_detail),
    path('add-employee/', views.add_employee),
    path('edit-employee/<uuid:employee_id>/', views.edit_employee),
    path('delete-employee/<uuid:employee_id>/', views.delete_employee),

]
