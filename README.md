# Nexus Desktop

Nexus helps Windows users work with local Ollama models and review proposed file edits before applying them.

**Version 0.1.0-beta.1 · Portable text beta · Windows x64 · GPLv3**

**[Download v0.1.0-beta.1 for Windows 11 x64](https://github.com/alimertbilgin543-tech/nexus/releases/tag/v0.1.0-beta.1)** · [Portable ZIP](https://github.com/alimertbilgin543-tech/nexus/releases/download/v0.1.0-beta.1/NexusDesktop-beta.1-win-x64.zip) · [SHA256 checksums](https://github.com/alimertbilgin543-tech/nexus/releases/download/v0.1.0-beta.1/SHA256SUMS.txt)

Use the portable text beta for local conversations, model downloads through Ollama, and review of proposed file edits. Voice and general web search are unavailable in this package. The full edition is available from source.

[Quick start](#quick-start-on-windows) · [First-user test guide](docs/beta-testing.md)

## Watch a two-file change in Nexus

The existing 33-second recording uses a fictional shop and Qwen2.5 Coder 7B running locally in Ollama.

1. Attach `shipping.py` and `test_shipping.py` through **Guided tasks → Edit my file**.
2. Ask Nexus to make shipping free for orders of $75 or more and update the matching test.
3. Inspect the proposed changes in both diffs, select the files, and confirm the edit.

![A Nexus session showing two attached Python files, their proposed diffs, and the file selection controls for approval](docs/images/nexus-demo.gif)

[Open the full-size demo](docs/images/nexus-demo.gif) · [Copy the sample files and try reject, approve and undo](docs/beta-testing.md#try-the-two-file-edit)

The recording shows the review-and-apply flow. The written guide covers the confirmation, rejection and undo steps. Both sample files stayed unchanged until the final confirmation in the recorded run.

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

### Before you start

- The portable beta was tested on Windows 11 x64. Windows 10 has not been verified for Nexus.
- For local inference, install and open [Ollama for Windows](https://ollama.com/download/windows) separately. Keep enough free space for the model you choose.
- If your system needs it, install the official [Microsoft Visual C++ Redistributable for x64](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist).
- Python is included. Git is optional. The portable beta uses Qt Widgets raster rendering.

### Download and run

1. Download the [Windows x64 ZIP](https://github.com/alimertbilgin543-tech/nexus/releases/download/v0.1.0-beta.1/NexusDesktop-beta.1-win-x64.zip) and [SHA256SUMS.txt](https://github.com/alimertbilgin543-tech/nexus/releases/download/v0.1.0-beta.1/SHA256SUMS.txt) from the [beta release](https://github.com/alimertbilgin543-tech/nexus/releases/tag/v0.1.0-beta.1).
2. In PowerShell, run the following command in the download folder and compare its result with the Windows ZIP entry in `SHA256SUMS.txt`. If they differ, stop and download the ZIP again from the release page.

   ```powershell
   Get-FileHash -Algorithm SHA256 .\NexusDesktop-beta.1-win-x64.zip
   ```

3. Extract the entire ZIP to a writable folder. Keep `NexusDesktop.exe` beside its `_internal` folder. The EXE is unsigned, so Windows may display a publisher warning.
4. Start Ollama, then open `NexusDesktop.exe` as a standard user. In the setup guide, choose an installed model. The default interface language is Turkish. Choose English or another language in Settings. The portable edition uses its own `%LOCALAPPDATA%\NexusTextBeta` profile.

If the service is offline, open Ollama and refresh. If you have no models, open **Model library**. The catalog uses rounded sizes from the official [Qwen2.5](https://ollama.com/library/qwen2.5), [Qwen2.5 Coder](https://ollama.com/library/qwen2.5-coder) and [Gemma 3](https://ollama.com/library/gemma3) pages. Open the model link to check its license and current details. Installed sizes come from the local service.

Downloads require confirmation. Nexus uses the local [Ollama pull API](https://docs.ollama.com/api/pull) and shows per-layer progress when available. Stopping closes the request. Ollama may keep partial data. The free space check uses the configured model directory or the default local volume. RAM guidance compares available memory with 1.5 times the model size plus 1 GiB. This rough estimate cannot predict GPU offloading, context usage or speed.

### Try your first task

Open **Guided tasks** on a blank conversation. Choose a task, attach files from an allowed folder and prepare the draft. Check the selected model and press **Ctrl+Enter** to send it. PDF summaries require the optional PDF reader and a text layer. For multi-file edits, incomplete model responses are rejected. Use smaller files if the request exceeds the context budget.

**Recovery.** Nexus checks file hashes before applying a group and attempts to roll back earlier writes if a later write fails. Several files cannot be replaced in one atomic operation. If a file changes externally or a backup cannot be verified, review the remaining files in **Tools → File history**. Select a group entry and choose **Undo group** to restore remaining eligible files. Keep independent backups.

For a remote model, select the OpenAI-compatible provider in settings, enter the server's API base URL (for example, `https://llm.example/v1`), model name and any required key. Use HTTPS for remote services. Keep keys out of URLs, source files and prompts.

## Run the full edition from source

Use Windows with 64-bit Python 3.13, the Python launcher (`py`) and PowerShell. Clone the repository or extract the source ZIP. Open PowerShell in the folder containing `nexus_v2_clean.py` and keep the adjacent `nexus` package in place.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe nexus_v2_clean.py
```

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

The full source edition stores conversations, settings and audit records in `%LOCALAPPDATA%\Nexus` on Windows. Treat this directory and exported conversations as private. The optional keyring stores keys per endpoint. When the keyring is unavailable, a newly entered key stays in memory for the session. Users upgrading from the older shared key entry need to enter their key again for the intended endpoint.

Automatic web checks are disabled for new full-edition profiles. The portable text beta does not enable general web search or online speech services. Saved full-edition choices are preserved. Explicit URL reading, web search (full source edition) and weather requests can reach external services. Remote model endpoints may receive prompts, attachments and retrieved context. Model downloads use the Ollama registry, the full source edition can fall back to Google speech recognition, and Edge TTS sends text to an online speech service. Configured MCP servers and approved commands may also access the network. Use an installed local model and local tools for offline work. See [security guidance](SECURITY.md).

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

## Build the portable text beta

Use 64-bit CPython 3.13.2 and the pinned text-beta build environment.

```powershell
py -3.13 -m venv .venv-beta
.\.venv-beta\Scripts\python.exe -m pip install -r requirements-build-text-win-x64.txt
.\.venv-beta\Scripts\python.exe -m pip check
.\.venv-beta\Scripts\python.exe -m PyInstaller --noconfirm --clean --workpath build/beta-work --distpath build/beta-candidate NexusDesktopTextBeta.spec
Get-FileHash -Algorithm SHA256 .\build\beta-candidate\NexusDesktop\NexusDesktop.exe
```

The portable directory is built in `build/beta-candidate/NexusDesktop`. Keep the executable and its sibling `_internal` directory together. Exact package versions are pinned. Independent builds have not been established to be byte-identical. Ollama and its model weights are separate. The build excludes Microsoft runtime DLLs. The official redistributable is a separate prerequisite.

## License

Nexus Desktop project code is licensed under [GNU GPL version 3 only](LICENSE) (SPDX identifier `GPL-3.0-only`). See [NOTICE](NOTICE) and [text-beta third-party distribution information](TEXT_BETA_NOTICES.md) and [full-source dependency information](THIRD_PARTY_NOTICES.md). The exact source and build recipe for every distributed beta must be made available under the applicable terms. See the [Qt library replacement guide](docs/portable-relink.md) for the portable DLL layout and a reproducible replacement test.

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
