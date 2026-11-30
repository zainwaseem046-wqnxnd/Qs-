"use client";

import * as Menu from "@radix-ui/react-dropdown-menu";
import { Download, FileSpreadsheet, FileText, Sheet } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/toast";
import { ApiError, downloadReport } from "@/lib/api";

const FORMATS = [
  { key: "pdf", label: "PDF", hint: "To print or send", icon: FileText },
  { key: "xlsx", label: "Excel (.xlsx)", hint: "To analyse further", icon: FileSpreadsheet },
  { key: "csv", label: "CSV", hint: "For other systems", icon: Sheet },
] as const;

/** Export button with a format menu. `path` is the API path of the report, without /api/v1 or the format. */
export function ExportMenu({ path, query, label = "Export", size = "md" }: { path: string; query?: Record<string, string | undefined>; label?: string; size?: "sm" | "md" }) {
  const { notify } = useToast();
  const [busy, setBusy] = useState(false);
  const run = async (format: "csv" | "xlsx" | "pdf") => {
    setBusy(true);
    try {
      const name = await downloadReport(path, format, query);
      notify(`Downloaded ${name}`);
    } catch (err) {
      notify(err instanceof ApiError ? err.message : "The export failed. Try again.", "danger");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Menu.Root>
      <Menu.Trigger asChild>
        <Button variant="secondary" size={size} loading={busy}><Download className="size-4" />{label}</Button>
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Content align="end" sideOffset={6} className="z-50 min-w-52 rounded-md border border-border bg-surface p-1 shadow-lg">
          {FORMATS.map((f) => (
            <Menu.Item key={f.key} onSelect={() => void run(f.key)}
              className="flex cursor-pointer items-start gap-2.5 rounded px-2.5 py-2 text-sm text-fg outline-none data-[highlighted]:bg-surface-2">
              <f.icon className="mt-0.5 size-4 text-muted" />
              <span><span className="block font-medium">{f.label}</span><span className="block text-xs text-subtle">{f.hint}</span></span>
            </Menu.Item>
          ))}
        </Menu.Content>
      </Menu.Portal>
    </Menu.Root>
  );
}
