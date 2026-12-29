---
title: Deploy a Vapi pizza squad
description: Test a fictional delivery across four assistants and check the price returned by a Vapi code tool.
sidebar:
  order: 7
---

Juniper Pizza is a fictional restaurant. The host routes the caller to Orders or the kitchen. Orders hands a complete cart to Checkout. Checkout calls `price_pizza`, reads back the quote and asks for **confirm order**. A separate confirmation hands a simulated ticket to Kitchen. A change before confirmation sends the cart back for review.

The [example source](https://github.com/TheFancyRobot/agent-studio/tree/main/examples/vapi_pizza) includes all four assistants, inline tools, a deployment script and four Studio scenarios. No phone number, webhook, point of sale or payment service is needed. Ticket 417 is always in the oven and 618 is always out for delivery. These fixtures do not track previous calls.

:::caution[Use a test organization]
Use fictional details only. Vapi can retain transcripts and tool arguments. Voice and chat runs can spend credits. Use a private key that can list, read and create assistants and squads. Check whether your organization supports [code tools](https://github.com/VapiAI/skills/blob/main/create-tool/SKILL.md) before deploying. A saved configuration alone does not prove execution.
:::

## Deploy from a checkout

Use the [source setup](/agent-studio/guides/quickstart/). Run these commands at the repository root. Preview the full configuration offline first.

```sh
.venv/bin/python -m examples.vapi_pizza.deploy
```

To use a [saved account](/agent-studio/guides/accounts/), finish active runs and stop Studio to release the workspace lock. Substitute your workspace directory and profile for the examples below. Unlock the workspace normally when prompted.

```sh
.venv/bin/python -m examples.vapi_pizza.deploy --profile qa --workspace ~/.local/share/agent-studio/workspace --apply
```

To keep Studio running, omit `--workspace` and supply `STUDIO_VAPI_QA_KEY` and `STUDIO_VAPI_QA_ORG_ID` to the script through your secret manager. This mode uses the named environment profile only. Keep keys out of command arguments, logs and YAML.

A saved or supplied organization ID pins the destination. Studio checks it against the organization returned for existing assistants and squads. An empty catalog cannot confirm a pin, so the script stops before creating anything. For a brand-new, empty organization, verify the test key and organization in Vapi first. To bootstrap using that key alone, run in environment mode without an organization ID. This first deployment relies entirely on the organization owning the key.

Expect four verified assistant names and **Juniper Pizza Demo** with its squad ID. Deployment makes no call. It creates missing resources, checks the saved settings and reuses matching resources. Run one deployment at a time. If a request fails, inspect the Vapi dashboard before retrying. A partial deployment can leave assistants behind. Resolve duplicate names or conflicting settings manually. The script never overwrites or deletes a resource. To remove the demo, verify the IDs and remove its squad first, then its four assistants. The tools live on the assistants.

An earlier demo may have different Checkout instructions or tool messages. The deployment check stops on a conflict. Compare the saved demo with the local preview before changing anything. For an isolated trial, use a fresh test account. Keep any squad connected to a public phone number unchanged while testing.

## Test one delivery

1. Enable [Vapi voice](/agent-studio/guides/vapi/) and configure both speech roles. For a saved account, start Studio and unlock your workspace. For an environment-only server profile, supply `STUDIO_VAPI_QA_KEY` to Studio and set `STUDIO_VAPI_QA_ORG_ID` to the verified organization ID even if you omitted it for the initial deployment. Set `STUDIO_VAPI_QA_SQUAD_ID` to the returned squad ID and include `qa` in both `STUDIO_VAPI_PROFILES` and `STUDIO_VAPI_VOICE_PROFILES` before starting Studio.
2. In an empty test workspace, choose **Create scenario → Project YAML** and replace the editor contents with the [scenario file](https://github.com/TheFancyRobot/agent-studio/blob/main/examples/vapi_pizza/studio.yaml). In an existing project, choose **Edit → Project YAML** and merge only the new scenarios and suite into the corresponding lists to preserve existing definitions. Choose **Preview**, check the changes, then choose **Save changes**.
3. Select **Confirm a delivery with a side**. The placeholder target is intentionally unavailable. For a saved account, choose **Refresh targets** in **Test setup**, then select **Juniper Pizza Demo · Squad · Voice** under your account in **Target**. For an environment profile, select `vapi-squad-voice.qa`. For a suite, use **Target override**. Selecting an individual assistant skips the squad routing.
4. Review the target and costs, then run one attempt. The script orders a large pepperoni with garlic knots for delivery to 10 Test Lane under Alex, then says “Confirm order.” Expect a $27 quote, a confirmation prompt and demo ticket 618. Verify names and amounts manually. The text checks look for phrases and cannot establish a correct tool result.

The other tests change a garden pizza before cancelling, ask about pickup ticket 417 and ask about a severe allergy. Delivery is limited to the two fictional addresses 10 Test Lane and 22 Demo Way. The [handoff rule](https://docs.vapi.ai/squads/handoff/messages-and-rejection) checks the latest caller message for the confirmation phrase. Never rely on this demonstration for actual purchase authorization.

## Check a correction and cancellation

Run **Change the size before confirming pickup** on a test squad. Verify each step in the provider record as well as the two spoken checks.

1. Find the medium garden pizza in the first `review_cart` and `price_pizza`. Expect 1400 cents with pickup and no sides.
2. After the caller requests a large instead, look for a return to Orders, a new `review_cart` and a second `price_pizza`. Expect 1800 cents. The second spoken answer should read back the large size.
3. Check that Checkout acknowledges the cancellation. There should be no `submit_demo_order` request and no transfer to Kitchen. A rejected submission still counts as an attempted submission.

The [tool start messages](https://docs.vapi.ai/tools/tool-messages) are silent so a short progress message is less likely to be mistaken for the whole reply. Compare the call transcript and tool history if a spoken check fails. Keep the confirmation rule in place. A prompt cannot guarantee that a model will use tools in the intended order.

## Compare a ticket lookup with Pipecat

Use **Track a pickup** to ask the same question and grade the same answer locally and on the deployed squad. The local example uses Pipecat text and needs no provider credentials. The optional voice step can incur charges.

1. Load the four scenarios into a disposable workspace as described above. Wait for any runs to finish, then stop Studio to release the workspace lock. From the checkout with the voice extra installed, start the example in its own terminal.

   ```sh
   .venv/bin/python examples/pipecat/booking.py
   ```

2. Restart Studio in a second terminal with your existing voice profile settings and the two Pipecat settings below. Replace `../pizza-lab` with that workspace. Enable tool results only for a trusted test agent. These results become part of saved evidence.

   ```sh
   STUDIO_PIPECAT_URL=ws://127.0.0.1:19834/tickets STUDIO_PIPECAT_RESULTS=1 .venv/bin/agent-studio serve ../pizza-lab
   ```

3. In **Track a pickup**, select **pipecat** and run once. Look for the `check_status` request for ticket 417, the result `{"status":"in the oven"}` and an answer citing the oven. Open the passing check to see that it cites the **agent reply**. This endpoint accepts the example ticket question for 417 or 618 in digits or spoken digits. It has no order history. If the tool result is missing, check the server settings before starting another local run.
4. For an authorized live comparison, leave the scenario unchanged, select the **Juniper Pizza Demo** squad voice target and run once. Check that the transcribed answer mentions the oven. [Refresh the call details](/agent-studio/guides/vapi/#refresh-call-details) to check termination and cost. In the provider record, verify the handoff from Host to Kitchen, the requested ticket and the Kitchen reply. Check that no order was submitted. A passing reply check alone cannot prove the handoff. If the attempt fails, inspect the call before retrying.
5. [Compare the two launches](/agent-studio/guides/regressions/). Expect **Setup changed** for two completed passing runs because only the deployed target used speech profiles. Compare the answers directly. The different setups preclude a timing comparison.
6. Add a required **Tool called** check for `check_status` to **Track a pickup** and save. [Rejudge both launches together](/agent-studio/guides/regressions/#rejudge-both-launches-together). Pipecat should pass with a citation to the tool request. Direct audio carries no tool event, so the new voice grade should be **Inconclusive** with the original reply check still passing. Confirm the original grades and call ID are unchanged. Remove the extra check when finished and stop the local example.

Two web calls to squad version 1 ended in silence after Vapi transcribed ticket 417. Only Host was active. In three further checks with a longer interval of quiet audio, Vapi recorded `check_status` and a handoff to Kitchen. The spoken answer cited the oven each time. No order was submitted. Treat each lookup independently and check the original call before repeating a billable test.

## Check a generated ticket number

This optional exercise makes two billable web calls. First [test the caller profile locally](/agent-studio/guides/write-a-test/#check-a-caller-profile-over-audio). Use a separate test workspace, the verified fictional squad above and a known spending limit. Leave the four example scenarios unchanged.

1. Create two scenarios with the same opening, “Can I check the status of my order using my ticket number?” Give them one shared **Brevity** profile with a two-turn limit. Ask the caller to reply with only “My ticket number is four one seven.” For the first scenario check for `oven` in reply two. For the second check for `delivery` in reply two.
2. Choose the squad voice target and run only the first scenario. Check that the host asks for the number, the generated line gives 417 and the spoken reply mentions the oven.
3. Edit the shared profile to **Correction** and change the number to “six one eight.” Preview the effect on both scenarios and save. Open the second scenario and select the verified squad voice target again. Check the target before starting one attempt. Check that the generated line gives 618 and the answer mentions delivery. Model output can vary. A separate `[END]` at the end of a [generated reply](/agent-studio/guides/inference/) stays out of the caller audio.
4. Refresh each call to check termination and cost. Verify the ticket passed to `check_status` and the handoff from Host to Kitchen in the Vapi record. In Studio, open the original grades and compare the caller profile revisions. Rejudge both saved runs and check that their call IDs and original answers stay unchanged.

## Check the quote

In Vapi, open the finished call and find the `price_pizza` result. For the delivery above, expect $18 for the pizza, $5 for garlic knots and $4 for delivery. The tool returns amounts in cents and an estimate in minutes.

```json
{"ok":true,"pizza_cents":1800,"knots_cents":500,"delivery_cents":400,"total_cents":2700,"eta_minutes":40}
```

## Cost and verification

The demo uses Gemini 2.5 Flash-Lite, AssemblyAI Universal Streaming English and a shared Cartesia voice. These providers had the lowest starting estimates in the three categories on the [Vapi calculator](https://vapi.ai/pricing) when tested. Actual cost depends on usage and account terms. Each assistant limits responses to 160 tokens and sets a 120-second maximum. The demo disables Vapi audio and video recording, live listening and control links, summaries and success evaluations. If you deployed an earlier version, turn off live listening, live control and video recording on all four demo assistants before checking them again.

On 24 December 2026, two Studio WebSocket calls used macOS caller synthesis and Wyoming Faster Whisper 3.13.0 reply transcription. Both calls ended and reported costs. The provider records confirmed the assistant sequence and tool results separately from Studio’s audio grades.

- **Pickup status** passed the same ticket 417 question and oven check as the local Pipecat 1.19.0 text example. Host handed the request to Kitchen. No order was submitted. Adding the tool check and rejudging both saved runs produced **Pass** locally and **Inconclusive** on direct audio. The original grades, attempts and call ID were unchanged.
- **Delivery** reached Host, Orders, Checkout and Kitchen in order. The pricing result matched all six fields above. The caller confirmed after the quote. The demo handoff preserved the cart, address, alias and total. Studio cited the spoken quote and confirmation request, then the reply giving demo ticket 618.

In a later call to the saved demo, Checkout attempted submission twice before confirmation. The handoff rule rejected both attempts. The caller cancelled and Kitchen never received an order.

Separate web calls used a temporary inline copy of the updated example with Studio’s audio worker. The [size change and cancellation](#check-a-correction-and-cancellation) followed both pricing steps and made no submission attempt. The delivery test sent one confirmed order to Kitchen after the 2700-cent quote. The allergy test warned about the shared kitchen without invoking a tool. The pickup question passed on a second call after the first ended in silence. These calls left the saved squad unchanged.

On 29 December 2026, a separate saved copy used distinct squad and assistant names, including the handoff destinations. A second deployment check reused all five resources. Studio ran all four scenarios with macOS synthesis and transcription. Each passed on the first call to this copy. Provider records confirmed the 1400-cent and 1800-cent quotes before cancellation, one confirmed delivery, the handoff for ticket 417 and no tool use for the allergy question. All four calls ended and cost $0.1494 in total on that account. Your cost can differ.

The test removed the separate copy and verified that the original squad and phone route were unchanged. These checks used scripted audio in one organization. A physical microphone and a second organization remain untested.

An earlier test with [Vapi Web SDK](https://docs.vapi.ai/quickstart/web) 3.1.1 sent scripted text during a browser voice call. It reached all four assistants, returned 2700 cents and handed the confirmed cart to Kitchen. The transcript rendered some names and address words incorrectly. The structured ticket retained the intended values. A separate chat request required a payment method. Check your account before selecting Chat.
