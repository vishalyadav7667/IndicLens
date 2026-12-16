"use client";

import React from "react";
import { Trash2, ImageIcon } from "lucide-react";
import { Button } from "@/components/ui/button";

interface ImagePreviewProps {
  file: File;
  previewUrl: string;
  onRemove: () => void;
  disabled?: boolean;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  return `${(kb / 1024).toFixed(2)} MB`;
}

export function ImagePreview({
  file,
  previewUrl,
  onRemove,
  disabled = false,
}: ImagePreviewProps) {
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-3 rounded-md border border-slate-200 bg-slate-50 px-3 py-2">
        <div className="flex min-w-0 items-center gap-2.5">
          <ImageIcon className="h-4 w-4 shrink-0 text-slate-500" />
          <div className="min-w-0">
            <p className="truncate text-xs font-medium text-slate-800">{file.name}</p>
            <p className="text-[11px] text-slate-500">
              {formatBytes(file.size)} &middot; {file.type || "image"}
            </p>
          </div>
        </div>

        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={onRemove}
          disabled={disabled}
          className="text-slate-600 hover:text-red-600"
        >
          <Trash2 className="h-3.5 w-3.5" />
          Remove
        </Button>
      </div>

      <div className="overflow-hidden rounded-md border border-slate-200 bg-slate-100/70">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={previewUrl}
          alt={`Preview of ${file.name}`}
          className="mx-auto max-h-72 w-full object-contain"
        />
      </div>
    </div>
  );
}
