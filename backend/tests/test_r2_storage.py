import unittest
from unittest.mock import MagicMock, patch

from app.services import storage


class R2StorageTests(unittest.TestCase):
    @patch("app.services.storage._client")
    def test_upload_bytes_puts_object(self, client_factory):
        client = MagicMock()
        client_factory.return_value = client
        storage.upload_bytes("videos/acme_demo/123/final.mp4", b"video", "video/mp4")
        client.put_object.assert_called_once_with(
            Bucket=storage.settings.r2_bucket_name,
            Key="videos/acme_demo/123/final.mp4",
            Body=b"video",
            ContentType="video/mp4",
        )

    @patch("app.services.storage._client")
    def test_presigned_download_expires_in_24_hours(self, client_factory):
        client = MagicMock()
        client.generate_presigned_url.return_value = "https://signed.example/file"
        client_factory.return_value = client
        result = storage.generate_presigned_url("videos/acme_demo/123/final.mp4", 86400)
        self.assertEqual(result, "https://signed.example/file")
        client.generate_presigned_url.assert_called_once_with(
            "get_object",
            Params={"Bucket": storage.settings.r2_bucket_name, "Key": "videos/acme_demo/123/final.mp4"},
            ExpiresIn=86400,
        )

    @patch("app.services.storage._client")
    def test_delete_object(self, client_factory):
        client = MagicMock()
        client_factory.return_value = client
        storage.delete_object("videos/acme_demo/123/final.mp4")
        client.delete_object.assert_called_once_with(
            Bucket=storage.settings.r2_bucket_name,
            Key="videos/acme_demo/123/final.mp4",
        )

    @patch("app.services.storage._client")
    def test_object_metadata_returns_existing_object(self, client_factory):
        client = MagicMock()
        client.head_object.return_value = {"ContentLength": 1234, "ContentType": "video/mp4"}
        client_factory.return_value = client
        result = storage.object_metadata("videos/acme_demo/123/final.mp4")
        self.assertEqual(result, {"size_bytes": 1234, "content_type": "video/mp4"})

    @patch("app.services.storage._client")
    def test_object_metadata_returns_none_for_missing_object(self, client_factory):
        from botocore.exceptions import ClientError
        client = MagicMock()
        client.head_object.side_effect = ClientError(
            {"Error": {"Code": "404"}, "ResponseMetadata": {"HTTPStatusCode": 404}}, "HeadObject"
        )
        client_factory.return_value = client
        self.assertIsNone(storage.object_metadata("videos/acme_demo/123/missing.mp4"))

    def test_rejects_path_traversal(self):
        with self.assertRaises(ValueError):
            storage.upload_bytes("../secret", b"x")
        with self.assertRaises(ValueError):
            storage.generate_presigned_url("../secret")
        with self.assertRaises(ValueError):
            storage.delete_object("../secret")

    @patch("app.services.storage._client")
    def test_download_link_must_use_24_hour_expiry(self, client_factory):
        with self.assertRaises(ValueError):
            storage.generate_presigned_url("videos/file.mp4", 3600)
        client_factory.assert_not_called()


if __name__ == "__main__":
    unittest.main()
