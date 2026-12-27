"use client";

import React, { useState } from "react";
import { Check, Copy, AlertTriangle, FileText, Info } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Textarea } from "@/components/ui/textarea";
import type { OCRResponse } from "@/types";

interface OCRResultProps {
  text: string;
  onChangeText: (value: string) => void;
  ocrMeta: OCRResponse | null;
  isExtracting: boolean;
  showRaw: boolean;
  onToggleShowRaw: () => void;
  preservedEditsNotice?: string | null;
  onDiscardEdits?: () => void;
}

export function OCRResult({
  text,
  onChangeText,
  ocrMeta,
  isExtracting,
  showRaw,
  onToggleShowRaw,
  preservedEditsNotice,
  onDiscardEdits,
}: OCRResultProps) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Fallback ignored if clipboard blocked
    }
  };

  return (
    <Card className="flex min-w-0 flex-col">
      <CardHeader className="flex flex-wrap items-center justify-between gap-2 space-y-0">
        <div className="flex min-w-0 items-center gap-2">
          <FileText className="h-4 w-4 shrink-0 text-slate-500" />
          <CardTitle className="truncate">Original Extracted Text</CardTitle>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {ocrMeta && (
            <Badge variant="default" className="max-w-full truncate">
              {ocrMeta.provider} &middot; {ocrMeta.language_name}
            </Badge>
          )}
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleCopy}
            disabled={!text.trim()}
          >
            {copied ? (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-600" />
                Copied
              </>
            ) : (
              <>
                <Copy className="h-3.5 w-3.5" />
                Copy
              </>
            )}
          </Button>
        </div>
      </CardHeader>

      <CardContent className="flex flex-1 flex-col space-y-3">
        {preservedEditsNotice && (
          <div
            role="status"
            className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800"
          >
            <div className="flex min-w-0 items-start gap-2">
              <Info className="mt-0.5 h-4 w-4 shrink-0" />
              <span className="break-words">{preservedEditsNotice}</span>
            </div>
            {onDiscardEdits && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={onDiscardEdits}
                className="h-7 px-2.5 text-xs"
              >
                Discard edits
              </Button>
            )}
          </div>
        )}

        {ocrMeta?.warning && (
          <div className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span className="break-words">{ocrMeta.warning}</span>
          </div>
        )}

        <Textarea
          value={text}
          onChange={(e) => onChangeText(e.target.value)}
          disabled={isExtracting}
          rows={11}
          placeholder="Upload a document image and click Extract Text, or type/paste text here to edit and translate."
          className="min-h-[240px] flex-1 resize-y break-words font-mono text-[13px] leading-relaxed"
        />

        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
          <div className="flex flex-wrap items-center gap-2">
            <span>Editable before translation</span>
            {ocrMeta?.normalization_applied && (
              <button
                type="button"
                onClick={onToggleShowRaw}
                className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[11px] font-medium text-slate-600 hover:bg-slate-100 cursor-pointer"
              >
                {showRaw ? "Hide raw OCR" : "Unicode normalized · View raw OCR"}
              </button>
            )}
          </div>
          <span className="tabular-nums">{text.length} characters</span>
        </div>

        {showRaw && ocrMeta?.normalization_applied && (
          <div className="min-w-0 rounded-md border border-slate-200 bg-slate-50 p-2.5 text-xs text-slate-600">
            <p className="mb-1 font-medium text-slate-700">
              Raw OCR Output ({ocrMeta.raw_extracted_text.length} characters, pre-normalization):
            </p>
            <pre className="max-w-full overflow-x-auto whitespace-pre-wrap break-all font-mono text-[11px] text-slate-600">
              {ocrMeta.raw_extracted_text}
            </pre>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
