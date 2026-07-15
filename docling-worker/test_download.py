from minio import Minio

client = Minio(
    "localhost:9002",
    access_key="minioadmin",
    secret_key="minioadmin",
    secure=False
)

bucket_name = "documents"
object_name = "2104049_1.pdf"
download_path = "downloaded_2104049_1.pdf"

client.fget_object(bucket_name, object_name, download_path)
print(f"✅ Downloaded '{object_name}' to '{download_path}'")
