from datetime import date

from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import Category, Client, Contract, ContractStatus, ContractVersion, Tag


def create_session() -> Session:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return Session(engine)


def test_contract_relationships_and_version_history_persist():
    with create_session() as session:
        client = Client(name="Example Client")
        category = Category(name="Services")
        tag = Tag(name="Renewal")
        contract = Contract(
            title="Services Agreement",
            client=client,
            effective_date=date(2026, 1, 1),
            expiration_date=date(2027, 1, 1),
            status=ContractStatus.ACTIVE,
            category=category,
            tags=[tag],
        )
        contract.versions.extend(
            [
                ContractVersion(
                    version_number=1,
                    original_filename="agreement.pdf",
                    storage_key="contracts/1/1.pdf",
                    content_type="application/pdf",
                    file_size=100,
                    sha256="a" * 64,
                ),
                ContractVersion(
                    version_number=2,
                    original_filename="agreement-v2.docx",
                    storage_key="contracts/1/2.docx",
                    content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    file_size=200,
                    sha256="b" * 64,
                ),
            ]
        )
        session.add(contract)
        session.commit()

        loaded = session.scalar(select(Contract).where(Contract.title == "Services Agreement"))
        assert loaded is not None
        assert loaded.client.name == "Example Client"
        assert loaded.category.name == "Services"
        assert [item.name for item in loaded.tags] == ["Renewal"]
        assert [item.version_number for item in loaded.versions] == [1, 2]
        assert loaded.status is ContractStatus.ACTIVE


def test_contract_versions_reject_duplicate_version_numbers():
    with create_session() as session:
        contract = Contract(title="Agreement", status=ContractStatus.DRAFT)
        session.add(contract)
        session.flush()
        common = {
            "contract_id": contract.id,
            "version_number": 1,
            "original_filename": "agreement.pdf",
            "content_type": "application/pdf",
            "file_size": 100,
            "sha256": "a" * 64,
        }
        session.add_all(
            [
                ContractVersion(storage_key="contracts/1/1a.pdf", **common),
                ContractVersion(storage_key="contracts/1/1b.pdf", **common),
            ]
        )
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
        else:
            raise AssertionError("Duplicate contract version numbers must be rejected.")
