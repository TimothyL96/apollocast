"""Size and concurrency limits shared by the planner and editors."""

MAX_SEATS = 500
MAX_JOBS = 500
MAX_SLOTS = 500
MAX_PLAN_SPEC_BYTES = 24 * 1024 * 1024
MAX_TEAM_DOCUMENT_BYTES = 128 * 1024 * 1024


def planning_limits():
    return dict(seats=MAX_SEATS, jobs=MAX_JOBS, slots=MAX_SLOTS, spec_bytes=MAX_PLAN_SPEC_BYTES)
