import * as vscode from "vscode";
import {
  ProblemFilter,
  ProblemSummary,
  ReviewRecord,
  TutorApiClient,
} from "./apiClient";

const PAGE_SIZE = 50;

class SidebarItem extends vscode.TreeItem {
  constructor(
    label: string,
    description?: string,
    tooltip?: string,
    icon?: vscode.ThemeIcon,
    command?: vscode.Command
  ) {
    super(label, vscode.TreeItemCollapsibleState.None);
    this.description = description;
    this.tooltip = tooltip;
    this.iconPath = icon;
    this.command = command;
  }
}

export class ProblemsProvider implements vscode.TreeDataProvider<SidebarItem> {
  private readonly _onDidChangeTreeData = new vscode.EventEmitter<SidebarItem | undefined>();
  readonly onDidChangeTreeData = this._onDidChangeTreeData.event;

  private filter: ProblemFilter = {};
  private semanticQuery: string | null = null;
  private items: ProblemSummary[] = [];
  private total = 0;
  private errorMessage: string | null = null;
  private loaded = false;

  constructor(private readonly api: TutorApiClient) {}

  get activeFilter(): ProblemFilter {
    return { ...this.filter };
  }

  get activeSemanticQuery(): string | null {
    return this.semanticQuery;
  }

  async setFilter(filter: ProblemFilter): Promise<void> {
    this.filter = filter;
    this.semanticQuery = null;
    await this.reload();
  }

  async setSemanticSearch(query: string, filter: ProblemFilter = {}): Promise<void> {
    this.semanticQuery = query;
    this.filter = filter;
    await this.reload();
  }

  async clearFilter(): Promise<void> {
    this.filter = {};
    this.semanticQuery = null;
    await this.reload();
  }

  async reload(): Promise<void> {
    this.errorMessage = null;
    this.loaded = true;
    try {
      if (this.semanticQuery) {
        const matches = await this.api.semanticSearch(this.semanticQuery, this.filter, 30);
        this.items = matches;
        this.total = matches.length;
      } else {
        const res = await this.api.listProblems(this.filter, PAGE_SIZE, 0);
        this.items = res.problems;
        this.total = res.total;
      }
    } catch (err) {
      this.items = [];
      this.total = 0;
      this.errorMessage = err instanceof Error ? err.message : String(err);
    }
    this._onDidChangeTreeData.fire(undefined);
  }

  async loadMore(): Promise<void> {
    if (this.semanticQuery || this.items.length >= this.total) {
      return;
    }
    try {
      const res = await this.api.listProblems(this.filter, PAGE_SIZE, this.items.length);
      this.items = [...this.items, ...res.problems];
      this.total = res.total;
      this._onDidChangeTreeData.fire(undefined);
    } catch (err) {
      vscode.window.showErrorMessage(
        err instanceof Error ? err.message : String(err)
      );
    }
  }

  getTreeItem(element: SidebarItem): vscode.TreeItem {
    return element;
  }

  async getChildren(): Promise<SidebarItem[]> {
    if (!this.loaded) {
      await this.reload();
    }

    if (this.errorMessage) {
      return [
        new SidebarItem(
          "API server unreachable",
          "Click to retry",
          this.errorMessage,
          new vscode.ThemeIcon("warning"),
          { command: "codeforcesTutor.refresh", title: "Retry" }
        ),
      ];
    }

    const nodes: SidebarItem[] = [];

    const summary = this.describeActiveFilter();
    if (summary) {
      nodes.push(
        new SidebarItem(
          summary,
          `${this.total} match${this.total === 1 ? "" : "es"}`,
          "Click to clear filters",
          new vscode.ThemeIcon(this.semanticQuery ? "sparkle" : "filter"),
          { command: "codeforcesTutor.clearFilter", title: "Clear Filter" }
        )
      );
    }

    if (this.items.length === 0) {
      nodes.push(
        new SidebarItem(
          "No matching problems",
          undefined,
          "Try clearing or broadening your filters",
          new vscode.ThemeIcon("info")
        )
      );
      return nodes;
    }

    for (const problem of this.items) {
      const ratingLabel = problem.rating !== null ? String(problem.rating) : "unrated";
      const desc =
        problem.score !== undefined
          ? `${problem.id} · ${ratingLabel} · ${(problem.score * 100).toFixed(0)}%`
          : `${problem.id} · ${ratingLabel}`;
      nodes.push(
        new SidebarItem(
          problem.title,
          desc,
          `${problem.id} — ${problem.title} (Rating: ${ratingLabel})`,
          new vscode.ThemeIcon("symbol-file"),
          {
            command: "codeforcesTutor.openProblem",
            title: "Open Problem",
            arguments: [problem.id],
          }
        )
      );
    }

    if (!this.semanticQuery && this.items.length < this.total) {
      const remaining = this.total - this.items.length;
      nodes.push(
        new SidebarItem(
          `Load more (${Math.min(PAGE_SIZE, remaining)} of ${remaining} remaining)...`,
          undefined,
          "Fetch next page of problems",
          new vscode.ThemeIcon("ellipsis"),
          { command: "codeforcesTutor.loadMoreProblems", title: "Load More" }
        )
      );
    }

    return nodes;
  }

  private describeActiveFilter(): string | null {
    const parts: string[] = [];
    if (this.semanticQuery) {
      parts.push(`Meaning: "${this.semanticQuery}"`);
    }
    if (this.filter.minRating !== undefined || this.filter.maxRating !== undefined) {
      parts.push(`${this.filter.minRating ?? "any"}–${this.filter.maxRating ?? "any"}`);
    }
    if (this.filter.tag) {
      parts.push(`#${this.filter.tag}`);
    }
    if (this.filter.query) {
      parts.push(`"${this.filter.query}"`);
    }
    return parts.length > 0 ? parts.join(" · ") : null;
  }
}

export class ReviewsProvider implements vscode.TreeDataProvider<SidebarItem> {
  private readonly _onDidChangeTreeData = new vscode.EventEmitter<SidebarItem | undefined>();
  readonly onDidChangeTreeData = this._onDidChangeTreeData.event;

  private reviews: ReviewRecord[] = [];
  private errorMessage: string | null = null;
  private loaded = false;

  constructor(private readonly api: TutorApiClient) {}

  get dueCount(): number {
    return this.reviews.length;
  }

  async reload(): Promise<void> {
    this.errorMessage = null;
    this.loaded = true;
    try {
      this.reviews = await this.api.dueReviews();
    } catch (err) {
      this.reviews = [];
      this.errorMessage = err instanceof Error ? err.message : String(err);
    }
    this._onDidChangeTreeData.fire(undefined);
  }

  getTreeItem(element: SidebarItem): vscode.TreeItem {
    return element;
  }

  async getChildren(): Promise<SidebarItem[]> {
    if (!this.loaded) {
      await this.reload();
    }
    if (this.errorMessage) {
      return [
        new SidebarItem(
          "API server unreachable",
          "Click to retry",
          this.errorMessage,
          new vscode.ThemeIcon("warning"),
          { command: "codeforcesTutor.refresh", title: "Retry" }
        ),
      ];
    }
    if (this.reviews.length === 0) {
      return [
        new SidebarItem(
          "No concepts due today",
          "All caught up!",
          "Request a hint on a problem to schedule its concept for review.",
          new vscode.ThemeIcon("check")
        ),
      ];
    }
    return this.reviews.map(
      (review) =>
        new SidebarItem(
          review.concept,
          `${review.problem_id} · step ${review.interval_step + 1}/5`,
          `Review concept "${review.concept}" from ${review.title ?? review.problem_id} (due ${review.next_review})`,
          new vscode.ThemeIcon("mortar-board"),
          {
            command: "codeforcesTutor.openReview",
            title: "Start Review",
            arguments: [review],
          }
        )
    );
  }
}
