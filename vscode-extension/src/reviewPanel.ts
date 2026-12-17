import * as vscode from "vscode";
import { ReviewRecord, TutorApiClient } from "./apiClient";
import { baseWebviewCss, clientRenderHelpersJs, katexUris, makeNonce } from "./webviewUtils";

type ReviewMessage =
  | { type: "loadQuestion" }
  | { type: "submitAnswer"; question: string; answer: string }
  | { type: "rate"; rating: "remembered" | "vague" | "forgot" }
  | { type: "openProblem"; problemId: string };

const INTERVAL_DAYS = [1, 3, 7, 14, 30];

export class ReviewPanel {
  private static current: ReviewPanel | undefined;

  private readonly panel: vscode.WebviewPanel;
  private review: ReviewRecord;
  private disposables: vscode.Disposable[] = [];

  static show(
    extensionUri: vscode.Uri,
    api: TutorApiClient,
    review: ReviewRecord,
    onReviewCompleted: () => void,
    onOpenProblem: (problemId: string) => void
  ): void {
    if (ReviewPanel.current) {
      ReviewPanel.current.review = review;
      ReviewPanel.current.panel.title = `Review: ${review.concept}`;
      ReviewPanel.current.render();
      ReviewPanel.current.panel.reveal(vscode.ViewColumn.Beside, false);
      return;
    }

    const panel = vscode.window.createWebviewPanel(
      "codeforcesTutor.review",
      `Review: ${review.concept}`,
      vscode.ViewColumn.Beside,
      {
        enableScripts: true,
        retainContextWhenHidden: true,
        localResourceRoots: [vscode.Uri.joinPath(extensionUri, "media")],
      }
    );

    ReviewPanel.current = new ReviewPanel(
      panel,
      extensionUri,
      api,
      review,
      onReviewCompleted,
      onOpenProblem
    );
  }

  private constructor(
    panel: vscode.WebviewPanel,
    private readonly extensionUri: vscode.Uri,
    private readonly api: TutorApiClient,
    review: ReviewRecord,
    private readonly onReviewCompleted: () => void,
    private readonly onOpenProblem: (problemId: string) => void
  ) {
    this.panel = panel;
    this.review = review;

    this.panel.onDidDispose(() => this.dispose(), null, this.disposables);
    this.panel.webview.onDidReceiveMessage(
      (msg: ReviewMessage) => this.handleMessage(msg),
      null,
      this.disposables
    );

    this.render();
  }

  private async handleMessage(msg: ReviewMessage): Promise<void> {
    if (msg.type === "openProblem") {
      this.onOpenProblem(msg.problemId);
      return;
    }

    if (msg.type === "loadQuestion") {
      try {
        const question = await this.api.reviewQuestion(this.review.problem_id);
        void this.panel.webview.postMessage({ type: "questionLoaded", question });
      } catch (err) {
        void this.panel.webview.postMessage({
          type: "questionError",
          error: err instanceof Error ? err.message : String(err),
        });
      }
      return;
    }

    if (msg.type === "submitAnswer") {
      try {
        const feedback = await this.api.reviewFeedback(
          this.review.problem_id,
          msg.question,
          msg.answer
        );
        void this.panel.webview.postMessage({ type: "feedbackLoaded", feedback });
      } catch (err) {
        void this.panel.webview.postMessage({
          type: "feedbackError",
          error: err instanceof Error ? err.message : String(err),
        });
      }
      return;
    }

    if (msg.type === "rate") {
      try {
        const res = await this.api.rateReview(this.review.problem_id, msg.rating);
        this.onReviewCompleted();
        void this.panel.webview.postMessage({
          type: "rated",
          rating: msg.rating,
          intervalStep: res.interval_step,
          nextReview: res.next_review,
        });
      } catch (err) {
        void this.panel.webview.postMessage({
          type: "rateError",
          error: err instanceof Error ? err.message : String(err),
        });
      }
    }
  }

  private render(): void {
    const webview = this.panel.webview;
    const nonce = makeNonce();
    const { cssUri, jsUri } = katexUris(webview, this.extensionUri);
    const step = this.review.interval_step;
    const nextRememberedDays = INTERVAL_DAYS[Math.min(step + 1, INTERVAL_DAYS.length - 1)];
    const nextVagueDays = INTERVAL_DAYS[step];
    const nextForgotDays = INTERVAL_DAYS[0];
    const payload = JSON.stringify({
      review: this.review,
      nextDays: {
        remembered: nextRememberedDays,
        vague: nextVagueDays,
        forgot: nextForgotDays,
      },
    }).replace(/</g, "\\u003c");

    webview.html = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta http-equiv="Content-Security-Policy"
        content="default-src 'none';
                 style-src ${webview.cspSource} 'unsafe-inline';
                 font-src ${webview.cspSource};
                 script-src ${webview.cspSource} 'nonce-${nonce}';" />
  <link rel="stylesheet" href="${cssUri}" />
  <style>
    ${baseWebviewCss()}
    .rating-row {
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
      margin-top: 10px;
    }
    .rating-row button {
      flex: 1;
      min-width: 140px;
      padding: 8px 12px;
    }
    .spinner {
      display: inline-block;
      width: 12px;
      height: 12px;
      border: 2px solid var(--subtle-border);
      border-top-color: var(--vscode-foreground);
      border-radius: 50%;
      animation: spin 0.8s linear infinite;
      margin-right: 8px;
      vertical-align: middle;
    }
    @keyframes spin { to { transform: rotate(360deg); } }
  </style>
</head>
<body>
  <div id="root"></div>

  <script src="${jsUri}"></script>
  <script nonce="${nonce}">
    const vscode = acquireVsCodeApi();
    const data = ${payload};
    let currentQuestion = "";

    ${clientRenderHelpersJs()}

    function init() {
      const r = data.review;
      document.getElementById("root").innerHTML =
        '<h1>Concept Review</h1>' +
        '<div class="pill-row">' +
          '<span class="pill rating">' + escapeHtml(r.concept) + '</span>' +
          '<span class="pill">From ' + escapeHtml(r.problem_id) + (r.title ? " · " + escapeHtml(r.title) : "") + '</span>' +
          '<span class="pill">Leitner step ' + (r.interval_step + 1) + ' / 5</span>' +
          '<button class="secondary" id="open-problem-btn" style="padding:2px 8px;">View Problem</button>' +
        '</div>' +
        '<h2>Question</h2>' +
        '<div id="question-box" class="card"><span class="spinner"></span>Generating review question from local LLM...</div>' +
        '<h2>Your Answer</h2>' +
        '<textarea id="answer-input" placeholder="Explain in your own words..."></textarea>' +
        '<div style="display:flex;align-items:center;gap:10px;">' +
          '<button id="feedback-btn" disabled>Get Advisory Feedback</button>' +
          '<span id="feedback-status" class="muted"></span>' +
        '</div>' +
        '<div id="feedback-box"></div>' +
        '<h2>Self-Rating <span class="muted">(your rating decides the schedule)</span></h2>' +
        '<div class="rating-row">' +
          '<button data-rate="remembered">Remembered (+' + data.nextDays.remembered + 'd)</button>' +
          '<button class="secondary" data-rate="vague">Vague (+' + data.nextDays.vague + 'd)</button>' +
          '<button class="secondary" data-rate="forgot">Forgot (+' + data.nextDays.forgot + 'd)</button>' +
        '</div>' +
        '<div id="rate-result" style="margin-top:12px;"></div>';

      document.getElementById("open-problem-btn").addEventListener("click", () => {
        vscode.postMessage({ type: "openProblem", problemId: r.problem_id });
      });

      document.getElementById("feedback-btn").addEventListener("click", () => {
        const answer = document.getElementById("answer-input").value.trim();
        if (!answer) {
          document.getElementById("feedback-box").innerHTML =
            '<div class="error-banner">Write your answer first, or skip directly to self-rating below.</div>';
          return;
        }
        document.getElementById("feedback-btn").disabled = true;
        document.getElementById("feedback-status").innerHTML = '<span class="spinner"></span>Asking local LLM...';
        document.getElementById("feedback-box").innerHTML = "";
        vscode.postMessage({ type: "submitAnswer", question: currentQuestion, answer });
      });

      document.querySelectorAll("[data-rate]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const rating = btn.getAttribute("data-rate");
          document.querySelectorAll("[data-rate]").forEach((b) => (b.disabled = true));
          vscode.postMessage({ type: "rate", rating });
        });
      });

      vscode.postMessage({ type: "loadQuestion" });
    }

    window.addEventListener("message", (event) => {
      const msg = event.data;
      if (msg.type === "questionLoaded") {
        currentQuestion = msg.question;
        document.getElementById("question-box").innerHTML = renderRichText(msg.question);
        document.getElementById("feedback-btn").disabled = false;
      } else if (msg.type === "questionError") {
        document.getElementById("question-box").innerHTML =
          '<div class="error-banner">' + escapeHtml(msg.error) + '</div>';
      } else if (msg.type === "feedbackLoaded") {
        document.getElementById("feedback-btn").disabled = false;
        document.getElementById("feedback-status").textContent = "";
        document.getElementById("feedback-box").innerHTML =
          '<div class="card"><h3>Advisory Feedback</h3>' + renderRichText(msg.feedback) + '</div>';
      } else if (msg.type === "feedbackError") {
        document.getElementById("feedback-btn").disabled = false;
        document.getElementById("feedback-status").textContent = "";
        document.getElementById("feedback-box").innerHTML =
          '<div class="error-banner">' + escapeHtml(msg.error) + '</div>';
      } else if (msg.type === "rated") {
        document.getElementById("rate-result").innerHTML =
          '<div class="card">Saved as <strong>' + escapeHtml(msg.rating) +
          '</strong> (Leitner step ' + (msg.intervalStep + 1) + ' / 5). Next review scheduled for <strong>' +
          escapeHtml(msg.nextReview) + '</strong>.</div>';
      } else if (msg.type === "rateError") {
        document.querySelectorAll("[data-rate]").forEach((b) => (b.disabled = false));
        document.getElementById("rate-result").innerHTML =
          '<div class="error-banner">' + escapeHtml(msg.error) + '</div>';
      }
    });

    init();
  </script>
</body>
</html>`;
  }

  private dispose(): void {
    ReviewPanel.current = undefined;
    while (this.disposables.length > 0) {
      this.disposables.pop()?.dispose();
    }
  }
}
