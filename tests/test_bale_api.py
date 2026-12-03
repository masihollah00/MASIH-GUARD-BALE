import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bale_api import BaleClient


class FakeResponse:
    def raise_for_status(self):
        return None

    def json(self):
        return {"ok": True, "result": {"message_id": 7}}


class FakeSession:
    def __init__(self):
        self.headers = {}
        self.posts = []

    def post(self, *args, **kwargs):
        self.posts.append((args, kwargs))
        return FakeResponse()


class BalePhotoUploadTests(unittest.TestCase):
    def test_png_upload_uses_png_mime_type(self):
        session = FakeSession()
        with tempfile.TemporaryDirectory() as folder:
            photo = Path(folder) / "card.png"
            photo.write_bytes(b"fake-png-data")
            with patch("bale_api.requests.Session", return_value=session):
                client = BaleClient(token="test-token")
                result = client.send_photo(123, photo, caption="test")

        self.assertEqual(result["message_id"], 7)
        uploaded = session.posts[0][1]["files"]["photo"]
        self.assertEqual(uploaded[0], "card.png")
        self.assertEqual(uploaded[2], "image/png")

    def test_jpeg_upload_uses_jpeg_mime_type(self):
        session = FakeSession()
        with tempfile.TemporaryDirectory() as folder:
            photo = Path(folder) / "card.jpg"
            photo.write_bytes(b"fake-jpeg-data")
            with patch("bale_api.requests.Session", return_value=session):
                client = BaleClient(token="test-token")
                client.send_photo(123, photo)

        uploaded = session.posts[0][1]["files"]["photo"]
        self.assertEqual(uploaded[2], "image/jpeg")


if __name__ == "__main__":
    unittest.main()
