"use client";

import React from "react";
import { ExternalLink } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import type { BhashiniStatusResponse, LocalOCRRuntimeStatus } from "@/types";

interface HeaderProps {
  bhashiniStatus: BhashiniStatusResponse | null;
  localOcrStatus: LocalOCRRuntimeStatus | null;
  statusLoading: boolean;
  backendError: string | null;
}

const GITHUB_URL =
  process.env.NEXT_PUBLIC_GITHUB_URL?.trim() ||
  "https://github.com/vishalyadav7667/IndicLens";

export function Header({
  bhashiniStatus,
  localOcrStatus,
  statusLoading,
  backendError,
}: HeaderProps) {
  const isLiveConfigured =
    bhashiniStatus?.mode === "live" &&
    Boolean(bhashiniStatus?.translation_live_configured ?? bhashiniStatus?.live_ready);
  const isLiveUnconfigured =
    bhashiniStatus?.mode === "live" &&
    !(bhashiniStatus?.translation_live_configured ?? bhashiniStatus?.live_ready);

  return (
    <header className="border-b border-slate-200 bg-white">
      <div className="mx-auto flex max-w-7xl flex-col gap-3 px-4 py-3.5 sm:px-6 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex min-w-0 items-center gap-3">
          <div
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-blue-700/20 bg-blue-600 text-white shadow-xs"
            aria-hidden="true"
          >
            {/* Bespoke IndicLens optical frame + lens mark */}
            <svg
              viewBox="0 0 24 24"
              fill="none"
              className="h-5 w-5"
              stroke="currentColor"
              strokeWidth="1.9"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M4 7V5a1 1 0 0 1 1-1h3" />
              <path d="M20 7V5a1 1 0 0 0-1-1h-3" />
              <path d="M4 17v2a1 1 0 0 0 1 1h3" />
              <path d="M20 17v2a1 1 0 0 1-1 1h-3" />
              <circle cx="11.5" cy="11.5" r="4" />
              <path d="M14.5 14.5 17 17" />
            </svg>
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-base font-semibold tracking-tight text-slate-900 sm:text-lg">
                IndicLens
              </h1>
              <span className="rounded border border-slate-200 bg-slate-100 px-1.5 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-slate-700">
                MVP
              </span>
            </div>
            <p className="text-xs text-slate-600">
              Multilingual Document OCR &amp; Translation Workspace
            </p>
          </div>
        </div>

        <div
          className="flex flex-wrap items-center gap-2"
          role="status"
          aria-live="polite"
          aria-label="Service integration status"
        >
          {statusLoading ? (
            <Badge variant="default">Checking integration status...</Badge>
          ) : backendError ? (
            <Badge variant="red">Backend Offline</Badge>
          ) : (
            <>
              {localOcrStatus && (
                <Badge variant={localOcrStatus.tesseract_installed ? "emerald" : "amber"}>
                  <span
                    aria-hidden="true"
                    className={`h-1.5 w-1.5 rounded-full ${
                      localOcrStatus.tesseract_installed ? "bg-emerald-600" : "bg-amber-600"
                    }`}
                  />
                  {localOcrStatus.tesseract_installed
                    ? `Local OCR: Tesseract (${localOcrStatus.installed_tesseract_langs.length} lang${
                        localOcrStatus.installed_tesseract_langs.length === 1 ? "" : "s"
                      })`
                    : "Local OCR: Tesseract Missing"}
                </Badge>
              )}

              {bhashiniStatus && (
                <Badge
                  title={bhashiniStatus.message}
                  variant={
                    isLiveConfigured ? "blue" : isLiveUnconfigured ? "amber" : "default"
                  }
                >
                  <span
                    aria-hidden="true"
                    className={`h-1.5 w-1.5 rounded-full ${
                      isLiveConfigured
                        ? "bg-blue-600"
                        : isLiveUnconfigured
                        ? "bg-amber-600"
                        : "bg-slate-600"
                    }`}
                  />
                  {isLiveConfigured
                    ? bhashiniStatus.live_verified
                      ? "Translation: BHASHINI Live"
                      : "BHASHINI: Configured (Unverified)"
                    : isLiveUnconfigured
                    ? "BHASHINI: Incomplete Config"
                    : "Translation: Demo / Mock Mode"}
                </Badge>
              )}
            </>
          )}

          {GITHUB_URL && (
            <a
              href={GITHUB_URL}
              target="_blank"
              rel="noopener noreferrer"
              aria-label="View IndicLens repository on GitHub (opens in new tab)"
              className="inline-flex min-h-9 items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 shadow-xs transition-colors hover:bg-slate-50 hover:text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
            >
              GitHub
              <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
            </a>
          )}
        </div>
      </div>
    </header>
  );
}
