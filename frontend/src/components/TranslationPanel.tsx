"use client";

import React, { useState } from "react";
import {
  Languages,
  Copy,
  Check,
  Download,
  Eraser,
  ArrowRight,
  Loader2,
  AlertCircle,
  Info,
} from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Textarea } from "@/components/ui/textarea";
import { LanguageSelector } from "@/components/LanguageSelector";
import type {
  BhashiniStatusResponse,
  LanguageCapability,
  TranslationResponse,
} from "@/types";

interface TranslationPanelProps {
  languages: LanguageCapability[];
  sourceLanguage: string;
  targetLanguage: string;
  onTargetLanguageChange: (code: string) => void;
  sourceText: string;
  translationResult: TranslationResponse | null;
  isTranslating: boolean;
  translationError: string | null;
  translationErrorDetail: string | null;
  bhashiniStatus: BhashiniStatusResponse | null;
  onTranslate: () => void;
  onClear: () => void;
}

export function TranslationPanel({
  languages,
  sourceLanguage,
  targetLanguage,
  onTargetLanguageChange,
  sourceText,
  translationResult,
  isTranslating,
  translationError,
  translationErrorDetail,
  bhashiniStatus,
  onTranslate,
  onClear,
}: TranslationPanelProps) {
  const [copied, setCopied] = useState(false);

  const srcLangObj = languages.find((l) => l.code === sourceLanguage);
  const tgtLangObj = languages.find((l) => l.code === targetLanguage);
  const isSameLanguage = Boolean(sourceLanguage && targetLanguage && sourceLanguage === targetLanguage);

  const handleCopy = async () => {
    if (!translationResult?.translated_text) return;
    try {
      await navigator.clipboard.writeText(translationResult.translated_text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API unavailable
    }
  };

  const handleDownloadTxt = () => {
    if (!translationResult?.translated_text) return;
    const blob = new Blob([translationResult.translated_text], {
      type: "text/plain;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `indiclens-translation-${translationResult.target_language}.txt`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  return (
    <Card className="flex min-w-0 flex-col">
      <CardHeader className="flex flex-wrap items-center justify-between gap-2 space-y-0">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <Languages className="h-4 w-4 shrink-0 text-slate-500" />
          <CardTitle>Translated Output</CardTitle>
          {translationResult && (
            <Badge variant={translationResult.is_simulated ? "amber" : "blue"}>
              {translationResult.is_simulated ? "DEMO / SIMULATED" : "BHASHINI Live"}
            </Badge>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleCopy}
            disabled={!translationResult?.translated_text}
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
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleDownloadTxt}
            disabled={!translationResult?.translated_text}
          >
            <Download className="h-3.5 w-3.5" />
            Download TXT
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={onClear}
            disabled={!translationResult && !translationError}
          >
            <Eraser className="h-3.5 w-3.5" />
            Clear
          </Button>
        </div>
      </CardHeader>

      <CardContent className="flex flex-1 flex-col space-y-4">
        <div className="grid grid-cols-1 gap-3 rounded-md border border-slate-200 bg-slate-50/70 p-3 sm:grid-cols-[1fr_auto] sm:items-end">
          <LanguageSelector
            id="target-language"
            label="Target Indian Language"
            value={targetLanguage}
            onChange={onTargetLanguageChange}
            languages={languages}
            mode="translation"
            disabled={isTranslating || languages.length === 0}
          />
          <Button
            type="button"
            onClick={onTranslate}
            disabled={
              isTranslating ||
              !sourceText.trim() ||
              languages.length === 0 ||
              isSameLanguage
            }
            className="w-full sm:w-auto"
          >
            {isTranslating ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Translating...
              </>
            ) : (
              <>
                <Languages className="h-4 w-4" />
                Translate
              </>
            )}
          </Button>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
          <span className="font-medium text-slate-700">
            {srcLangObj ? `${srcLangObj.name} (${srcLangObj.code})` : sourceLanguage}
          </span>
          <ArrowRight className="h-3.5 w-3.5 text-slate-400" />
          <span className="font-medium text-slate-700">
            {tgtLangObj ? `${tgtLangObj.name} (${tgtLangObj.code})` : targetLanguage}
          </span>
        </div>

        {isSameLanguage && (
          <div
            role="status"
            className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800"
          >
            <Info className="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              Source and target languages are both set to{" "}
              {tgtLangObj ? `${tgtLangObj.name} (${tgtLangObj.code})` : targetLanguage}.
              Select a different target language to translate.
            </span>
          </div>
        )}

        {bhashiniStatus && !bhashiniStatus.live_ready && (
          <div className="flex items-start gap-2 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700">
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-blue-600" />
            <span>
              Live BHASHINI translation is not configured yet. Register for developer access
              and add your API credentials to enable live translation.
            </span>
          </div>
        )}

        {translationError && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <div className="min-w-0 space-y-1">
              <p className="break-words font-medium">{translationError}</p>
              {translationErrorDetail && (
                <p className="break-words text-red-600">{translationErrorDetail}</p>
              )}
            </div>
          </div>
        )}

        <Textarea
          readOnly
          value={translationResult?.translated_text ?? ""}
          rows={9}
          placeholder="Translated text will appear here."
          className="min-h-[190px] flex-1 resize-y break-words bg-slate-50/50 font-sans text-sm leading-relaxed"
        />

        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
          <span className="min-w-0 break-words">
            {translationResult
              ? `Provider: ${translationResult.provider}`
              : "Waiting for translation"}
          </span>
          <span className="tabular-nums">
            {translationResult ? `${translationResult.translated_text.length} characters` : "0 characters"}
          </span>
        </div>
      </CardContent>
    </Card>
  );
}
