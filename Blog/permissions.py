def is_collaborator(user):
    """True for companies, professors, tech people, employees (and staff)."""
    if not user.is_authenticated:
        return False
    if user.is_staff or user.is_superuser:
        return True
    # Option 1: a "role" field on your custom user model
    if getattr(user, "role", None) == "collaborator":
        return True
    # Option 2: a Django group named "Collaborator"
    return user.groups.filter(name="Collaborator").exists()


def can_post_opportunity(user):
    """Only collaborators may publish opportunities (jobs, internships...)."""
    return is_collaborator(user)