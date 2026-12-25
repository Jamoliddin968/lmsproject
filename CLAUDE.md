# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

eSchool: a server-rendered Django 6.1 admin system for a learning centre (students, groups, payments, expenses, attendance, staff). UI text, messages, docstrings and code comments are in Uzbek (Latin); keep new ones in Uzbek too.

## Commands

The virtualenv is `.venv` (Python 3.12, Windows). Run from the project root:

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe manage.py runserver
.venv\Scripts\python.exe manage.py check
.venv\Scripts\python.exe manage.py makemigrations
.venv\Scripts\python.exe manage.py migrate
.venv\Scripts\python.exe manage.py createsuperuser   # login is the phone number
```

Tests are in `app_main/tests.py` and `app_users/tests.py`; no linter is configured.

```powershell
.venv\Scripts\python.exe manage.py test
.venv\Scripts\python.exe manage.py test app_main.tests.SalaryTests.test_rate_change_and_payment
```

`db.sqlite3` is the working database and is not tracked by git (nor are its backups or `media/`), so changes to it cannot be reverted; before data-changing migrations it has been copied to `db.sqlite3.backup-<date>`.

## Configuration

Settings are read from `.env` with `environs`; `SECRET_KEY`, `DEBUG` and `ALLOWED_HOSTS` are required. `DEBUG` also selects the database: SQLite when true, MySQL (`DB_*` variables) when false. Django 6.1 needs MySQL 8.4 or later.

With `DEBUG=False` the site is HTTPS-only (redirect, secure cookies, HSTS). Optional variables: `BEHIND_PROXY` (trust `X-Forwarded-Proto` / `X-Forwarded-For`; only behind a proxy that sets them), `CSRF_TRUSTED_ORIGINS`, `SECURE_HSTS_SECONDS`, `SECURE_SSL_REDIRECT`. Django does not serve static or media files in that mode; the web server must.

## Architecture

- `PROJECT/`: settings and root URLs.
- `app_users/`: custom `User` (`AUTH_USER_MODEL`, UUID pk, `phone_number` as username), login/logout.
- `app_main/`: everything else. All pages are function views in `views.py`; shared calculations are in `utils.py`, Excel helpers in `excel.py`.
- `templates/`: all templates, at project level. Styling is Tailwind via CDN, with no build step.

URLs have no names: views and templates use hard-coded paths (`redirect("/groups/")`), so changing a route means searching for its path everywhere.

### Roles and access (`app_main/permissions.py`)

Superadmin, admin and teacher. Every view needs either `@admin_required` or `@login_required(login_url=LOGIN_URL)`. Views open to teachers must fetch groups through `visible_groups(request.user)`, which limits teachers to their own groups (others give 404). Templates get `is_admin` and `is_superadmin` from a context processor. Only a superadmin can manage superadmins or grant that role; `EmployeeForm.save()` keeps `is_staff` / `is_superuser` in sync with `role`.

### Payments and debts

- Payments are never deleted, only marked `is_cancelled`. `Payment.objects` returns active payments only; use `Payment.all_objects` when cancelled ones matter (history, signals).
- A payment's `year` / `month` is the period being paid for; `paid_at` is the day the money arrived and `created` when it was entered. `month` is a string, `"1"` to `"12"` (`MonthChoices`). Expenses have no period and are reported by their own `paid_at`, the day the money was spent (`PaidAtMixin` validates both forms).
- Several partial payments per month are allowed. `PaymentForm.clean()` checks that the student belongs to the group and that the monthly total does not exceed `group.price`.
- Debt is computed per (student, group) membership by `get_membership_debts()`; overpayment in one membership never offsets another. Reuse it rather than recalculating. Months never carry over into each other: unpaid earlier months come from `get_old_debts()` and are shown separately as "Eski qarz".

- Net profit is cash-based: everything received in the month (`Payment.paid_at`) minus everything spent in it (`Expense.paid_at`); both are user-entered dates. Always take it from `get_month_cash()` (dashboard and Excel report), not from the period-based totals.

### Monthly history

Anything calculated for a given month must use history, not current values:

- `Enrollment` holds the periods a student studied in a group; `Student.groups` is only the current membership. An `m2m_changed` signal keeps them in step, so change membership through the M2M. A month with at least one enrolled day is charged in full. Rows with `is_estimated=True` were backfilled by migration 0012 with approximate join dates.
- `GroupTerm` holds a group's price and teacher from a given month, written by a `post_save` signal on `Group`. `Group.price` / `Group.teacher` are the latest values and may only take effect next month: use `get_group_price()`, `get_group_terms()` or `get_membership_prices()`.
- `SalaryRate` holds a teacher's percent or fixed salary from a given month. `get_salary_rows()` takes the percent of active payments for that month in the groups the teacher had then. Paying a salary creates an `Expense` with `category="salary"`, `user` and `salary_year` / `salary_month`; no other salary record exists. Salaries are entered only on `/salaries/`: `ExpenseForm` offers neither that category nor an employee.

### Change log

`app_main/audit.py` writes `ChangeLog` rows through signals for the models in `AUDITED_MODELS`; `AuditMiddleware` supplies the user. `queryset.update()` and `bulk_create()` bypass it. A new audited model also needs an entry in `ChangeLog.Types`.

### Login lockout

`app_users/lockout.py` is the authentication backend, so it covers both `/users/login/` and `/admin/login/`: 5 failures per phone and IP, or 20 per IP, lock for 15 minutes.

### Preserving history on delete

`pre_delete` signals in `app_main/signals.py` copy names into `Payment._student`, `Payment._group` and `Expense._user` before the foreign key becomes NULL. Display these through `get_student`, `get_group` and `get_user`. `Group.subject` and `Group.teacher` are `PROTECT`, so deleting one still in use raises `ProtectedError`.

### Attendance

One `Lesson` per group per day (unique constraint), with one `Attendance` per student. Saving the same day again updates it; future dates are rejected. Deleting a group or student cascades to its attendance. The dashboard's "3 in a row" list is recalculated on every load by `get_consecutive_absentees()`; an `AbsenceContact` marks a student as contacted only until they miss a later lesson (`last_absence`).

### Conventions

- Forms extend `BaseForm`, which applies the Tailwind input classes. Most add/edit/delete views share `create.html`, `edit.html` and `delete.html`; `delete.html` also serves other confirmations via `question`, `note` and `confirm_text`.
- Primary keys default to `uuid4`, so unsaved instances already have a `pk`. Use `instance._state.adding` to detect new objects.
- Lists use `paginate_queryset()` with `components/_pagination.html`, which expects `page_obj` and `page_range`.
- Post-action `?next=` redirects must go through `get_next_url()`, which blocks external URLs.
- The payments page and its Excel export share `filter_payments()`, so add new filters there.
