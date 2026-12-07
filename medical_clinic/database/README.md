# PostgreSQL database

The application is Python/Streamlit and has no existing relational ORM or
migration framework. ChromaDB remains separate for vector search. This schema
uses Psycopg 3 directly and creates exactly five application tables:
`doctors`, `doctor_schedule`, `patients`, `appointments`, and `procedure_prices`.

The scheduling agent reads future unbooked slots from `doctor_schedule`. It
collects the patient's full name, phone number, and selected slot before using
[`appointment_service.py`](../services/appointment_service.py) to create or
reuse the patient record and insert the appointment in one transaction. The
database constraints remain authoritative for date, doctor, and slot validity.
For cancellations, the agent matches a future appointment by patient name,
date, time, and medical specialization; no appointment ID is required. After
the patient confirms the displayed appointment, only the matching row in
`appointments` is deleted, so the patient record remains in `patients`.
The `appointments.hour` column stores the appointment time explicitly; the
initializer backfills it from `doctor_schedule` for existing rows, and the
database trigger enforces that it matches the selected schedule slot.

## Configure and initialize

1. Install the project dependencies:

   ```powershell
   pip install -r requirements.txt
   ```

2. Create an empty PostgreSQL database (for example, `clinic_db`) using your
   PostgreSQL administrator tools. With PostgreSQL command-line tools installed:

   ```powershell
   createdb -U postgres clinic_db
   ```

3. Copy `.env.example` to `.env` and set `DATABASE_URL` to the connection URL
   for that database. Keep `.env` private; it is excluded by `.gitignore`.
4. Create the tables and constraints:

   ```powershell
   python -m database.initialize
   ```

5. Start the Streamlit app:

   ```powershell
   streamlit run app.py
   ```

The app checks the PostgreSQL connection at startup. The initializer executes
`database/schema.sql`; it does not create seed records or an extra migration
tracking table.

Each row in `doctor_schedule` represents one 30-minute slot for one doctor and
weekday. Add schedule rows using each real doctor's working hours; the schema
allows individual hours within 08:00–18:00 and does not populate sample doctors
or schedules.

Appointment constraints ensure a slot is booked at most once per date, the
selected doctor owns that slot, the date matches the slot's weekday, and dates
in the past cannot be booked. A schedule slot already referenced by an
appointment cannot be edited or deleted.
