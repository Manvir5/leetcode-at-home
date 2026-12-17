import * as crypto from "node:crypto";
import * as vscode from "vscode";

export function makeNonce(): string {
  return crypto.randomBytes(16).toString("base64");
}

export function katexUris(
  webview: vscode.Webview,
  extensionUri: vscode.Uri
): { cssUri: vscode.Uri; jsUri: vscode.Uri } {
  const base = vscode.Uri.joinPath(extensionUri, "media", "katex");
  return {
    cssUri: webview.asWebviewUri(vscode.Uri.joinPath(base, "katex.min.css")),
    jsUri: webview.asWebviewUri(vscode.Uri.joinPath(base, "katex.min.js")),
  };
}

export function baseWebviewCss(): string {
  return `
    :root {
      --card-bg: color-mix(in srgb, var(--vscode-editor-background) 92%, var(--vscode-foreground) 8%);
      --subtle-border: var(--vscode-panel-border, rgba(128, 128, 128, 0.25));
      --muted: var(--vscode-descriptionForeground);
      --accent: var(--vscode-button-background);
      --accent-fg: var(--vscode-button-foreground);
      --accent-hover: var(--vscode-button-hoverBackground);
      --badge-bg: var(--vscode-badge-background);
      --badge-fg: var(--vscode-badge-foreground);
    }
    * { box-sizing: border-box; }
    body {
      font-family: var(--vscode-font-family);
      font-size: var(--vscode-font-size, 13.5px);
      color: var(--vscode-foreground);
      background: var(--vscode-editor-background);
      line-height: 1.6;
      padding: 16px 20px 48px;
      margin: 0;
      max-width: 960px;
    }
    h1, h2, h3 {
      margin: 0 0 8px;
      font-weight: 600;
      line-height: 1.3;
    }
    h1 { font-size: 1.45em; }
    h2 {
      font-size: 1.08em;
      margin-top: 20px;
      padding-bottom: 4px;
      border-bottom: 1px solid var(--subtle-border);
    }
    h3 { font-size: 1em; margin-top: 14px; }
    p { margin: 0 0 10px; }
    ul, ol { margin: 4px 0 12px; padding-left: 22px; }
    li { margin-bottom: 4px; }
    code {
      font-family: var(--vscode-editor-font-family, monospace);
      background: var(--card-bg);
      padding: 1px 5px;
      border-radius: 4px;
      font-size: 0.92em;
    }
    pre {
      font-family: var(--vscode-editor-font-family, monospace);
      background: var(--card-bg);
      border: 1px solid var(--subtle-border);
      border-radius: 6px;
      padding: 10px 12px;
      overflow-x: auto;
      margin: 6px 0 0;
      white-space: pre;
      font-size: 0.92em;
    }
    .pill-row {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      align-items: center;
      margin: 8px 0 4px;
    }
    .pill {
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 0.84em;
      background: var(--card-bg);
      border: 1px solid var(--subtle-border);
    }
    .pill.rating {
      background: var(--badge-bg);
      color: var(--badge-fg);
      border-color: transparent;
      font-weight: 600;
    }
    .pill.warn {
      border-color: var(--vscode-editorWarning-foreground, #cca700);
      color: var(--vscode-editorWarning-foreground, #cca700);
    }
    .muted { color: var(--muted); font-size: 0.92em; }
    .card {
      background: var(--card-bg);
      border: 1px solid var(--subtle-border);
      border-radius: 8px;
      padding: 12px 14px;
      margin: 10px 0;
    }
    button {
      background: var(--accent);
      color: var(--accent-fg);
      border: none;
      border-radius: 5px;
      padding: 6px 12px;
      font-family: inherit;
      font-size: 0.92em;
      cursor: pointer;
    }
    button:hover:not(:disabled) { background: var(--accent-hover); }
    button:disabled { opacity: 0.55; cursor: not-allowed; }
    button.secondary {
      background: transparent;
      color: var(--vscode-foreground);
      border: 1px solid var(--subtle-border);
    }
    button.secondary:hover:not(:disabled) {
      background: var(--card-bg);
    }
    textarea {
      width: 100%;
      min-height: 92px;
      resize: vertical;
      font-family: inherit;
      font-size: inherit;
      color: var(--vscode-input-foreground);
      background: var(--vscode-input-background);
      border: 1px solid var(--vscode-input-border, var(--subtle-border));
      border-radius: 6px;
      padding: 8px 10px;
      margin: 6px 0 10px;
    }
    textarea:focus {
      outline: 1px solid var(--vscode-focusBorder);
    }
    .error-banner {
      border: 1px solid var(--vscode-errorForeground, #f48771);
      color: var(--vscode-errorForeground, #f48771);
      background: color-mix(in srgb, var(--vscode-errorForeground, #f48771) 10%, transparent);
      border-radius: 6px;
      padding: 10px 12px;
      margin: 10px 0;
    }
    .katex-display { margin: 10px 0; overflow-x: auto; overflow-y: hidden; }
  `;
}

/**
 * Client-side JS helpers injected into webviews to safely escape HTML,
 * render Markdown (paragraphs, bold, italic, inline code, bullet/numbered lists),
 * and render Codeforces `$$$...$$$` plus LLM `$...$` / `$$...$$` math with bundled KaTeX.
 */
export function clientRenderHelpersJs(): string {
  return `
    function escapeHtml(text) {
      return String(text ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
    }

    function renderKatexExpr(expr, displayMode) {
      if (typeof katex !== "undefined") {
        try {
          return katex.renderToString(expr.trim(), {
            displayMode,
            throwOnError: false,
            strict: false,
          });
        } catch {
          // Fall back to escaped source if KaTeX rejects malformed TeX.
        }
      }
      return "<code>" + escapeHtml(expr.trim()) + "</code>";
    }

    function renderRichText(rawText) {
      if (!rawText) return "";
      const placeholders = [];
      const stash = (html) => {
        const key = "@@MATH_" + placeholders.length + "@@";
        placeholders.push(html);
        return key;
      };

      // 1. Extract math spans before HTML/Markdown formatting so TeX characters
      //    like underscores (_) and asterisks (*) are not turned into italics.
      let text = String(rawText).replace(/\\r\\n/g, "\\n");

      // Codeforces triple-dollar math: $$$...$$$
      text = text.replace(/\\$\\$\\$([\\s\\S]+?)\\$\\$\\$/g, (_, expr) =>
        stash(renderKatexExpr(expr, false))
      );

      // Display math: $$...$$
      text = text.replace(/\\$\\$([\\s\\S]+?)\\$\\$/g, (_, expr) =>
        stash(renderKatexExpr(expr, true))
      );

      // Inline LLM math: $...$ (skip currency like "$5" or "$5 and $10")
      text = text.replace(/(?<!\\\\)(?<!\\$)\\$(?!\\$|\\s)([^$\\n]+?)(?<!\\s)\\$(?!\\$|\\d)/g, (_, expr) =>
        stash(renderKatexExpr(expr, false))
      );

      // 2. Escape raw HTML and convert light Markdown line-by-line.
      const formatInline = (line) => {
        let out = escapeHtml(line);
        out = out.replace(/\`([^\`]+)\`/g, "<code>$1</code>");
        out = out.replace(/\\*\\*([^*]+)\\*\\*/g, "<strong>$1</strong>");
        out = out.replace(/(?<!\\*)\\*([^*]+)\\*(?!\\*)/g, "<em>$1</em>");
        return out;
      };

      const lines = text.split("\\n");
      const htmlParts = [];
      let listTag = null;
      let paraLines = [];

      const flushPara = () => {
        if (paraLines.length > 0) {
          htmlParts.push("<p>" + paraLines.map(formatInline).join("<br>") + "</p>");
          paraLines = [];
        }
      };
      const closeList = () => {
        if (listTag) {
          htmlParts.push("</" + listTag + ">");
          listTag = null;
        }
      };

      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed) {
          flushPara();
          closeList();
          continue;
        }
        const heading = trimmed.match(/^(#{1,3})\\s+(.+)$/);
        if (heading) {
          flushPara();
          closeList();
          const level = Math.min(3, heading[1].length + 1);
          htmlParts.push("<h" + level + ">" + formatInline(heading[2]) + "</h" + level + ">");
          continue;
        }
        const ulMatch = trimmed.match(/^[-*•]\\s+(.+)$/);
        if (ulMatch) {
          flushPara();
          if (listTag !== "ul") {
            closeList();
            listTag = "ul";
            htmlParts.push("<ul>");
          }
          htmlParts.push("<li>" + formatInline(ulMatch[1]) + "</li>");
          continue;
        }
        const olMatch = trimmed.match(/^\\d+[.)]\\s+(.+)$/);
        if (olMatch) {
          flushPara();
          if (listTag !== "ol") {
            closeList();
            listTag = "ol";
            htmlParts.push("<ol>");
          }
          htmlParts.push("<li>" + formatInline(olMatch[1]) + "</li>");
          continue;
        }
        closeList();
        paraLines.push(line);
      }
      flushPara();
      closeList();

      let result = htmlParts.join("\\n");
      placeholders.forEach((html, idx) => {
        result = result.replace("@@MATH_" + idx + "@@", () => html);
      });
      return result;
    }
  `;
}
