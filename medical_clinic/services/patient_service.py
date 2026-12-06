
from database.patients import search_patients


def find_patient(first_or_full_name):
    """
    Search for a patient by name.
    Returns matching patient records.
    """
    return search_patients(first_or_full_name)
