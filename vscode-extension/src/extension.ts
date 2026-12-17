import * as path from "node:path";
import * as vscode from "vscode";
import { ProblemFilter, ReviewRecord, TutorApiClient } from "./apiClient";
import { ProblemPanel } from "./problemPanel";
import { ReviewPanel } from "./reviewPanel";
import { ProblemsProvider, ReviewsProvider } from "./sidebar";

export function activate(context: vscode.ExtensionContext): void {
  const api = new TutorApiClient();
  const problemsProvider = new ProblemsProvider(api);
  const reviewsProvider = new ReviewsProvider(api);

  const isRunnableDoc = (doc: vscode.TextDocument | undefined): doc is vscode.TextDocument =>
    Boolean(doc && (doc.uri.scheme === "file" || doc.uri.scheme === "untitled"));

  let lastCodeDoc: vscode.TextDocument | undefined = isRunnableDoc(
    vscode.window.activeTextEditor?.document
  )
    ? vscode.window.activeTextEditor?.document
    : undefined;

  const getTargetDocument = (): vscode.TextDocument | undefined => {
    const active = vscode.window.activeTextEditor?.document;
    if (isRunnableDoc(active)) {
      lastCodeDoc = active;
      return active;
    }
    if (lastCodeDoc && !lastCodeDoc.isClosed) {
      return lastCodeDoc;
    }
    const visibleDocs = vscode.window.visibleTextEditors
      .map((editor) => editor.document)
      .filter(isRunnableDoc);
    const pythonDoc = visibleDocs.find(
      (doc) => doc.languageId === "python" || doc.fileName.toLowerCase().endsWith(".py")
    );
    return pythonDoc ?? visibleDocs[0];
  };

  const notifyTargetFile = () => {
    const doc = getTargetDocument();
    ProblemPanel.notifyTargetFileChanged(doc ? path.basename(doc.fileName) : null);
  };

  const problemsView = vscode.window.createTreeView("codeforcesTutor.problems", {
    treeDataProvider: problemsProvider,
    showCollapseAll: false,
  });
  const reviewsView = vscode.window.createTreeView("codeforcesTutor.reviews", {
    treeDataProvider: reviewsProvider,
    showCollapseAll: false,
  });

  const statusBar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 100);
  statusBar.command = "codeforcesTutor.refresh";
  statusBar.text = "$(mortar-board) CF Tutor";
  statusBar.show();

  const updateHealthAndBadges = async () => {
    try {
      const health = await api.health();
      if (health.llm_reachable) {
        statusBar.text = `$(mortar-board) CF Tutor: LLM Ready`;
        statusBar.tooltip = `${health.problems} problems · LLM at ${health.llm_base_url} · ${health.due_reviews} due`;
        statusBar.backgroundColor = undefined;
      } else {
        statusBar.text = `$(warning) CF Tutor: LLM Offline`;
        statusBar.tooltip = `API reachable (${health.problems} problems), but LLM server at ${health.llm_base_url} did not respond. Click to recheck.`;
        statusBar.backgroundColor = new vscode.ThemeColor("statusBarItem.warningBackground");
      }
      reviewsView.badge =
        health.due_reviews > 0
          ? { value: health.due_reviews, tooltip: `${health.due_reviews} review(s) due` }
          : undefined;
    } catch (err) {
      statusBar.text = `$(error) CF Tutor: API Offline`;
      statusBar.tooltip = err instanceof Error ? err.message : String(err);
      statusBar.backgroundColor = new vscode.ThemeColor("statusBarItem.errorBackground");
      reviewsView.badge = undefined;
    }
  };

  const refreshAll = async () => {
    await Promise.all([
      problemsProvider.reload(),
      reviewsProvider.reload(),
      updateHealthAndBadges(),
    ]);
  };

  const editProfileFlow = async () => {
    let existing = null;
    try {
      existing = await api.getProfile();
    } catch (err) {
      vscode.window.showErrorMessage(err instanceof Error ? err.message : String(err));
      return;
    }

    const goal = await vscode.window.showInputBox({
      title: "Codeforces Tutor Profile (1/4): Goal",
      prompt: "What is your coding practice goal?",
      value: existing?.goal ?? "",
      placeHolder: "e.g., pass coding interviews, reach Candidate Master",
    });
    if (goal === undefined || !goal.trim()) return;

    const level = await vscode.window.showInputBox({
      title: "Codeforces Tutor Profile (2/4): Current Level",
      prompt: "Describe your current comfort level",
      value: existing?.level ?? "",
      placeHolder: "e.g., comfortable with loops and arrays, new to graphs",
    });
    if (level === undefined || !level.trim()) return;

    const language = await vscode.window.showInputBox({
      title: "Codeforces Tutor Profile (3/4): Programming Language",
      prompt: "Primary programming language",
      value: existing?.language ?? "Python",
      placeHolder: "Python, C++, Java...",
    });
    if (language === undefined || !language.trim()) return;

    const defaultLevel = await vscode.window.showQuickPick(
      [
        { label: "nudge", description: "1-2 sentences pointing at the missing observation" },
        { label: "approach", description: "Name the technique and explain the key idea" },
        { label: "walkthrough", description: "Step-by-step plain-English plan (no code)" },
      ],
      {
        title: "Codeforces Tutor Profile (4/4): Default Hint Level",
        placeHolder: `Current: ${existing?.default_hint_level ?? "nudge"}`,
      }
    );
    if (!defaultLevel) return;

    try {
      await api.saveProfile({
        goal: goal.trim(),
        level: level.trim(),
        language: language.trim(),
        default_hint_level: defaultLevel.label as "nudge" | "approach" | "walkthrough",
      });
      vscode.window.showInformationMessage("Codeforces Tutor profile saved.");
    } catch (err) {
      vscode.window.showErrorMessage(err instanceof Error ? err.message : String(err));
    }
  };

  const openProblemById = async (problemId: string) => {
    try {
      await ProblemPanel.show(
        context.extensionUri,
        api,
        problemId,
        () => {
          void reviewsProvider.reload();
          void updateHealthAndBadges();
        },
        editProfileFlow,
        getTargetDocument
      );
    } catch (err) {
      vscode.window.showErrorMessage(err instanceof Error ? err.message : String(err));
    }
  };

  const filterFlow = async () => {
    const current = problemsProvider.activeFilter;
    const minInput = await vscode.window.showInputBox({
      title: "Filter Problems (1/4): Minimum Rating",
      prompt: "Leave empty for no minimum",
      value: current.minRating !== undefined ? String(current.minRating) : "",
      placeHolder: "e.g., 800",
      validateInput: (v) => (v === "" || /^\d+$/.test(v.trim()) ? null : "Enter a whole number"),
    });
    if (minInput === undefined) return;

    const maxInput = await vscode.window.showInputBox({
      title: "Filter Problems (2/4): Maximum Rating",
      prompt: "Leave empty for no maximum",
      value: current.maxRating !== undefined ? String(current.maxRating) : "",
      placeHolder: "e.g., 1400",
      validateInput: (v) => (v === "" || /^\d+$/.test(v.trim()) ? null : "Enter a whole number"),
    });
    if (maxInput === undefined) return;

    let tag: string | undefined;
    try {
      const tags = await api.tags();
      const picked = await vscode.window.showQuickPick(
        [
          { label: "(Any tag)", description: "No tag filter", tag: undefined as string | undefined },
          ...tags.map((t) => ({
            label: t.tag,
            description: `${t.problems} problems`,
            tag: t.tag as string | undefined,
          })),
        ],
        {
          title: "Filter Problems (3/4): Tag",
          placeHolder: current.tag ? `Current: ${current.tag}` : "Pick a tag or choose (Any tag)",
        }
      );
      if (!picked) return;
      tag = picked.tag;
    } catch (err) {
      vscode.window.showErrorMessage(err instanceof Error ? err.message : String(err));
      return;
    }

    const queryInput = await vscode.window.showInputBox({
      title: "Filter Problems (4/4): Title or ID contains",
      prompt: "Optional keyword match on title or ID (leave empty for all)",
      value: current.query ?? "",
      placeHolder: "e.g., bouquet or 1995",
    });
    if (queryInput === undefined) return;

    const nextFilter: ProblemFilter = {
      minRating: minInput.trim() ? Number(minInput.trim()) : undefined,
      maxRating: maxInput.trim() ? Number(maxInput.trim()) : undefined,
      tag,
      query: queryInput.trim() || undefined,
    };
    await problemsProvider.setFilter(nextFilter);
  };

  const semanticSearchFlow = async () => {
    const query = await vscode.window.showInputBox({
      title: "Search Problems by Meaning (AI Semantic Search)",
      prompt: "Describe the kind of problem you want to practice",
      placeHolder: 'e.g., "shortest subarray meeting a condition" or "two pointers on sorted array"',
    });
    if (!query || !query.trim()) return;

    await vscode.window.withProgress(
      {
        location: vscode.ProgressLocation.Notification,
        title: `Searching for "${query.trim()}"...`,
      },
      async () => {
        await problemsProvider.setSemanticSearch(query.trim(), problemsProvider.activeFilter);
      }
    );
  };

  context.subscriptions.push(
    problemsView,
    reviewsView,
    statusBar,
    vscode.commands.registerCommand("codeforcesTutor.refresh", refreshAll),
    vscode.commands.registerCommand("codeforcesTutor.filter", filterFlow),
    vscode.commands.registerCommand("codeforcesTutor.semanticSearch", semanticSearchFlow),
    vscode.commands.registerCommand("codeforcesTutor.clearFilter", () =>
      problemsProvider.clearFilter()
    ),
    vscode.commands.registerCommand("codeforcesTutor.editProfile", editProfileFlow),
    vscode.commands.registerCommand("codeforcesTutor.loadMoreProblems", () =>
      problemsProvider.loadMore()
    ),
    vscode.commands.registerCommand("codeforcesTutor.openProblem", (problemId: string) =>
      openProblemById(problemId)
    ),
    vscode.commands.registerCommand("codeforcesTutor.openById", async () => {
      const id = await vscode.window.showInputBox({
        title: "Open Codeforces Problem by ID",
        prompt: "Enter problem ID (e.g. 1995B1 or 1995/B1)",
        placeHolder: "1995B1",
      });
      if (id && id.trim()) {
        await openProblemById(id.trim());
      }
    }),
    vscode.commands.registerCommand("codeforcesTutor.randomProblem", async () => {
      try {
        const picked = await api.randomProblem(problemsProvider.activeFilter);
        await openProblemById(picked.id);
      } catch (err) {
        vscode.window.showErrorMessage(err instanceof Error ? err.message : String(err));
      }
    }),
    vscode.commands.registerCommand("codeforcesTutor.openReview", (review: ReviewRecord) => {
      ReviewPanel.show(
        context.extensionUri,
        api,
        review,
        () => {
          void reviewsProvider.reload();
          void updateHealthAndBadges();
        },
        (problemId) => void openProblemById(problemId)
      );
    }),
    vscode.window.onDidChangeActiveTextEditor((editor) => {
      if (isRunnableDoc(editor?.document)) {
        lastCodeDoc = editor.document;
        notifyTargetFile();
      }
    }),
    vscode.workspace.onDidCloseTextDocument((closed) => {
      if (lastCodeDoc === closed) {
        lastCodeDoc = undefined;
      }
      notifyTargetFile();
    }),
    vscode.workspace.onDidSaveTextDocument((saved) => {
      if (isRunnableDoc(saved)) {
        lastCodeDoc = saved;
        notifyTargetFile();
      }
    }),
    vscode.workspace.onDidChangeConfiguration((event) => {
      if (event.affectsConfiguration("codeforcesTutor.apiUrl")) {
        void refreshAll();
      }
    })
  );

  void updateHealthAndBadges();
}

export function deactivate(): void {
  // Nothing to clean up; disposables are registered on context.subscriptions.
}
