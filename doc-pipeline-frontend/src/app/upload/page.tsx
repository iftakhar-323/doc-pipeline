"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import Navbar from "@/components/Navbar";
import { useRequireAuth } from "@/lib/useRequireAuth";
import { listDocuments, uploadBatch, uploadDocument } from "@/lib/api";

type Stage = "idle" | "uploading" | "processing" | "error";

const ACCEPT = ".pdf,.docx,.pptx,.png,.jpg,.jpeg";

export default function UploadPage() {
  const ready = useRequireAuth();
  const router = useRouter();
  const [stage, setStage] = useState<Stage>("idle");
  const [files, setFiles] = useState<File[]>([]);
  const [batchName, setBatchName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  if (!ready) return null;

  function addFiles(picked: FileList | File[] | null) {
    if (!picked) return;
    const incoming = Array.from(picked);
    if (incoming.length === 0) return;

    setFiles((prev) => {
      const seen = new Set(prev.map((f) => `${f.name}|${f.size}|${f.lastModified}`));
      const merged = [...prev];
      for (const f of incoming) {
        const key = `${f.name}|${f.size}|${f.lastModified}`;
        if (!seen.has(key)) {
          merged.push(f);
          seen.add(key);
        }
      }
      return merged;
    });
    setError(null);
    if (stage === "error" || stage === "idle") setStage("idle");
  }

  function removeFile(idx: number) {
    setFiles((prev) => prev.filter((_, i) => i !== idx));
  }

  async function handleUpload() {
    if (files.length === 0) return;
    setError(null);
    setStage("uploading");

    try {
      if (files.length === 1) {
        await uploadDocument(files[0]);
      } else {
        await uploadBatch(files, batchName.trim() || undefined);
      }
      setStage("processing");
      await pollUntilProcessed();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
      setStage("error");
    }
  }

  async function pollUntilProcessed() {
    const maxAttempts = 60; // ~3 minutes at 3s intervals
    let baseline = 0;
    try {
      const initial = await listDocuments();
      baseline = initial.reduce((m, d) => Math.max(m, d.id), 0);
    } catch {
      baseline = 0;
    }
    for (let attempt = 0; attempt < maxAttempts; attempt++) {
      await new Promise((r) => setTimeout(r, 3000));
      let docs;
      try {
        docs = await listDocuments();
      } catch {
        continue;
      }
      const fresh = docs
        .filter((d) => d.id > baseline && d.status === "completed")
        .sort((a, b) => b.id - a.id);
      if (fresh.length > 0) {
        router.push(`/documents/${fresh[0].id}`);
        return;
      }
    }
    setError("Processing is taking longer than expected. Check 'My Documents' shortly.");
    setStage("error");
  }

  function onDrop(e: React.DragEvent) {
    e.preventDefault();
    addFiles(e.dataTransfer.files);
  }

  return (
    <div className="min-h-screen bg-neutral-950">
      <Navbar />
      <div className="max-w-2xl mx-auto px-6 py-16">
        <h1 className="text-2xl font-semibold text-neutral-100 mb-2">
          Upload documents
        </h1>
        <p className="text-neutral-500 mb-8">
          PDF, DOCX, PPTX, or an image. Drop several files at once and
          they&apos;ll be merged into one combined document.
        </p>

        <div
          onDragOver={(e) => e.preventDefault()}
          onDrop={onDrop}
          onClick={() => inputRef.current?.click()}
          className="border-2 border-dashed border-neutral-700 hover:border-blue-600 rounded-xl p-12 text-center cursor-pointer transition"
        >
          <input
            ref={inputRef}
            type="file"
            className="hidden"
            accept={ACCEPT}
            multiple
            onChange={(e) => {
              addFiles(e.target.files);
              if (inputRef.current) inputRef.current.value = "";
            }}
          />
          <p className="text-neutral-400">
            Drag &amp; drop one or more files here, or click to browse
          </p>
          <p className="text-xs text-neutral-600 mt-2">{ACCEPT}</p>
        </div>

        {files.length > 0 && (
          <div className="mt-6 bg-neutral-900 border border-neutral-800 rounded-xl p-5">
            <div className="flex items-center justify-between mb-3">
              <p className="text-sm text-neutral-400">
                {files.length} file{files.length === 1 ? "" : "s"} selected
              </p>
              <button
                type="button"
                onClick={() => setFiles([])}
                className="text-xs text-neutral-500 hover:text-red-400"
              >
                Clear all
              </button>
            </div>

            <ul className="space-y-1.5 mb-4 max-h-48 overflow-y-auto">
              {files.map((f, i) => (
                <li
                  key={`${f.name}-${i}`}
                  className="flex items-center justify-between text-sm bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2"
                >
                  <span className="truncate text-neutral-200">{f.name}</span>
                  <span className="flex items-center gap-3 shrink-0">
                    <span className="text-xs text-neutral-500">
                      {(f.size / 1024).toFixed(1)} KB
                    </span>
                    <button
                      type="button"
                      onClick={() => removeFile(i)}
                      className="text-neutral-500 hover:text-red-400"
                      aria-label={`Remove ${f.name}`}
                    >
                      ×
                    </button>
                  </span>
                </li>
              ))}
            </ul>

            {files.length > 1 && (
              <div className="mb-4">
                <label className="block text-sm text-neutral-400 mb-1">
                  Batch name (optional)
                </label>
                <input
                  type="text"
                  value={batchName}
                  onChange={(e) => setBatchName(e.target.value)}
                  placeholder="e.g. Q3 Research Notes"
                  className="w-full bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2 text-neutral-100 text-sm focus:outline-none focus:border-blue-600"
                />
              </div>
            )}

            <button
              type="button"
              onClick={handleUpload}
              disabled={stage === "uploading" || stage === "processing"}
              className="w-full bg-blue-600 hover:bg-blue-500 disabled:bg-neutral-700 disabled:text-neutral-500 text-white font-medium rounded-lg py-2 transition"
            >
              {stage === "uploading"
                ? "Uploading…"
                : stage === "processing"
                ? "Processing…"
                : files.length === 1
                ? "Upload 1 file"
                : `Upload ${files.length} files`}
            </button>
          </div>
        )}

        {stage !== "idle" && files.length > 0 && (
          <div className="mt-6 bg-neutral-900 border border-neutral-800 rounded-xl p-6">
            <p className="text-sm text-neutral-400 mb-2">
              {files.length === 1
                ? files[0].name
                : `${files.length} files: ${files
                    .slice(0, 3)
                    .map((f) => f.name)
                    .join(", ")}${files.length > 3 ? ", …" : ""}`}
            </p>
            {stage === "uploading" && (
              <StatusRow label="Uploading…" active />
            )}
            {stage === "processing" && (
              <>
                <StatusRow label="Uploaded" done />
                <StatusRow
                  label={
                    files.length === 1
                      ? "Converting & analyzing…"
                      : "Converting all files & analyzing combined document…"
                  }
                  active
                />
              </>
            )}
            {stage === "error" && (
              <p className="text-sm text-red-400">{error}</p>
            )}
          </div>
        )}

        {stage === "error" && files.length === 0 && (
          <p className="mt-4 text-sm text-red-400">{error}</p>
        )}
      </div>
    </div>
  );
}

function StatusRow({
  label,
  active,
  done,
}: {
  label: string;
  active?: boolean;
  done?: boolean;
}) {
  return (
    <div className="flex items-center gap-3 py-1.5">
      <span
        className={
          "h-2.5 w-2.5 rounded-full " +
          (done
            ? "bg-green-500"
            : active
            ? "bg-blue-500 animate-pulse"
            : "bg-neutral-700")
        }
      />
      <span className={done ? "text-neutral-400" : "text-neutral-200"}>
        {label}
      </span>
    </div>
  );
}
