doctor_schedule = {
    "Cardiologist": [
        "2026-05-30 10:00",
        "2026-05-30 14:00"
    ],

    "Dermatologist": [
        "2026-05-31 09:00",
        "2026-05-31 11:00"
    ],

    "Neurologist": [
        "2026-06-01 15:00"
    ]
}


def get_available_slots():

    return doctor_schedule


def book_slot(doctor, slot):

    if doctor in doctor_schedule:

        if slot in doctor_schedule[doctor]:

            doctor_schedule[doctor].remove(slot)

            return f"Appointment booked with {doctor} at {slot}"

    return "Slot unavailable"
