"""Install the checked-in ESCO subset separately from candidate data."""

from sqlalchemy.orm import Session

from app.db.models import TaxonomyOccupation
from app.taxonomy.catalog import load_catalog
from app.taxonomy.service import installed_catalog, occupations


def install(session: Session) -> None:
    catalog = load_catalog()
    stored = occupations(session, catalog)
    for role in catalog.roles:
        if role.uri not in stored:
            session.add(
                TaxonomyOccupation(
                    taxonomy="ESCO",
                    external_id=role.uri,
                    preferred_label=role.esco_label,
                )
            )
    session.flush()
    installed_catalog(session)


if __name__ == "__main__":
    from app.db.session import SessionLocal

    with SessionLocal.begin() as session:
        install(session)
    print("Target role catalog installed")
