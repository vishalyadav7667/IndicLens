"use client";

import React from "react";
import { FileScan, ExternalLink } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import type { BhashiniStatusResponse, LocalOCRRuntimeStatus } from "@/types";

interface HeaderProps {
  bhashiniStatus: BhashiniStatusResponse | null;
  localOcrStatus: LocalOCRRuntimeStatus | null;
  statusLoading: boolean;
  backendError: string | null;
}

const GITHUB_URL = process.env.NEXT_PUBLIC_GITHUB_URL?.trim();

export function Header({
  bhashiniStatus,
  localOcrStatus,
  statusLoading,
  backendError,
}: HeaderProps) {
  const isLiveReady = bhashiniStatus?.mode === "live" && bhashiniStatus?.live_ready;
  const isLiveUnconfigured = bhashiniStatus?.mode === "live" && !bhashiniStatus?.live_ready;

  return (
    <header className="border-b border-slate-200 bg-white">
      <div className="mx-auto flex max-w-7xl flex-col gap-3 px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between sm:px-6">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-blue-600 text-white shadow-xs">
            <FileScan className="h-5 w-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-base font-semibold tracking-tight text-slate-900">
                IndicLens
              </h1>
              <span className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[11px] font-medium text-slate-600">
                MVP
              </span>
            </div>
            <p className="text-xs text-slate-500">
              Indian Language Document Intelligence
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {statusLoading ? (
            <Badge variant="default">Checking integration status...</Badge>
          ) : backendError ? (
            <Badge variant="red">Backend Offline</Badge>
          ) : (
            <>
              {localOcrStatus && (
                <Badge variant={localOcrStatus.tesseract_installed ? "emerald" : "amber"}>
                  <span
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
                  variant={
                    isLiveReady ? "blue" : isLiveUnconfigured ? "amber" : "default"
                  }
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      isLiveReady
                        ? "bg-blue-600"
                        : isLiveUnconfigured
                        ? "bg-amber-600"
                        : "bg-slate-500"
                    }`}
                  />
                  {isLiveReady
                    ? "Translation: BHASHINI Live"
                    : isLiveUnconfigured
                    ? "BHASHINI Live (Incomplete Config)"
                    : "Translation: Local / Mock Mode"}
                </Badge>
              )}
            </>
          )}

          {GITHUB_URL && (
            <a
              href={GITHUB_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50 hover:text-slate-900"
            >
              GitHub
              <ExternalLink className="h-3 w-3" />
            </a>
          )}
        </div>
      </div>
    </header>
  );
}
