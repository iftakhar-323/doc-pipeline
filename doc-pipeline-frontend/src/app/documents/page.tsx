"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import Navbar from "@/components/Navbar";
import { useRequireAuth } from "@/lib/useRequireAuth";
import { listDocuments, DocumentSummary } from "@/lib/api";

export default function DocumentsPage() {
  const ready = useRequireAuth();
  const [docs, setDocs] = useState<DocumentSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!ready) return;
    listDocuments()
      .then(setDocs)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load"))
      .finally(() => setLoading(false));
  }, [ready]);

  if (!ready) return null;

  return (
    <div className="min-h-screen bg-neutral-950">
      <Navbar />
      <div className="max-w-3xl mx-auto px-6 py-16">
        <h1 className="text-2xl font-semibold text-neutral-100 mb-8">
          My Documents
        </h1>

        {loading && <p className="text-neutral-500">Loading…</p>}
        {error && <p className="text-red-400">{error}</p>}

        {!loading && docs.length === 0 && (
          <p className="text-neutral-500">
            No documents yet.{" "}
            <Link href="/upload" className="text-blue-500 hover:underline">
              Upload one
            </Link>
            .
          </p>
        )}

        <div className="space-y-3">
          {docs.map((doc) => (
            <Link
              key={doc.id}
              href={`/documents/${doc.id}`}
              className="block bg-neutral-900 border border-neutral-800 hover:border-neutral-600 rounded-xl px-5 py-4 transition"
            >
              <div className="flex items-center justify-between">
                <span className="text-neutral-100 font-medium truncate">
                  {doc.filename}
                </span>
                <span
                  className={
                    "text-xs px-2 py-0.5 rounded-full " +
                    (doc.status === "completed"
                      ? "bg-green-950 text-green-400 border border-green-900"
                      : "bg-yellow-950 text-yellow-400 border border-yellow-900")
                  }
                >
                  {doc.status}
                </span>
              </div>
              <p className="text-sm text-neutral-500 mt-1">
                {new Date(doc.created_at).toLocaleString()}
              </p>
            </Link>
          ))}
        </div>
      </div>
    </div>
  );
}
