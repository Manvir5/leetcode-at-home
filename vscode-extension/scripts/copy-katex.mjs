import fs from "node:fs";
import path from "node:path";

const root = path.resolve(import.meta.dirname, "..");
const srcDir = path.join(root, "node_modules", "katex", "dist");
const destDir = path.join(root, "media", "katex");

fs.mkdirSync(destDir, { recursive: true });
fs.copyFileSync(path.join(srcDir, "katex.min.js"), path.join(destDir, "katex.min.js"));
fs.copyFileSync(path.join(srcDir, "katex.min.css"), path.join(destDir, "katex.min.css"));

const fontsSrc = path.join(srcDir, "fonts");
const fontsDest = path.join(destDir, "fonts");
fs.mkdirSync(fontsDest, { recursive: true });
for (const file of fs.readdirSync(fontsSrc)) {
  // woff2 covers all modern Chromium-based VS Code / VSCodium webviews while keeping the VSIX small.
  if (file.endsWith(".woff2")) {
    fs.copyFileSync(path.join(fontsSrc, file), path.join(fontsDest, file));
  }
}
console.log("Copied offline KaTeX assets to media/katex/");
