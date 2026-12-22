// Silva Spotlight: shows where Silva says your code goes.
//
// Silva writes ~/.silva/spotlight.json. This extension watches that file and:
//   - makes the file (and every folder above it) pulse green in the Explorer
//     side bar, and scrolls the side bar to it, until you open the file
//   - when the file is open, draws a green box with a light running around it
//     on the exact lines, plus a green mark on the scrollbar so you can find it
//     again after scrolling
//   - puts "Silva: file:line" in the status bar; click it to jump back
"use strict";

const vscode = require("vscode");
const fs = require("fs");
const os = require("os");
const path = require("path");

const GREEN = "#39ff14";
const GREEN_MID = "rgba(57, 255, 20, 0.55)";
const GREEN_DIM = "rgba(57, 255, 20, 0.22)";
const FILE_FRAMES = ["◐", "◓", "◑", "◒"];
const FOLDER_FRAMES = ["●", "○"];
const SIDES = ["top", "right", "bottom", "left"];
const WIDTH = { top: "2px 0 0 0", right: "0 2px 0 0", bottom: "0 0 2px 0", left: "0 0 0 2px" };

let spot = null; // { id, file, nfile, line, endLine, label, isFolder, opened }
let frame = 0;
let tick = 0;
let explorerTimer = null;
let boxTimer = null;
let boxStopTimer = null;
let statusItem = null;
let lastId = "";
let decorationEmitter = null;
let types = null;

function spotFile() {
  const home = process.env.SILVA_HOME || path.join(os.homedir(), ".silva");
  return path.join(home, "spotlight.json");
}

function norm(p) {
  let value = path.normalize(String(p || ""));
  if (process.platform === "win32") value = value.toLowerCase();
  return value.replace(/[\\/]+$/, "");
}

function makeTypes() {
  const base = vscode.window.createTextEditorDecorationType({
    isWholeLine: true,
    backgroundColor: "rgba(57, 255, 20, 0.07)",
    overviewRulerColor: GREEN,
    overviewRulerLane: vscode.OverviewRulerLane.Full,
  });
  const make = (side, color) =>
    vscode.window.createTextEditorDecorationType({
      isWholeLine: true,
      borderStyle: "solid",
      borderColor: color,
      borderWidth: WIDTH[side],
    });
  const out = { base, dim: {}, mid: {}, bright: {} };
  for (const side of SIDES) {
    out.dim[side] = make(side, GREEN_DIM);
    out.mid[side] = make(side, GREEN_MID);
    out.bright[side] = make(side, GREEN);
  }
  return out;
}

function allTypes() {
  if (!types) return [];
  const list = [types.base];
  for (const level of ["dim", "mid", "bright"]) {
    for (const side of SIDES) list.push(types[level][side]);
  }
  return list;
}

// ------------------------------------------------------------ explorer side bar

class SpotDecorations {
  constructor() {
    decorationEmitter = new vscode.EventEmitter();
    this.onDidChangeFileDecorations = decorationEmitter.event;
  }
  provideFileDecoration(uri) {
    if (!spot || spot.opened) return undefined;
    const target = norm(uri.fsPath);
    if (target === spot.nfile) {
      const frames = spot.isFolder ? FOLDER_FRAMES : FILE_FRAMES;
      return new vscode.FileDecoration(
        frames[frame % frames.length],
        "Silva: " + (spot.isFolder ? "this is the folder" : "put your code in this file"),
        new vscode.ThemeColor("silvaSpotlight.green")
      );
    }
    if (spot.nfile.startsWith(target + path.sep)) {
      return new vscode.FileDecoration(
        FOLDER_FRAMES[frame % 2],
        "Silva: the spot is inside this folder",
        new vscode.ThemeColor("silvaSpotlight.green")
      );
    }
    return undefined;
  }
}

function spotUris() {
  if (!spot) return [];
  const uris = [];
  let current = spot.file;
  for (let i = 0; i < 12; i += 1) {
    uris.push(vscode.Uri.file(current));
    const parent = path.dirname(current);
    if (!parent || parent === current) break;
    current = parent;
  }
  return uris;
}

function startExplorerPulse() {
  stopExplorerPulse();
  explorerTimer = setInterval(() => {
    frame += 1;
    if (decorationEmitter) decorationEmitter.fire(spotUris());
  }, 350);
}

function stopExplorerPulse() {
  if (explorerTimer) clearInterval(explorerTimer);
  explorerTimer = null;
  if (decorationEmitter) decorationEmitter.fire(spotUris());
}

// ------------------------------------------------------------ the running box

function perimeter(start, end) {
  const segments = [{ side: "top", line: start }];
  for (let l = start; l <= end; l += 1) segments.push({ side: "right", line: l });
  segments.push({ side: "bottom", line: end });
  for (let l = end; l >= start; l -= 1) segments.push({ side: "left", line: l });
  return segments;
}

function lineRange(doc, line) {
  const safe = Math.max(0, Math.min(line, doc.lineCount - 1));
  return new vscode.Range(safe, 0, safe, 0);
}

function editorsForSpot() {
  if (!spot) return [];
  return vscode.window.visibleTextEditors.filter((e) => norm(e.document.uri.fsPath) === spot.nfile);
}

function drawBox() {
  if (!spot || !types || !spot.line) return;
  const start = Math.max(0, spot.line - 1);
  const end = Math.max(start, (spot.endLine || spot.line) - 1);
  const segments = perimeter(start, end);
  const head = tick % segments.length;
  const level = (index) => {
    const behind = (head - index + segments.length) % segments.length;
    if (behind === 0 || behind === 1) return "bright";
    if (behind <= 4) return "mid";
    return "dim";
  };
  for (const editor of editorsForSpot()) {
    const doc = editor.document;
    const buckets = { dim: {}, mid: {}, bright: {} };
    for (const lvl of ["dim", "mid", "bright"]) for (const side of SIDES) buckets[lvl][side] = [];
    segments.forEach((seg, index) => buckets[level(index)][seg.side].push(lineRange(doc, seg.line)));
    const all = [];
    for (let l = start; l <= end; l += 1) all.push(lineRange(doc, l));
    editor.setDecorations(types.base, all);
    for (const lvl of ["dim", "mid", "bright"]) {
      for (const side of SIDES) editor.setDecorations(types[lvl][side], buckets[lvl][side]);
    }
  }
}

function clearBox() {
  if (boxTimer) clearInterval(boxTimer);
  boxTimer = null;
  if (boxStopTimer) clearTimeout(boxStopTimer);
  boxStopTimer = null;
  for (const editor of vscode.window.visibleTextEditors) {
    for (const type of allTypes()) editor.setDecorations(type, []);
  }
}

function startBox(editor) {
  if (!spot || !spot.line) return;
  if (!boxTimer) {
    boxTimer = setInterval(() => {
      tick += 1;
      drawBox();
    }, 90);
    boxStopTimer = setTimeout(clearBox, 10 * 60 * 1000); // ten minutes at most
  }
  const range = new vscode.Range(
    Math.max(0, spot.line - 1),
    0,
    Math.max(0, (spot.endLine || spot.line) - 1),
    0
  );
  editor.revealRange(range, vscode.TextEditorRevealType.InCenterIfOutsideViewport);
  drawBox();
}

// ------------------------------------------------------------ applying a spot

function onFileOpened(editor) {
  if (!spot || !editor || norm(editor.document.uri.fsPath) !== spot.nfile) return;
  if (!spot.opened) {
    spot.opened = true;
    stopExplorerPulse(); // the side-bar pulse runs until you open the file
  }
  startBox(editor);
}

async function applySpot(data) {
  clearBox();
  stopExplorerPulse();
  if (!data || data.clear || !data.file) {
    spot = null;
    if (statusItem) statusItem.hide();
    return;
  }
  spot = {
    id: data.id,
    file: data.file,
    nfile: norm(data.file),
    line: Number(data.line || 0),
    endLine: Number(data.end_line || data.line || 0),
    label: data.label || path.basename(data.file),
    isFolder: Boolean(data.is_folder),
    opened: false,
  };
  const where = spot.line ? `${path.basename(spot.file)}:${spot.line}` : path.basename(spot.file);
  statusItem.text = `$(target) Silva: ${where}`;
  statusItem.tooltip = `Silva found the spot: ${spot.file}${spot.line ? " line " + spot.line : ""}. Click to go there.`;
  statusItem.show();
  startExplorerPulse();

  const uri = vscode.Uri.file(spot.file);
  if (vscode.workspace.getWorkspaceFolder(uri)) {
    try {
      await vscode.commands.executeCommand("revealInExplorer", uri);
    } catch (err) {
      /* the side bar may be hidden; the status bar still works */
    }
  }
  const visible = editorsForSpot();
  if (visible.length) {
    onFileOpened(visible[0]);
    return;
  }
  if (!spot.isFolder) {
    const pick = await vscode.window.showInformationMessage(
      `Silva found the spot: ${where}`,
      "Open it"
    );
    if (pick === "Open it") goToSpot();
  }
}

async function goToSpot() {
  if (!spot || spot.isFolder) return;
  try {
    const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(spot.file));
    const editor = await vscode.window.showTextDocument(doc, { preview: false });
    onFileOpened(editor);
  } catch (err) {
    vscode.window.showWarningMessage("Silva: I couldn't open " + spot.file);
  }
}

function readSpot(force) {
  let data = null;
  try {
    data = JSON.parse(fs.readFileSync(spotFile(), "utf8"));
  } catch (err) {
    return;
  }
  if (!data || !data.id || (!force && data.id === lastId)) return;
  lastId = data.id;
  if (force && data.created) {
    const age = Date.now() - Date.parse(String(data.created).replace(" ", "T"));
    if (!(age < 10 * 60 * 1000)) return; // only recent spots when VS Code starts
  }
  applySpot(data);
}

function activate(context) {
  types = makeTypes();
  statusItem = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 1000);
  statusItem.command = "silvaSpotlight.goToSpot";
  statusItem.color = new vscode.ThemeColor("silvaSpotlight.green");
  context.subscriptions.push(statusItem);
  context.subscriptions.push(vscode.window.registerFileDecorationProvider(new SpotDecorations()));
  context.subscriptions.push(vscode.commands.registerCommand("silvaSpotlight.goToSpot", goToSpot));
  context.subscriptions.push(
    vscode.commands.registerCommand("silvaSpotlight.clear", () => applySpot({ clear: true }))
  );
  context.subscriptions.push(vscode.window.onDidChangeActiveTextEditor(onFileOpened));
  context.subscriptions.push(
    vscode.window.onDidChangeVisibleTextEditors((editors) => editors.forEach(onFileOpened))
  );
  context.subscriptions.push(
    vscode.workspace.onDidChangeTextDocument((event) => {
      // Once you paste or type in that file, the box fades out after 15 seconds.
      if (spot && spot.opened && norm(event.document.uri.fsPath) === spot.nfile && boxTimer) {
        if (boxStopTimer) clearTimeout(boxStopTimer);
        boxStopTimer = setTimeout(clearBox, 15000);
      }
    })
  );
  fs.watchFile(spotFile(), { interval: 600 }, () => readSpot(false));
  context.subscriptions.push({ dispose: () => fs.unwatchFile(spotFile()) });
  readSpot(true);
}

function deactivate() {
  clearBox();
  stopExplorerPulse();
  try {
    fs.unwatchFile(spotFile());
  } catch (err) {
    /* nothing to do */
  }
}

module.exports = { activate, deactivate, _test: { perimeter, norm } };
