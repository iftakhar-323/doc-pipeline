"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import Navbar from "@/components/Navbar";
import { useRequireAuth } from "@/lib/useRequireAuth";
import { getDocument, DocumentDetail } from "@/lib/api";

type Tab = "markdown" | "analysis";

// react-markdown's default urlTransform strips "data:" URIs for security
// (it only whitelists http/https/mailto/etc by default). Our backend embeds
// images as base64 data:image/... URIs, so we need to explicitly allow that
// scheme through -- otherwise every <img src="data:..."> gets blanked to "".
function allowDataUri(uri: string): string {
  if (uri.startsWith("data:image/")) return uri;
  // fall back to react-markdown's normal safe-scheme behavior for everything else
  return /^(https?:|mailto:|tel:|#)/i.test(uri) ? uri : "";
}

export default function DocumentDetailPage() {
  const ready = useRequireAuth();
  const params = useParams();
  const id = Number(params.id);

  const [doc, setDoc] = useState<DocumentDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("analysis");

  useEffect(() => {
    if (!ready) return;
    if (!Number.isFinite(id)) {
      setError("Invalid document id");
      setLoading(false);
      return;
    }
    getDocument(id)
      .then(setDoc)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load"))
      .finally(() => setLoading(false));
  }, [ready, id]);

  if (!ready) return null;

  return (
    <div className="min-h-screen bg-neutral-950">
      <Navbar />
      <div className="max-w-3xl mx-auto px-6 py-12">
        {loading && <p className="text-neutral-500">Loading…</p>}
        {error && <p className="text-red-400">{error}</p>}

        {doc && (
          <>
            <h1 className="text-2xl font-semibold text-neutral-100 mb-1 break-words">
              {doc.filename}
            </h1>
            <p className="text-sm text-neutral-500 mb-6">
              {new Date(doc.created_at).toLocaleString()}
            </p>

            <div className="flex gap-2 mb-6 border-b border-neutral-800">
              <TabButton active={tab === "analysis"} onClick={() => setTab("analysis")}>
                Analysis
              </TabButton>
              <TabButton active={tab === "markdown"} onClick={() => setTab("markdown")}>
                Converted Document
              </TabButton>
            </div>

            {tab === "analysis" && (
              <article className="prose prose-invert prose-neutral max-w-none">
                <ReactMarkdown remarkPlugins={[remarkGfm]} urlTransform={allowDataUri}>
                  {doc.synthesis_text}
                </ReactMarkdown>
              </article>
            )}

            {tab === "markdown" && (
              <article className="prose prose-invert prose-neutral max-w-none">
                {/* Images come through as ![alt](data:image/...;base64,...) from the
                    backend. allowDataUri lets react-markdown's sanitizer pass these
                    through -- by default it strips "data:" URIs entirely. */}
                <ReactMarkdown remarkPlugins={[remarkGfm]} urlTransform={allowDataUri}>
                  {doc.markdown_text}
                </ReactMarkdown>
              </article>
            )}
          </>
        )}
      </div>
    </div>
  );
}

function TabButton({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      className={
        "px-4 py-2 text-sm font-medium border-b-2 transition " +
        (active
          ? "border-blue-500 text-neutral-100"
          : "border-transparent text-neutral-500 hover:text-neutral-300")
      }
    >
      {children}
    </button>
  );
}
