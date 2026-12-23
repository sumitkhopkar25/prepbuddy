> **Superseded ingestion milestone.** Preserved as originally written on 1 December 2026.
> See [current project state](../../project-state.md) for implemented behavior.

# Next step summary

## What

Build a complete backend workflow for CV file uploads, background text extraction, processing status, and safe retries.

## Why

Candidates need reliable CV text before PrepBuddy can extract and confirm their profiles.

## How

Store uploads privately and use recoverable background jobs so accepted CVs become readable text without blocking requests.
