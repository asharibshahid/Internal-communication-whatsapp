
import os
import json
from .storage import STORAGE_PATHS
from .config import DELIVERY_DEFAULT

def load_employees():
    try:
        with open(STORAGE_PATHS["employees"], "r", encoding="utf-8") as f:
            raw = json.load(f)
            upgraded = {}
            default_pref = DELIVERY_DEFAULT
            for name, val in raw.items():
                if isinstance(val, str):
                    upgraded[name] = {"msisdn": val, "pref": default_pref}
                else:
                    val.setdefault("pref", default_pref)
                    upgraded[name] = val
            return upgraded
    except (FileNotFoundError, json.JSONDecodeError):
        return {}

def get_employee_by_name(name: str, employees: dict):
    if name in employees:
        return name, employees[name]
    for emp_name, emp_data in employees.items():
        if emp_name.lower() == name.lower():
            return emp_name, emp_data
    return None, None
