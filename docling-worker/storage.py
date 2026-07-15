import os

from minio import Minio

MINIO_CLIENT = Minio(
    "minio:9000",
    access_key="minioadmin",
    secret_key="minioadmin",
    secure=False,
)

BUCKET_NAME = "documents"
DOWNLOAD_DIR = "downloads"


def download_file(object_name: str) -> str:
    """
    Download a file from the MinIO bucket to local disk.
    Returns the local file path. object_name may include a "{user_id}/"
    prefix (e.g. "3/report.pdf"), so we make sure the local subfolder exists.
    """
    local_path = os.path.join(DOWNLOAD_DIR, object_name)
    os.makedirs(os.path.dirname(local_path) or DOWNLOAD_DIR, exist_ok=True)

    MINIO_CLIENT.fget_object(BUCKET_NAME, object_name, local_path)
    return local_path


def upload_file(local_path: str, object_name: str) -> None:
    """
    Upload a local file to the MinIO bucket under the given object key.
    Used by the authenticated /upload endpoint -- object_name is normally
    "{user_id}/{original_filename}" so the webhook can tell whose file it is.
    """
    MINIO_CLIENT.fput_object(BUCKET_NAME, object_name, local_path)