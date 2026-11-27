# College Complaint Management System (v2: complete)

A web portal where students, teachers and non-teaching staff raise complaints, complaint handlers resolve them, and admins manage everything.
**Stack:** Python Flask (backend), MySQL (database), HTML + CSS + plain JavaScript (frontend).

---

## 1. Run it (Windows, MySQL)

Open PowerShell in this folder.

```powershell
pip install -r requirements.txt

# your MySQL login
$env:DB_USER="root"
$env:DB_PASSWORD="yourMySQLpassword"

python app.py init-db        # creates the college_cms database + tables + departments
python app.py seed-demo      # optional: demo accounts and sample complaints
python app.py                # start the server
```

Open **http://127.0.0.1:5000**

> The new database is called `college_cms`, so it will not clash with the old `complaints_db` from v1.
> You can also create it manually with `mysql -u root -p < schema.sql`.

### No MySQL installed? Quick demo with SQLite

```powershell
$env:DB_ENGINE="sqlite"
python app.py init-db
python app.py seed-demo
python app.py
```

SQLite saves everything in a `cms.db` file in this folder. Use the same `$env:DB_ENGINE="sqlite"` line each time you open a new PowerShell window.

### Demo accounts (after `seed-demo`)

| Role | Email | Password |
|---|---|---|
| Admin | admin@college.edu | admin123 |
| Complaint handler (Hostel) | warden@college.edu | handler123 |
| Complaint handler (Maintenance) | maintenance@college.edu | handler123 |
| Complaint handler (IT) | it@college.edu | handler123 |
| Student | student@college.edu | student123 |
| Teacher | teacher@college.edu | teacher123 |

Already ran v2 before? Run `python app.py init-db` once more: it adds the new `user_type` column without losing data.

Create your own admin any time: `python app.py create-admin "Your Name" you@college.edu yourpassword`

---

## 2. Email notifications (optional)

Without settings, emails are **printed in the terminal** (so you can show them in a demo), and the
"Forgot password" page shows the reset link on screen. To send real emails with Gmail:

```powershell
$env:SMTP_HOST="smtp.gmail.com"
$env:SMTP_PORT="587"
$env:SMTP_USER="yourgmail@gmail.com"
$env:SMTP_PASS="your 16-letter Gmail app password"
```

(Create an *App password* in your Google account → Security → 2-Step Verification → App passwords.)

---

## 3. Features: checklist against the project list

### Must have: all done
| # | Feature | Where |
|---|---|---|
| 2 | User registration | Register page: choose **Student, Teacher or Non-teaching staff** (roll no or employee ID). Handler and admin accounts are created by the admin. |
| 3 | Login and logout | Sign in / Sign out, server-side sessions, hashed passwords |
| 4 | Role-based access (Student, Admin, Complaint Handler) | Every API checks the role; each role gets its own menu. Students, teachers and staff share the *complainant* role (`role = 'student'` in the database, with `user_type` saying which) |
| 5 | Student profile management | Profile page: name, phone, branch, year |
| 6 | Submit new complaint | New complaint page |
| 7 | Complaint category selection | 9 categories |
| 8 | Complaint description | Subject + description |
| 9 | Complaint ID generation | Format `CMP-2026-0001` |
| 10 | View submitted complaints | My complaints |
| 11 | Track complaint status | Status timeline + public **Track by ID** page (no personal data shown) |
| 12 | Admin dashboard | Dashboard with counts and charts |
| 13 | View all complaints | All complaints page |
| 14 | Assign to staff / departments | Assign box on the complaint page |
| 15 | Status: Pending, In Progress, Resolved, Rejected | Update status box (a reason is required to reject) |
| 16 | Complaint management (edit / delete / review) | Admin: Edit / review and Delete buttons |
| 17 | Password reset | Forgot password → emailed link, valid 30 minutes, one use only |

### Should have: all done
| # | Feature | Where |
|---|---|---|
| 20 | File / image attachment | PNG, JPG, GIF, WEBP or PDF, max 5 MB; only people with access can open it |
| 21 | Priority (Low, Medium, High) | Chosen by the student, editable by admin |
| 22 | Department management | Admin → Departments (add, edit, delete) |
| 23 | Search complaints | Search by ID, subject, description, student name, roll no |
| 24 | Filter by status / category | Plus priority and department filters |
| 25 | Comments / responses | Conversation thread on each complaint |
| 26 | Student feedback after resolution | 1–5 star rating + comment once Resolved |
| 27 | Email notifications | On submit, assignment, status change, reply, new staff account, password reset |
| 28 | Complaint history | Full history with who did what and when |
| 29 | Handler dashboard | Handlers see complaints assigned to them or their department |
| 30 | Date and time tracking | Submitted, last updated, resolved times |
| 31 | Admin analytics | Totals per status, by category, department, priority; average resolution time |
| 32 | Change password | Profile page |
| 33 | Anonymous submission | Handlers and admins see "Anonymous user" instead of the name and ID |
| + | Send a complaint to a teacher / staff | Admin → complaint → **Send to a teacher or staff** with a message. They get an email, see it marked *Sent to you by admin*, can view, track and reply, but can't change the status. Admin can remove access. |
| + | Person concerned and place | New complaint asks *who it is about* (teacher, warden or handler, based on the category) and the place (room, block, bus). Naming a warden or handler sends it straight to them; naming a teacher can also send it to that teacher. Harassment or Ragging has no name picker (confidential). |

### Optional extras included
| # | Feature | Notes |
|---|---|---|
| 39 | Download reports (Excel) | **Export to Excel (CSV)** on All complaints, respects your filters |
| 40 | Analytics graphs | Bar charts on the admin dashboard |
| 42 | Dark mode | Moon button in the header (remembers your choice) |
| 43 | FAQ section | FAQ page |
| 45 | Automatic assignment | Each category is routed to its department automatically |
| 46 | Escalation (basic) | Open complaints are flagged **Overdue** after 24 h (High) or 3 days (others) |
| 47 | User activity logs | Admin → Activity log |
| 50 | Rating system | Covered by the feedback stars |

Not done (optional, need paid services or a lot of extra work): live chat, SMS, push notifications,
multi-language, AI categorisation, 2FA, social login.

---

## 4. Project structure

```
app.py               Flask backend: all APIs, roles, email, CLI commands
schema.sql           MySQL tables (9 tables) + default departments
schema_sqlite.sql    Same tables for SQLite
requirements.txt
static/index.html    Page shell
static/style.css     Styles (light + dark theme, mobile friendly)
static/app.js        Front end: all screens, talks to the API with fetch()
uploads/             Attachments are saved here (created automatically)
```

### Database tables
`users` (students, handlers, admins) · `departments` · `complaints` · `complaint_history` ·
`comments` · `feedback` · `complaint_shares` · `password_resets` · `activity_log`

### Main API endpoints
| Method | URL | Who |
|---|---|---|
| POST | /api/register, /api/login, /api/logout | anyone |
| GET/PUT | /api/me · POST /api/me/password | signed in |
| POST | /api/forgot, /api/reset | anyone |
| GET/POST | /api/complaints | GET: everyone sees their own scope · POST: student |
| GET/PUT/DELETE | /api/complaints/&lt;id&gt; | GET: with access · PUT/DELETE: admin |
| POST | /api/complaints/&lt;id&gt;/status | admin, handler |
| POST | /api/complaints/&lt;id&gt;/assign | admin |
| POST | /api/complaints/&lt;id&gt;/comments | anyone with access |
| POST | /api/complaints/&lt;id&gt;/feedback | the student, after Resolved |
| GET | /api/track/&lt;id&gt; | public (status only) |
| GET | /api/stats, /api/export.csv, /api/activity | stats: all roles (own scope) · others: admin |
| CRUD | /api/departments, /api/users | admin |

---

## 5. Security notes (good to mention in the viva)
- Passwords are hashed (Werkzeug scrypt), never stored as plain text.
- All SQL uses parameterised queries, which prevents SQL injection.
- Every API checks the role and whether the user may see that complaint. Students can't open other students' complaints.
- Uploads: type and size checked, saved under random names.
- Reset tokens are random, stored only as a SHA-256 hash, expire in 30 minutes and work once.
- **Before going live:** set `SECRET_KEY` to a long random value and `APP_DEBUG=0`
  (debug mode also shows the reset link on screen when email isn't set up).

---

## 6. Upload to GitHub

First create an empty repository on github.com (no README), then run these in this folder:

```powershell
git init
git add .
git commit -m "College Complaint Management System v2"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/college-complaint-portal.git
git push -u origin main
```

After later changes:

```powershell
git add .
git commit -m "Describe what you changed"
git push
```

`.gitignore` keeps the local database (`cms.db`), uploaded files and `__pycache__` out of GitHub.
