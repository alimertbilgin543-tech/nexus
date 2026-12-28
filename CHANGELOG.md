# Changelog

## v0.1.0-beta.2 (local candidate)

- Add per-model automatic, low-VRAM, maximum-performance and manual placement profiles for local Ollama.
- Show available RAM, VRAM and disk space, with non-blocking preflight and measured-pressure notices.
- Offer opt-in file-backed model weights and a controlled same-model A/B comparison.
- Integrate the memory controls with the existing model settings and 13 interface languages.
- Use separate Beta 2 profiles for the portable text build and the full source edition.

## v0.1.0-beta.1 (published)

- Start new profiles with automatic web checks disabled. Restore explicit saved choices.
- Prevent the model classifier from enabling automatic web search when it is disabled.
- Explain network access in the privacy dialog and documentation.
- Add Windows version information and a pinned Windows x64 build environment.
- Verify file review, reject, approve, conflict handling and group undo across all 13 languages.
- Include the existing setup guide, model library, guided tasks, message bubbles, file review and model comparison.
- Adopt GPL-3.0-only for the Nexus project.
- Use a portable text-beta folder with separately replaceable Qt libraries and the official Microsoft VC++ runtime prerequisite.
- Keep the full source edition. Exclude voice libraries, the general web-search backend and the Mesa software OpenGL fallback from this beta.
- Isolate the text-beta profile from existing Nexus settings and conversations.

