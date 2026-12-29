---
title: Choose a connection
description: Understand which parts of an interaction text, direct audio and phone tests can observe.
sidebar:
  order: 2
---

The preview supports text, [microphone turns](/agent-studio/guides/connect/#use-your-microphone), synthesized caller audio and optional recognition of bot audio over Pipecat. [Raw PCM WebSockets](/agent-studio/guides/websocket/) work with your own audio server. [Deepgram Voice Agent](/agent-studio/guides/deepgram/) accepts an operator-provided Settings file. [Vapi voice calls](/agent-studio/guides/vapi/) support direct audio to a hosted assistant or squad. [Retell web calls](/agent-studio/guides/retell/) connect to a voice agent over WebRTC. [ElevenLabs](/agent-studio/guides/elevenlabs/) connects by agent ID. [OpenAI Realtime](/agent-studio/guides/realtime/) tests a direct model session. [LiveKit](/agent-studio/guides/livekit/) joins a room with one agent. For an existing phone connection, [join an active SIP call](/agent-studio/guides/livekit/#test-an-active-sip-call). For Twilio or Telnyx, optionally [check the call or trunk](/agent-studio/guides/livekit/#check-the-carrier-before-joining). Twilio Elastic SIP can also confirm one leg ended after cancellation. Direct dialing remains planned. See [available connections](/agent-studio/guides/connect/).

Start with the failure you want to reproduce. The target controls which connection types and evidence are available.

| Question | Useful input | What to inspect |
| --- | --- | --- |
| Did the agent choose the right tool? | Text, if supported | Tool name and arguments |
| Did it hear Friday correctly? | Spoken audio | Submitted audio and recognition output |
| Did the bot report my interruption? | [Live correction](/agent-studio/guides/connect/#interrupt-a-speaking-agent) or [scripted Pipecat audio](/agent-studio/guides/connect/#test-an-interruption) | Measured send delay, target report and next reply |
| Did it talk over the caller? | Two-way audio | Playback timing and interruptions |
| Did the transfer reach the destination? | Phone call | Carrier events and destination confirmation |

## Before making a live call

Use a designated test number and verify any destination, cost limit and tool configuration. An automated caller can cause the deployed agent to perform real actions. A locally hosted caller cannot turn off the target's integrations.

## Common surprises

- A typed message inside a live call can still generate spoken audio and charges.
- A successful tool response may confirm that a request was accepted before the downstream action finishes.
- A remote call can expose a transcript without tool history. Mark missing evidence explicitly. See [verdicts](/agent-studio/reference/verdicts/).
