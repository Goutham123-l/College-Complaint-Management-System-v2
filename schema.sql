-- College Complaint Management System - MySQL schema
-- Run with:  python app.py init-db   (or: mysql -u root -p < schema.sql)

CREATE DATABASE IF NOT EXISTS college_cms CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE college_cms;

CREATE TABLE IF NOT EXISTS departments (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(80) NOT NULL UNIQUE,
  description VARCHAR(255),
  created_at DATETIME NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(100) NOT NULL,
  email VARCHAR(120) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  role ENUM('student','handler','admin') NOT NULL DEFAULT 'student',
  user_type VARCHAR(30) NULL,
  roll_no VARCHAR(30) UNIQUE,
  phone VARCHAR(20),
  branch VARCHAR(60),
  year_of_study VARCHAR(10),
  department_id INT NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at DATETIME NOT NULL,
  FOREIGN KEY (department_id) REFERENCES departments(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS complaints (
  id INT AUTO_INCREMENT PRIMARY KEY,
  code VARCHAR(20) UNIQUE,
  student_id INT NOT NULL,
  is_anonymous TINYINT(1) NOT NULL DEFAULT 0,
  category VARCHAR(40) NOT NULL,
  priority ENUM('Low','Medium','High') NOT NULL DEFAULT 'Medium',
  title VARCHAR(120) NOT NULL,
  description TEXT NOT NULL,
  status ENUM('Pending','In Progress','Resolved','Rejected') NOT NULL DEFAULT 'Pending',
  department_id INT NULL,
  handler_id INT NULL,
  concerned_user_id INT NULL,
  place VARCHAR(120),
  attachment VARCHAR(255),
  attachment_name VARCHAR(255),
  created_at DATETIME NOT NULL,
  updated_at DATETIME NOT NULL,
  resolved_at DATETIME NULL,
  FOREIGN KEY (student_id) REFERENCES users(id) ON DELETE CASCADE,
  FOREIGN KEY (department_id) REFERENCES departments(id) ON DELETE SET NULL,
  FOREIGN KEY (handler_id) REFERENCES users(id) ON DELETE SET NULL,
  FOREIGN KEY (concerned_user_id) REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS complaint_history (
  id INT AUTO_INCREMENT PRIMARY KEY,
  complaint_id INT NOT NULL,
  status VARCHAR(20) NOT NULL,
  note VARCHAR(500),
  changed_by INT NULL,
  changed_at DATETIME NOT NULL,
  FOREIGN KEY (complaint_id) REFERENCES complaints(id) ON DELETE CASCADE,
  FOREIGN KEY (changed_by) REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS comments (
  id INT AUTO_INCREMENT PRIMARY KEY,
  complaint_id INT NOT NULL,
  user_id INT NOT NULL,
  body TEXT NOT NULL,
  created_at DATETIME NOT NULL,
  FOREIGN KEY (complaint_id) REFERENCES complaints(id) ON DELETE CASCADE,
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS feedback (
  id INT AUTO_INCREMENT PRIMARY KEY,
  complaint_id INT NOT NULL UNIQUE,
  rating TINYINT NOT NULL,
  comment VARCHAR(500),
  created_at DATETIME NOT NULL,
  FOREIGN KEY (complaint_id) REFERENCES complaints(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS password_resets (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  token_hash CHAR(64) NOT NULL UNIQUE,
  expires_at DATETIME NOT NULL,
  used TINYINT(1) NOT NULL DEFAULT 0,
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS complaint_shares (
  id INT AUTO_INCREMENT PRIMARY KEY,
  complaint_id INT NOT NULL,
  user_id INT NOT NULL,
  shared_by INT NULL,
  message VARCHAR(500),
  created_at DATETIME NOT NULL,
  UNIQUE KEY one_share (complaint_id, user_id),
  FOREIGN KEY (complaint_id) REFERENCES complaints(id) ON DELETE CASCADE,
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  FOREIGN KEY (shared_by) REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS activity_log (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NULL,
  action VARCHAR(255) NOT NULL,
  created_at DATETIME NOT NULL,
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL
);

INSERT IGNORE INTO departments (name, description, created_at) VALUES
  ('Academic Office', 'Timetables, exams, attendance and faculty issues', NOW()),
  ('Hostel Administration', 'Rooms, water, electricity and mess in hostels', NOW()),
  ('Transport Office', 'College buses and routes', NOW()),
  ('Canteen Committee', 'Food quality, hygiene and pricing', NOW()),
  ('Maintenance', 'Classrooms, furniture, fans, lights and buildings', NOW()),
  ('Library', 'Books, reading rooms and digital library', NOW()),
  ('IT Services', 'Wi-Fi, lab computers and college portals', NOW()),
  ('Anti-Ragging Cell', 'Ragging and harassment complaints (confidential)', NOW()),
  ('General Administration', 'Anything that does not fit another department', NOW());
