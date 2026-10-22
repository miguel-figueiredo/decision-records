---
name: clarification-meeting-summary
description: "Summarize a clarification meeting where questions were asked and answers were given. Use when asked to turn meeting notes, Q&A transcripts, or follow-up clarifications into a concise decision-ready summary."
user-invocable: true
---

# Clarification Meeting Summary

Use this skill when a clarification meeting needs to be turned into a clear summary of what was asked, what was answered, and what remains unresolved.

## Goal

Produce a concise record that helps the team understand:
- the original question or ambiguity
- the answer or clarification provided
- any decision, assumption, or action item that followed
- any open questions that still need follow-up

## Expected Input

Prefer one of the following:
- a transcript
- raw meeting notes
- a list of questions and answers
- a discussion thread with clarifications

If the source is incomplete, summarize only what is supported by the available material.

## Output Format

Use this structure unless the user asks for a different format:

### Summary
A short paragraph describing the purpose of the meeting and the outcome, who participated (if identifiable), and the date or time reference if mentioned.

### Questions and Answers
- Question: ...
  Answer: ...
- Question: ...
  Answer: ...

### Decisions
- ...

### Open Items
- ...

### Action Items
- ...

## Writing Rules

- Keep wording factual and neutral.
- Preserve the meaning of the answers without inventing missing details.
- Group repeated questions under one entry when they share the same answer.
- If a question led to a decision, make that connection explicit.
- If nothing remains open, state that explicitly.

## Optional Enhancements

If useful, also produce:
- a one-line executive summary
- a decision log
- a follow-up email draft