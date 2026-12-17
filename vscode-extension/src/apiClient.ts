import * as vscode from "vscode";

export interface HealthResponse {
  status: string;
  problems: number;
  search_ready: boolean;
  due_reviews: number;
  llm_base_url: string;
  llm_reachable: boolean;
}

export interface TagCount {
  tag: string;
  problems: number;
}

export interface ProblemSummary {
  id: string;
  title: string;
  rating: number | null;
  score?: number;
}

export interface ProblemListResponse {
  total: number;
  offset: number;
  limit: number;
  problems: ProblemSummary[];
}

export interface ProblemExample {
  input: string;
  output: string;
}

export interface HintRecord {
  id: number;
  problem_id: string;
  created_at: string;
  attempt_text: string;
  hint_level: "nudge" | "approach" | "walkthrough";
  hint_text: string;
  concept: string;
}

export interface ReviewRecord {
  problem_id: string;
  title?: string;
  concept: string;
  interval_step: number;
  next_review: string;
  last_rating: string | null;
}

export interface ProblemDetail {
  id: string;
  contest_id: string;
  problem_index: string;
  title: string;
  contest_name: string;
  contest_year: number | null;
  rating: number | null;
  description: string | null;
  input_format: string | null;
  output_format: string | null;
  interaction_format: string | null;
  note: string | null;
  examples: ProblemExample[];
  has_editorial: boolean;
  time_limit: number | null;
  memory_limit: number | null;
  tags: string[];
  past_hints: HintRecord[];
  review: ReviewRecord | null;
}

export interface Profile {
  goal: string;
  level: string;
  language: string;
  default_hint_level: "nudge" | "approach" | "walkthrough";
}

export interface HintResponse {
  hint: string;
  concept: string;
  hint_level: "nudge" | "approach" | "walkthrough";
  next_review: string;
}

export interface ProblemFilter {
  minRating?: number;
  maxRating?: number;
  tag?: string;
  query?: string;
}

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status?: number
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export class TutorApiClient {
  get baseUrl(): string {
    const raw = vscode.workspace
      .getConfiguration("codeforcesTutor")
      .get<string>("apiUrl", "http://127.0.0.1:8765");
    return raw.replace(/\/+$/, "");
  }

  private async request<T>(
    path: string,
    init?: RequestInit,
    timeoutMs = 15_000
  ): Promise<T> {
    const url = `${this.baseUrl}${path}`;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);

    try {
      const response = await fetch(url, {
        ...init,
        headers: {
          "Content-Type": "application/json",
          ...(init?.headers ?? {}),
        },
        signal: controller.signal,
      });

      const text = await response.text();
      let parsed: unknown = {};
      if (text) {
        try {
          parsed = JSON.parse(text);
        } catch {
          throw new ApiError(
            `Unexpected non-JSON reply from ${url} (HTTP ${response.status}).`,
            response.status
          );
        }
      }

      if (!response.ok) {
        const message =
          typeof parsed === "object" &&
          parsed !== null &&
          "error" in parsed &&
          typeof (parsed as { error: unknown }).error === "string"
            ? (parsed as { error: string }).error
            : `API request failed with HTTP ${response.status}`;
        throw new ApiError(message, response.status);
      }

      return parsed as T;
    } catch (err) {
      if (err instanceof ApiError) {
        throw err;
      }
      if (err instanceof Error && err.name === "AbortError") {
        throw new ApiError(`Request to ${url} timed out.`);
      }
      throw new ApiError(
        `Cannot reach Codeforces Tutor API at ${this.baseUrl}. Make sure \`python -m tutor.api\` is running.`
      );
    } finally {
      clearTimeout(timer);
    }
  }

  health(): Promise<HealthResponse> {
    return this.request<HealthResponse>("/api/health", undefined, 5_000);
  }

  async tags(): Promise<TagCount[]> {
    const data = await this.request<{ tags: TagCount[] }>("/api/tags");
    return data.tags;
  }

  listProblems(
    filter: ProblemFilter,
    limit = 50,
    offset = 0
  ): Promise<ProblemListResponse> {
    const params = new URLSearchParams();
    params.set("limit", String(limit));
    params.set("offset", String(offset));
    if (filter.minRating !== undefined) {
      params.set("min_rating", String(filter.minRating));
    }
    if (filter.maxRating !== undefined) {
      params.set("max_rating", String(filter.maxRating));
    }
    if (filter.tag) {
      params.set("tag", filter.tag);
    }
    if (filter.query) {
      params.set("q", filter.query);
    }
    return this.request<ProblemListResponse>(`/api/problems?${params.toString()}`);
  }

  getProblem(problemId: string): Promise<ProblemDetail> {
    return this.request<ProblemDetail>(`/api/problems/${encodeURIComponent(problemId)}`);
  }

  randomProblem(filter: ProblemFilter): Promise<ProblemSummary> {
    const params = new URLSearchParams();
    if (filter.minRating !== undefined) {
      params.set("min_rating", String(filter.minRating));
    }
    if (filter.maxRating !== undefined) {
      params.set("max_rating", String(filter.maxRating));
    }
    if (filter.tag) {
      params.set("tag", filter.tag);
    }
    if (filter.query) {
      params.set("q", filter.query);
    }
    const qs = params.toString();
    return this.request<ProblemSummary>(`/api/problems/random${qs ? `?${qs}` : ""}`);
  }

  async similarProblems(problemId: string, limit = 15): Promise<ProblemSummary[]> {
    const data = await this.request<{ problems: ProblemSummary[] }>(
      `/api/problems/${encodeURIComponent(problemId)}/similar?limit=${limit}`
    );
    return data.problems;
  }

  async semanticSearch(
    query: string,
    filter: ProblemFilter,
    limit = 30
  ): Promise<ProblemSummary[]> {
    const params = new URLSearchParams();
    params.set("q", query);
    params.set("limit", String(limit));
    if (filter.minRating !== undefined) {
      params.set("min_rating", String(filter.minRating));
    }
    if (filter.maxRating !== undefined) {
      params.set("max_rating", String(filter.maxRating));
    }
    if (filter.tag) {
      params.set("tag", filter.tag);
    }
    const data = await this.request<{ problems: ProblemSummary[] }>(
      `/api/search?${params.toString()}`,
      undefined,
      60_000
    );
    return data.problems;
  }

  async getProfile(): Promise<Profile | null> {
    const data = await this.request<{ profile: Profile | null }>("/api/profile");
    return data.profile;
  }

  async saveProfile(profile: Profile): Promise<Profile> {
    const data = await this.request<{ profile: Profile }>("/api/profile", {
      method: "PUT",
      body: JSON.stringify(profile),
    });
    return data.profile;
  }

  requestHint(
    problemId: string,
    attempt: string,
    level?: "nudge" | "approach" | "walkthrough"
  ): Promise<HintResponse> {
    return this.request<HintResponse>(
      `/api/problems/${encodeURIComponent(problemId)}/hint`,
      {
        method: "POST",
        body: JSON.stringify({ attempt, level }),
      },
      310_000
    );
  }

  async dueReviews(): Promise<ReviewRecord[]> {
    const data = await this.request<{ reviews: ReviewRecord[] }>("/api/reviews/due");
    return data.reviews;
  }

  async reviewQuestion(problemId: string): Promise<string> {
    const data = await this.request<{ question: string }>(
      `/api/reviews/${encodeURIComponent(problemId)}/question`,
      { method: "POST" },
      310_000
    );
    return data.question;
  }

  async reviewFeedback(
    problemId: string,
    question: string,
    answer: string
  ): Promise<string> {
    const data = await this.request<{ feedback: string }>(
      `/api/reviews/${encodeURIComponent(problemId)}/feedback`,
      {
        method: "POST",
        body: JSON.stringify({ question, answer }),
      },
      310_000
    );
    return data.feedback;
  }

  rateReview(
    problemId: string,
    rating: "remembered" | "vague" | "forgot"
  ): Promise<{ interval_step: number; next_review: string }> {
    return this.request<{ interval_step: number; next_review: string }>(
      `/api/reviews/${encodeURIComponent(problemId)}/rate`,
      {
        method: "POST",
        body: JSON.stringify({ rating }),
      }
    );
  }
}
