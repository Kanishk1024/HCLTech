from policyqa.schemas import DocumentRecord, User


def can_read(user: User, doc: DocumentRecord) -> bool:
    if user.account_status != "active":
        return False
    if user.role == "admin":
        return True
    if doc.department == "General" or doc.visibility == "everyone":
        return True
    return doc.department == user.department or doc.department in user.readable_departments


def can_upload(user: User, department: str) -> bool:
    if user.account_status != "active":
        return False
    if department not in ("HR", "Finance", "Legal", "IT", "Operations", "General"):
        return False
    return user.role == "admin" or department in (user.department, "General")


def can_approve(user: User, department: str) -> bool:
    if user.account_status != "active":
        return False
    if department not in ("HR", "Finance", "Legal", "IT", "Operations", "General"):
        return False
    if user.role == "admin":
        return True
    return user.role == "head" and department == user.department and department != "General"
