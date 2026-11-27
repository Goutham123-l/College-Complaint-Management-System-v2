-- SQLite version of the schema (used when DB_ENGINE=sqlite). Created by: python app.py init-db
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS departments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  description TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'student' CHECK (role IN ('student','handler','admin')),
  user_type TEXT,
  roll_no TEXT UNIQUE,
  phone TEXT,
  branch TEXT,
  year_of_study TEXT,
  department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS complaints (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT UNIQUE,
  student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  is_anonymous INTEGER NOT NULL DEFAULT 0,
  category TEXT NOT NULL,
  priority TEXT NOT NULL DEFAULT 'Medium' CHECK (priority IN ('Low','Medium','High')),
  title TEXT NOT NULL,
  description TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'Pending' CHECK (status IN ('Pending','In Progress','Resolved','Rejected')),
  department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
  handler_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  concerned_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  place TEXT,
  attachment TEXT,
  attachment_name TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS complaint_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  complaint_id INTEGER NOT NULL REFERENCES complaints(id) ON DELETE CASCADE,
  status TEXT NOT NULL,
  note TEXT,
  changed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  changed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS comments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  complaint_id INTEGER NOT NULL REFERENCES complaints(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  body TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  complaint_id INTEGER NOT NULL UNIQUE REFERENCES complaints(id) ON DELETE CASCADE,
  rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
  comment TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS password_resets (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash TEXT NOT NULL UNIQUE,
  expires_at TEXT NOT NULL,
  used INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS complaint_shares (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  complaint_id INTEGER NOT NULL REFERENCES complaints(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  shared_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  message TEXT,
  created_at TEXT NOT NULL,
  UNIQUE (complaint_id, user_id)
);

CREATE TABLE IF NOT EXISTS activity_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  action TEXT NOT NULL,
  created_at TEXT NOT NULL
);

INSERT OR IGNORE INTO departments (name, description, created_at) VALUES
  ('Academic Office', 'Timetables, exams, attendance and faculty issues', datetime('now','localtime')),
  ('Hostel Administration', 'Rooms, water, electricity and mess in hostels', datetime('now','localtime')),
  ('Transport Office', 'College buses and routes', datetime('now','localtime')),
  ('Canteen Committee', 'Food quality, hygiene and pricing', datetime('now','localtime')),
  ('Maintenance', 'Classrooms, furniture, fans, lights and buildings', datetime('now','localtime')),
  ('Library', 'Books, reading rooms and digital library', datetime('now','localtime')),
  ('IT Services', 'Wi-Fi, lab computers and college portals', datetime('now','localtime')),
  ('Anti-Ragging Cell', 'Ragging and harassment complaints (confidential)', datetime('now','localtime')),
  ('General Administration', 'Anything that does not fit another department', datetime('now','localtime'));
