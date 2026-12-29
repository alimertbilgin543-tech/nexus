# Nexus Desktop

Nexus helps Windows users work with local Ollama models and review proposed file edits before applying them.

**Version 0.1.0-beta.2 · Portable text beta · Windows x64 · GPLv3**

**[Download v0.1.0-beta.2 for Windows x64](https://github.com/alimertbilgin543-tech/nexus/releases/download/v0.1.0-beta.2/NexusDesktop-v0.1.0-beta.2-win-x64.zip)** · [Release notes](https://github.com/alimertbilgin543-tech/nexus/releases/tag/v0.1.0-beta.2) · [SHA-256 checksums](https://github.com/alimertbilgin543-tech/nexus/releases/download/v0.1.0-beta.2/SHA256SUMS.txt) · [Corresponding GPL source and third-party notices](https://github.com/alimertbilgin543-tech/nexus/releases/download/v0.1.0-beta.2/NexusDesktop-v0.1.0-beta.2-source.zip)

This portable prerelease includes local text chat, model comparison, file review, approval and group undo. It bundles Python. Install the official [Microsoft Visual C++ v14 x64 runtime](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist) if it is missing. The executable is unsigned. Voice and general web search are available in the full source edition. The portable build supports explicit URL reading but omits the voice and general search integrations.

## Smart memory demo

The recording shows Automatic, Low VRAM and manual GPU layer placement. Its final screen replays a previously measured 14B run. The Beta 2 7B results below are from a separate validation run.

![Nexus Smart memory profiles and previously measured Qwen2.5 14B results](docs/images/nexus-beta2-smart-memory.gif)

## Plan memory for a local model

Open **Settings → Connection → Smart memory** for an installed Ollama model. Automatic lets Ollama choose placement. Low VRAM suggests a GPU layer count and uses a smaller batch. Maximum performance requests all GPU layers. Manual lets you choose the count, including zero for CPU-only. Keep the default if it works for your hardware. Changes take effect after saving Settings. Choose Automatic with mapping unselected to clear the stored override for a model.

Nexus checks the local model identity and Ollama version before applying a saved override. Explicit placement and mapping are verified for Ollama 0.40.26. Other versions use automatic placement after resetting any stale profile. Memory estimates and measured pressure are informational. The application does not reject requests based on estimated memory.

Opt-in mapping lets Ollama use file-backed model weights where its runtime supports them. The runtime decides whether to map them. Disk I/O can slow inference, and RAM is still needed for weights in use and for working memory. Nexus does not change Windows paging or system settings. KV cache types are Ollama server settings, and individual MoE expert placement is unavailable through this integration.

Select a single model in **Tools → Model comparison**, then choose **A/B · Smart memory**. A and B share the model snapshot, prompt, context, seed and output limit. The profile controls placement and batch size. The RAM row shows system-wide usage at first output. VRAM reports Ollama's allocation for the model. Neither reading is a peak. Disk cache and other processes can affect both timings and memory.

### Measured memory and speed

Both comparisons used Windows 11, an RTX 4060 Ti 8 GB, 16 GB of system RAM, a 4096-token context and seed 42. System RAM is measured across the machine at first output. These are individual runs.

| Model and profile | Model VRAM | System RAM | Generation | First output |
| --- | ---: | ---: | ---: | ---: |
| Qwen2.5 Coder 7B · Automatic, Beta 2 | 4.42 GiB | 9.72 GiB | 59.50 tok/s | 4.39 s |
| Qwen2.5 Coder 7B · Low VRAM, Beta 2 | 3.13 GiB | 10.75 GiB | 23.79 tok/s | 3.18 s |
| Qwen2.5 14B Q4_K_M · Automatic, prior run | 5.77 GiB | 11.75 GiB | 9.66 tok/s | 8.70 s |
| Qwen2.5 14B Q4_K_M · Low VRAM + mmap, prior run | 3.58 GiB | 15.76 GiB | 6.12 tok/s | 12.85 s |

The prior 14B run used about 38% less model VRAM in Low VRAM mode with file mapping enabled. Only about 0.06 GiB of system RAM remained at first output. The 14B comparison was not repeated for Beta 2.

For the two-file review workflow, see [the original recording](docs/images/nexus-demo.gif) and [beta test guide](docs/beta-testing.md).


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

### System requirements

- Windows 11 x64 is the tested beta target. Ollama supports Windows 10 22H2 and newer; Nexus has not yet been tested on Windows 10.
- The Windows executable requires the free [Microsoft Visual C++ Redistributable (x64)](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist). Install it directly from Microsoft before starting Nexus on a new system that does not already have the runtime.
- Ollama must be installed separately for local inference. Its Windows installation requires approximately 4 GB plus space for downloaded models. Qwen2.5 Coder 7B requires about 4.7 GB of download space. RAM/VRAM and speed vary by hardware, model and context.
- Git is optional. The portable beta uses Qt Widgets raster painting and excludes the Mesa software OpenGL fallback. The full source edition supports optional microphone and Vosk model setup.

### Run the executable

Download the portable Windows x64 ZIP and its `SHA256SUMS.txt` from the release above. Verify the ZIP checksum with `Get-FileHash -Algorithm SHA256 .\NexusDesktop-v0.1.0-beta.2-win-x64.zip`. Extract the entire ZIP to a writable folder and keep the `_internal` directory next to `NexusDesktop.exe`. Complete the Microsoft runtime prerequisite if needed. Start the app as a standard user. Choose an installed model and review the setup guide. Python is bundled. The beta executable is unsigned; Windows may display a publisher reputation warning. Compare the result with the published SHA-256 before running.

### Run from source

Use Windows with 64-bit Python 3.13, the Python launcher (`py`) and PowerShell. Download the repository as a ZIP and extract it, or clone it with Git. Open PowerShell in the folder containing `nexus_v2_clean.py`. Keep the adjacent `nexus` package in place.

### 1. Choose how to run a model

For local use, install [Ollama for Windows](https://ollama.com/download/windows) and open the app. The setup guide checks the [local Ollama service](https://docs.ollama.com/windows) at `http://127.0.0.1:11434`. You can pick a model in Nexus without running any Ollama commands. Skip this step if you plan to use an OpenAI-compatible server.

### 2. Install and launch

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe nexus_v2_clean.py
```

The first launch opens the setup guide. Choose **Use model** to save your selection or **Skip** to continue. The default language is Turkish. Select English or another supported language in Settings at the bottom left. Open **Tools → Nexus first-time setup** to return to the guide. The portable edition uses a separate `%LOCALAPPDATA%\NexusTextBeta2` profile. The Beta 2 full-source launcher also starts separately in `%LOCALAPPDATA%\NexusBeta2`, leaving other profiles available to the earlier editions.

If the service is offline, open Ollama and refresh. If you have no models, open **Model library**. The catalog uses rounded sizes from the official [Qwen2.5](https://ollama.com/library/qwen2.5), [Qwen2.5 Coder](https://ollama.com/library/qwen2.5-coder) and [Gemma 3](https://ollama.com/library/gemma3) pages. Open the model link to check its license and current details. Installed sizes come from the local service.

Downloads require confirmation. Nexus uses the local [Ollama pull API](https://docs.ollama.com/api/pull) and shows per-layer progress when available. Stopping closes the request. Ollama may keep partial data. The free space check uses the configured model directory or the default local volume. RAM guidance compares available memory with 1.5 times the model size plus 1 GiB. This rough estimate cannot predict GPU offloading, context usage or speed.

### 3. Try your first task

Open **Guided tasks** on a blank conversation. Choose a task, attach files from an allowed folder and prepare the draft. Check the selected model and press **Ctrl+Enter** to send it. PDF summaries require the optional PDF reader and a text layer. For multi-file edits, incomplete model responses are rejected. Use smaller files if the request exceeds the context budget.

**Recovery.** Nexus checks file hashes before applying a group and attempts to roll back earlier writes if a later write fails. Several files cannot be replaced in one atomic operation. If a file changes externally or a backup cannot be verified, review the remaining files in **Tools → File history**. Select a group entry and choose **Undo group** to restore remaining eligible files. Keep independent backups.

For a remote model, select the OpenAI-compatible provider in settings, enter the server's API base URL (for example, `https://llm.example/v1`), model name and any required key. Use HTTPS for remote services. Keep keys out of URLs, source files and prompts.

### Optional components (full source edition)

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

The full source edition stores conversations, settings and audit records in `%LOCALAPPDATA%\NexusBeta2` on Windows. Treat this directory and exported conversations as private. The optional keyring stores keys per endpoint. When the keyring is unavailable, a newly entered key stays in memory for the session. Users upgrading from the older shared key entry need to enter their key again for the intended endpoint.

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
