# Nexus Desktop

Nexus is a Windows desktop assistant for working with local models, documents and code. Start a conversation with Ollama, attach a project file, then review the proposed changes before letting Nexus write to disk.

## Watch a local model edit a file

In this 39-second Windows demo, we select Qwen2.5 Coder 7B in Nexus and attach `shipping.py` from a sample store. The model runs locally through Ollama with web search off.

Cancelling the first proposal leaves the file untouched. We then review the diff and approve a one-character fix so orders of exactly $50 qualify for free shipping.

![Nexus Desktop demo showing model selection, a file attachment, and the review and approval of a Python edit](docs/images/nexus-demo.gif)

[Open the full-size GIF](docs/images/nexus-demo.gif) · [View a still screenshot](docs/images/nexus.png)

## What you can do

- **Work with a folder.** Search files, ask questions about documents, inspect Git changes and review file edits side by side.
- **Keep a conversation going.** Search local history, branch an earlier reply, summarize a long thread or export it to Markdown, JSON, HTML or ZIP.
- **Choose a model for the task.** Use Ollama or an OpenAI-compatible endpoint and assign separate models for code or images.
- **Review actions.** Inspect tool activity, approval requests and local audit records. Use a disposable workspace for experiments.

## Quick start on Windows

Use Windows with 64-bit Python 3.13, the Python launcher (`py`) and PowerShell. Download the repository as a ZIP and extract it, or clone it with Git. Open PowerShell in the folder containing `nexus_v2_clean.py`. Keep the adjacent `nexus` package in place.

### 1. Prepare a model

Install [Ollama for Windows](https://ollama.com/download/windows), launch it and open a new PowerShell window. Check the local service and installed models.

```powershell
ollama --version
ollama list
```

If the service is unavailable, start the Ollama app or run `ollama serve` in a separate terminal. The default local address is `http://127.0.0.1:11434`. If you do not already have a suitable model, try this example model.

```powershell
ollama pull qwen2.5:7b
```

Download size, memory use and tool support vary by model. You can skip this step if you intend to use an OpenAI-compatible server.

### 2. Install and launch

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe nexus_v2_clean.py
```

The interface initially opens in Turkish. Use the settings control at the bottom left to select a language (13 supported, including English, German, Italian, Russian and Japanese). Select an installed model in the composer. Type a short prompt and press **Ctrl+Enter**. For a first file task, attach a sample text file and ask for a summary. Check the proposed path and content before approving any edits.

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
