"use client";

import React, { useId, useState } from "react";
import { Check, Copy, AlertTriangle, FileText, Info, Eraser } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Textarea } from "@/components/ui/textarea";
import type { OCRResponse } from "@/types";

interface OCRResultProps {
  text: string;
  onChangeText: (value: string) => void;
  sourceLanguage: string;
  sourceLanguageLabel: string;
  ocrMeta: OCRResponse | null;
  isExtracting: boolean;
  isTextEdited: boolean;
  mismatchAcknowledged: boolean;
  onMismatchAcknowledgedChange: (acknowledged: boolean) => void;
  showRaw: boolean;
  onToggleShowRaw: () => void;
  preservedEditsNotice?: string | null;
  onDiscardEdits?: () => void;
  onClearText?: () => void;
  onCopySuccess?: (label: string) => void;
}

const RTL_LANGS = new Set(["ur"]);

export function OCRResult({
  text,
  onChangeText,
  sourceLanguage,
  sourceLanguageLabel,
  ocrMeta,
  isExtracting,
  isTextEdited,
  mismatchAcknowledged,
  onMismatchAcknowledgedChange,
  showRaw,
  onToggleShowRaw,
  preservedEditsNotice,
  onDiscardEdits,
  onClearText,
  onCopySuccess,
}: OCRResultProps) {
  const [copied, setCopied] = useState(false);
  const textareaId = useId();
  const statusId = useId();

  const sourceLanguageMismatch = Boolean(
    ocrMeta && text.trim() && sourceLanguage !== ocrMeta.source_language
  );

  const handleCopy = async () => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      onCopySuccess?.("Original extracted text copied to clipboard.");
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API unavailable
    }
  };

  return (
    <Card className="flex min-w-0 flex-col">
      <CardHeader className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <FileText className="h-4 w-4 shrink-0 text-slate-600" aria-hidden="true" />
          <CardTitle>Original Extracted Text</CardTitle>
          {ocrMeta ? (
            <Badge variant="default" className="max-w-full">
              {ocrMeta.provider} &middot; {ocrMeta.language_name}
            </Badge>
          ) : (
            isTextEdited &&
            text.trim() && <Badge variant="default">Manual Text</Badge>
          )}
          {isTextEdited && text.trim() && <Badge variant="amber">Edited</Badge>}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleCopy}
            disabled={!text.trim()}
            aria-label={copied ? "Copied original extracted text" : "Copy original extracted text"}
          >
            {copied ? (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-700" aria-hidden="true" />
                Copied
              </>
            ) : (
              <>
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                Copy
              </>
            )}
          </Button>
          {onClearText && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={onClearText}
              disabled={!text.trim() || isExtracting}
              aria-label="Clear original extracted text"
            >
              <Eraser className="h-3.5 w-3.5" aria-hidden="true" />
              Clear
            </Button>
          )}
        </div>
      </CardHeader>

      <CardContent className="flex flex-1 flex-col space-y-3">
        {preservedEditsNotice && (
          <div
            role="status"
            className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900"
          >
            <div className="flex min-w-0 items-start gap-2">
              <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <span className="break-words">{preservedEditsNotice}</span>
            </div>
            {onDiscardEdits && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={onDiscardEdits}
                className="min-h-8 px-2.5 text-xs"
              >
                Discard edits
              </Button>
            )}
          </div>
        )}

        {sourceLanguageMismatch && ocrMeta && (
          <div
            role="status"
            className="space-y-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-900"
          >
            <div className="flex items-start gap-2">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <span className="break-words">
                This text was extracted as {ocrMeta.language_name} ({ocrMeta.source_language}), but
                the source selector is now {sourceLanguageLabel}. Re-extract from the image or
                explicitly confirm below before translating.
              </span>
            </div>
            <label className="flex cursor-pointer items-start gap-2 pl-6 font-medium text-amber-950">
              <input
                type="checkbox"
                checked={mismatchAcknowledged}
                onChange={(e) => onMismatchAcknowledgedChange(e.target.checked)}
                className="mt-0.5 h-4 w-4 rounded border-amber-400 text-blue-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-1"
              />
              <span>
                I confirm the text above matches {sourceLanguageLabel} and should be translated as{" "}
                {sourceLanguageLabel}.
              </span>
            </label>
          </div>
        )}

        {ocrMeta?.warning && (
          <div
            role="status"
            className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span className="break-words">{ocrMeta.warning}</span>
          </div>
        )}

        <label htmlFor={textareaId} className="sr-only">
          Original extracted text (editable before translation)
        </label>
        <Textarea
          id={textareaId}
          value={text}
          onChange={(e) => onChangeText(e.target.value)}
          disabled={isExtracting}
          lang={sourceLanguage}
          dir={RTL_LANGS.has(sourceLanguage) ? "rtl" : "ltr"}
          aria-describedby={statusId}
          rows={11}
          placeholder="Upload a document image and click Extract Text, or type/paste text here to edit and translate."
          className="min-h-[240px] flex-1 resize-y break-words font-sans text-sm leading-relaxed"
        />

        <div
          id={statusId}
          className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600"
        >
          <div className="flex flex-wrap items-center gap-2">
            <span>
              {ocrMeta
                ? isTextEdited
                  ? `Manually edited (originally extracted via ${ocrMeta.provider})`
                  : "Editable before translation"
                : isTextEdited && text.trim()
                ? "Manual input (no active OCR extraction)"
                : "Editable before translation"}
            </span>
            {ocrMeta?.normalization_applied && (
              <button
                type="button"
                onClick={onToggleShowRaw}
                aria-expanded={showRaw}
                className="min-h-8 rounded border border-slate-300 bg-slate-50 px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-1 cursor-pointer"
              >
                {showRaw ? "Hide raw OCR" : "Unicode normalized · View raw OCR"}
              </button>
            )}
          </div>
          <span className="tabular-nums">{text.length} characters</span>
        </div>

        {showRaw && ocrMeta?.normalization_applied && (
          <div className="min-w-0 rounded-md border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
            <p className="mb-1.5 font-medium text-slate-800">
              Raw OCR Output ({ocrMeta.raw_extracted_text.length} characters, pre-normalization):
            </p>
            <pre
              lang={ocrMeta.source_language}
              dir={RTL_LANGS.has(ocrMeta.source_language) ? "rtl" : "ltr"}
              className="max-w-full overflow-x-auto whitespace-pre-wrap break-words font-sans text-xs leading-relaxed text-slate-700"
            >
              {ocrMeta.raw_extracted_text}
            </pre>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
