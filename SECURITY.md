# Security and privacy

## Reporting an issue

Do not include a real token, conversation export, private document, database or identifying screenshot in a public issue. If the repository offers **Report a vulnerability** under Security, use that private channel. Otherwise, ask the maintainer for a private reporting channel without posting the sensitive details. Include the affected revision, operating system, expected behavior and a minimal reproduction using fictional data.

If a credential may have been exposed, revoke or rotate it at the provider immediately. Removing the file from the latest commit does not remove older copies.

## Operating boundaries

- Run Nexus as a standard user. Restrict file tools to a dedicated workspace and keep independent backups. File approval and undo cannot protect every change.
- Inspect paths, diffs, commands and code before approval. Generated Python uses a temporary working directory and a timeout. It can still access resources available to the user. PowerShell filtering is also not an operating system sandbox.
- Treat model output, web pages, attachments and tool responses as untrusted. Only configure MCP servers you trust. A local server command can run when the client connects.
- For sensitive work, use a trusted local model, disable automatic web search and avoid external tools, hosted models and online voice services. Review attached files and retrieved context before sending.
- Store API keys through the settings panel. Use HTTPS for remote providers. Verify the endpoint before entering a key. Older unscoped credentials are not reused automatically.
- Protect the local data directory, undo copies, audio cache and exports using operating system access controls. SQLite records may include sensitive tool results and prompts. Do not assume the database is encrypted.


## Network access

New full-edition profiles start with automatic web checks disabled; stored full-edition choices are restored. The portable text beta disables general web search and voice features and uses a separate local profile. Explicit URL reading and weather requests contact external services. Remote Ollama or OpenAI-compatible endpoints receive the context sent to them. Model downloads contact the registry. Online speech recognition and Edge text-to-speech transmit audio or text. Configured MCP servers and approved commands can use the network.

For offline work use an installed local model and local tools, avoid external providers, web and online speech. Nexus does not enforce an operating-system network sandbox.
