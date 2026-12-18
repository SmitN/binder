"use client";

import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { DOC_TYPE_LABELS } from "@/lib/format";
import { DOC_TYPES, type DocType } from "@/lib/types";

export function DocTypeSelect({
  id,
  value,
  onChange,
  exclude = [],
}: {
  id?: string;
  value: DocType | "";
  onChange: (t: DocType) => void;
  exclude?: DocType[];
}) {
  return (
    <Select value={value || undefined} onValueChange={(v) => onChange(v as DocType)}>
      <SelectTrigger id={id}>
        <SelectValue placeholder="Choose a document type" />
      </SelectTrigger>
      <SelectContent className="max-h-72">
        {DOC_TYPES.filter((t) => !exclude.includes(t)).map((t) => (
          <SelectItem key={t} value={t}>
            {DOC_TYPE_LABELS[t]}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
