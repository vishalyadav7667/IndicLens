"use client";

import React, { useId } from "react";
import type { LanguageCapability } from "@/types";

interface LanguageSelectorProps {
  id: string;
  label: string;
  value: string;
  onChange: (code: string) => void;
  languages: LanguageCapability[];
  mode: "ocr" | "translation";
  disabled?: boolean;
  helperText?: string;
}

export function LanguageSelector({
  id,
  label,
  value,
  onChange,
  languages,
  mode,
  disabled = false,
  helperText,
}: LanguageSelectorProps) {
  const helperId = useId();
  const installedOcr = languages.filter((lang) => lang.local_ocr_installed);
  const unavailableOcr = languages.filter((lang) => !lang.local_ocr_installed);

  return (
    <div className="min-w-0 space-y-1.5">
      <label htmlFor={id} className="block text-xs font-semibold text-slate-800">
        {label}
      </label>
      <select
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
        aria-describedby={helperText ? helperId : undefined}
        className="flex min-h-10 w-full min-w-0 rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 shadow-xs focus-visible:border-blue-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-1 disabled:cursor-not-allowed disabled:bg-slate-100 disabled:text-slate-600"
      >
        {mode === "ocr" && installedOcr.length > 0 ? (
          <>
            <optgroup label="Installed locally (ready for OCR)">
              {installedOcr.map((lang) => (
                <option key={lang.code} value={lang.code}>
                  {lang.name} — {lang.native_name} ({lang.tesseract_code} installed)
                </option>
              ))}
            </optgroup>
            {unavailableOcr.length > 0 && (
              <optgroup label="Not installed locally (requires Tesseract pack)">
                {unavailableOcr.map((lang) => (
                  <option key={lang.code} value={lang.code}>
                    {lang.name} — {lang.native_name} ({lang.tesseract_code} not installed)
                  </option>
                ))}
              </optgroup>
            )}
          </>
        ) : (
          languages.map((lang) => {
            const suffix =
              mode === "ocr"
                ? lang.local_ocr_installed
                  ? `(${lang.tesseract_code} installed)`
                  : `(${lang.tesseract_code} not installed)`
                : lang.bhashini_live_translation_configured
                ? "(BHASHINI configured)"
                : "(demo mode)";

            return (
              <option key={lang.code} value={lang.code}>
                {lang.name} — {lang.native_name} {suffix}
              </option>
            );
          })
        )}
      </select>
      {helperText && (
        <p id={helperId} className="break-words text-xs text-slate-600">
          {helperText}
        </p>
      )}
    </div>
  );
}
