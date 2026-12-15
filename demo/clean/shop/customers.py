"""Customer details."""


def normalize_email(email: str) -> str:
    """Emails are stored trimmed and lower-case so the same customer is never registered twice."""
    return email.strip().lower()


def display_name(first: str, last: str, middle: str | None = None) -> str:
    return " ".join(part for part in (first, middle, last) if part)
