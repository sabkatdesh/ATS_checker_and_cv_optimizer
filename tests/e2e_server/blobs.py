"""Files kept in memory and served by the test server itself."""

from urllib.parse import quote, unquote

from fastapi import APIRouter
from fastapi.responses import Response

from tests.fakes.fake_blob_storage import FakeBlobStorage


class ServedBlobStorage(FakeBlobStorage):
    def __init__(self, base_url: str) -> None:
        super().__init__()
        self.base_url = base_url

    def signed_url(
        self, bucket: str, path: str, ttl_s: int, *, download_name: str | None = None
    ) -> str:
        url = f"{self.base_url}/__files__/{bucket}/{quote(path)}?ttl={ttl_s}"
        return url if download_name is None else f"{url}&download={quote(download_name)}"


def files_router(storage: ServedBlobStorage) -> APIRouter:
    router = APIRouter()

    @router.get("/__files__/{bucket}/{path:path}")
    def read(bucket: str, path: str, download: str | None = None) -> Response:
        found = storage.objects.get((bucket, unquote(path)))
        if found is None:
            return Response(status_code=404)
        headers = {"cross-origin-resource-policy": "cross-origin"}
        if download:
            headers["content-disposition"] = f'attachment; filename="{download}"'
        return Response(found[0], media_type=found[1], headers=headers)

    return router
