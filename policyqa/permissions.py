from policyqa.schemas import DocumentRecord, User


def can_read(user: User, doc: DocumentRecord) -> bool:
    if user.account_status != "active":
        return False
    if user.role == "admin":
        return True
    if doc.status in ("pending", "scheduled", "expired"):    # not released, or no longer usable
        return False
    if doc.department == "General" or doc.visibility == "everyone":
        return True
    return doc.department == user.department or doc.department in user.readable_departments


def can_upload(user: User, department: str) -> bool:
    """Only an active administrator uploads documents and sets their dates."""
    if department not in ("HR", "Finance", "Legal", "IT", "Operations", "General"):
        return False
    return user.account_status == "active" and user.role == "admin"


def can_approve(user: User, department: str) -> bool:
    return can_upload(user, department)


def can_ask(user: User) -> bool:
    """Employees and department heads ask questions. The administrator only manages documents."""
    return user.account_status == "active" and user.role != "admin"
