import type {
  AnalysisJobStatus,
  AnalysisReport,
  AnalysisSummary,
  CorpusSource,
  StatuteNode,
  StatuteTree,
  SystemStatus,
} from "./types";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: {
      Accept: "application/json",
      ...(init?.headers ?? {}),
    },
  });

  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") {
        detail = body.detail;
      } else if (Array.isArray(body.detail) && body.detail.length > 0) {
        const first = body.detail[0] as { msg?: string };
        detail = first.msg ?? detail;
      }
    } catch {
      // Ignore parse errors on non-JSON failure responses.
    }
    throw new ApiError(response.status, detail);
  }

  return (await response.json()) as T;
}

export function fetchSystemStatus(): Promise<SystemStatus> {
  return requestJson<SystemStatus>("/v1/system/status");
}

export function fetchCorpusSources(): Promise<CorpusSource[]> {
  return requestJson<CorpusSource[]>("/v1/corpus");
}

export function fetchRecentAnalyses(limit = 30): Promise<AnalysisSummary[]> {
  return requestJson<AnalysisSummary[]>(`/v1/analyses?limit=${limit}`);
}

export function fetchAnalysis(analysisId: string): Promise<AnalysisReport> {
  return requestJson<AnalysisReport>(`/v1/analyses/${encodeURIComponent(analysisId)}`);
}

export async function fetchAnalysisMarkdown(analysisId: string): Promise<string> {
  const response = await fetch(`/v1/analyses/${encodeURIComponent(analysisId)}/markdown`);
  if (!response.ok) {
    throw new ApiError(response.status, `Could not export Markdown (${response.status})`);
  }
  return response.text();
}

export async function deleteAnalysis(analysisId: string): Promise<void> {
  const response = await fetch(`/v1/analyses/${encodeURIComponent(analysisId)}`, {
    method: "DELETE",
  });
  if (!response.ok && response.status !== 204) {
    throw new ApiError(response.status, `Could not delete analysis (${response.status})`);
  }
}

export function startCorpusJob(slug: string): Promise<AnalysisJobStatus> {
  return requestJson<AnalysisJobStatus>(`/v1/jobs/corpus/${encodeURIComponent(slug)}`, {
    method: "POST",
  });
}

export function startUrlJob(url: string): Promise<AnalysisJobStatus> {
  return requestJson<AnalysisJobStatus>("/v1/jobs/url", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url }),
  });
}

export function startTextJob(payload: {
  text: string;
  title?: string;
  publisher?: string;
}): Promise<AnalysisJobStatus> {
  return requestJson<AnalysisJobStatus>("/v1/jobs/text", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function startPdfJob(file: File): Promise<AnalysisJobStatus> {
  const formData = new FormData();
  formData.append("file", file);
  return requestJson<AnalysisJobStatus>("/v1/jobs/pdf", {
    method: "POST",
    body: formData,
  });
}

export function fetchJobStatus(jobId: string): Promise<AnalysisJobStatus> {
  return requestJson<AnalysisJobStatus>(`/v1/jobs/${encodeURIComponent(jobId)}`);
}

let cachedStatuteTree: Promise<StatuteTree> | null = null;

export function fetchStatuteTree(slug = "dpdp-act-2023"): Promise<StatuteTree> {
  if (slug === "dpdp-act-2023") {
    if (!cachedStatuteTree) {
      cachedStatuteTree = requestJson<StatuteTree>(`/v1/statutes/${encodeURIComponent(slug)}`).catch(
        (err) => {
          cachedStatuteTree = null;
          throw err;
        },
      );
    }
    return cachedStatuteTree;
  }
  return requestJson<StatuteTree>(`/v1/statutes/${encodeURIComponent(slug)}`);
}

export function indexStatuteNodes(tree: StatuteTree): Map<string, StatuteNode> {
  const map = new Map<string, StatuteNode>();
  const walk = (node: StatuteNode) => {
    map.set(node.node_id, node);
    for (const child of node.children) {
      walk(child);
    }
  };
  walk(tree.root);
  return map;
}
