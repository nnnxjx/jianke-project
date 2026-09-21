from app.rpa_platform.api import _delete_storage_quietly


class FailingStorage:
    def delete(self, _key: str) -> None:
        raise RuntimeError("COS unavailable")


def test_storage_cleanup_does_not_mask_publish_failure() -> None:
    _delete_storage_quietly(FailingStorage(), "artifacts/package.zip")
