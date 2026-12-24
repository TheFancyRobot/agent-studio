---
title: Test a voice agent
description: Design a repeatable conversation and verify the evidence behind each decision.
---

Agent Studio is a local-first tool for AI integration engineers. Its purpose is to run a caller against an existing agent, capture what happened and judge the conversation against explicit criteria.

:::note[Development preview]
[Run your first local test](/agent-studio/guides/quickstart/) from source. No credentials are needed. This preview supports text, synthesized speech and [microphone input](/agent-studio/guides/connect/#use-your-microphone) on Pipecat. Full duplex audio, telephony and team deployment are still in development.
:::

Before using private evidence or real credentials, read the [local threat model](/agent-studio/reference/threat-model/).

## Design your first test

1. [Write a test](/agent-studio/guides/write-a-test/) for your agent or [try the offline examples](/agent-studio/guides/quickstart/#try-the-examples).
2. [Choose the evidence](/agent-studio/guides/choose-a-mode/) a connection can actually provide.
3. [Interpret a result](/agent-studio/reference/verdicts/) using the transcript and tool events.
4. [Verify a change](/agent-studio/guides/changes/) across scenarios, targets and test clients.

## How the pieces fit

You supply the agent and the inference services. Studio controls the test. A local model can play the caller while a different model evaluates the transcript. Connecting to a hosted agent still uses that agent's provider.

[Learn how to contribute](https://github.com/TheFancyRobot/agent-studio/blob/main/CONTRIBUTING.md) or [report a security issue privately](https://github.com/TheFancyRobot/agent-studio/security/advisories/new).
