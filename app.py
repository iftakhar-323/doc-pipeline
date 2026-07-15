@app.post("/minio-webhook")
async def minio_webhook(request: dict):
    try:
        records = request.get("Records", [])
        if not records:
            return {"status": "no records"}

        results = []
        for record in records:
            object_name = record["s3"]["object"]["key"]

            local_path = download_file(object_name)
            markdown_text = convert_to_markdown(local_path)
            synthesis_text = synthesize(markdown_text)
            doc_id = insert_document(
                filename=object_name,
                s3_key=object_name,
                synthesis_text=synthesis_text,
                status="completed"
            )
            results.append({"id": doc_id, "filename": object_name})

        return {"status": "processed", "results": results}

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
