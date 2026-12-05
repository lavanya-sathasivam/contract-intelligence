from app.config import get_settings
from app.storage import LocalDocumentStorage


def get_storage() -> LocalDocumentStorage:
    return LocalDocumentStorage(get_settings().contract_storage_path)
