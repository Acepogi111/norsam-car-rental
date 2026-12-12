-- NorSam Car Rental: MySQL 8.0+ schema
-- Mirrors the SQLite schema in backend/db.py (same 9 tables, same columns, same rules).
-- Usage:
--   mysql -u root -p -e "CREATE DATABASE norsam CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
--   mysql -u root -p norsam < backend/schema_mysql.sql
--
-- NOTE: backend/app.py currently runs SQLite-style SQL (? placeholders, datetime('now'),
-- BEGIN IMMEDIATE). This file creates the MySQL tables; running the app on MySQL also
-- needs a database adapter that translates those statements.

SET NAMES utf8mb4;

CREATE TABLE IF NOT EXISTS users (
  id            INT UNSIGNED NOT NULL AUTO_INCREMENT,
  full_name     VARCHAR(120) NOT NULL,
  email         VARCHAR(190) NOT NULL,
  phone         VARCHAR(20)  NOT NULL,
  password_hash VARCHAR(255) NOT NULL,
  role          ENUM('customer','admin','driver') NOT NULL,
  created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_users_email (email)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS cars (
  id               INT UNSIGNED NOT NULL AUTO_INCREMENT,
  name             VARCHAR(100) NOT NULL,
  plate_no         VARCHAR(20)  NOT NULL,
  type             ENUM('Van','MPV','Sedan') NOT NULL,
  seats            INT NOT NULL,
  rate_self_drive  INT NOT NULL,
  rate_with_driver INT NOT NULL,
  status           ENUM('available','maintenance') NOT NULL DEFAULT 'available',
  created_at       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_cars_plate (plate_no)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS bookings (
  id              INT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id         INT UNSIGNED NOT NULL,
  car_id          INT UNSIGNED NOT NULL,
  driver_id       INT UNSIGNED NULL,
  start_date      DATE NOT NULL,
  end_date        DATE NOT NULL,
  rental_type     ENUM('self_drive','with_driver') NOT NULL,
  pickup_place    VARCHAR(255) NOT NULL,
  id_doc_path     VARCHAR(255) NULL,
  total_amount    INT NOT NULL,
  deposit_amount  INT NOT NULL,
  status          ENUM('pending','approved','rejected','cancelled','active','completed') NOT NULL DEFAULT 'pending',
  late_alert_sent TINYINT(1) NOT NULL DEFAULT 0,
  created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_bookings_car_dates (car_id, start_date, end_date),
  KEY idx_bookings_user (user_id),
  KEY idx_bookings_driver (driver_id),
  KEY idx_bookings_status (status),
  CONSTRAINT fk_bookings_user   FOREIGN KEY (user_id)   REFERENCES users(id),
  CONSTRAINT fk_bookings_car    FOREIGN KEY (car_id)    REFERENCES cars(id),
  CONSTRAINT fk_bookings_driver FOREIGN KEY (driver_id) REFERENCES users(id),
  CONSTRAINT ck_bookings_dates  CHECK (end_date >= start_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS payments (
  id           INT UNSIGNED NOT NULL AUTO_INCREMENT,
  booking_id   INT UNSIGNED NOT NULL,
  method       ENUM('gcash','bank_transfer','cash') NOT NULL,
  amount       INT NOT NULL,
  reference_no VARCHAR(40)  NULL,
  receipt_path VARCHAR(255) NULL,
  status       ENUM('pending','paid','rejected') NOT NULL DEFAULT 'pending',
  confirmed_by INT UNSIGNED NULL,
  created_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  confirmed_at DATETIME NULL,
  PRIMARY KEY (id),
  KEY idx_payments_booking (booking_id),
  KEY idx_payments_status (status),
  CONSTRAINT fk_payments_booking FOREIGN KEY (booking_id)   REFERENCES bookings(id),
  CONSTRAINT fk_payments_admin   FOREIGN KEY (confirmed_by) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS gps_positions (
  id          INT UNSIGNED NOT NULL AUTO_INCREMENT,
  car_id      INT UNSIGNED NOT NULL,
  latitude    DOUBLE NOT NULL,
  longitude   DOUBLE NOT NULL,
  speed       DOUBLE NOT NULL DEFAULT 0,
  recorded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_gps_car_time (car_id, recorded_at),
  CONSTRAINT fk_gps_car FOREIGN KEY (car_id) REFERENCES cars(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS ratings (
  id         INT UNSIGNED NOT NULL AUTO_INCREMENT,
  booking_id INT UNSIGNED NOT NULL,
  user_id    INT UNSIGNED NOT NULL,
  stars      INT NOT NULL,
  comment    VARCHAR(500) NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_ratings_booking (booking_id),
  CONSTRAINT fk_ratings_booking FOREIGN KEY (booking_id) REFERENCES bookings(id),
  CONSTRAINT fk_ratings_user    FOREIGN KEY (user_id)    REFERENCES users(id),
  CONSTRAINT ck_ratings_stars   CHECK (stars BETWEEN 1 AND 5)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS notifications (
  id         INT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id    INT UNSIGNED NULL,
  booking_id INT UNSIGNED NULL,
  event_type VARCHAR(50) NOT NULL,
  channel    VARCHAR(20) NOT NULL DEFAULT 'sms',
  recipient  VARCHAR(40) NOT NULL,
  message    TEXT NOT NULL,
  status     ENUM('queued','sent','failed') NOT NULL DEFAULT 'queued',
  attempts   INT NOT NULL DEFAULT 0,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  sent_at    DATETIME NULL,
  PRIMARY KEY (id),
  KEY idx_notifications_user (user_id),
  KEY idx_notifications_status (status, created_at),
  CONSTRAINT fk_notifications_user    FOREIGN KEY (user_id)    REFERENCES users(id),
  CONSTRAINT fk_notifications_booking FOREIGN KEY (booking_id) REFERENCES bookings(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS dead_letters (
  id              INT UNSIGNED NOT NULL AUTO_INCREMENT,
  notification_id INT UNSIGNED NULL,
  routing_key     VARCHAR(100) NOT NULL,
  payload         JSON NOT NULL,
  error           TEXT NOT NULL,
  retry_count     INT NOT NULL,
  status          ENUM('dead','replayed') NOT NULL DEFAULT 'dead',
  created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_dead_letters_status (status),
  CONSTRAINT fk_dead_letters_notification FOREIGN KEY (notification_id) REFERENCES notifications(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS audit_logs (
  id         INT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id    INT UNSIGNED NULL,
  action     VARCHAR(50) NOT NULL,
  entity     VARCHAR(50) NOT NULL,
  entity_id  INT UNSIGNED NULL,
  detail     TEXT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_audit_entity (entity, entity_id),
  KEY idx_audit_user (user_id),
  CONSTRAINT fk_audit_user FOREIGN KEY (user_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
