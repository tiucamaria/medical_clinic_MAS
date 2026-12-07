BEGIN;

-- Insert the requested doctors without changing or duplicating existing rows.
LOCK TABLE doctors IN SHARE ROW EXCLUSIVE MODE;

INSERT INTO doctors (full_name, specialization)
SELECT seed.full_name, seed.specialization
FROM (
    VALUES
        ('Dr. Andrei Popescu', 'Cardiologie'),
        ('Dr. Elena Ionescu', 'Cardiologie'),
        ('Dr. Mihai Georgescu', 'Dermatologie'),
        ('Dr. Ana Marinescu', 'Dermatologie'),
        ('Dr. Radu Dumitrescu', 'Neurologie'),
        ('Dr. Ioana Stan', 'Neurologie'),
        ('Dr. Vlad Petrescu', 'Ortopedie'),
        ('Dr. Maria Dobre', 'Medicină internă')
) AS seed(full_name, specialization)
WHERE NOT EXISTS (
    SELECT 1
    FROM doctors AS existing
    WHERE existing.full_name = seed.full_name
      AND existing.specialization = seed.specialization
);

-- Add procedures only when missing; existing prices and currencies are preserved.
INSERT INTO procedure_prices (
    specialization,
    procedure_name,
    price,
    currency
)
VALUES
    ('Cardiologie', 'Consultație cardiologică', 250.00, 'RON'),
    ('Cardiologie', 'Electrocardiogramă (EKG)', 100.00, 'RON'),
    ('Cardiologie', 'Ecografie cardiacă', 350.00, 'RON'),
    ('Cardiologie', 'Holter ECG', 300.00, 'RON'),
    ('Dermatologie', 'Consultație dermatologică', 220.00, 'RON'),
    ('Dermatologie', 'Dermatoscopie', 150.00, 'RON'),
    ('Dermatologie', 'Control dermatologic', 120.00, 'RON'),
    ('Neurologie', 'Consultație neurologică', 250.00, 'RON'),
    ('Neurologie', 'Electroencefalogramă (EEG)', 400.00, 'RON'),
    ('Neurologie', 'Control neurologic', 150.00, 'RON'),
    ('Ortopedie', 'Consultație ortopedică', 230.00, 'RON'),
    ('Ortopedie', 'Control ortopedic', 140.00, 'RON'),
    ('Ortopedie', 'Infiltrație articulară', 300.00, 'RON'),
    ('Medicină internă', 'Consultație medicină internă', 200.00, 'RON'),
    ('Medicină internă', 'Ecografie abdominală', 280.00, 'RON')
ON CONFLICT (specialization, procedure_name) DO NOTHING;

-- Generate each doctor's own 30-minute slots for the specified working days.
WITH schedule_settings (
    full_name,
    specialization,
    working_days,
    work_start,
    work_end
) AS (
    VALUES
        (
            'Dr. Andrei Popescu',
            'Cardiologie',
            ARRAY[1, 2, 3, 4, 5],
            TIME '08:00',
            TIME '16:00'
        ),
        (
            'Dr. Elena Ionescu',
            'Cardiologie',
            ARRAY[1, 2, 3, 4],
            TIME '09:00',
            TIME '17:00'
        ),
        (
            'Dr. Mihai Georgescu',
            'Dermatologie',
            ARRAY[1, 2, 3, 4, 5],
            TIME '08:00',
            TIME '14:00'
        ),
        (
            'Dr. Ana Marinescu',
            'Dermatologie',
            ARRAY[1, 3, 5],
            TIME '10:00',
            TIME '18:00'
        ),
        (
            'Dr. Radu Dumitrescu',
            'Neurologie',
            ARRAY[1, 2, 3, 4, 5],
            TIME '09:00',
            TIME '17:00'
        ),
        (
            'Dr. Ioana Stan',
            'Neurologie',
            ARRAY[2, 3, 4, 5],
            TIME '08:00',
            TIME '16:00'
        ),
        (
            'Dr. Vlad Petrescu',
            'Ortopedie',
            ARRAY[1, 2, 3, 4, 5],
            TIME '10:00',
            TIME '18:00'
        ),
        (
            'Dr. Maria Dobre',
            'Medicină internă',
            ARRAY[1, 2, 3, 4],
            TIME '08:00',
            TIME '16:00'
        )
),
seed_doctors AS (
    SELECT
        full_name,
        specialization,
        MIN(id_doctor) AS id_doctor
    FROM doctors
    GROUP BY full_name, specialization
)
INSERT INTO doctor_schedule (
    id_doctor,
    day_of_week,
    start_time,
    end_time
)
SELECT
    doctor.id_doctor,
    weekdays.day_of_week,
    slots.slot_start::TIME,
    (slots.slot_start + INTERVAL '30 minutes')::TIME
FROM schedule_settings AS settings
JOIN seed_doctors AS doctor
  ON doctor.full_name = settings.full_name
 AND doctor.specialization = settings.specialization
CROSS JOIN LATERAL unnest(settings.working_days) AS weekdays(day_of_week)
CROSS JOIN LATERAL generate_series(
    DATE '2000-01-03' + settings.work_start,
    DATE '2000-01-03' + settings.work_end - INTERVAL '30 minutes',
    INTERVAL '30 minutes'
) AS slots(slot_start)
ON CONFLICT (id_doctor, day_of_week, start_time) DO NOTHING;

COMMIT;

-- Verify all doctors and their specializations.
SELECT id_doctor, full_name, specialization
FROM doctors
ORDER BY full_name, id_doctor;

-- Verify procedure prices and currencies.
SELECT specialization, procedure_name, price, currency
FROM procedure_prices
ORDER BY specialization, procedure_name;

-- Verify the number of weekly slots for each doctor.
SELECT
    doctor.id_doctor,
    doctor.full_name,
    doctor.specialization,
    COUNT(schedule.id_schedule) AS weekly_slot_count
FROM doctors AS doctor
LEFT JOIN doctor_schedule AS schedule
  ON schedule.id_doctor = doctor.id_doctor
GROUP BY doctor.id_doctor, doctor.full_name, doctor.specialization
ORDER BY doctor.full_name, doctor.id_doctor;

-- Verify the stored slots grouped by weekday for each doctor.
SELECT
    doctor.id_doctor,
    doctor.full_name,
    schedule.day_of_week,
    CASE schedule.day_of_week
        WHEN 1 THEN 'Monday'
        WHEN 2 THEN 'Tuesday'
        WHEN 3 THEN 'Wednesday'
        WHEN 4 THEN 'Thursday'
        WHEN 5 THEN 'Friday'
    END AS weekday,
    COUNT(*) AS slot_count,
    MIN(schedule.start_time) AS first_slot_start,
    MAX(schedule.end_time) AS last_slot_end
FROM doctors AS doctor
JOIN doctor_schedule AS schedule
  ON schedule.id_doctor = doctor.id_doctor
GROUP BY
    doctor.id_doctor,
    doctor.full_name,
    schedule.day_of_week
ORDER BY doctor.full_name, schedule.day_of_week;
