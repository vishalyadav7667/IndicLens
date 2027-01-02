"use client";

import React from "react";
import { Check } from "lucide-react";

export type WorkflowStepId = "upload" | "extract" | "review" | "translate" | "export";

interface WorkflowStepsProps {
  hasFile: boolean;
  hasExtractedText: boolean;
  hasTranslation: boolean;
  isExtracting: boolean;
  isTranslating: boolean;
}

interface StepItem {
  id: WorkflowStepId;
  number: number;
  label: string;
}

const STEPS: StepItem[] = [
  { id: "upload", number: 1, label: "Upload" },
  { id: "extract", number: 2, label: "Extract" },
  { id: "review", number: 3, label: "Review" },
  { id: "translate", number: 4, label: "Translate" },
  { id: "export", number: 5, label: "Export" },
];

export function WorkflowSteps({
  hasFile,
  hasExtractedText,
  hasTranslation,
  isExtracting,
  isTranslating,
}: WorkflowStepsProps) {
  let activeIndex = 0;
  if (hasTranslation) {
    activeIndex = 4;
  } else if (isTranslating || hasExtractedText) {
    activeIndex = 3;
  } else if (isExtracting) {
    activeIndex = 1;
  } else if (hasFile) {
    activeIndex = 1;
  }

  return (
    <nav
      aria-label="Document workflow progression"
      className="rounded-lg border border-slate-200 bg-white px-4 py-3 shadow-xs"
    >
      <ol className="flex flex-wrap items-center gap-x-3 gap-y-2 sm:justify-between">
        {STEPS.map((step, idx) => {
          const isComplete = idx < activeIndex || (hasTranslation && idx === 4);
          const isCurrent = idx === activeIndex && !isComplete;

          return (
            <li
              key={step.id}
              aria-current={isCurrent ? "step" : undefined}
              className="flex items-center gap-2 text-xs"
            >
              <span
                aria-hidden="true"
                className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-[11px] font-semibold ${
                  isComplete
                    ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                    : isCurrent
                    ? "border-blue-600 bg-blue-600 text-white"
                    : "border-slate-300 bg-slate-50 text-slate-600"
                }`}
              >
                {isComplete ? <Check className="h-3.5 w-3.5" aria-hidden="true" /> : step.number}
              </span>
              <span
                className={`font-medium ${
                  isComplete
                    ? "text-slate-800"
                    : isCurrent
                    ? "text-blue-700"
                    : "text-slate-600"
                }`}
              >
                {step.label}
              </span>
              {idx < STEPS.length - 1 && (
                <span aria-hidden="true" className="hidden text-slate-300 md:inline">
                  /
                </span>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
