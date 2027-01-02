"use client";

import React, { useId, useRef, useState } from "react";
import { Upload, AlertCircle, FileImage } from "lucide-react";
import { Button } from "@/components/ui/button";

interface UploadPanelProps {
  onFileSelected: (file: File) => void;
  disabled?: boolean;
}

const MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024; // 10 MB
const ALLOWED_MIME_TYPES = new Set(["image/jpeg", "image/jpg", "image/png"]);
const ALLOWED_EXTENSIONS = [".jpg", ".jpeg", ".png"];

export function UploadPanel({ onFileSelected, disabled = false }: UploadPanelProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const inputId = useId();
  const helperId = useId();
  const [isDragging, setIsDragging] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);

  const validateAndSelect = (file: File | undefined) => {
    setValidationError(null);
    if (!file) return;

    const lowerName = file.name.toLowerCase();
    const hasValidExt = ALLOWED_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
    const hasValidMime = file.type ? ALLOWED_MIME_TYPES.has(file.type.toLowerCase()) : true;

    if (!hasValidExt || !hasValidMime) {
      setValidationError(
        "Unsupported file format. Please upload a JPG, JPEG, or PNG image."
      );
      return;
    }

    if (file.size === 0) {
      setValidationError("The selected file is empty.");
      return;
    }

    if (file.size > MAX_FILE_SIZE_BYTES) {
      setValidationError(
        "File exceeds the 10 MB size limit. Please choose a smaller image."
      );
      return;
    }

    onFileSelected(file);
  };

  const handleDrop = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setIsDragging(false);
    if (disabled) return;
    const droppedFile = event.dataTransfer.files?.[0];
    validateAndSelect(droppedFile);
  };

  const handleDragOver = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    if (!disabled) setIsDragging(true);
  };

  const handleDragLeave = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setIsDragging(false);
  };

  const handleInputChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const selected = event.target.files?.[0];
    validateAndSelect(selected);
    event.target.value = "";
  };

  return (
    <div className="space-y-3">
      <div
        onDrop={handleDrop}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        className={`flex flex-col items-center justify-center rounded-md border-2 border-dashed px-4 py-7 text-center transition-colors sm:px-6 sm:py-8 ${
          isDragging
            ? "border-blue-600 bg-blue-50/70"
            : "border-slate-300 bg-slate-50/70 hover:border-slate-400"
        } ${disabled ? "cursor-not-allowed opacity-60" : ""}`}
      >
        <div
          className="mb-3 flex h-10 w-10 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-700 shadow-xs"
          aria-hidden="true"
        >
          <Upload className="h-5 w-5" aria-hidden="true" />
        </div>
        <p className="text-sm font-medium text-slate-900">
          Drag and drop a document image here
        </p>
        <p id={helperId} className="mt-1 text-xs text-slate-600">
          Accepted formats: JPG, JPEG, PNG &middot; Max size: 10 MB
        </p>

        <input
          id={inputId}
          ref={inputRef}
          type="file"
          accept=".jpg,.jpeg,.png,image/jpeg,image/png"
          aria-label="Choose document image file"
          aria-describedby={helperId}
          onChange={handleInputChange}
          className="sr-only"
          disabled={disabled}
        />

        <Button
          type="button"
          variant="outline"
          size="sm"
          className="mt-4"
          disabled={disabled}
          onClick={() => inputRef.current?.click()}
        >
          <FileImage className="h-4 w-4 text-slate-600" aria-hidden="true" />
          Browse File
        </Button>
      </div>

      {validationError && (
        <div
          role="alert"
          aria-live="assertive"
          className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span className="break-words">{validationError}</span>
        </div>
      )}
    </div>
  );
}
