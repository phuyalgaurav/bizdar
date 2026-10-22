"""Read-only phase admission; the existing Go/SQL reservation still enforces spending."""

from datetime import timedelta


class AcquisitionBudgetHeld(RuntimeError):
    def __init__(self, available_at):
        self.available_at = available_at
        super().__init__("Shared acquisition allowance is held")


def require_acquisition_budget(conn, budget_id, *, kind, requests, byte_allowance):
    if kind not in {"search", "html", "catalog"} or requests < 1 or byte_allowance < 0:
        raise ValueError("invalid acquisition phase allowance")
    row = conn.execute(
        "SELECT clock_timestamp() AS now,window_start,window_end,"
        "max_requests-requests_committed AS requests,"
        "max_bytes-bytes_committed AS bytes,kind_limits,kind_committed "
        "FROM resource_budgets WHERE id=%s",
        (budget_id,),
    ).fetchone()
    if row is None:
        raise ValueError("acquisition budget does not exist")
    ceiling = row["kind_limits"].get(kind)
    used = row["kind_committed"].get(kind, 0)
    if type(ceiling) is not int or type(used) is not int or used < 0 or ceiling < 0:
        raise ValueError("acquisition kind ceiling is unavailable")
    if (
        not row["window_start"] <= row["now"] < row["window_end"]
        or row["requests"] < requests
        or row["bytes"] < byte_allowance
        or used >= ceiling
    ):
        raise AcquisitionBudgetHeld(max(row["window_end"], row["now"] + timedelta(minutes=5)))
