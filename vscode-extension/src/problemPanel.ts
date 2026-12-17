import * as vscode from "vscode";
import { ProblemDetail, Profile, TutorApiClient } from "./apiClient";
import { baseWebviewCss, clientRenderHelpersJs, katexUris, makeNonce } from "./webviewUtils";

type WebviewMessage =
  | { type: "copyInput"; text: string; index: number }
  | { type: "requestHint"; attempt: string; level: "nudge" | "approach" | "walkthrough" }
  | { type: "loadSimilar" }
  | { type: "openProblem"; problemId: string }
  | { type: "editProfile" };

export class ProblemPanel {
  private static current: ProblemPanel | undefined;

  private readonly panel: vscode.WebviewPanel;
  private problem: ProblemDetail;
  private profile: Profile | null;
  private disposables: vscode.Disposable[] = [];

  static async show(
    extensionUri: vscode.Uri,
    api: TutorApiClient,
    problemId: string,
    onHintLogged: () => void,
    onEditProfile: () => Promise<void>
  ): Promise<void> {
    const [problem, profile] = await Promise.all([
      api.getProblem(problemId),
      api.getProfile().catch(() => null),
    ]);

    if (ProblemPanel.current) {
      ProblemPanel.current.problem = problem;
      ProblemPanel.current.profile = profile;
      ProblemPanel.current.panel.title = `${problem.id} ${problem.title}`;
      ProblemPanel.current.render();
      ProblemPanel.current.panel.reveal(vscode.ViewColumn.Beside, false);
      return;
    }

    const panel = vscode.window.createWebviewPanel(
      "codeforcesTutor.problem",
      `${problem.id} ${problem.title}`,
      vscode.ViewColumn.Beside,
      {
        enableScripts: true,
        retainContextWhenHidden: true,
        localResourceRoots: [vscode.Uri.joinPath(extensionUri, "media")],
      }
    );

    ProblemPanel.current = new ProblemPanel(
      panel,
      extensionUri,
      api,
      problem,
      profile,
      onHintLogged,
      onEditProfile
    );
  }

  private constructor(
    panel: vscode.WebviewPanel,
    private readonly extensionUri: vscode.Uri,
    private readonly api: TutorApiClient,
    problem: ProblemDetail,
    profile: Profile | null,
    private readonly onHintLogged: () => void,
    private readonly onEditProfile: () => Promise<void>
  ) {
    this.panel = panel;
    this.problem = problem;
    this.profile = profile;

    this.panel.onDidDispose(() => this.dispose(), null, this.disposables);
    this.panel.webview.onDidReceiveMessage(
      (msg: WebviewMessage) => this.handleMessage(msg),
      null,
      this.disposables
    );

    this.render();
  }

  private async handleMessage(msg: WebviewMessage): Promise<void> {
    if (msg.type === "copyInput") {
      await vscode.env.clipboard.writeText(msg.text);
      void this.panel.webview.postMessage({ type: "copiedInput", index: msg.index });
      return;
    }

    if (msg.type === "openProblem") {
      try {
        await ProblemPanel.show(
          this.extensionUri,
          this.api,
          msg.problemId,
          this.onHintLogged,
          this.onEditProfile
        );
      } catch (err) {
        vscode.window.showErrorMessage(err instanceof Error ? err.message : String(err));
      }
      return;
    }

    if (msg.type === "editProfile") {
      await this.onEditProfile();
      this.profile = await this.api.getProfile().catch(() => null);
      void this.panel.webview.postMessage({ type: "profileUpdated", profile: this.profile });
      return;
    }

    if (msg.type === "loadSimilar") {
      try {
        const similar = await this.api.similarProblems(this.problem.id, 15);
        void this.panel.webview.postMessage({ type: "similarLoaded", problems: similar });
      } catch (err) {
        void this.panel.webview.postMessage({
          type: "similarError",
          error: err instanceof Error ? err.message : String(err),
        });
      }
      return;
    }

    if (msg.type === "requestHint") {
      try {
        const res = await this.api.requestHint(this.problem.id, msg.attempt, msg.level);
        // Reload problem detail so past_hints and review stay in sync.
        this.problem = await this.api.getProblem(this.problem.id);
        this.onHintLogged();
        void this.panel.webview.postMessage({
          type: "hintResult",
          result: res,
          pastHints: this.problem.past_hints,
        });
      } catch (err) {
        void this.panel.webview.postMessage({
          type: "hintError",
          error: err instanceof Error ? err.message : String(err),
        });
      }
    }
  }

  private render(): void {
    const webview = this.panel.webview;
    const nonce = makeNonce();
    const { cssUri, jsUri } = katexUris(webview, this.extensionUri);
    const initialData = JSON.stringify({
      problem: this.problem,
      profile: this.profile,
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
    .examples-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 12px;
      margin: 10px 0 14px;
    }
    @media (max-width: 600px) {
      .examples-grid { grid-template-columns: 1fr; }
    }
    .example-box {
      background: var(--card-bg);
      border: 1px solid var(--subtle-border);
      border-radius: 6px;
      padding: 8px 10px;
    }
    .example-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 0.86em;
      color: var(--muted);
      margin-bottom: 4px;
    }
    .example-box pre {
      border: none;
      padding: 4px 0 0;
      margin: 0;
      background: transparent;
    }
    .copy-btn {
      padding: 2px 8px;
      font-size: 0.85em;
    }
    .tabs {
      display: flex;
      gap: 6px;
      border-bottom: 1px solid var(--subtle-border);
      margin-top: 26px;
      padding-bottom: 8px;
    }
    .tab-btn {
      background: transparent;
      color: var(--muted);
      border: 1px solid transparent;
      border-radius: 6px;
      padding: 6px 12px;
      font-weight: 500;
    }
    .tab-btn.active {
      background: var(--card-bg);
      color: var(--vscode-foreground);
      border-color: var(--subtle-border);
    }
    .tab-pane { display: none; padding-top: 12px; }
    .tab-pane.active { display: block; }
    .level-group {
      display: flex;
      gap: 8px;
      margin-bottom: 8px;
    }
    .level-btn {
      flex: 1;
      text-align: center;
      padding: 6px 10px;
      border-radius: 6px;
      border: 1px solid var(--subtle-border);
      background: transparent;
      color: var(--vscode-foreground);
    }
    .level-btn.selected {
      background: var(--accent);
      color: var(--accent-fg);
      border-color: var(--accent);
    }
    .similar-item {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 8px 10px;
      border-radius: 6px;
      border: 1px solid var(--subtle-border);
      background: var(--card-bg);
      margin-bottom: 8px;
      cursor: pointer;
    }
    .similar-item:hover {
      border-color: var(--accent);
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
    const state = ${initialData};
    let selectedLevel = (state.profile && state.profile.default_hint_level) || "nudge";
    let similarLoaded = false;

    ${clientRenderHelpersJs()}

    function sectionHtml(title, rawText) {
      if (!rawText) return "";
      return "<h2>" + escapeHtml(title) + "</h2><div>" + renderRichText(rawText) + "</div>";
    }

    function renderPastHints(list) {
      if (!list || list.length === 0) {
        return '<p class="muted">No hints logged for this problem yet.</p>';
      }
      return list
        .slice()
        .reverse()
        .map((h) =>
          '<div class="card">' +
            '<div class="pill-row" style="margin-top:0;">' +
              '<span class="pill rating">' + escapeHtml(h.hint_level) + '</span>' +
              '<span class="pill">' + escapeHtml(h.concept) + '</span>' +
              '<span class="muted">' + escapeHtml(h.created_at) + '</span>' +
            '</div>' +
            '<div style="margin-top:8px;">' + renderRichText(h.hint_text) + '</div>' +
          '</div>'
        )
        .join("");
    }

    function buildPage() {
      const p = state.problem;
      const ratingText = p.rating !== null ? "Rating " + p.rating : "Unrated";
      const limitsText = [
        p.time_limit !== null ? p.time_limit + " s" : null,
        p.memory_limit !== null ? p.memory_limit + " MB" : null,
      ].filter(Boolean).join(" · ");

      const tagsHtml = (p.tags || [])
        .map((t) => '<span class="pill">' + escapeHtml(t) + '</span>')
        .join("");

      const editorialWarning = p.has_editorial
        ? ""
        : '<span class="pill warn">No editorial (unaided hints)</span>';

      const examplesHtml = (p.examples || [])
        .map((ex, idx) =>
          '<div class="examples-grid">' +
            '<div class="example-box">' +
              '<div class="example-header">' +
                '<span>Example ' + (idx + 1) + ' Input</span>' +
                '<button class="secondary copy-btn" data-copy-idx="' + idx + '">Copy Input</button>' +
              '</div>' +
              '<pre>' + escapeHtml((ex.input || "").replace(/\\s+$/, "")) + '</pre>' +
            '</div>' +
            '<div class="example-box">' +
              '<div class="example-header"><span>Example ' + (idx + 1) + ' Output</span></div>' +
              '<pre>' + escapeHtml((ex.output || "").replace(/\\s+$/, "")) + '</pre>' +
            '</div>' +
          '</div>'
        )
        .join("");

      const profileBanner = state.profile
        ? '<p class="muted">Profile: ' + escapeHtml(state.profile.language) + ' · ' + escapeHtml(state.profile.level) +
          ' <button class="secondary" id="edit-profile-btn" style="padding:2px 8px;margin-left:6px;">Edit Profile</button></p>'
        : '<div class="card">' +
            '<p style="margin-bottom:8px;"><strong>Set up your profile first</strong> so hints match your experience and language.</p>' +
            '<button id="edit-profile-btn">Set Up Profile</button>' +
          '</div>';

      document.getElementById("root").innerHTML =
        '<h1>' + escapeHtml(p.id) + ' · ' + escapeHtml(p.title) + '</h1>' +
        '<div class="muted">' + escapeHtml(p.contest_name || "") + (p.contest_year ? " (" + p.contest_year + ")" : "") +
          (limitsText ? " · " + escapeHtml(limitsText) : "") + '</div>' +
        '<div class="pill-row">' +
          '<span class="pill rating">' + escapeHtml(ratingText) + '</span>' +
          tagsHtml +
          editorialWarning +
        '</div>' +
        '<div style="margin-top:14px;">' + renderRichText(p.description || "") + '</div>' +
        sectionHtml("Input", p.input_format) +
        sectionHtml("Output", p.output_format) +
        sectionHtml("Interaction", p.interaction_format) +
        (examplesHtml ? "<h2>Examples</h2>" + examplesHtml : "") +
        sectionHtml("Note", p.note) +
        '<div class="tabs">' +
          '<button class="tab-btn active" data-tab="hint">Get Hint</button>' +
          '<button class="tab-btn" data-tab="past">Past Hints (<span id="past-count">' + (p.past_hints || []).length + '</span>)</button>' +
          '<button class="tab-btn" data-tab="similar">Similar Problems</button>' +
        '</div>' +
        '<div id="tab-hint" class="tab-pane active">' +
          profileBanner +
          '<div class="level-group">' +
            '<button class="level-btn' + (selectedLevel === "nudge" ? " selected" : "") + '" data-level="nudge">Nudge</button>' +
            '<button class="level-btn' + (selectedLevel === "approach" ? " selected" : "") + '" data-level="approach">Approach</button>' +
            '<button class="level-btn' + (selectedLevel === "walkthrough" ? " selected" : "") + '" data-level="walkthrough">Walkthrough</button>' +
          '</div>' +
          '<textarea id="attempt-input" placeholder="Describe what you tried and where you are stuck..."></textarea>' +
          '<div style="display:flex;align-items:center;gap:10px;">' +
            '<button id="submit-hint-btn">Request Hint</button>' +
            '<span id="hint-status" class="muted"></span>' +
          '</div>' +
          '<div id="hint-output"></div>' +
        '</div>' +
        '<div id="tab-past" class="tab-pane">' +
          '<div id="past-list">' + renderPastHints(p.past_hints) + '</div>' +
        '</div>' +
        '<div id="tab-similar" class="tab-pane">' +
          '<div id="similar-list"><p class="muted">Loading similar problems...</p></div>' +
        '</div>';

      // Copy Input buttons
      document.querySelectorAll("[data-copy-idx]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const idx = Number(btn.getAttribute("data-copy-idx"));
          const text = (state.problem.examples[idx] && state.problem.examples[idx].input) || "";
          vscode.postMessage({ type: "copyInput", text, index: idx });
        });
      });

      // Edit Profile button
      const editBtn = document.getElementById("edit-profile-btn");
      if (editBtn) {
        editBtn.addEventListener("click", () => vscode.postMessage({ type: "editProfile" }));
      }

      // Tabs
      document.querySelectorAll(".tab-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          const target = btn.getAttribute("data-tab");
          document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
          document.querySelectorAll(".tab-pane").forEach((pane) => pane.classList.remove("active"));
          btn.classList.add("active");
          document.getElementById("tab-" + target).classList.add("active");
          if (target === "similar" && !similarLoaded) {
            similarLoaded = true;
            vscode.postMessage({ type: "loadSimilar" });
          }
        });
      });

      // Hint level selector
      document.querySelectorAll(".level-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          selectedLevel = btn.getAttribute("data-level");
          document.querySelectorAll(".level-btn").forEach((b) => b.classList.remove("selected"));
          btn.classList.add("selected");
        });
      });

      // Request Hint
      document.getElementById("submit-hint-btn").addEventListener("click", () => {
        const attemptEl = document.getElementById("attempt-input");
        const attempt = attemptEl.value.trim();
        const outEl = document.getElementById("hint-output");
        if (!attempt) {
          outEl.innerHTML = '<div class="error-banner">Type what you tried or where you are stuck before requesting a hint.</div>';
          return;
        }
        const submitBtn = document.getElementById("submit-hint-btn");
        submitBtn.disabled = true;
        document.getElementById("hint-status").innerHTML = '<span class="spinner"></span>Asking local LLM...';
        outEl.innerHTML = "";
        vscode.postMessage({ type: "requestHint", attempt, level: selectedLevel });
      });
    }

    window.addEventListener("message", (event) => {
      const msg = event.data;
      if (msg.type === "copiedInput") {
        const btn = document.querySelector('[data-copy-idx="' + msg.index + '"]');
        if (btn) {
          btn.textContent = "Copied!";
          setTimeout(() => { btn.textContent = "Copy Input"; }, 1200);
        }
      } else if (msg.type === "profileUpdated") {
        state.profile = msg.profile;
        if (state.profile && state.profile.default_hint_level) {
          selectedLevel = state.profile.default_hint_level;
        }
        buildPage();
      } else if (msg.type === "hintResult") {
        const submitBtn = document.getElementById("submit-hint-btn");
        submitBtn.disabled = false;
        document.getElementById("hint-status").textContent = "";
        const r = msg.result;
        document.getElementById("hint-output").innerHTML =
          '<div class="card" style="margin-top:12px;">' +
            '<div class="pill-row" style="margin-top:0;">' +
              '<span class="pill rating">' + escapeHtml(r.hint_level) + '</span>' +
              '<span class="pill">Concept: ' + escapeHtml(r.concept) + '</span>' +
              '<span class="muted">Next review: ' + escapeHtml(r.next_review) + '</span>' +
            '</div>' +
            '<div style="margin-top:8px;">' + renderRichText(r.hint) + '</div>' +
          '</div>';
        state.problem.past_hints = msg.pastHints || [];
        document.getElementById("past-count").textContent = String(state.problem.past_hints.length);
        document.getElementById("past-list").innerHTML = renderPastHints(state.problem.past_hints);
      } else if (msg.type === "hintError") {
        document.getElementById("submit-hint-btn").disabled = false;
        document.getElementById("hint-status").textContent = "";
        document.getElementById("hint-output").innerHTML =
          '<div class="error-banner">' + escapeHtml(msg.error) + '</div>';
      } else if (msg.type === "similarLoaded") {
        const list = msg.problems || [];
        const container = document.getElementById("similar-list");
        if (list.length === 0) {
          container.innerHTML = '<p class="muted">No similar problems found.</p>';
          return;
        }
        container.innerHTML = list
          .map((item) =>
            '<div class="similar-item" data-open-id="' + escapeHtml(item.id) + '">' +
              '<div><strong>' + escapeHtml(item.id) + '</strong> · ' + escapeHtml(item.title) + '</div>' +
              '<div class="pill-row" style="margin:0;">' +
                '<span class="pill">' + escapeHtml(item.rating !== null ? String(item.rating) : "unrated") + '</span>' +
                '<span class="muted">' + Math.round((item.score || 0) * 100) + '% match</span>' +
              '</div>' +
            '</div>'
          )
          .join("");
        container.querySelectorAll("[data-open-id]").forEach((el) => {
          el.addEventListener("click", () => {
            vscode.postMessage({ type: "openProblem", problemId: el.getAttribute("data-open-id") });
          });
        });
      } else if (msg.type === "similarError") {
        document.getElementById("similar-list").innerHTML =
          '<div class="error-banner">' + escapeHtml(msg.error) + '</div>';
      }
    });

    buildPage();
  </script>
</body>
</html>`;
  }

  private dispose(): void {
    ProblemPanel.current = undefined;
    while (this.disposables.length > 0) {
      this.disposables.pop()?.dispose();
    }
  }
}
