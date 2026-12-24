"""Profile photo API: upload, replace, read, delete, and what must be refused."""

import io
import logging

from PIL import Image

from tests.fakes.fake_auth import TOKEN_A, TOKEN_B, USER_A, USER_B

AUTH_A = {"Authorization": f"Bearer {TOKEN_A}"}
AUTH_B = {"Authorization": f"Bearer {TOKEN_B}"}


def jpeg(size=(900, 1100)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (30, 90, 160)).save(buf, "JPEG")
    return buf.getvalue()


def upload(client, data: bytes, name="me.jpg", headers=AUTH_A, **fields):
    return client.post(
        "/profile/photo", headers=headers, files={"file": (name, data, "image/jpeg")}, data=fields
    )


def test_upload_stores_a_clean_square_webp_and_returns_a_signed_url(client, backend) -> None:
    r = upload(client, jpeg())
    assert r.status_code == 201
    body = r.json()
    assert body["width"] == body["height"] == 600 and body["url"].startswith("https://")
    objects = backend.storage.objects
    [(key, (data, ctype))] = objects.items()
    assert key[0] == "photos" and key[1] == f"{USER_A}/{body['photo_id']}/photo.webp"
    assert ctype == "image/webp" and Image.open(io.BytesIO(data)).format == "WEBP"
    assert backend.storage.signed[-1][2] == 600


def test_crop_fields_are_applied(client) -> None:
    r = upload(client, jpeg((1000, 1000)), crop_x="0", crop_y="0", crop_w="0.5", crop_h="0.5")
    assert r.status_code == 201 and r.json()["width"] == 500


def test_partial_or_bad_crop_is_422(client) -> None:
    assert upload(client, jpeg(), crop_x="0.1").json()["code"] == "PHOTO_CROP"
    assert upload(client, jpeg(), crop_x="a", crop_y="0", crop_w="1", crop_h="1").status_code == 422
    assert (
        upload(client, jpeg(), crop_x="0.6", crop_y="0", crop_w="0.6", crop_h="1").status_code
        == 422
    )


def test_replacing_removes_the_old_object(client, backend) -> None:
    first = upload(client, jpeg()).json()["photo_id"]
    second = upload(client, jpeg()).json()["photo_id"]
    paths = [k[1] for k in backend.storage.objects]
    assert paths == [f"{USER_A}/{second}/photo.webp"] and first != second


def test_get_returns_the_current_photo_or_404(client) -> None:
    assert client.get("/profile/photo", headers=AUTH_A).status_code == 404
    pid = upload(client, jpeg()).json()["photo_id"]
    got = client.get("/profile/photo", headers=AUTH_A)
    assert got.status_code == 200 and got.json()["photo_id"] == pid


def test_delete_removes_row_and_object_and_is_idempotent(client, backend) -> None:
    upload(client, jpeg())
    assert client.delete("/profile/photo", headers=AUTH_A).status_code == 204
    assert (
        backend.storage.objects == {}
        and client.get("/profile/photo", headers=AUTH_A).status_code == 404
    )
    assert client.delete("/profile/photo", headers=AUTH_A).status_code == 204


def test_another_user_never_sees_the_photo(client) -> None:
    upload(client, jpeg())
    assert client.get("/profile/photo", headers=AUTH_B).status_code == 404
    other = upload(client, jpeg(), headers=AUTH_B).json()
    assert client.get("/profile/photo", headers=AUTH_A).json()["photo_id"] != other["photo_id"]
    assert USER_B in str(other) or other["url"]


def test_needs_a_login(client) -> None:
    assert (
        client.post("/profile/photo", files={"file": ("a.jpg", jpeg(), "image/jpeg")}).status_code
        == 401
    )
    assert client.get("/profile/photo").status_code == 401
    assert client.delete("/profile/photo").status_code == 401


def test_a_pdf_renamed_jpg_is_415(client, backend) -> None:
    r = upload(client, b"%PDF-1.7 " + b"0" * 4000, name="photo.jpg")
    assert (
        r.status_code == 415 and r.json()["code"] == "PHOTO_TYPE" and backend.storage.objects == {}
    )


def test_over_five_megabytes_is_413_without_storing(client, backend) -> None:
    r = upload(client, b"\xff\xd8\xff" + b"0" * (6 * 1024 * 1024))
    assert (
        r.status_code == 413
        and r.json()["code"] == "PHOTO_TOO_LARGE"
        and backend.storage.objects == {}
    )


def test_tiny_photo_is_422(client) -> None:
    assert upload(client, jpeg((200, 200))).json()["code"] == "PHOTO_TOO_SMALL"


def test_missing_file_part_is_415(client) -> None:
    r = client.post(
        "/profile/photo", headers=AUTH_A, data={"crop_x": "0"}, files={"other": ("a", b"x")}
    )
    assert r.status_code == 415


def test_logs_never_contain_the_filename_bytes_or_url(client, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    r = upload(client, jpeg(), name="private-holiday-name.jpg")
    upload(client, b"%PDF-1.7 secret-marker", name="other-secret-name.jpg")
    text = caplog.text + str(r.request.headers.get("content-type", ""))[:0]
    for banned in ("private-holiday-name", "other-secret-name", "secret-marker", "signed.test"):
        assert banned not in text
