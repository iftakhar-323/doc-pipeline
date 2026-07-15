"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { clearToken } from "@/lib/api";

export default function Navbar() {
  const router = useRouter();

  function handleLogout() {
    clearToken();
    router.replace("/");
  }

  return (
    <nav className="flex items-center justify-between px-6 py-4 border-b border-neutral-800 bg-neutral-950">
      <Link href="/upload" className="font-semibold text-neutral-100">
        Doc Pipeline
      </Link>
      <div className="flex items-center gap-4 text-sm">
        <Link href="/upload" className="text-neutral-400 hover:text-neutral-100">
          Upload
        </Link>
        <Link href="/documents" className="text-neutral-400 hover:text-neutral-100">
          My Documents
        </Link>
        <button
          onClick={handleLogout}
          className="text-neutral-400 hover:text-red-400"
        >
          Logout
        </button>
      </div>
    </nav>
  );
}
