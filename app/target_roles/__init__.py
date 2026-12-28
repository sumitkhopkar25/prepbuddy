"""Authenticated target-direction preferences."""


class InputConflict(Exception):
    """The client observed a different profile or preference revision."""


class UnsupportedRole(Exception):
    """The selection contains a role outside the installed catalog."""
