"""Resolve a complete local release without writing during candidate requests."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import TaxonomyOccupation
from app.taxonomy.catalog import Catalog, load_catalog


def occupations(session: Session, catalog: Catalog) -> dict[str, TaxonomyOccupation]:
    rows = session.scalars(
        select(TaxonomyOccupation).where(
            TaxonomyOccupation.taxonomy == "ESCO",
            TaxonomyOccupation.external_id.in_([r.uri for r in catalog.roles]),
        )
    )
    return {row.external_id: row for row in rows}


def installed_catalog(session: Session) -> tuple[Catalog, dict[str, UUID]]:
    catalog = load_catalog()
    stored = occupations(session, catalog)
    ids = {}
    for role in catalog.roles:
        row = stored.get(role.uri)
        if row is None or row.preferred_label != role.esco_label:
            raise RuntimeError("Missing or mismatched ESCO occupation. Check the catalog seed.")
        ids[role.id] = row.id
    return catalog, ids
