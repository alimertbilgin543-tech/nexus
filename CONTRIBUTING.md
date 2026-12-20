# Contributing to Nexus Desktop

Use the Windows setup in [README.md](README.md) and install the development requirements. Work on a short-lived branch. Keep each change focused and add a regression test for a bug fix.

- Place provider and routing behavior in `nexus/core`, tool implementations in `nexus/tools`, persistence in `nexus/storage` and Qt interaction in `nexus/ui`.
- Use temporary directories and simulated services in tests. Do not require personal credentials, a running model or audio hardware.
- Preserve cancellation, localized messages, approval prompts, workspace restrictions and audit behavior.
- Run the lint and test commands from the README. For interface changes, also check keyboard navigation, narrow windows and both color schemes.
- Review `git diff --cached` before committing. Exclude local settings, logs, model files, builds and real user data. Use synthetic examples for screenshots.

Describe the behavior before and after the change, the checks you ran and any platform limitations in the pull request. Follow [SECURITY.md](SECURITY.md) for sensitive reports.
