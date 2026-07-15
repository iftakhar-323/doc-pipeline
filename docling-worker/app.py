import logging
import os
import tempfile
import time
import traceback
import uuid
from urllib.parse import unquote_plus

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, EmailStr

import auth
import db
from converter import convert_files_to_markdown, convert_to_markdown
from storage import MINIO_CLIENT, BUCKET_NAME, download_file, upload_file
from synthesizer import synthesize

# ---- Logging setup: full tracebacks will now be visible in the console ----
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("docling-worker")

app = FastAPI(title="Docling Worker Pipeline")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],  # Next.js dev server
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup():
    db.init_db()
    logger.info("Database tables verified/created")


@app.get("/")
def root():
    return {"status": "docling-worker is running"}


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str


@app.post("/auth/register")
def register(request: RegisterRequest):
    if db.get_user_by_email(request.email):
        raise HTTPException(status_code=400, detail="Email already registered")

    hashed = auth.hash_password(request.password)
    user_id = db.create_user(request.email, hashed)
    logger.info(f"Registered new user id={user_id} email={request.email}")
    return {"id": user_id, "email": request.email}


@app.post("/auth/login")
def login(form_data: OAuth2PasswordRequestForm = Depends()):
    # OAuth2PasswordRequestForm names the identifier field "username" even
    # though we're using it for email -- that's just the standard form shape.
    user = db.get_user_by_email(form_data.username)
    if not user or not auth.verify_password(form_data.password, user["hashed_password"]):
        raise HTTPException(status_code=401, detail="Incorrect email or password")

    token = auth.create_access_token(user_id=user["id"], email=user["email"])
    return {"access_token": token, "token_type": "bearer"}


# ---------------------------------------------------------------------------
# Pipeline (shared by the webhook)
# ---------------------------------------------------------------------------

def run_pipeline(user_id: int | None, filename: str, object_names: list[str]):
    """Download -> convert -> synthesize -> save.

    Single-file legacy path passes a 1-element list. Multi-file batches
    pass several MinIO keys that all live under the same batch prefix --
    they're downloaded, concatenated into one markdown string with
    per-file section headers, summarized once, and stored as a single
    Postgres row.
    """
    if not object_names:
        raise ValueError("run_pipeline requires at least one object key")

    logger.info(f"[1/4] Downloading {len(object_names)} file(s) from MinIO: {object_names}")
    local_paths: list[str] = []
    original_filenames: list[str] = []
    for obj in object_names:
        local_paths.append(download_file(obj))
        # Filename is the last path segment of the MinIO key, stripping
        # any "{user_id}/{batch_id}/" prefix that the uploader added.
        original_filenames.append(obj.rsplit("/", 1)[-1])
    logger.info(f"[1/4] Downloaded to: {local_paths}")

    logger.info("[2/4] Converting to Markdown via Docling...")
    if len(local_paths) == 1:
        markdown_text = convert_to_markdown(local_paths[0])
    else:
        markdown_text = convert_files_to_markdown(local_paths, original_filenames)
    logger.info(f"[2/4] Markdown length: {len(markdown_text)} chars")

    logger.info("[3/4] Synthesizing summary via llama.cpp...")
    synthesis_text = synthesize(markdown_text)
    logger.info("[3/4] Synthesis complete")

    logger.info("[4/4] Inserting into Postgres...")
    # For batches we store the batch root prefix in s3_key so it's still
    # useful for traceability (e.g. debugging what was uploaded together).
    s3_key = object_names[0] if len(object_names) == 1 else object_names[0].rsplit("/", 1)[0]
    doc_id = db.insert_document(
        user_id=user_id,
        filename=filename,
        s3_key=s3_key,
        markdown_text=markdown_text,
        synthesis_text=synthesis_text,
        status="completed",
    )
    logger.info(f"[4/4] Inserted with id={doc_id}")

    return doc_id, synthesis_text


# ---------------------------------------------------------------------------
# Authenticated upload + per-user document list
# ---------------------------------------------------------------------------

@app.post("/upload")
async def upload_document(file: UploadFile = File(...),
                           user: dict = Depends(auth.get_current_user)):
    """
    Authenticated upload: saves the file into MinIO under the caller's own
    prefix ("{user_id}/{filename}"). The existing MinIO webhook then fires
    automatically and runs the pipeline -- this endpoint does NOT call the
    pipeline directly, to avoid double-processing.
    """
    object_name = f"{user['id']}/{file.filename}"

    with tempfile.NamedTemporaryFile(delete=False, suffix=f"_{file.filename}") as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name

    try:
        upload_file(tmp_path, object_name)
    finally:
        os.remove(tmp_path)

    logger.info(f"Uploaded '{file.filename}' to MinIO as '{object_name}' for user {user['id']}")
    return {"status": "uploaded", "object_name": object_name}


@app.post("/upload-batch")
async def upload_batch(files: list[UploadFile] = File(...),
                       batch_name: str | None = None,
                       user: dict = Depends(auth.get_current_user)):
    """
    Authenticated batch upload: save every file under
    "{user_id}/{batch_id}/{filename}" so the webhook can coalesce them
    into a single combined document. `batch_name` is the user-visible
    label (defaults to a comma-joined list of filenames). The MinIO
    webhook does the actual conversion; this endpoint only stores files.
    """
    if not files:
        raise HTTPException(status_code=400, detail="No files provided")

    # Avoid collisions if two users happen to upload the same file at the
    # same instant. Short UUID keeps the MinIO keys readable.
    batch_id = uuid.uuid4().hex[:8]
    display_name = (batch_name or ", ".join(f.filename for f in files)).strip() or "batch"

    uploaded: list[str] = []
    for f in files:
        # Sanitize: MinIO keys with spaces/slashes can confuse downstream
        # parsing, so keep the basename only and let the user-supplied
        # batch_name carry the friendly label.
        safe_name = os.path.basename(f.filename) or "file"
        object_name = f"{user['id']}/{batch_id}/{safe_name}"

        with tempfile.NamedTemporaryFile(delete=False, suffix=f"_{safe_name}") as tmp:
            tmp.write(await f.read())
            tmp_path = tmp.name

        try:
            upload_file(tmp_path, object_name)
        finally:
            os.remove(tmp_path)
        uploaded.append(object_name)

    logger.info(
        f"Uploaded batch '{display_name}' ({len(uploaded)} file(s)) "
        f"to MinIO under '{user['id']}/{batch_id}/' for user {user['id']}"
    )
    return {
        "status": "uploaded",
        "batch_id": batch_id,
        "batch_name": display_name,
        "object_names": uploaded,
    }


@app.get("/documents")
def list_documents(user: dict = Depends(auth.get_current_user)):
    """Returns only the caller's own documents (summary fields only --
    markdown_text is omitted here since it can be large; use the detail
    endpoint below to fetch it for a single document)."""
    return db.get_documents_for_user(user["id"])


@app.get("/documents/{doc_id}")
def get_document(doc_id: int, user: dict = Depends(auth.get_current_user)):
    """Returns a single document, including its full markdown_text, if it
    belongs to the calling user. Used by the frontend's detail page."""
    doc = db.get_document_for_user(doc_id, user["id"])
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


# ---------------------------------------------------------------------------
# MinIO webhook (automatic trigger on every upload)
# ---------------------------------------------------------------------------

# How long the webhook waits for sibling files to arrive before deciding
# that this is the last file of a batch. Tuned for MinIO's event
# delivery: in practice all sibling events for the same batch arrive
# within a second or two when the client uploads them in parallel, so
# 4 seconds is a comfortable margin without making the user wait long.
BATCH_SETTLE_SECONDS = 4
_pending_batches: set[str] = set()
_pending_lock = __import__("threading").Lock()


def _list_batch_siblings(batch_prefix: str) -> list[str]:
    """Return all object keys under a MinIO prefix. Used by the webhook to
    pick up the rest of the batch that came in alongside the triggering
    upload."""
    keys: list[str] = []
    for obj in MINIO_CLIENT.list_objects(BUCKET_NAME, prefix=batch_prefix, recursive=True):
        keys.append(obj.object_name)
    return sorted(keys)


@app.post("/minio-webhook")
async def minio_webhook(request: dict):
    try:
        records = request.get("Records", [])
        if not records:
            logger.warning("Webhook called with no Records")
            return {"status": "no records"}

        results = []
        for record in records:
            raw_key = record["s3"]["object"]["key"]
            object_name = unquote_plus(raw_key)  # MinIO URL-encodes keys
            logger.info(f"Webhook event for object: raw='{raw_key}' decoded='{object_name}'")

            # Three key shapes can land here:
            #   "{user_id}/{filename}"                  -- single-file /upload
            #   "{user_id}/{batch_id}/{filename}"       -- /upload-batch member
            #   anything else (no numeric top prefix)   -- legacy / test
            user_id = None
            filename = object_name
            batch_prefix = None
            parts = object_name.split("/")
            if len(parts) >= 2 and parts[0].isdigit():
                user_id = int(parts[0])
                if len(parts) >= 3:
                    # batch member: {user_id}/{batch_id}/{filename}
                    batch_id = parts[1]
                    filename = "/".join(parts[2:])
                    batch_prefix = f"{user_id}/{batch_id}/"
                else:
                    # single file: {user_id}/{filename}
                    filename = parts[1]

            if batch_prefix is None:
                # Single-file path: just process this one object now.
                try:
                    doc_id, _ = run_pipeline(user_id, filename, [object_name])
                    results.append({"id": doc_id, "filename": filename, "status": "completed"})
                except Exception as e:
                    logger.error(f"Failed processing {object_name}: {e}")
                    traceback.print_exc()
                    results.append({"filename": filename, "status": "failed", "error": str(e)})
                continue

            # Batch path: claim the batch prefix so only one webhook call
            # does the work. Sibling events for the same prefix will see
            # the prefix already claimed and just drop their key into the
            # result list without re-processing.
            with _pending_lock:
                if batch_prefix in _pending_batches:
                    logger.info(
                        f"Batch '{batch_prefix}' already being processed; "
                        f"this event for {object_name} will be skipped."
                    )
                    results.append({"filename": filename, "status": "skipped-already-in-batch"})
                    continue
                _pending_batches.add(batch_prefix)

            try:
                # Give MinIO time to flush all sibling upload events
                # before we ask for the list of objects in the batch.
                time.sleep(BATCH_SETTLE_SECONDS)
                sibling_keys = _list_batch_siblings(batch_prefix)
                logger.info(
                    f"Batch '{batch_prefix}': {len(sibling_keys)} file(s) "
                    f"after settle: {sibling_keys}"
                )
                if not sibling_keys:
                    # Pathological: prefix vanished. Fall back to this one
                    # object so the user still gets something.
                    sibling_keys = [object_name]

                # The batch's display name is what the user called it
                # (defaults to a comma-joined filename list on the client).
                # We have no way to recover the original comma-joined
                # string server-side, so synthesize a readable label from
                # the individual filenames instead of the prefix.
                visible_names = [k.rsplit("/", 1)[-1] for k in sibling_keys]
                display_name = ", ".join(visible_names)

                try:
                    doc_id, _ = run_pipeline(user_id, display_name, sibling_keys)
                    results.append({
                        "id": doc_id,
                        "filename": display_name,
                        "status": "completed",
                        "batch_size": len(sibling_keys),
                    })
                except Exception as e:
                    logger.error(f"Failed processing batch '{batch_prefix}': {e}")
                    traceback.print_exc()
                    results.append({
                        "filename": display_name,
                        "status": "failed",
                        "error": str(e),
                    })
            finally:
                with _pending_lock:
                    _pending_batches.discard(batch_prefix)

        return {"status": "processed", "results": results}

    except Exception as e:
        logger.error(f"Webhook handler failed: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))