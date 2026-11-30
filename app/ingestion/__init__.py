"""Source-document ingestion."""


class CVAlreadySubmitted(Exception):
    """The candidate already has a CV with the same canonical text."""
