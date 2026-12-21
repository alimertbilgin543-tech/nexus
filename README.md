# Nexus Desktop

Nexus is a Windows desktop assistant for working with local models, documents and code. Start a conversation with Ollama, attach a project file, then review the proposed changes before letting Nexus write to disk.

## Watch a two-file change in Nexus

A sample shop offers free shipping on orders of $75 or more. In this 33-second Windows recording, **Guided tasks** prepares a draft with the shipping function and its tests. Qwen2.5 Coder 7B runs locally through Ollama with automatic web search turned off.

![Nexus prepares a two-file draft, shows the proposed changes to shipping.py and test_shipping.py, and lets the user select files for approval](docs/images/nexus-demo.gif)

[Watch the full-size demo](docs/images/nexus-demo.gif)

The recording omits dialogs that show local paths. Both sample files stayed unchanged until the final confirmation. Nexus then wrote the two approved changes. Always check the proposed logic and run your own tests.

## What you can do

- **Start a local session.** Check the Ollama connection, select an installed model and optionally grant access to a folder. Reopen the setup guide from **Tools**.
- **Find a model.** Search the curated **Model library**, filter by family or installed models and review the approximate download size before confirming.
- **Compare installed models.** **Tools → Model comparison** runs the same prompt sequentially with fixed settings. It reports time to first output (including thinking), generation speed, elapsed time and model VRAM allocation when available. A dash means unavailable. Loading, caching and other workloads affect timings.
- **Draft a task.** Choose code review, PDF summary or file editing in **Guided tasks**. Edit the example prompt before sending. Right-aligned bubbles distinguish your messages from the assistant's replies.
- **Review a group of edits.** Attach two or more complete text files in **Edit my file**. Compare each diff with its proposed content. Only checked files can be written after confirmation. The single-file preview still offers a destination picker.
- **Work with a folder.** Search files, ask questions about documents, inspect Git changes and review file edits side by side.
- **Keep a conversation going.** Search local history, branch an earlier reply, summarize a long thread or export it to Markdown, JSON, HTML or ZIP.
- **Choose a model for the task.** Use Ollama or an OpenAI-compatible endpoint and assign separate models for code or images.
- **Review actions.** Inspect tool activity, approval requests and local audit records. Use a disposable workspace for experiments.

## Quick start on Windows

Use Windows with 64-bit Python 3.13, the Python launcher (`py`) and PowerShell. Download the repository as a ZIP and extract it, or clone it with Git. Open PowerShell in the folder containing `nexus_v2_clean.py`. Keep the adjacent `nexus` package in place.

### 1. Choose how to run a model

For local use, install [Ollama for Windows](https://ollama.com/download/windows) and open the app. The setup guide checks the [local Ollama service](https://docs.ollama.com/windows) at `http://127.0.0.1:11434`. You can pick a model in Nexus without running any Ollama commands. Skip this step if you plan to use an OpenAI-compatible server.

### 2. Install and launch

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe nexus_v2_clean.py
```

The first launch opens the setup guide. Choose **Use model** to save your selection or **Skip** to continue. The default language is Turkish. Select English or another supported language in Settings at the bottom left. Open **Tools → Nexus first-time setup** to return to the guide. Existing profiles retain their saved preferences.

If the service is offline, open Ollama and refresh. If you have no models, open **Model library**. The catalog uses rounded sizes from the official [Qwen2.5](https://ollama.com/library/qwen2.5), [Qwen2.5 Coder](https://ollama.com/library/qwen2.5-coder) and [Gemma 3](https://ollama.com/library/gemma3) pages. Open the model link to check its license and current details. Installed sizes come from the local service.

Downloads require confirmation. Nexus uses the local [Ollama pull API](https://docs.ollama.com/api/pull) and shows per-layer progress when available. Stopping closes the request. Ollama may keep partial data. The free space check uses the configured model directory or the default local volume. RAM guidance compares available memory with 1.5 times the model size plus 1 GiB. This rough estimate cannot predict GPU offloading, context usage or speed.

### 3. Try your first task

Open **Guided tasks** on a blank conversation. Choose a task, attach files from an allowed folder and prepare the draft. Check the selected model and press **Ctrl+Enter** to send it. PDF summaries require the optional PDF reader and a text layer. For multi-file edits, incomplete model responses are rejected. Use smaller files if the request exceeds the context budget.

**Recovery.** Nexus checks file hashes before applying a group and attempts to roll back earlier writes if a later write fails. Several files cannot be replaced in one atomic operation. If a file changes externally or a backup cannot be verified, review the remaining files in **Tools → File history**. Select a group entry and choose **Undo group** to restore remaining eligible files. Keep independent backups.

For a remote model, select the OpenAI-compatible provider in settings, enter the server's API base URL (for example, `https://llm.example/v1`), model name and any required key. Use HTTPS for remote services. Keep keys out of URLs, source files and prompts.

### Optional components

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-optional.txt
```

These packages add PDF text extraction, microphone support, Vosk speech recognition and operating system credential storage. For local speech recognition, extract a compatible Vosk model, set `VOSK_MODEL_PATH` to its directory before launching, and select Vosk explicitly. Git must be on your PATH for repository tools.

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| Ctrl+Enter | Send a message |
| Ctrl+N | Start a conversation |
| Ctrl+K | Search conversation history |
| Ctrl+F | Find text in the current conversation |
| Ctrl+B | Toggle the sidebar |
| Ctrl+O | Attach a file from the start screen |

## Data and permissions

Nexus stores conversations, settings and audit records in `%LOCALAPPDATA%\Nexus` on Windows. Treat this directory and exported conversations as private. The optional keyring stores keys per endpoint. When the keyring is unavailable, a newly entered key stays in memory for the session. Users upgrading from the older shared key entry need to enter their key again for the intended endpoint.

**Local model inference does not guarantee offline operation.** Automatic web search is enabled by default. Web tools, remote providers, speech services and configured MCP servers can send data outside your computer. Automatic speech recognition can fall back to Google, and text-to-speech uses an online service. Review [security guidance](SECURITY.md) before using confidential material or running generated code.

## Run the checks

Run these commands from the repository root in the same virtual environment.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m ruff check nexus tests nexus_v2_clean.py
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -rs
Remove-Item Env:QT_QPA_PLATFORM
```

The tests use simulated model responses and temporary data. Some filesystem checks depend on Windows permissions. The test summary lists any skips. Run the desktop app outside offscreen mode for an interactive check.

## Build a Windows executable

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm NexusDesktop.spec
```

The build produces `dist\NexusDesktop.exe`. Model weights and the Ollama service are separate from the executable.

## Project map

| Location | Responsibility |
| --- | --- |
| `nexus/core/` | Model providers, routing, context, retrieval and tasks |
| `nexus/tools/` | Tool registry, file operations, web, Git and command execution |
| `nexus/storage/` | SQLite, full-text search, migrations and exports |
| `nexus/ui/` | PyQt6 windows, controls, themes and background workers |
| `nexus/audio/` | Speech recognition and playback |
| `tests/` | Regression tests and desktop interaction checks |

See [CONTRIBUTING.md](CONTRIBUTING.md) for the development workflow.
