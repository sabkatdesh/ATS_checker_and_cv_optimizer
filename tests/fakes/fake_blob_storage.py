"""In-memory BlobStorage; signed URLs are fake and carry the ttl so tests can assert it."""

from app.ports.blob_storage import BlobStorage, StorageError


class FakeBlobStorage:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], tuple[bytes, str]] = {}
        self.signed: list[tuple[str, str, int]] = []
        self.fail_put = False

    def put(self, bucket: str, path: str, data: bytes, content_type: str) -> None:
        if self.fail_put:
            raise RuntimeError("put failed")
        self.objects[(bucket, path)] = (data, content_type)

    def get(self, bucket: str, path: str) -> bytes:
        if (bucket, path) not in self.objects:
            raise StorageError("Storage download failed")
        return self.objects[(bucket, path)][0]

    def signed_url(
        self, bucket: str, path: str, ttl_s: int, *, download_name: str | None = None
    ) -> str:
        self.signed.append((bucket, path, ttl_s))
        url = f"https://signed.test/{bucket}/{path}?ttl={ttl_s}"
        return url if download_name is None else f"{url}&download={download_name}"

    def delete(self, bucket: str, paths: list[str]) -> None:
        for path in paths:
            self.objects.pop((bucket, path), None)

    def delete_prefix(self, bucket: str, prefix: str) -> int:
        base = prefix.rstrip("/")
        if not base:
            raise StorageError("Storage prefix is not a user prefix")
        keys = [k for k in self.objects if k[0] == bucket and k[1].startswith(base + "/")]
        for k in keys:
            del self.objects[k]
        return len(keys)


_conforms: BlobStorage = FakeBlobStorage()
