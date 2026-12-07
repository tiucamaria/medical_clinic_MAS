CREATE TABLE IF NOT EXISTS doctors (
    id_doctor SERIAL PRIMARY KEY,
    full_name VARCHAR(150) NOT NULL,
    specialization VARCHAR(150) NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_doctors_specialization
    ON doctors (specialization);

CREATE TABLE IF NOT EXISTS doctor_schedule (
    id_schedule SERIAL PRIMARY KEY,
    id_doctor INTEGER NOT NULL,
    day_of_week INTEGER NOT NULL,
    start_time TIME NOT NULL,
    end_time TIME NOT NULL,
    CONSTRAINT fk_doctor_schedule_doctor
        FOREIGN KEY (id_doctor) REFERENCES doctors (id_doctor)
        ON DELETE RESTRICT,
    CONSTRAINT ck_doctor_schedule_weekday
        CHECK (day_of_week BETWEEN 1 AND 5),
    CONSTRAINT ck_doctor_schedule_times
        CHECK (
            start_time >= TIME '08:00:00'
            AND end_time <= TIME '18:00:00'
            AND end_time > start_time
            AND end_time = start_time + INTERVAL '30 minutes'
            AND EXTRACT(MINUTE FROM start_time)::INTEGER IN (0, 30)
            AND EXTRACT(SECOND FROM start_time) = 0
        ),
    CONSTRAINT uq_doctor_schedule_doctor_day_start
        UNIQUE (id_doctor, day_of_week, start_time),
    CONSTRAINT uq_doctor_schedule_id_doctor
        UNIQUE (id_schedule, id_doctor)
);

CREATE TABLE IF NOT EXISTS patients (
    id_patient SERIAL PRIMARY KEY,
    full_name VARCHAR(150) NOT NULL,
    phone VARCHAR(20) NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_patients_phone
    ON patients (phone);

CREATE TABLE IF NOT EXISTS appointments (
    id_appointment SERIAL PRIMARY KEY,
    id_patient INTEGER NOT NULL,
    id_doctor INTEGER NOT NULL,
    id_schedule INTEGER NOT NULL,
    appointment_date DATE NOT NULL,
    hour TIME NOT NULL,
    CONSTRAINT fk_appointments_patient
        FOREIGN KEY (id_patient) REFERENCES patients (id_patient)
        ON DELETE RESTRICT,
    CONSTRAINT fk_appointments_doctor
        FOREIGN KEY (id_doctor) REFERENCES doctors (id_doctor)
        ON DELETE RESTRICT,
    CONSTRAINT fk_appointments_schedule
        FOREIGN KEY (id_schedule) REFERENCES doctor_schedule (id_schedule)
        ON DELETE RESTRICT,
    CONSTRAINT fk_appointments_schedule_owner
        FOREIGN KEY (id_schedule, id_doctor)
        REFERENCES doctor_schedule (id_schedule, id_doctor)
        ON DELETE RESTRICT,
    CONSTRAINT uq_appointments_schedule_date
        UNIQUE (id_schedule, appointment_date)
);

ALTER TABLE appointments
    ADD COLUMN IF NOT EXISTS hour TIME;

UPDATE appointments AS appointment
SET hour = schedule.start_time
FROM doctor_schedule AS schedule
WHERE schedule.id_schedule = appointment.id_schedule
  AND appointment.hour IS DISTINCT FROM schedule.start_time;

ALTER TABLE appointments
    ALTER COLUMN hour SET NOT NULL;

CREATE INDEX IF NOT EXISTS idx_appointments_patient
    ON appointments (id_patient);

CREATE INDEX IF NOT EXISTS idx_appointments_date
    ON appointments (appointment_date);

CREATE INDEX IF NOT EXISTS idx_appointments_doctor_date
    ON appointments (id_doctor, appointment_date);

CREATE OR REPLACE FUNCTION validate_appointment_booking()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    scheduled_weekday INTEGER;
    scheduled_start_time TIME;
BEGIN
    IF NEW.appointment_date < CURRENT_DATE THEN
        RAISE EXCEPTION 'Appointment date cannot be in the past.'
            USING ERRCODE = '23514';
    END IF;

    SELECT day_of_week, start_time
    INTO scheduled_weekday, scheduled_start_time
    FROM doctor_schedule
    WHERE id_schedule = NEW.id_schedule
      AND id_doctor = NEW.id_doctor
    FOR SHARE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'The selected schedule slot does not belong to this doctor.'
            USING ERRCODE = '23503';
    END IF;

    IF EXTRACT(ISODOW FROM NEW.appointment_date)::INTEGER <> scheduled_weekday THEN
        RAISE EXCEPTION 'Appointment date must match the schedule weekday.'
            USING ERRCODE = '23514';
    END IF;

    IF NEW.hour IS DISTINCT FROM scheduled_start_time THEN
        RAISE EXCEPTION 'Appointment hour must match the selected schedule slot.'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_appointments_validate_booking ON appointments;

CREATE TRIGGER trg_appointments_validate_booking
BEFORE INSERT OR UPDATE OF
    id_patient, id_doctor, id_schedule, appointment_date, hour
ON appointments
FOR EACH ROW
EXECUTE FUNCTION validate_appointment_booking();

CREATE OR REPLACE FUNCTION prevent_booked_schedule_changes()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF ROW(NEW.id_doctor, NEW.day_of_week, NEW.start_time, NEW.end_time)
       IS DISTINCT FROM
       ROW(OLD.id_doctor, OLD.day_of_week, OLD.start_time, OLD.end_time)
       AND EXISTS (
           SELECT 1
           FROM appointments
           WHERE id_schedule = OLD.id_schedule
       )
    THEN
        RAISE EXCEPTION 'A schedule slot with appointments cannot be changed.'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_doctor_schedule_prevent_booked_changes
    ON doctor_schedule;

CREATE TRIGGER trg_doctor_schedule_prevent_booked_changes
BEFORE UPDATE ON doctor_schedule
FOR EACH ROW
EXECUTE FUNCTION prevent_booked_schedule_changes();

CREATE TABLE IF NOT EXISTS procedure_prices (
    id_procedure SERIAL PRIMARY KEY,
    specialization VARCHAR(150) NOT NULL,
    procedure_name VARCHAR(255) NOT NULL,
    price DECIMAL(10, 2) NOT NULL,
    currency VARCHAR(3) NOT NULL DEFAULT 'RON',
    CONSTRAINT ck_procedure_prices_nonnegative
        CHECK (price >= 0),
    CONSTRAINT uq_procedure_prices_specialization_name
        UNIQUE (specialization, procedure_name)
);
