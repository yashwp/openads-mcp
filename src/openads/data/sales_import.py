"""Import publisher sales report files into the database.

Each file replaces its source's stored rows for the dates it covers, in one
transaction, so re-downloading a period (KDP estimates firm up) is safe and
never double counts. A byte-identical file already imported is skipped.
"""

from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from openads.core.errors import InvalidRequestError
from openads.core.models import SalesImportResult
from openads.data.repositories.sales import SalesRepository
from openads.providers.registry import SALES_FILE_PATTERNS, parse_sales_file


def find_sales_files(folder: Path) -> list[Path]:
    """Report downloads in a folder, oldest first, so the newest download of a day wins."""
    if not folder.is_dir():
        raise InvalidRequestError(f"Sales import folder '{folder}' does not exist. Set SALES_IMPORT_DIR.")
    found = {p for pattern in SALES_FILE_PATTERNS for p in folder.glob(pattern) if p.is_file()}
    return sorted(found, key=lambda p: (p.stat().st_mtime, p.name))


def import_sales_files(
    session_factory: sessionmaker[Session], paths: list[Path], force: bool = False
) -> list[SalesImportResult]:
    results = []
    for path in paths:
        data = parse_sales_file(path)
        with session_factory() as session, session.begin():
            repo = SalesRepository(session)
            if not force and (done := repo.already_imported(data.file_sha256)):
                results.append(SalesImportResult(
                    file_name=data.file_name, source=data.source, start_date=data.start_date,
                    end_date=data.end_date, royalty_lines=done.royalty_lines, order_lines=done.order_lines,
                    pages_read_lines=done.pages_read_lines, skipped=True, imported_at=done.imported_at,
                ))
                continue
            results.append(repo.replace(data))
    return results
