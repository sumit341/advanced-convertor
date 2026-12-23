"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity, ArrowDownToLine, ArrowRight, AudioLines, BookOpen,
  Clock3, CloudUpload, FileArchive, FileImage, FileSpreadsheet,
  FileText, Film, Gauge, HardDrive, LayoutDashboard, LifeBuoy,
  LockKeyhole, Menu, RefreshCw, Settings2, ShieldCheck, Sparkles,
  X, CheckCircle2, AlertCircle, Loader2, Download, FileAudio,
} from "lucide-react";

type ServiceState = "checking" | "online" | "offline";
type JobStatus = "queued" | "processing" | "completed" | "failed" | "cancelled";

type SystemStatus = {
  api: ServiceState;
  database: ServiceState;
  checkedAt: string | null;
};

type ConversionRoute = {
  source: string;
  target: string;
  engine: string;
  adapter: string;
};

type Engine = {
  name: string;
  executable: string;
  purpose: string;
  available: boolean;
};

type Capabilities = {
  categories: Record<string, { extension: string; category: string; label: string }[]>;
  engines: Engine[];
  registered_routes: ConversionRoute[];
  format_count: number;
  route_count: number;
};

type ConversionJob = {
  job_id: string;
  status: JobStatus;
  source_format: string;
  target_format: string;
  input_size_bytes: number;
  output_size_bytes?: number | null;
  error_code?: string | null;
  original_filename?: string;
  created_at?: string | null;
  completed_at?: string | null;
  assets?: {
    role: string;
    filename: string;
    format: string;
    size_bytes: number;
    sha256: string;
  }[];
  download_url?: string | null;
};

type JobHistoryResponse = {
  items: ConversionJob[];
  total: number;
  active_count: number;
  limit: number;
  offset: number;
};

const categories = [
  { name: "Documents", key: "documents", detail: "PDF, DOCX and text formats", icon: FileText },
  { name: "Images", key: "images", detail: "Raster and vector images", icon: FileImage },
  { name: "Spreadsheets", key: "spreadsheets", detail: "Workbook and tabular files", icon: FileSpreadsheet },
  { name: "Presentations", key: "presentations", detail: "Slides and presentation files", icon: LayoutDashboard },
  { name: "Video", key: "video", detail: "Video and media containers", icon: Film },
  { name: "Audio", key: "audio", detail: "Audio and sound formats", icon: AudioLines },
  { name: "Archives", key: "archives", detail: "ZIP and TAR archives", icon: FileArchive },
  { name: "eBooks", key: "ebooks", detail: "Digital books and publications", icon: BookOpen },
];

async function apiRequest<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...options,
    cache: "no-store",
  });

  const payload = await response.json().catch(() => ({}));

  if (!response.ok) {
    const detail =
      typeof payload.detail === "string"
        ? payload.detail
        : `Request failed with HTTP ${response.status}.`;
    throw new Error(detail);
  }

  return payload as T;
}

function formatBytes(bytes?: number | null): string {
  if (bytes === undefined || bytes === null || !Number.isFinite(bytes)) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function StatusDot({ state }: { state: ServiceState }) {
  const color =
    state === "online" ? "bg-emerald-500" :
    state === "offline" ? "bg-rose-500" : "bg-amber-400";
  return <span className={`inline-block h-2 w-2 rounded-full ${color}`} />;
}

function Sidebar({ close }: { close?: () => void }) {
  return (
    <aside className="flex h-full w-[260px] shrink-0 flex-col border-r border-slate-200 bg-white">
      <div className="flex h-[76px] items-center gap-3 border-b border-slate-100 px-6">
        <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-lg shadow-indigo-200">
          <ArrowDownToLine size={21} strokeWidth={2.5} />
        </div>
        <div>
          <div className="text-[15px] font-bold tracking-tight text-slate-900">Advanced Converter</div>
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-400">File workspace</div>
        </div>
      </div>

      <div className="px-4 pt-7">
        <p className="mb-3 px-3 text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400">Workspace</p>
        <nav className="space-y-1">
          <a href="#overview" onClick={close} className="flex items-center gap-3 rounded-xl bg-indigo-50 px-3 py-3 text-sm font-semibold text-indigo-700">
            <LayoutDashboard size={18} /> Overview
          </a>
          <a href="#categories" onClick={close} className="flex items-center gap-3 rounded-xl px-3 py-3 text-sm font-medium text-slate-600 transition hover:bg-slate-50 hover:text-slate-900">
            <FileText size={18} /> File categories
          </a>
          <a href="#system" onClick={close} className="flex items-center gap-3 rounded-xl px-3 py-3 text-sm font-medium text-slate-600 transition hover:bg-slate-50 hover:text-slate-900">
            <Activity size={18} /> System status
          </a>
        </nav>
      </div>

      <div className="px-4 pt-8">
        <p className="mb-3 px-3 text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400">Preferences</p>
        <nav className="space-y-1">
          <a href="#security" onClick={close} className="flex items-center gap-3 rounded-xl px-3 py-3 text-sm font-medium text-slate-600 transition hover:bg-slate-50">
            <ShieldCheck size={18} /> Security
          </a>
          <a href="#settings" onClick={close} className="flex items-center gap-3 rounded-xl px-3 py-3 text-sm font-medium text-slate-600 transition hover:bg-slate-50">
            <Settings2 size={18} /> Settings
          </a>
        </nav>
      </div>

      <div className="mt-auto p-4">
        <div className="rounded-2xl bg-slate-950 p-4 text-white">
          <div className="mb-3 flex h-9 w-9 items-center justify-center rounded-xl bg-white/10">
            <LifeBuoy size={18} />
          </div>
          <p className="text-sm font-semibold">Need assistance?</p>
          <p className="mt-1 text-xs leading-5 text-slate-400">Your local-first conversion workspace is being built.</p>
          <div className="mt-4 flex items-center gap-2 text-xs font-semibold text-indigo-300">
            Project setup <ArrowRight size={14} />
          </div>
        </div>
        <p className="px-2 pt-4 text-[10px] text-slate-400">Advanced Converter · Local workspace</p>
      </div>
    </aside>
  );
}

function ServiceCard({
  title, state, description,
}: {
  title: string;
  state: ServiceState;
  description: string;
}) {
  const label =
    state === "online" ? "Connected" :
    state === "offline" ? "Unavailable" : "Checking";

  return (
    <div className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4">
      <div className="flex min-w-0 items-center gap-3">
        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-slate-100 text-slate-600">
          {title === "API service" ? <Activity size={19} /> : <HardDrive size={19} />}
        </div>
        <div className="min-w-0">
          <p className="text-sm font-semibold text-slate-800">{title}</p>
          <p className="text-xs text-slate-500">{description}</p>
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-2 text-xs font-semibold text-slate-600">
        <StatusDot state={state} /> {label}
      </div>
    </div>
  );
}

function JobStatusBadge({ status }: { status: JobStatus }) {
  const styles: Record<JobStatus, string> = {
    queued: "bg-amber-50 text-amber-700",
    processing: "bg-indigo-50 text-indigo-700",
    completed: "bg-emerald-50 text-emerald-700",
    failed: "bg-rose-50 text-rose-700",
    cancelled: "bg-slate-100 text-slate-600",
  };

  return (
    <span className={`inline-flex rounded-full px-3 py-1.5 text-[10px] font-bold uppercase ${styles[status]}`}>
      {status}
    </span>
  );
}

export default function DashboardPage() {
  const [status, setStatus] = useState<SystemStatus>({
    api: "checking",
    database: "checking",
    checkedAt: null,
  });
  const [capabilities, setCapabilities] = useState<Capabilities | null>(null);
  const [capabilityError, setCapabilityError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [mobileMenu, setMobileMenu] = useState(false);

  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [selectedRouteKey, setSelectedRouteKey] = useState("wav->mp3");
  const [job, setJob] = useState<ConversionJob | null>(null);
  const [history, setHistory] = useState<ConversionJob[]>([]);
  const [historyTotal, setHistoryTotal] = useState(0);
  const [activeJobCount, setActiveJobCount] = useState(0);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [historyOffset, setHistoryOffset] = useState(0);
  const historyLimit = 20;
  const [uploading, setUploading] = useState(false);
  const [processing, setProcessing] = useState(false);
  const [jobRefreshing, setJobRefreshing] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  // Independent state for the dedicated PDF Merge tool.
  const [mergeFiles, setMergeFiles] = useState<File[]>([]);
  const [merging, setMerging] = useState(false);
  const [mergeError, setMergeError] = useState<string | null>(null);
  const [mergeSuccess, setMergeSuccess] = useState<string | null>(null);
  const [mergeDropActive, setMergeDropActive] = useState(false);
  const [mergeDragIndex, setMergeDragIndex] = useState<number | null>(null);

  const MAX_MERGE_FILES = 20;
  const MAX_MERGE_BYTES = 100 * 1024 * 1024;
  // Independent PDF Split state and processing logic.
  const splitInputRef = useRef<HTMLInputElement>(null);
  const [splitFile, setSplitFile] = useState<File | null>(null);
  const [splitPages, setSplitPages] = useState("1,2");
  const [splitRanges, setSplitRanges] = useState("1-2");
  const [splitting, setSplitting] = useState(false);
  const [splitError, setSplitError] = useState<string | null>(null);
  const [splitSuccess, setSplitSuccess] = useState<string | null>(null);
  const compressInputRef = useRef<HTMLInputElement>(null);
  const [compressFile, setCompressFile] = useState<File | null>(null);
  const [compressing, setCompressing] = useState(false);
  const [compressError, setCompressError] = useState<string | null>(null);
  const [compressSuccess, setCompressSuccess] = useState<string | null>(null);

  const MAX_SPLIT_BYTES = 100 * 1024 * 1024;

  function selectSplitFile(file: File | null) {
    if (!file) return;

    if (!file.name.toLowerCase().endsWith(".pdf")) {
      setSplitError("Please select a PDF file.");
      return;
    }

    if (file.size <= 0) {
      setSplitError("The selected PDF is empty.");
      return;
    }

    if (file.size > MAX_SPLIT_BYTES) {
      setSplitError("PDF size cannot exceed 100 MiB.");
      return;
    }

    setSplitFile(file);
    setSplitError(null);
    setSplitSuccess(null);
  }

  async function runPdfSplit(
    operation: "extract" | "ranges" | "every-page",
  ) {
    if (splitting || !splitFile) return;

    const input = operation === "extract"
      ? splitPages.trim()
      : splitRanges.trim();

    if (operation === "extract" && !input) {
      setSplitError("Enter page numbers, e.g. 1,2,5.");
      return;
    }

    if (operation === "ranges" && !input) {
      setSplitError("Enter page ranges, e.g. 1-3,5-7.");
      return;
    }

    setSplitting(true);
    setSplitError(null);
    setSplitSuccess(null);

    try {
      const formData = new FormData();
      formData.append("file", splitFile, splitFile.name);

      let endpoint: string;
      let downloadName: string;

      if (operation === "extract") {
        formData.append("pages", input);
        endpoint = "/api/pdf-tools/split/extract";
        downloadName = "extracted.pdf";
      } else if (operation === "ranges") {
        formData.append("ranges", input);
        endpoint = "/api/pdf-tools/split/ranges";
        downloadName = "split-ranges.zip";
      } else {
        endpoint = "/api/pdf-tools/split/every-page";
        downloadName = "split-pages.zip";
      }

      const response = await fetch(endpoint, {
        method: "POST",
        body: formData,
        cache: "no-store",
      });

      if (!response.ok) {
        const payload = await response.json().catch(() => ({}));
        throw new Error(
          typeof payload.detail === "string"
            ? payload.detail
            : `PDF split failed with HTTP ${response.status}.`,
        );
      }

      const blob = await response.blob();

      if (blob.size === 0) {
        throw new Error("The backend returned an empty output file.");
      }

      const signature = new Uint8Array(
        await blob.slice(0, 5).arrayBuffer(),
      );

      if (operation === "extract") {
        const validPdf =
          signature.length === 5 &&
          signature[0] === 0x25 &&
          signature[1] === 0x50 &&
          signature[2] === 0x44 &&
          signature[3] === 0x46 &&
          signature[4] === 0x2D;

        if (!validPdf) {
          throw new Error("The backend response is not a valid PDF.");
        }
      } else if (
        signature.length < 2 ||
        signature[0] !== 0x50 ||
        signature[1] !== 0x4B
      ) {
        throw new Error("The backend response is not a valid ZIP archive.");
      }

      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = downloadName;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 5000);

      if (operation === "extract") {
        const count = Number(
          response.headers.get("x-extracted-page-count") || 0,
        );

        setSplitSuccess(
          count > 0
            ? `Successfully extracted ${count} pages. Download started.`
            : "Pages extracted successfully. Download started.",
        );
      } else {
        const files = Number(
          response.headers.get("x-split-file-count") || 0,
        );
        const pages = Number(
          response.headers.get("x-split-page-count") || 0,
        );

        setSplitSuccess(
          files > 0
            ? `Successfully created ${files} PDF files containing ${pages} pages. Download started.`
            : "PDF split successfully. Download started.",
        );
      }
    } catch (error) {
      setSplitError(
        error instanceof Error
          ? error.message
          : "An unexpected PDF split error occurred.",
      );
    } finally {
      setSplitting(false);
    }
  }



  async function runPdfCompress() {
    if (compressing || !compressFile) return;

    if (!compressFile.name.toLowerCase().endsWith(".pdf")) {
      setCompressError("Please select a PDF file.");
      return;
    }
    if (compressFile.size > 100 * 1024 * 1024) {
      setCompressError("PDF size cannot exceed 100 MiB.");
      return;
    }

    setCompressing(true);
    setCompressError(null);
    setCompressSuccess(null);

    try {
      const formData = new FormData();
      formData.append("file", compressFile, compressFile.name);

      const response = await fetch("/api/pdf-tools/compress", {
        method: "POST",
        body: formData,
        cache: "no-store",
      });

      if (!response.ok) {
        const payload = await response.json().catch(() => ({}));
        throw new Error(
          typeof payload.detail === "string"
            ? payload.detail
            : `PDF compression failed with HTTP ${response.status}.`,
        );
      }

      const blob = await response.blob();
      if (!blob.size) throw new Error("The backend returned an empty PDF.");

      const signature = await blob.slice(0, 5).text();
      if (signature !== "%PDF-") {
        throw new Error("The backend response is not a valid PDF.");
      }

      const original = Number(response.headers.get("x-original-size-bytes") || compressFile.size);
      const output = Number(response.headers.get("x-output-size-bytes") || blob.size);
      const saved = Number(response.headers.get("x-compression-saved-bytes") || 0);
      const percent = Number(response.headers.get("x-compression-saved-percent") || 0);
      const reduced = response.headers.get("x-compression-reduced") === "true";

      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "compressed.pdf";
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 5000);

      setCompressSuccess(
        reduced
          ? `PDF optimized. Reduced by ${(saved / 1024).toFixed(1)} KB (${percent.toFixed(2)}%). Original: ${(original / 1024).toFixed(1)} KB; output: ${(output / 1024).toFixed(1)} KB. Download started.`
          : `No size reduction: this PDF was already optimized or contains content that cannot be reduced losslessly. Original and output: ${(original / 1024).toFixed(1)} KB. Download started.`,
      );
    } catch (error) {
      setCompressError(
        error instanceof Error ? error.message : "PDF compression failed.",
      );
    } finally {
      setCompressing(false);
    }
  }
  function addMergeFiles(incoming: File[]) {
    if (incoming.length === 0) return;

    const combined = [...mergeFiles, ...incoming];

    if (combined.length > MAX_MERGE_FILES) {
      setMergeError(`You can select a maximum of ${MAX_MERGE_FILES} PDF files.`);
      return;
    }

    const invalidFile = combined.find(
      (file) => !file.name.toLowerCase().endsWith(".pdf"),
    );

    if (invalidFile) {
      setMergeError(`"${invalidFile.name}" is not a PDF file.`);
      return;
    }

    const totalBytes = combined.reduce((total, file) => total + file.size, 0);

    if (totalBytes > MAX_MERGE_BYTES) {
      setMergeError("Combined PDF size cannot exceed 100 MiB.");
      return;
    }

    setMergeFiles(combined);
    setMergeError(null);
    setMergeSuccess(null);
  }

  function removeMergeFile(index: number) {
    setMergeFiles((current) => current.filter((_, i) => i !== index));
    setMergeError(null);
    setMergeSuccess(null);
  }

  function moveMergeFile(from: number, to: number) {
    setMergeFiles((current) => {
      if (
        from < 0 ||
        to < 0 ||
        from >= current.length ||
        to >= current.length ||
        from === to
      ) {
        return current;
      }

      const updated = [...current];
      const [moved] = updated.splice(from, 1);
      updated.splice(to, 0, moved);
      return updated;
    });

    setMergeSuccess(null);
  }

  async function mergePdfs() {
    if (merging || mergeFiles.length < 2 || mergeFiles.length > MAX_MERGE_FILES) {
      return;
    }

    const totalBytes = mergeFiles.reduce((total, file) => total + file.size, 0);

    if (totalBytes > MAX_MERGE_BYTES) {
      setMergeError("Combined PDF size cannot exceed 100 MiB.");
      return;
    }

    setMerging(true);
    setMergeError(null);
    setMergeSuccess(null);

    try {
      const formData = new FormData();

      mergeFiles.forEach((file) => {
        formData.append("files", file, file.name);
      });

      const response = await fetch("/api/pdf-tools/merge", {
        method: "POST",
        body: formData,
        cache: "no-store",
      });

      if (!response.ok) {
        const payload = await response.json().catch(() => ({}));
        const detail =
          typeof payload.detail === "string"
            ? payload.detail
            : `PDF merge failed with HTTP ${response.status}.`;

        throw new Error(detail);
      }

      const blob = await response.blob();

      if (blob.size === 0) {
        throw new Error("The backend returned an empty PDF.");
      }

      const signature = await blob.slice(0, 5).text();

      if (signature !== "%PDF-") {
        throw new Error("The server response is not a valid PDF file.");
      }

      const fileCount = Number(
        response.headers.get("x-merged-file-count") || mergeFiles.length,
      );
      const pageCount = Number(
        response.headers.get("x-merged-page-count") || 0,
      );

      const downloadUrl = URL.createObjectURL(blob);
      const anchor = document.createElement("a");

      anchor.href = downloadUrl;
      anchor.download = "merged.pdf";
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();

      window.setTimeout(() => URL.revokeObjectURL(downloadUrl), 1000);

      setMergeSuccess(
        pageCount > 0
          ? `Successfully merged ${fileCount} PDF files into ${pageCount} pages. Download started.`
          : `Successfully merged ${fileCount} PDF files. Download started.`,
      );
    } catch (error) {
      setMergeError(
        error instanceof Error ? error.message : "PDF merge failed.",
      );
    } finally {
      setMerging(false);
    }
  }

  const refreshStatus = useCallback(async () => {
    setRefreshing(true);
    try {
      const data = await apiRequest<{
        api: string;
        database: string;
        checkedAt?: string | null;
      }>("/api/system-status");

      setStatus({
        api: data.api === "online" ? "online" : "offline",
        database: data.database === "online" ? "online" : "offline",
        checkedAt: data.checkedAt ?? null,
      });
    } catch {
      setStatus({
        api: "offline",
        database: "offline",
        checkedAt: new Date().toISOString(),
      });
    } finally {
      setRefreshing(false);
    }
  }, []);

  const refreshCapabilities = useCallback(async () => {
    try {
      const data = await apiRequest<Capabilities>("/api/conversion-capabilities");
      setCapabilities(data);
      setCapabilityError(null);
    } catch (error) {
      setCapabilityError(error instanceof Error ? error.message : "Capabilities unavailable.");
    }
  }, []);

  const refreshHistory = useCallback(async (offset = historyOffset) => {
    setHistoryLoading(true);
    try {
      const data = await apiRequest<JobHistoryResponse>(
        `/api/jobs?limit=${historyLimit}&offset=${offset}`,
      );
      setHistory(data.items);
      setHistoryTotal(data.total);
      setActiveJobCount(data.active_count);
      setHistoryOffset(data.offset);
      setHistoryError(null);
    } catch (error) {
      setHistoryError(
        error instanceof Error ? error.message : "Unable to load conversion history.",
      );
    } finally {
      setHistoryLoading(false);
    }
  }, [historyOffset]);

  async function refreshJob() {
    if (!job?.job_id) return;
    setJobRefreshing(true);
    try {
      const data = await apiRequest<ConversionJob>(
        `/api/jobs/${encodeURIComponent(job.job_id)}`,
      );
      setJob(data);
      setUploadError(null);
    } catch (error) {
      setUploadError(error instanceof Error ? error.message : "Unable to refresh job.");
    } finally {
      setJobRefreshing(false);
      void refreshHistory();
    }
  }

  useEffect(() => {
    const initialCheck = window.setTimeout(() => {
      void refreshStatus();
      void refreshCapabilities();
      void refreshHistory(0);
    }, 0);

    const timer = window.setInterval(() => {
      void refreshStatus();
      void refreshCapabilities();
      void refreshHistory();
    }, 30000);

    return () => {
      window.clearTimeout(initialCheck);
      window.clearInterval(timer);
    };
  }, [refreshStatus, refreshCapabilities, refreshHistory]);

  const overallOnline = status.api === "online" && status.database === "online";
  const routes = capabilities?.registered_routes ?? [];
  const availableEngines = capabilities?.engines.filter((engine) => engine.available).length ?? 0;
  const activeRoute =
    routes.find((route) => `${route.source}->${route.target}` === selectedRouteKey)
    ?? routes[0];
  const canUpload = Boolean(activeRoute && status.api === "online" && status.database === "online");

  async function uploadFile() {
    if (selectedFiles.length === 0 || !activeRoute) return;

    const filesToUpload = [...selectedFiles];
    let uploadedCount = 0;

    setUploading(true);
    setUploadError(null);
    setJob(null);

    try {
      for (const file of filesToUpload) {
        const form = new FormData();
        form.append("file", file);
        form.append("target_format", activeRoute.target);

        try {
          const data = await apiRequest<ConversionJob>("/api/uploads", {
            method: "POST",
            body: form,
          });

          setJob({
            ...data,
            original_filename: data.original_filename ?? file.name,
          });
          uploadedCount += 1;
        } catch (error) {
          const reason = error instanceof Error ? error.message : "Upload failed.";
          const remainingFiles = filesToUpload.slice(uploadedCount);
          setSelectedFiles(remainingFiles);
          setUploadError(
            `Uploaded ${uploadedCount} of ${filesToUpload.length} file(s). ` +
            `Upload stopped at "${file.name}": ${reason}. ` +
            `${remainingFiles.length} file(s) remain selected for retry.`,
          );
          break;
        }
      }

      if (uploadedCount === filesToUpload.length) {
        setSelectedFiles([]);
        setUploadError(null);
      }
    } finally {
      setUploading(false);
      void refreshHistory(0);
    }
  }

  async function processJob() {
    if (!job?.job_id || job.status !== "queued") return;

    setProcessing(true);
    setUploadError(null);

    try {
      const data = await apiRequest<ConversionJob>(
        `/api/jobs/${encodeURIComponent(job.job_id)}/process`,
        { method: "POST" },
      );
      setJob(data);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Conversion failed.";
      setUploadError(message);

      // A failed process response may still have changed the server-side job state.
      try {
        const latest = await apiRequest<ConversionJob>(
          `/api/jobs/${encodeURIComponent(job.job_id)}`,
        );
        setJob(latest);
      } catch {
        // Keep the original process error visible.
      }
    } finally {
      setProcessing(false);
      void refreshHistory();
    }
  }

  async function openHistoryJob(item: ConversionJob) {
    setHistoryError(null);
    try {
      const latest = await apiRequest<ConversionJob>(
        `/api/jobs/${encodeURIComponent(item.job_id)}`,
      );
      setJob(latest);
      setUploadError(null);
    } catch (error) {
      setHistoryError(
        error instanceof Error ? error.message : "Unable to open this conversion job.",
      );
    }
  }

  const inputAsset = job?.assets?.find((asset) => asset.role === "source");
  const outputAsset = job?.assets?.find((asset) => asset.role === "output");

  return (
    <div className="min-h-screen bg-[#f6f8fc] text-slate-900">
      <div className="flex min-h-screen">
        <div className="hidden lg:block"><Sidebar /></div>

        {mobileMenu && (
          <div className="fixed inset-0 z-50 lg:hidden">
            <button aria-label="Close navigation" className="absolute inset-0 bg-slate-950/40" onClick={() => setMobileMenu(false)} />
            <div className="relative h-full w-[280px] max-w-[85vw] shadow-2xl">
              <button aria-label="Close menu" onClick={() => setMobileMenu(false)} className="absolute right-3 top-5 z-10 rounded-lg p-2 text-slate-500">
                <X size={20} />
              </button>
              <Sidebar close={() => setMobileMenu(false)} />
            </div>
          </div>
        )}

        <main className="min-w-0 flex-1">
          <header className="sticky top-0 z-30 flex h-[76px] items-center justify-between border-b border-slate-200/80 bg-white/90 px-4 backdrop-blur-xl sm:px-7 lg:px-10">
            <div className="flex items-center gap-3">
              <button aria-label="Open navigation" onClick={() => setMobileMenu(true)} className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 lg:hidden">
                <Menu size={21} />
              </button>
              <div>
                <p className="text-sm font-bold text-slate-900">Workspace overview</p>
                <p className="hidden text-xs text-slate-500 sm:block">Your files, tools and system health in one place.</p>
              </div>
            </div>
            <div className="flex items-center gap-3">
              <div className={`hidden items-center gap-2 rounded-full px-3 py-2 text-xs font-semibold sm:flex ${overallOnline ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700"}`}>
                <StatusDot state={overallOnline ? "online" : status.api === "checking" ? "checking" : "offline"} />
                {overallOnline ? "System operational" : "System check"}
              </div>
              <div className="flex h-9 w-9 items-center justify-center rounded-full bg-indigo-100 text-xs font-bold text-indigo-700">AC</div>
            </div>
          </header>

          <div className="mx-auto max-w-[1440px] space-y-7 px-4 py-7 sm:px-7 sm:py-9 lg:px-10">
            <section id="overview" className="relative overflow-hidden rounded-[26px] bg-gradient-to-br from-[#172554] via-[#312e81] to-[#4338ca] p-6 text-white shadow-xl shadow-indigo-950/10 sm:p-9">
              <div className="pointer-events-none absolute -right-20 -top-28 h-80 w-80 rounded-full border border-white/10" />
              <div className="pointer-events-none absolute -right-5 -top-16 h-64 w-64 rounded-full border border-white/10" />
              <div className="relative max-w-2xl">
                <div className="mb-4 inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/10 px-3 py-1.5 text-[11px] font-semibold text-indigo-100">
                  <Sparkles size={13} /> YOUR FILE WORKSPACE
                </div>
                <h1 className="text-3xl font-bold tracking-tight sm:text-[40px] sm:leading-[1.15]">Every file. One simple workspace.</h1>
                <p className="mt-3 max-w-xl text-sm leading-6 text-indigo-100 sm:text-base">
                  A local-first workspace with verified conversion routes. Upload, convert and retrieve supported files.
                </p>
                <a href="#upload" className="mt-6 inline-flex items-center gap-2 rounded-xl bg-white px-5 py-3 text-sm font-bold text-indigo-800 shadow-lg transition hover:-translate-y-0.5 hover:bg-indigo-50">
                  Convert a file <ArrowRight size={16} />
                </a>
              </div>
              <div className="relative mt-8 grid max-w-xl grid-cols-2 gap-3 sm:absolute sm:bottom-8 sm:right-8 sm:mt-0 sm:w-[300px]">
                <div className="rounded-2xl border border-white/15 bg-white/10 p-4 backdrop-blur-sm">
                  <LockKeyhole size={18} className="text-indigo-200" />
                  <p className="mt-3 text-sm font-bold">Local-first</p>
                  <p className="mt-1 text-[11px] text-indigo-100">Designed for private workflows</p>
                </div>
                <div className="rounded-2xl border border-white/15 bg-white/10 p-4 backdrop-blur-sm">
                  <Gauge size={18} className="text-indigo-200" />
                  <p className="mt-3 text-sm font-bold">Verified routes</p>
                  <p className="mt-1 text-[11px] text-indigo-100">{capabilities ? `${capabilities.route_count} active route(s)` : "Loading capabilities"}</p>
                </div>
              </div>
            </section>

            <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
              <div className="rounded-2xl border border-slate-200 bg-white p-5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-500">API service</span>
                  <Activity size={18} className="text-indigo-500" />
                </div>
                <p className="mt-3 text-2xl font-bold">{status.api === "online" ? "Online" : status.api === "offline" ? "Offline" : "Checking"}</p>
                <p className="mt-1 text-xs text-slate-500">Live backend health check</p>
              </div>
              <div className="rounded-2xl border border-slate-200 bg-white p-5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-500">Database</span>
                  <HardDrive size={18} className="text-violet-500" />
                </div>
                <p className="mt-3 text-2xl font-bold">{status.database === "online" ? "Connected" : status.database === "offline" ? "Offline" : "Checking"}</p>
                <p className="mt-1 text-xs text-slate-500">Live database health check</p>
              </div>
              <div className="rounded-2xl border border-slate-200 bg-white p-5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-500">Active jobs</span>
                  <Gauge size={18} className="text-amber-500" />
                </div>
                <p className="mt-3 text-2xl font-bold">{historyLoading && history.length === 0 ? "—" : activeJobCount}</p>
                <p className="mt-1 text-xs text-slate-500">Queued and processing jobs</p>
              </div>
              <div className="rounded-2xl border border-slate-200 bg-white p-5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-500">Available engines</span>
                  <Clock3 size={18} className="text-slate-500" />
                </div>
                <p className="mt-3 text-2xl font-bold">{capabilities ? `${availableEngines}/${capabilities.engines.length}` : "—"}</p>
                <p className="mt-1 text-xs text-slate-500">Live executable detection</p>
              </div>
            </section>

            <section className="grid gap-6 xl:grid-cols-[minmax(0,1.55fr)_minmax(300px,0.8fr)]">
              <div id="categories" className="rounded-2xl border border-slate-200 bg-white p-5 sm:p-6">
                <div className="flex flex-wrap items-end justify-between gap-3">
                  <div>
                    <p className="text-lg font-bold tracking-tight">Explore file categories</p>
                    <p className="mt-1 text-xs text-slate-500">Availability counts routes where a category format can be used as input or output.</p>
                  </div>
                  <span className="rounded-full bg-slate-100 px-3 py-1.5 text-[10px] font-bold text-slate-500">
                    {capabilities ? `${Object.keys(capabilities.categories).length} categories recognized` : "Loading categories"}
                  </span>
                </div>
                <div className="mt-5 grid gap-3 sm:grid-cols-2">
                  {categories.map((category) => {
                    const Icon = category.icon;
                    const categoryFormats = capabilities?.categories[category.key] ?? [];
                    const supportedRouteCount = routes.filter((route) =>
                      categoryFormats.some(
                        (format) => format.extension === route.source || format.extension === route.target,
                      ),
                    ).length;
                    const supported = supportedRouteCount > 0;
                    return (
                      <div key={category.name} className="group flex items-center gap-3 rounded-xl border border-slate-200 p-4 transition hover:border-indigo-200 hover:bg-indigo-50/40">
                        <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-slate-100 text-slate-600 transition group-hover:bg-indigo-100 group-hover:text-indigo-700">
                          <Icon size={20} />
                        </div>
                        <div className="min-w-0 flex-1">
                          <p className="text-sm font-bold text-slate-800">{category.name}</p>
                          <p className="mt-1 text-[11px] text-slate-500">{category.detail}</p>
                        </div>
                        <span className={`shrink-0 rounded-full px-2 py-1 text-[9px] font-semibold ${supported ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-500"}`}>
                          {supported ? `${supportedRouteCount} route(s)` : "Planned"}
                        </span>
                      </div>
                    );
                  })}
                </div>
                {capabilityError && <p className="mt-4 text-xs text-rose-600">{capabilityError}</p>}
              </div>

              <div className="space-y-5">
                <div id="upload" className="rounded-2xl border border-slate-200 bg-white p-5 sm:p-6">
                  <div className="flex items-center gap-2">
                    <CloudUpload size={19} className="text-indigo-600" />
                    <h2 className="text-base font-bold">Universal file converter</h2>
                  </div>
                  <p className="mt-2 text-xs leading-5 text-slate-500">
                    Choose a verified conversion route. Only formats with an implemented local engine are selectable.
                  </p>

                  <label htmlFor="conversion-route" className="mt-4 block text-xs font-semibold text-slate-700">
                    Conversion format
                  </label>
                  <select
                    id="conversion-route"
                    value={activeRoute ? `${activeRoute.source}->${activeRoute.target}` : ""}
                    onChange={(event) => {
                      setSelectedRouteKey(event.target.value);
                      setSelectedFiles([]);
                      setJob(null);
                      setUploadError(null);
                    }}
                    disabled={uploading || processing || routes.length === 0}
                    className="mt-2 w-full rounded-xl border border-slate-200 bg-white px-3 py-3 text-sm font-semibold text-slate-800 outline-none focus:border-indigo-500"
                  >
                    {routes.map((route) => (
                      <option key={`${route.source}->${route.target}`} value={`${route.source}->${route.target}`}>
                        {route.source.toUpperCase()} → {route.target.toUpperCase()} · {route.engine}
                      </option>
                    ))}
                  </select>

                  <div className="mt-4 rounded-xl border border-dashed border-slate-300 bg-slate-50 px-4 py-5">
                    <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-50 text-indigo-600">
                      {activeRoute?.engine === "pillow" ? <FileImage size={23} /> : activeRoute?.engine === "pypdf" || activeRoute?.engine === "python_docx" ? <FileText size={23} /> : <FileAudio size={23} />}
                    </div>
                    <label htmlFor="conversion-file" className="mt-3 block cursor-pointer text-center text-sm font-bold text-slate-800">
                      {selectedFiles.length > 0
                        ? `${selectedFiles.length} ${activeRoute?.source.toUpperCase()} file(s) selected`
                        : `Choose ${activeRoute?.source.toUpperCase() ?? "supported"} files`}
                    </label>
                    <p className="mt-1 text-center text-[11px] text-slate-500">
                      {selectedFiles.length > 0
                        ? `${selectedFiles.map((file) => file.name).join(", ")} · Total ${formatBytes(selectedFiles.reduce((total, file) => total + file.size, 0))}`
                        : `${activeRoute?.source.toUpperCase() ?? "Supported format"} format · Maximum 100 MiB per file`}
                    </p>
                    <p className="mt-2 text-center text-[11px] text-slate-500">
                      Each selected file creates a separate conversion job.
                    </p>
                    <input
                      id="conversion-file"
                      type="file"
                      multiple
                      accept={activeRoute ? `.${activeRoute.source}` : ""}
                      className="mt-4 block w-full text-xs text-slate-500 file:mr-3 file:rounded-lg file:border-0 file:bg-indigo-50 file:px-3 file:py-2 file:text-xs file:font-semibold file:text-indigo-700 hover:file:bg-indigo-100"
                      disabled={uploading || processing}
                      onChange={(event) => {
                        const files = Array.from(event.target.files ?? []);
                        const expected = activeRoute?.source.toLowerCase();
                        const invalid = files.find((file) =>
                          file.name.split(".").pop()?.toLowerCase() !== expected
                        );
                        if (invalid) {
                          setSelectedFiles([]);
                          setUploadError(`Select only ${expected?.toUpperCase()} files for this conversion route.`);
                        } else {
                          setSelectedFiles(files);
                          setUploadError(null);
                        }
                        setJob(null);
                      }}
                    />
                    <button
                      onClick={() => void uploadFile()}
                      disabled={selectedFiles.length === 0 || !canUpload || uploading || processing}
                      className="mt-4 flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-3 text-xs font-bold text-white transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-500"
                    >
                      {uploading ? <><Loader2 size={15} className="animate-spin" /> Uploading files...</> : <><CloudUpload size={15} /> Upload {selectedFiles.length || ""} {activeRoute?.source.toUpperCase() ?? "file"} file(s)</>}
                    </button>
                    {!canUpload && (
                      <p className="mt-3 text-center text-[11px] text-amber-700">
                        {capabilityError || "Waiting for API, database and supported route availability."}
                      </p>
                    )}
                  </div>

                  {uploadError && (
                    <div role="alert" className="mt-4 flex gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs leading-5 text-rose-700">
                      <AlertCircle size={16} className="mt-0.5 shrink-0" />
                      <span>{uploadError}</span>
                    </div>
                  )}

                  {job && (
                    <div className="mt-4 rounded-xl border border-slate-200 p-4">
                      <div className="flex items-center justify-between gap-2">
                        <p className="text-sm font-bold">Conversion job</p>
                        <JobStatusBadge status={job.status} />
                      </div>
                      <p className="mt-2 break-all font-mono text-[10px] text-slate-500">ID: {job.job_id}</p>
                      <div className="mt-3 grid grid-cols-2 gap-3 text-xs">
                        <div>
                          <p className="text-slate-500">Input</p>
                          <p className="mt-1 font-semibold text-slate-800">{job.source_format.toUpperCase()} · {formatBytes(job.input_size_bytes)}</p>
                        </div>
                        <div>
                          <p className="text-slate-500">Output</p>
                          <p className="mt-1 font-semibold text-slate-800">{job.target_format.toUpperCase()} · {formatBytes(job.output_size_bytes)}</p>
                        </div>
                      </div>

                      {job.status === "queued" && (
                        <button
                          onClick={() => void processJob()}
                          disabled={processing}
                          className="mt-4 flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-3 text-xs font-bold text-white hover:bg-indigo-700 disabled:opacity-60"
                        >
                          {processing ? <><Loader2 size={15} className="animate-spin" /> Converting...</> : <><AudioLines size={15} /> Start conversion</>}
                        </button>
                      )}

                      {job.status === "processing" && (
                        <p className="mt-4 rounded-lg bg-indigo-50 p-3 text-xs text-indigo-700">
                          Conversion is processing. No estimated percentage is available.
                        </p>
                      )}

                      {job.status === "completed" && (
                        <div className="mt-4 space-y-3">
                          <p className="flex items-center gap-2 text-xs font-semibold text-emerald-700">
                            <CheckCircle2 size={16} /> Conversion completed successfully.
                          </p>
                          {outputAsset && (
                            <div className="rounded-lg bg-slate-50 p-3 text-xs">
                              <p className="font-semibold text-slate-800">{outputAsset.filename}</p>
                              <p className="mt-1 text-slate-500">{formatBytes(outputAsset.size_bytes)}</p>
                              <p className="mt-2 break-all font-mono text-[10px] text-slate-400">SHA-256: {outputAsset.sha256}</p>
                            </div>
                          )}
                          <a
                            href={`/api/jobs/${encodeURIComponent(job.job_id)}/download`}
                            className="flex w-full items-center justify-center gap-2 rounded-xl bg-emerald-600 px-4 py-3 text-xs font-bold text-white hover:bg-emerald-700"
                          >
                            <Download size={15} /> Download {job.target_format.toUpperCase()}
                          </a>
                        </div>
                      )}

                      {job.status === "failed" && (
                        <div className="mt-4 rounded-lg bg-rose-50 p-3 text-xs text-rose-700">
                          <p className="font-semibold">Conversion failed.</p>
                          <p className="mt-1">Error code: {job.error_code || "Not provided"}</p>
                        </div>
                      )}

                      <button
                        onClick={() => void refreshJob()}
                        disabled={jobRefreshing || processing}
                        className="mt-3 flex w-full items-center justify-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50 disabled:opacity-50"
                      >
                        <RefreshCw size={13} className={jobRefreshing ? "animate-spin" : ""} />
                        Refresh job status
                      </button>

                      {inputAsset && (
                        <p className="mt-3 break-all text-[10px] text-slate-400">
                          Source checksum: {inputAsset.sha256}
                        </p>
                      )}
                    </div>
                  )}

                  <p className="mt-3 flex items-start gap-2 text-[11px] leading-5 text-slate-500">
                    <ShieldCheck size={15} className="mt-0.5 shrink-0 text-emerald-600" />
                    Only registered and implemented conversion routes are accepted by the backend.
                  </p>
                </div>

                <div id="system" className="rounded-2xl border border-slate-200 bg-white p-5">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <h2 className="text-sm font-bold">System status</h2>
                      <p className="mt-1 text-[11px] text-slate-500">Live checks from your local API</p>
                    </div>
                    <button onClick={() => void refreshStatus()} disabled={refreshing} aria-label="Refresh system status" className="rounded-lg border border-slate-200 p-2 text-slate-600 transition hover:bg-slate-50 disabled:opacity-50">
                      <RefreshCw size={15} className={refreshing ? "animate-spin" : ""} />
                    </button>
                  </div>
                  <div className="mt-4 space-y-2">
                    <ServiceCard title="API service" state={status.api} description="FastAPI application" />
                    <ServiceCard title="Database" state={status.database} description="SQLite connectivity" />
                  </div>
                  <p className="mt-3 text-[10px] text-slate-400">
                    {status.checkedAt ? `Last checked: ${new Date(status.checkedAt).toLocaleTimeString()}` : "Waiting for first health check"}
                  </p>
                </div>
              </div>
            </section>

            <section
              id="pdf-merge"
              className="rounded-2xl border border-slate-200 bg-white p-5 sm:p-6"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2">
                    <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
                      <FileText size={19} />
                    </div>
                    <h2 className="text-sm font-bold text-slate-900">Merge PDF files</h2>
                  </div>
                  <p className="mt-2 text-xs leading-5 text-slate-500">
                    Combine multiple PDF documents into one file. The selected order
                    determines the final page order.
                  </p>
                </div>
                <span className="rounded-full bg-indigo-50 px-3 py-1 text-[10px] font-bold text-indigo-700">
                  PDF TOOLS
                </span>
              </div>

              <div
                onDragOver={(event) => {
                  event.preventDefault();
                  setMergeDropActive(true);
                }}
                onDragLeave={(event) => {
                  if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
                    setMergeDropActive(false);
                  }
                }}
                onDrop={(event) => {
                  event.preventDefault();
                  setMergeDropActive(false);
                  addMergeFiles(Array.from(event.dataTransfer.files));
                }}
                className={`mt-5 rounded-2xl border-2 border-dashed p-6 text-center transition ${
                  mergeDropActive
                    ? "border-indigo-500 bg-indigo-50"
                    : "border-slate-200 bg-slate-50 hover:border-indigo-300"
                }`}
              >
                <CloudUpload size={26} className="mx-auto text-indigo-500" />
                <p className="mt-3 text-sm font-bold text-slate-800">
                  Drop PDF files here
                </p>
                <p className="mt-1 text-[11px] text-slate-500">
                  Or choose files from your device
                </p>
                <label
                  htmlFor="pdf-merge-input"
                  className="mt-4 inline-flex cursor-pointer items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-xs font-bold text-white transition hover:bg-indigo-700"
                >
                  <FileText size={14} />
                  Choose PDF files
                </label>
                <input
                  id="pdf-merge-input"
                  type="file"
                  accept=".pdf,application/pdf"
                  multiple
                  disabled={merging}
                  className="sr-only"
                  onChange={(event) => {
                    addMergeFiles(Array.from(event.target.files ?? []));
                    event.target.value = "";
                  }}
                />
                <p className="mt-3 text-[10px] text-slate-400">
                  2–20 PDF files · Maximum combined size 100 MiB
                </p>
              </div>

              <div className="mt-5 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-xs font-bold text-slate-800">
                    Selected documents ({mergeFiles.length}/{MAX_MERGE_FILES})
                  </h3>
                  <p className="mt-1 text-[10px] text-slate-500">
                    Drag a document to reorder it, or use the arrow controls.
                  </p>
                </div>
                {mergeFiles.length > 0 && (
                  <button
                    type="button"
                    disabled={merging}
                    onClick={() => {
                      setMergeFiles([]);
                      setMergeError(null);
                      setMergeSuccess(null);
                    }}
                    className="text-[11px] font-semibold text-rose-600 hover:text-rose-700 disabled:opacity-50"
                  >
                    Clear all
                  </button>
                )}
              </div>

              {mergeFiles.length > 0 ? (
                <div className="mt-3 space-y-2">
                  {mergeFiles.map((file, index) => (
                    <div
                      key={`${file.name}-${file.size}-${file.lastModified}-${index}`}
                      draggable={!merging}
                      onDragStart={() => setMergeDragIndex(index)}
                      onDragOver={(event) => event.preventDefault()}
                      onDrop={(event) => {
                        event.preventDefault();
                        event.stopPropagation();

                        if (mergeDragIndex !== null) {
                          moveMergeFile(mergeDragIndex, index);
                        }

                        setMergeDragIndex(null);
                      }}
                      onDragEnd={() => setMergeDragIndex(null)}
                      className={`flex items-center gap-3 rounded-xl border p-3 ${
                        mergeDragIndex === index
                          ? "border-indigo-300 bg-indigo-50 opacity-60"
                          : "border-slate-200 bg-white"
                      }`}
                    >
                      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-rose-50 text-rose-600">
                        <FileText size={17} />
                      </div>

                      <div className="min-w-0 flex-1">
                        <p className="truncate text-xs font-semibold text-slate-800">
                          {index + 1}. {file.name}
                        </p>
                        <p className="mt-1 text-[10px] text-slate-400">
                          {(file.size / (1024 * 1024)).toFixed(2)} MiB
                        </p>
                      </div>

                      <div className="flex shrink-0 items-center gap-1">
                        <button
                          type="button"
                          title="Move up"
                          aria-label={`Move ${file.name} up`}
                          disabled={merging || index === 0}
                          onClick={() => moveMergeFile(index, index - 1)}
                          className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 disabled:opacity-30"
                        >
                          ↑
                        </button>
                        <button
                          type="button"
                          title="Move down"
                          aria-label={`Move ${file.name} down`}
                          disabled={merging || index === mergeFiles.length - 1}
                          onClick={() => moveMergeFile(index, index + 1)}
                          className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 disabled:opacity-30"
                        >
                          ↓
                        </button>
                        <button
                          type="button"
                          title="Remove file"
                          aria-label={`Remove ${file.name}`}
                          disabled={merging}
                          onClick={() => removeMergeFile(index)}
                          className="rounded-lg p-2 text-rose-500 hover:bg-rose-50 disabled:opacity-30"
                        >
                          <X size={15} />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="mt-3 rounded-xl border border-slate-100 bg-slate-50 p-4 text-center text-xs text-slate-400">
                  No PDF files selected yet.
                </p>
              )}

              <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-50 px-3 py-3">
                <span className="text-[11px] text-slate-500">
                  Total selected size
                </span>
                <span className="text-xs font-bold tabular-nums text-slate-800">
                  {(mergeFiles.reduce((total, file) => total + file.size, 0) / (1024 * 1024)).toFixed(2)} / 100 MiB
                </span>
              </div>

              {mergeError && (
                <div role="alert" className="mt-4 flex gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs leading-5 text-rose-700">
                  <AlertCircle size={16} className="mt-0.5 shrink-0" />
                  <span>{mergeError}</span>
                </div>
              )}

              {mergeSuccess && (
                <div role="status" className="mt-4 flex gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs leading-5 text-emerald-700">
                  <CheckCircle2 size={16} className="mt-0.5 shrink-0" />
                  <span>{mergeSuccess}</span>
                </div>
              )}

              <button
                type="button"
                onClick={() => void mergePdfs()}
                disabled={merging || mergeFiles.length < 2 || mergeFiles.length > MAX_MERGE_FILES}
                className="mt-5 flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-3 text-xs font-bold text-white transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-500"
              >
                {merging ? (
                  <>
                    <Loader2 size={15} className="animate-spin" />
                    Merging PDF files...
                  </>
                ) : (
                  <>
                    <FileText size={15} />
                    Merge {mergeFiles.length >= 2 ? `${mergeFiles.length} PDF files` : "PDF files"}
                  </>
                )}
              </button>
            </section>
            <section id="pdf-split-tool" className="rounded-2xl border border-slate-200 bg-white p-5 sm:p-6">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2">
                    <div className="rounded-xl bg-violet-50 p-2 text-violet-600">
                      <FileText size={19} />
                    </div>
                    <h2 className="text-sm font-bold text-slate-900">
                      PDF Split
                    </h2>
                  </div>
                  <p className="mt-2 text-xs leading-5 text-slate-500">
                    Extract selected pages, split custom page ranges, or create one PDF per page.
                  </p>
                </div>
                <span className="rounded-full bg-violet-50 px-3 py-1 text-[10px] font-bold text-violet-700">
                  Maximum 100 MiB
                </span>
              </div>

              <div className="mt-5 rounded-2xl border-2 border-dashed border-slate-200 bg-slate-50 p-5 text-center transition hover:border-violet-300">
                <CloudUpload size={28} className="mx-auto text-violet-500" />
                <p className="mt-3 text-sm font-bold text-slate-800">
                  Choose a PDF to split
                </p>
                <p className="mt-1 text-[11px] text-slate-500">
                  Select a PDF from your device. Maximum file size 100 MiB.
                </p>

                <button
                  type="button"
                  disabled={splitting}
                  onClick={() => splitInputRef.current?.click()}
                  className="mt-4 inline-flex cursor-pointer items-center gap-2 rounded-xl bg-violet-600 px-4 py-2.5 text-xs font-bold text-white transition hover:bg-violet-700 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <FileText size={14} />
                  Browse PDF
                </button>

                <input
                  ref={splitInputRef}
                  id="pdf-split-input"
                  type="file"
                  accept=".pdf,application/pdf"
                  disabled={splitting}
                  className="hidden"
                  onChange={(event) => {
                    selectSplitFile(event.target.files?.[0] ?? null);
                    event.target.value = "";
                  }}
                />
              </div>

              {splitFile && (
                <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-violet-100 bg-violet-50/60 p-3">
                  <div className="flex min-w-0 items-center gap-3">
                    <div className="rounded-lg bg-white p-2 text-violet-600">
                      <FileText size={18} />
                    </div>
                    <div className="min-w-0">
                      <p className="truncate text-xs font-bold text-slate-800">
                        {splitFile.name}
                      </p>
                      <p className="mt-1 text-[10px] text-slate-500">
                        {(splitFile.size / (1024 * 1024)).toFixed(2)} MiB
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={splitting}
                    onClick={() => {
                      setSplitFile(null);
                      setSplitError(null);
                      setSplitSuccess(null);
                    }}
                    className="rounded-lg p-2 text-slate-500 transition hover:bg-white hover:text-rose-600 disabled:opacity-40"
                    aria-label="Remove selected PDF"
                    title="Remove PDF"
                  >
                    <X size={16} />
                  </button>
                </div>
              )}

              <div className="mt-5 grid gap-4 lg:grid-cols-2">
                <div className="rounded-xl border border-slate-200 p-4">
                  <div className="flex items-center gap-2">
                    <span className="flex size-7 items-center justify-center rounded-lg bg-blue-50 text-xs font-bold text-blue-700">
                      1
                    </span>
                    <h3 className="text-xs font-bold text-slate-800">
                      Extract selected pages
                    </h3>
                  </div>
                  <p className="mt-2 text-[11px] leading-5 text-slate-500">
                    Enter individual page numbers separated by commas.
                  </p>
                  <label
                    htmlFor="pdf-split-pages"
                    className="mt-4 block text-[11px] font-semibold text-slate-700"
                  >
                    Page numbers
                  </label>
                  <input
                    id="pdf-split-pages"
                    type="text"
                    value={splitPages}
                    disabled={splitting}
                    onChange={(event) => {
                      setSplitPages(event.target.value);
                      setSplitError(null);
                      setSplitSuccess(null);
                    }}
                    placeholder="Example: 1,2,5"
                    className="mt-2 w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-xs text-slate-800 outline-none transition focus:border-blue-400 focus:ring-2 focus:ring-blue-100 disabled:bg-slate-50"
                  />
                  <button
                    type="button"
                    onClick={() => void runPdfSplit("extract")}
                    disabled={splitting || !splitFile || !splitPages.trim()}
                    className="mt-4 flex w-full items-center justify-center gap-2 rounded-lg bg-blue-600 px-3 py-2.5 text-xs font-bold text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-500"
                  >
                    {splitting ? (
                      <Loader2 size={14} className="animate-spin" />
                    ) : (
                      <Download size={14} />
                    )}
                    Extract pages
                  </button>
                </div>

                <div className="rounded-xl border border-slate-200 p-4">
                  <div className="flex items-center gap-2">
                    <span className="flex size-7 items-center justify-center rounded-lg bg-amber-50 text-xs font-bold text-amber-700">
                      2
                    </span>
                    <h3 className="text-xs font-bold text-slate-800">
                      Split custom ranges
                    </h3>
                  </div>
                  <p className="mt-2 text-[11px] leading-5 text-slate-500">
                    Define inclusive page ranges. Each range becomes a separate PDF.
                  </p>
                  <label
                    htmlFor="pdf-split-ranges"
                    className="mt-4 block text-[11px] font-semibold text-slate-700"
                  >
                    Page ranges
                  </label>
                  <input
                    id="pdf-split-ranges"
                    type="text"
                    value={splitRanges}
                    disabled={splitting}
                    onChange={(event) => {
                      setSplitRanges(event.target.value);
                      setSplitError(null);
                      setSplitSuccess(null);
                    }}
                    placeholder="Example: 1-3,5-7"
                    className="mt-2 w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-xs text-slate-800 outline-none transition focus:border-amber-400 focus:ring-2 focus:ring-amber-100 disabled:bg-slate-50"
                  />
                  <button
                    type="button"
                    onClick={() => void runPdfSplit("ranges")}
                    disabled={splitting || !splitFile || !splitRanges.trim()}
                    className="mt-4 flex w-full items-center justify-center gap-2 rounded-lg bg-amber-600 px-3 py-2.5 text-xs font-bold text-white transition hover:bg-amber-700 disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-500"
                  >
                    {splitting ? (
                      <Loader2 size={14} className="animate-spin" />
                    ) : (
                      <FileArchive size={14} />
                    )}
                    Split ranges and download ZIP
                  </button>
                </div>
              </div>

              <div className="mt-4 rounded-xl border border-slate-200 p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <div className="rounded-lg bg-emerald-50 p-2 text-emerald-600">
                      <FileArchive size={18} />
                    </div>
                    <div>
                      <h3 className="text-xs font-bold text-slate-800">
                        Split every page
                      </h3>
                      <p className="mt-1 text-[11px] text-slate-500">
                        Create one individual PDF for every page and download them together as a ZIP.
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => void runPdfSplit("every-page")}
                    disabled={splitting || !splitFile}
                    className="flex shrink-0 items-center justify-center gap-2 rounded-lg bg-emerald-600 px-4 py-2.5 text-xs font-bold text-white transition hover:bg-emerald-700 disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-500"
                  >
                    {splitting ? (
                      <Loader2 size={14} className="animate-spin" />
                    ) : (
                      <Download size={14} />
                    )}
                    Split every page
                  </button>
                </div>
              </div>

              {splitting && (
                <div role="status" className="mt-4 flex items-center gap-2 rounded-xl border border-blue-100 bg-blue-50 p-3 text-xs text-blue-700">
                  <Loader2 size={15} className="animate-spin" />
                  Processing PDF. Please wait and keep this page open.
                </div>
              )}

              {splitError && (
                <div role="alert" className="mt-4 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs leading-5 text-rose-700">
                  <AlertCircle size={16} className="mt-0.5 shrink-0" />
                  <span>{splitError}</span>
                </div>
              )}

              {splitSuccess && (
                <div role="status" className="mt-4 flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs leading-5 text-emerald-700">
                  <CheckCircle2 size={16} className="mt-0.5 shrink-0" />
                  <span>{splitSuccess}</span>
                </div>
              )}
            </section>
            <section id="pdf-compress-tool" className="rounded-2xl border border-slate-200 bg-white p-5 sm:p-6">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2">
                    <div className="rounded-xl bg-emerald-50 p-2 text-emerald-600">
                      <FileText size={19} />
                    </div>
                    <h2 className="text-sm font-bold text-slate-900">PDF Compress</h2>
                  </div>
                  <p className="mt-2 text-xs leading-5 text-slate-500">
                    Optimize PDF structure and streams using lossless compression.
                    Scanned PDFs and already optimized files may not become smaller.
                  </p>
                </div>
                <span className="rounded-full bg-emerald-50 px-3 py-1 text-[10px] font-bold text-emerald-700">
                  LOSSLESS OPTIMIZATION
                </span>
              </div>

              <div className="mt-5 rounded-2xl border-2 border-dashed border-slate-200 bg-slate-50 p-5 text-center">
                <CloudUpload size={28} className="mx-auto text-emerald-500" />
                <p className="mt-3 text-sm font-bold text-slate-800">
                  Select a PDF to optimize
                </p>
                <p className="mt-1 text-[11px] text-slate-500">
                  Maximum file size 100 MiB. Processing runs on your local backend.
                </p>
                <button
                  type="button"
                  disabled={compressing}
                  onClick={() => compressInputRef.current?.click()}
                  className="mt-4 inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2.5 text-xs font-bold text-white transition hover:bg-emerald-700 disabled:opacity-50"
                >
                  <FileText size={14} />
                  Browse PDF
                </button>
                <input
                  ref={compressInputRef}
                  type="file"
                  accept=".pdf,application/pdf"
                  className="hidden"
                  disabled={compressing}
                  onChange={(event) => {
                    const selected = event.target.files?.[0] ?? null;
                    setCompressFile(selected);
                    setCompressError(null);
                    setCompressSuccess(null);
                    event.target.value = "";
                  }}
                />
              </div>

              {compressFile && (
                <div className="mt-4 flex items-center justify-between gap-3 rounded-xl border border-emerald-100 bg-emerald-50/60 p-3">
                  <div className="min-w-0">
                    <p className="truncate text-xs font-bold text-slate-800">{compressFile.name}</p>
                    <p className="mt-1 text-[10px] text-slate-500">
                      {(compressFile.size / (1024 * 1024)).toFixed(2)} MiB
                    </p>
                  </div>
                  <button
                    type="button"
                    disabled={compressing}
                    onClick={() => {
                      setCompressFile(null);
                      setCompressError(null);
                      setCompressSuccess(null);
                    }}
                    aria-label="Remove selected compression PDF"
                    className="rounded-lg p-2 text-slate-500 hover:bg-white hover:text-rose-600 disabled:opacity-40"
                  >
                    <X size={16} />
                  </button>
                </div>
              )}

              {compressError && (
                <div role="alert" className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
                  {compressError}
                </div>
              )}
              {compressSuccess && (
                <div role="status" className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs leading-5 text-emerald-700">
                  {compressSuccess}
                </div>
              )}

              <button
                type="button"
                onClick={() => void runPdfCompress()}
                disabled={compressing || !compressFile}
                className="mt-5 flex w-full items-center justify-center gap-2 rounded-xl bg-emerald-600 px-4 py-3 text-xs font-bold text-white transition hover:bg-emerald-700 disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-500"
              >
                {compressing ? (
                  <>
                    <Loader2 size={15} className="animate-spin" />
                    Optimizing PDF...
                  </>
                ) : (
                  <>
                    <Download size={15} />
                    Compress PDF
                  </>
                )}
              </button>
            </section>
            <section id="history" className="rounded-2xl border border-slate-200 bg-white p-5 sm:p-6">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-sm font-bold">Conversion history</h2>
                  <p className="mt-1 text-[11px] text-slate-500">
                    Real jobs stored in your local conversion database.
                  </p>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-xs text-slate-500">
                    {historyTotal} total job(s)
                  </span>
                  <button
                    onClick={() => void refreshHistory()}
                    disabled={historyLoading}
                    aria-label="Refresh conversion history"
                    className="rounded-lg border border-slate-200 p-2 text-slate-600 transition hover:bg-slate-50 disabled:opacity-50"
                  >
                    <RefreshCw size={15} className={historyLoading ? "animate-spin" : ""} />
                  </button>
                </div>
              </div>

              {historyError && (
                <div className="mt-4 rounded-lg border border-rose-100 bg-rose-50 p-3 text-xs text-rose-700">
                  {historyError}
                </div>
              )}

              {historyLoading && history.length === 0 ? (
                <p className="mt-5 rounded-xl bg-slate-50 p-5 text-center text-xs text-slate-500">
                  Loading conversion history...
                </p>
              ) : history.length === 0 ? (
                <div className="mt-5 rounded-xl border border-dashed border-slate-200 p-8 text-center">
                  <Clock3 size={24} className="mx-auto text-slate-300" />
                  <p className="mt-3 text-sm font-semibold text-slate-700">
                    No conversion jobs yet
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    Uploaded conversion jobs will appear here.
                  </p>
                </div>
              ) : (
                <div className="mt-5 space-y-2">
                  {history.map((item) => {
                    const sourceAsset = item.assets?.find((asset) => asset.role === "source");
                    const outputAsset = item.assets?.find((asset) => asset.role === "output");
                    const filename = sourceAsset?.filename ?? `Job ${item.job_id.slice(0, 8)}`;

                    return (
                      <div
                        key={item.job_id}
                        className="grid gap-3 rounded-xl border border-slate-200 p-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center"
                      >
                        <div className="min-w-0">
                          <p className="truncate text-xs font-bold text-slate-800" title={filename}>
                            {filename}
                          </p>
                          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] text-slate-500">
                            <span>
                              {item.source_format.toUpperCase()} → {item.target_format.toUpperCase()}
                            </span>
                            <span>Input: {formatBytes(item.input_size_bytes)}</span>
                            {outputAsset && (
                              <span>Output: {formatBytes(outputAsset.size_bytes)}</span>
                            )}
                            <span>
                              {item.created_at
                                ? new Date(item.created_at).toLocaleString()
                                : "Date unavailable"}
                            </span>
                          </div>
                          <p className="mt-1 break-all font-mono text-[9px] text-slate-400">
                            {item.job_id}
                          </p>
                        </div>

                        <div className="flex flex-wrap items-center gap-2 sm:justify-end">
                          <JobStatusBadge status={item.status} />
                          <button
                            onClick={() => void openHistoryJob(item)}
                            className="rounded-lg border border-slate-200 px-3 py-2 text-[10px] font-semibold text-slate-600 hover:bg-slate-50"
                          >
                            View job
                          </button>
                          {item.status === "completed" && outputAsset && (
                            <a
                              href={`/api/jobs/${encodeURIComponent(item.job_id)}/download`}
                              className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-2 text-[10px] font-semibold text-white hover:bg-emerald-700"
                            >
                              <Download size={12} />
                              Download
                            </a>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

              <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
                <p className="text-[10px] text-slate-500">
                  {historyTotal === 0
                    ? "No records"
                    : `Showing ${historyOffset + 1}–${historyOffset + history.length} of ${historyTotal}`}
                </p>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => void refreshHistory(Math.max(0, historyOffset - historyLimit))}
                    disabled={historyLoading || historyOffset === 0}
                    className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    Previous
                  </button>
                  <button
                    onClick={() => void refreshHistory(historyOffset + historyLimit)}
                    disabled={historyLoading || historyOffset + history.length >= historyTotal}
                    className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    Next
                  </button>
                </div>
              </div>
            </section>

            <section className="rounded-2xl border border-slate-200 bg-white p-5 sm:p-6">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <h2 className="text-sm font-bold">Conversion engine availability</h2>
                  <p className="mt-1 text-[11px] text-slate-500">Executable detection from the backend registry.</p>
                </div>
                <button onClick={() => void refreshCapabilities()} className="rounded-lg border border-slate-200 p-2 text-slate-600 hover:bg-slate-50" aria-label="Refresh engine availability">
                  <RefreshCw size={15} />
                </button>
              </div>
              {capabilities ? (
                <div className="mt-4 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                  {capabilities.engines.map((engine) => (
                    <div key={engine.name} className="flex items-center justify-between gap-2 rounded-xl border border-slate-200 p-3">
                      <div className="min-w-0">
                        <p className="text-xs font-bold text-slate-800">{engine.name}</p>
                        <p className="text-[10px] text-slate-500">{engine.executable}</p>
                      </div>
                      <span className={`shrink-0 rounded-full px-2 py-1 text-[9px] font-semibold ${engine.available ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-500"}`}>
                        {engine.available ? "Detected" : "Not detected"}
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="mt-4 text-xs text-slate-500">Engine information is not available.</p>
              )}
              <p className="mt-3 text-[10px] text-slate-400">
                Recognized formats: {capabilities?.format_count ?? "—"} · Tested routes: {capabilities?.route_count ?? "—"}
              </p>
            </section>

            <section id="security" className="flex flex-col gap-3 rounded-2xl border border-slate-200 bg-white p-5 sm:flex-row sm:items-center sm:justify-between sm:p-6">
              <div className="flex items-start gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-emerald-700">
                  <ShieldCheck size={20} />
                </div>
                <div>
                  <p className="text-sm font-bold">Privacy-first architecture</p>
                  <p className="mt-1 max-w-2xl text-xs leading-5 text-slate-500">
                    Local storage and controlled processing are implemented. Authentication, rate limiting and stronger worker isolation remain necessary before public production use.
                  </p>
                </div>
              </div>
              <span className="shrink-0 rounded-full bg-amber-50 px-3 py-1.5 text-[10px] font-bold text-amber-700">Security hardening in progress</span>
            </section>

            <footer id="settings" className="flex flex-col gap-2 pb-4 text-[11px] text-slate-400 sm:flex-row sm:items-center sm:justify-between">
              <span>© 2026 Advanced Converter</span>
              <span>Local-first · Built for a simpler file workflow</span>
            </footer>
          </div>
        </main>
      </div>
    </div>
  );
}

