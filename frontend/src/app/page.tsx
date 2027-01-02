"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, Loader2, ScanText, Terminal } from "lucide-react";
import { Header } from "@/components/Header";
import { WorkflowSteps } from "@/components/WorkflowSteps";
import { UploadPanel } from "@/components/UploadPanel";
import { ImagePreview } from "@/components/ImagePreview";
import { LanguageSelector } from "@/components/LanguageSelector";
import { OCRResult } from "@/components/OCRResult";
import { TranslationPanel } from "@/components/TranslationPanel";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import {
  ApiClientError,
  extractTextFromImage,
  fetchBhashiniStatus,
  fetchLanguages,
  translateText,
} from "@/lib/api";
import type {
  BhashiniStatusResponse,
  LanguageCapability,
  LocalOCRRuntimeStatus,
  OCRResponse,
  TranslationResponse,
} from "@/types";

export default function IndicLensWorkspacePage() {
  const [languages, setLanguages] = useState<LanguageCapability[]>([]);
  const [localOcrStatus, setLocalOcrStatus] = useState<LocalOCRRuntimeStatus | null>(null);
  const [bhashiniStatus, setBhashiniStatus] = useState<BhashiniStatusResponse | null>(null);
  const [statusLoading, setStatusLoading] = useState(true);
  const [backendError, setBackendError] = useState<string | null>(null);

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);

  const [sourceLanguage, setSourceLanguage] = useState("en");
  const [targetLanguage, setTargetLanguage] = useState("hi");

  const [isExtracting, setIsExtracting] = useState(false);
  const [ocrError, setOcrError] = useState<string | null>(null);
  const [ocrErrorDetail, setOcrErrorDetail] = useState<string | null>(null);
  const [ocrMeta, setOcrMeta] = useState<OCRResponse | null>(null);
  const [extractedText, setExtractedText] = useState("");
  const [showRawOcr, setShowRawOcr] = useState(false);
  const [isTextEdited, setIsTextEdited] = useState(false);
  const [mismatchAcknowledged, setMismatchAcknowledged] = useState(false);
  const [preservedEditsNotice, setPreservedEditsNotice] = useState<string | null>(null);
  const [pendingExtractConfirm, setPendingExtractConfirm] = useState(false);

  const [isTranslating, setIsTranslating] = useState(false);
  const [translationError, setTranslationError] = useState<string | null>(null);
  const [translationErrorDetail, setTranslationErrorDetail] = useState<string | null>(null);
  const [translationResult, setTranslationResult] = useState<TranslationResponse | null>(null);

  const [liveAnnouncement, setLiveAnnouncement] = useState("");

  const ocrSeqRef = useRef(0);
  const ocrAbortRef = useRef<AbortController | null>(null);
  const translateSeqRef = useRef(0);
  const translateAbortRef = useRef<AbortController | null>(null);

  const invalidateInFlightOcr = useCallback(() => {
    ocrSeqRef.current += 1;
    if (ocrAbortRef.current) {
      ocrAbortRef.current.abort();
      ocrAbortRef.current = null;
    }
    setIsExtracting(false);
  }, []);

  const invalidateInFlightTranslation = useCallback(() => {
    translateSeqRef.current += 1;
    if (translateAbortRef.current) {
      translateAbortRef.current.abort();
      translateAbortRef.current = null;
    }
    setIsTranslating(false);
    setTranslationResult(null);
    setTranslationError(null);
    setTranslationErrorDetail(null);
  }, []);

  const applyRuntimeMetadata = useCallback(
    (
      langRes: Awaited<ReturnType<typeof fetchLanguages>>,
      statusRes: BhashiniStatusResponse
    ) => {
      setLanguages(langRes.languages);
      setLocalOcrStatus(langRes.local_ocr);
      setBhashiniStatus(statusRes);

      const english = langRes.languages.find((l) => l.code === "en");
      const firstInstalled = langRes.languages.find((l) => l.local_ocr_installed);
      if (english?.local_ocr_installed) {
        setSourceLanguage("en");
      } else if (firstInstalled) {
        setSourceLanguage(firstInstalled.code);
      } else {
        setSourceLanguage("en");
      }
    },
    []
  );

  const handleRetryConnection = useCallback(async () => {
    setStatusLoading(true);
    setBackendError(null);
    try {
      const [langRes, statusRes] = await Promise.all([
        fetchLanguages(),
        fetchBhashiniStatus(),
      ]);
      applyRuntimeMetadata(langRes, statusRes);
      setLiveAnnouncement("Connected to IndicLens backend.");
    } catch (err) {
      const message =
        err instanceof ApiClientError
          ? err.message
          : "Unable to connect to the IndicLens backend.";
      setBackendError(message);
    } finally {
      setStatusLoading(false);
    }
  }, [applyRuntimeMetadata]);

  useEffect(() => {
    let cancelled = false;
    Promise.all([fetchLanguages(), fetchBhashiniStatus()])
      .then(([langRes, statusRes]) => {
        if (cancelled) return;
        applyRuntimeMetadata(langRes, statusRes);
        setBackendError(null);
      })
      .catch((err) => {
        if (cancelled) return;
        const message =
          err instanceof ApiClientError
            ? err.message
            : "Unable to connect to the IndicLens backend.";
        setBackendError(message);
      })
      .finally(() => {
        if (!cancelled) {
          setStatusLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [applyRuntimeMetadata]);

  useEffect(() => {
    return () => {
      if (previewUrl) {
        URL.revokeObjectURL(previewUrl);
      }
    };
  }, [previewUrl]);

  useEffect(() => {
    return () => {
      if (ocrAbortRef.current) ocrAbortRef.current.abort();
      if (translateAbortRef.current) translateAbortRef.current.abort();
    };
  }, []);

  const resetDocumentContext = (reason: "changed" | "removed") => {
    invalidateInFlightOcr();
    invalidateInFlightTranslation();
    setOcrMeta(null);
    setShowRawOcr(false);
    setMismatchAcknowledged(false);
    setOcrError(null);
    setOcrErrorDetail(null);
    setPendingExtractConfirm(false);

    if (isTextEdited && extractedText.trim()) {
      setPreservedEditsNotice(
        reason === "removed"
          ? "Image removed. Your manually edited text was preserved."
          : "Document replaced. Your manually edited text was preserved."
      );
    } else {
      setExtractedText("");
      setIsTextEdited(false);
      setPreservedEditsNotice(null);
    }
  };

  const handleFileSelected = (file: File) => {
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
    }
    const nextUrl = URL.createObjectURL(file);
    setSelectedFile(file);
    setPreviewUrl(nextUrl);
    resetDocumentContext("changed");
    setLiveAnnouncement(`Selected image ${file.name}.`);
  };

  const handleRemoveFile = () => {
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
    }
    setSelectedFile(null);
    setPreviewUrl(null);
    resetDocumentContext("removed");
    setLiveAnnouncement("Uploaded image removed.");
  };

  const handleSourceLanguageChange = (code: string) => {
    setSourceLanguage(code);
    setMismatchAcknowledged(false);
    invalidateInFlightTranslation();
  };

  const handleTargetLanguageChange = (code: string) => {
    setTargetLanguage(code);
    invalidateInFlightTranslation();
  };

  const handleTextChange = (value: string) => {
    setExtractedText(value);
    const baseline = ocrMeta?.extracted_text ?? "";
    setIsTextEdited(value !== baseline && value.trim().length > 0);
    if (!value.trim()) {
      setPreservedEditsNotice(null);
      setPendingExtractConfirm(false);
      if (ocrMeta && !selectedFile) {
        setOcrMeta(null);
        setShowRawOcr(false);
      }
    }
    invalidateInFlightTranslation();
  };

  const handleDiscardEdits = () => {
    setExtractedText("");
    setIsTextEdited(false);
    setMismatchAcknowledged(false);
    setPreservedEditsNotice(null);
    setPendingExtractConfirm(false);
    setOcrMeta(null);
    setShowRawOcr(false);
    invalidateInFlightTranslation();
    setLiveAnnouncement("Original text cleared.");
  };

  const runExtraction = async () => {
    if (!selectedFile) return;

    const priorText = extractedText;
    const priorEdited = isTextEdited;

    invalidateInFlightOcr();
    invalidateInFlightTranslation();

    const seq = ++ocrSeqRef.current;
    const controller = new AbortController();
    ocrAbortRef.current = controller;

    // Clear prior OCR metadata/text before extraction so failures never leave stale context
    setOcrMeta(null);
    setExtractedText("");
    setIsTextEdited(false);
    setMismatchAcknowledged(false);
    setPendingExtractConfirm(false);
    setPreservedEditsNotice(null);
    setShowRawOcr(false);
    setIsExtracting(true);
    setOcrError(null);
    setOcrErrorDetail(null);
    setLiveAnnouncement("Extracting text from uploaded image...");

    try {
      const result = await extractTextFromImage(
        selectedFile,
        sourceLanguage,
        controller.signal
      );
      if (seq !== ocrSeqRef.current) return;
      invalidateInFlightTranslation();
      setOcrMeta(result);
      setExtractedText(result.extracted_text);
      setIsTextEdited(false);
      setMismatchAcknowledged(false);
      setLiveAnnouncement(
        `Extracted ${result.character_count} characters in ${result.language_name}.`
      );
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      if (seq !== ocrSeqRef.current) return;
      if (priorEdited && priorText.trim()) {
        setExtractedText(priorText);
        setIsTextEdited(true);
        setPreservedEditsNotice(
          "OCR extraction failed. Your previous manually edited text was restored."
        );
      }
      if (err instanceof ApiClientError) {
        setOcrError(err.message);
        setOcrErrorDetail(err.detail ?? null);
        setLiveAnnouncement(`OCR failed: ${err.message}`);
      } else {
        setOcrError("OCR extraction failed unexpectedly.");
        setLiveAnnouncement("OCR extraction failed unexpectedly.");
      }
    } finally {
      if (seq === ocrSeqRef.current) {
        setIsExtracting(false);
        ocrAbortRef.current = null;
      }
    }
  };

  const handleExtractText = () => {
    if (!selectedFile) return;
    if (isTextEdited && extractedText.trim()) {
      setPendingExtractConfirm(true);
      return;
    }
    void runExtraction();
  };

  const sourceLanguageMismatch = Boolean(
    ocrMeta && extractedText.trim() && sourceLanguage !== ocrMeta.source_language
  );
  const needsMismatchAck = sourceLanguageMismatch && !mismatchAcknowledged;

  const handleTranslate = async () => {
    if (
      isExtracting ||
      !extractedText.trim() ||
      sourceLanguage === targetLanguage ||
      needsMismatchAck
    ) {
      return;
    }

    invalidateInFlightTranslation();
    const seq = ++translateSeqRef.current;
    const controller = new AbortController();
    translateAbortRef.current = controller;

    setIsTranslating(true);
    setTranslationError(null);
    setTranslationErrorDetail(null);
    setLiveAnnouncement("Translating text...");

    try {
      const result = await translateText(
        {
          text: extractedText,
          source_language: sourceLanguage,
          target_language: targetLanguage,
        },
        controller.signal
      );
      if (seq !== translateSeqRef.current) return;
      setTranslationResult(result);
      setLiveAnnouncement(
        result.is_simulated
          ? `Simulated translation to ${result.target_language_name} complete.`
          : `Translation to ${result.target_language_name} complete.`
      );
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      if (seq !== translateSeqRef.current) return;
      if (err instanceof ApiClientError) {
        setTranslationError(err.message);
        setTranslationErrorDetail(err.detail ?? null);
        setLiveAnnouncement(`Translation failed: ${err.message}`);
      } else {
        setTranslationError("Translation request failed unexpectedly.");
        setLiveAnnouncement("Translation request failed unexpectedly.");
      }
    } finally {
      if (seq === translateSeqRef.current) {
        setIsTranslating(false);
        translateAbortRef.current = null;
      }
    }
  };

  const handleClearTranslation = () => {
    invalidateInFlightTranslation();
    setLiveAnnouncement("Translated output cleared.");
  };

  const selectedSourceMeta = languages.find((l) => l.code === sourceLanguage);
  const selectedSourcePackMissing =
    localOcrStatus?.tesseract_installed &&
    selectedSourceMeta &&
    !selectedSourceMeta.local_ocr_installed;

  const sourceLanguageLabel = selectedSourceMeta
    ? `${selectedSourceMeta.name} (${selectedSourceMeta.code})`
    : sourceLanguage;

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-md focus:bg-blue-600 focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-white focus:shadow-md focus:outline-none focus:ring-2 focus:ring-white"
      >
        Skip to main content
      </a>

      <div className="sr-only" aria-live="polite" role="status">
        {liveAnnouncement}
      </div>

      <Header
        bhashiniStatus={bhashiniStatus}
        localOcrStatus={localOcrStatus}
        statusLoading={statusLoading}
        backendError={backendError}
      />

      <main
        id="main-content"
        tabIndex={-1}
        className="mx-auto w-full max-w-7xl flex-1 space-y-5 px-4 py-5 focus:outline-none sm:space-y-6 sm:px-6 sm:py-6"
      >
        <WorkflowSteps
          hasFile={Boolean(selectedFile)}
          hasExtractedText={Boolean(extractedText.trim())}
          hasTranslation={Boolean(translationResult?.translated_text)}
          isExtracting={isExtracting}
          isTranslating={isTranslating}
        />

        {backendError && (
          <div
            role="alert"
            aria-live="assertive"
            className="flex flex-col justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-900 sm:flex-row sm:items-center"
          >
            <div className="flex min-w-0 items-start gap-2.5">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-700" aria-hidden="true" />
              <div className="min-w-0">
                <p className="font-semibold">Backend Connection Error</p>
                <p className="mt-0.5 break-words text-red-800">{backendError}</p>
              </div>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={handleRetryConnection}
              className="shrink-0"
            >
              Retry Connection
            </Button>
          </div>
        )}

        {localOcrStatus && !localOcrStatus.tesseract_installed && (
          <div
            role="status"
            className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900"
          >
            <div className="flex items-start gap-2.5">
              <Terminal className="mt-0.5 h-4 w-4 shrink-0 text-amber-800" aria-hidden="true" />
              <div className="min-w-0 space-y-1">
                <p className="font-semibold">
                  Tesseract OCR is not installed on this machine
                </p>
                <p className="break-words text-amber-900">
                  {localOcrStatus.windows_install_instructions}
                </p>
              </div>
            </div>
          </div>
        )}

        {/* Upload & OCR Configuration Section */}
        <Card>
          <CardHeader className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>Document Upload &amp; OCR Configuration</CardTitle>
            <span className="text-xs text-slate-600">
              Processed in memory &middot; No permanent file storage
            </span>
          </CardHeader>
          <CardContent className="space-y-5">
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-12 lg:gap-6">
              <div className="min-w-0 lg:col-span-7">
                {selectedFile && previewUrl ? (
                  <ImagePreview
                    file={selectedFile}
                    previewUrl={previewUrl}
                    onRemove={handleRemoveFile}
                    disabled={isExtracting}
                  />
                ) : (
                  <UploadPanel onFileSelected={handleFileSelected} disabled={isExtracting} />
                )}
              </div>

              <div className="flex min-w-0 flex-col justify-between space-y-4 rounded-md border border-slate-200 bg-slate-50/70 p-4 lg:col-span-5">
                <div className="space-y-4">
                  <LanguageSelector
                    id="source-language"
                    label="Source Document Language (OCR)"
                    value={sourceLanguage}
                    onChange={handleSourceLanguageChange}
                    languages={languages}
                    mode="ocr"
                    disabled={isExtracting || languages.length === 0}
                    helperText={
                      statusLoading
                        ? "Checking locally installed Tesseract language packs..."
                        : localOcrStatus?.tesseract_installed
                        ? `Installed Tesseract packs: ${
                            localOcrStatus.installed_tesseract_langs.join(", ") || "none"
                          }`
                        : "Local Tesseract runtime not detected."
                    }
                  />

                  {selectedSourcePackMissing && localOcrStatus && (
                    <div
                      role="status"
                      className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900"
                    >
                      <p className="font-medium">
                        Language pack &ldquo;{selectedSourceMeta?.tesseract_code}&rdquo; is not
                        installed locally.
                      </p>
                      <p className="mt-1 break-words text-xs">
                        {localOcrStatus.indic_tessdata_instructions}
                      </p>
                    </div>
                  )}

                  {ocrError && (
                    <div
                      role="alert"
                      aria-live="assertive"
                      className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-2.5 text-xs text-red-800"
                    >
                      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                      <div className="min-w-0 space-y-1">
                        <p className="break-words font-medium">{ocrError}</p>
                        {ocrErrorDetail && (
                          <p className="break-words text-xs text-red-700">{ocrErrorDetail}</p>
                        )}
                      </div>
                    </div>
                  )}

                  {pendingExtractConfirm && (
                    <div
                      role="alert"
                      className="space-y-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-900"
                    >
                      <p className="font-medium">
                        Extracting text from this image will overwrite your edited text.
                      </p>
                      <div className="flex flex-wrap gap-2">
                        <Button
                          type="button"
                          size="sm"
                          onClick={() => void runExtraction()}
                        >
                          Replace &amp; Extract
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => setPendingExtractConfirm(false)}
                        >
                          Cancel
                        </Button>
                      </div>
                    </div>
                  )}
                </div>

                <div className="pt-2">
                  <Button
                    type="button"
                    size="lg"
                    className="w-full"
                    disabled={!selectedFile || isExtracting || Boolean(backendError)}
                    onClick={handleExtractText}
                  >
                    {isExtracting ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                        Extracting Text...
                      </>
                    ) : (
                      <>
                        <ScanText className="h-4 w-4" aria-hidden="true" />
                        Extract Text
                      </>
                    )}
                  </Button>
                </div>
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Side-by-Side Original Text & Translated Text Workspace */}
        <section
          aria-label="OCR and Translation Workspace"
          className="grid grid-cols-1 gap-6 lg:grid-cols-2"
        >
          <OCRResult
            text={extractedText}
            onChangeText={handleTextChange}
            sourceLanguage={sourceLanguage}
            sourceLanguageLabel={sourceLanguageLabel}
            ocrMeta={ocrMeta}
            isExtracting={isExtracting}
            isTextEdited={isTextEdited}
            mismatchAcknowledged={mismatchAcknowledged}
            onMismatchAcknowledgedChange={setMismatchAcknowledged}
            showRaw={showRawOcr}
            onToggleShowRaw={() => setShowRawOcr((prev) => !prev)}
            preservedEditsNotice={preservedEditsNotice}
            onDiscardEdits={handleDiscardEdits}
            onClearText={handleDiscardEdits}
            onCopySuccess={setLiveAnnouncement}
          />

          <TranslationPanel
            languages={languages}
            sourceLanguage={sourceLanguage}
            targetLanguage={targetLanguage}
            onTargetLanguageChange={handleTargetLanguageChange}
            sourceText={extractedText}
            translationResult={translationResult}
            isExtracting={isExtracting}
            isTranslating={isTranslating}
            needsMismatchAck={needsMismatchAck}
            translationError={translationError}
            translationErrorDetail={translationErrorDetail}
            bhashiniStatus={bhashiniStatus}
            onTranslate={() => void handleTranslate()}
            onClear={handleClearTranslation}
            onCopySuccess={setLiveAnnouncement}
          />
        </section>
      </main>

      <footer className="border-t border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-col gap-2 px-4 py-4 text-xs text-slate-600 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="font-semibold text-slate-800">IndicLens</span>
            <span>Next.js &middot; FastAPI &middot; Tesseract OCR &middot; BHASHINI Adapter</span>
            <span className="text-slate-500">
              Independent open-source project (not affiliated with BHASHINI).
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span>
              Integration:{" "}
              {bhashiniStatus?.live_ready
                ? "BHASHINI Dhruva Configured (verified per request)"
                : "BHASHINI Demo / Mock Adapter (awaiting developer credentials)"}
            </span>
            <a
              href="https://bhashini-developer-portal.bhashini.co.in/docs/get-started"
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex min-h-8 items-center rounded px-1.5 py-1 font-medium text-blue-700 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2"
            >
              BHASHINI Docs
            </a>
          </div>
        </div>
      </footer>
    </div>
  );
}
