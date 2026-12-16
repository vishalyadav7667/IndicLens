"use client";

import React from "react";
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
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-xs font-medium text-slate-700">
        {label}
      </label>
      <select
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
        className="flex h-9 w-full rounded-md border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-900 shadow-xs focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/20 disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-500"
      >
        {languages.map((lang) => {
          const suffix =
            mode === "ocr"
              ? lang.local_ocr_installed
                ? `(${lang.tesseract_code} installed)`
                : `(${lang.tesseract_code} not installed)`
              : lang.bhashini_live_translation_configured
              ? "(BHASHINI live)"
              : "(demo mode)";

          return (
            <option key={lang.code} value={lang.code}>
              {lang.name} — {lang.native_name} {suffix}
            </option>
          );
        })}
      </select>
      {helperText && <p className="text-[11px] text-slate-500">{helperText}</p>}
    </div>
  );
}
