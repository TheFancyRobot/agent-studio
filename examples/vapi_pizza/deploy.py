"""Preview or deploy Juniper Pizza from a trusted checkout. Run as a module."""

import argparse
import asyncio
import json
import os
import re
import subprocess
from pathlib import Path

import httpx
import sqlcipher3

from agent_studio.providers import HOSTED_ID, Account, AccountRef, _catalog_json, profile_names
from agent_studio.storage import DATABASE, storage

from .squad import CHECKOUT, SQUAD, assistants
from .verify import verify_call


def configured(profile, workspace):
    ref = AccountRef(provider="vapi", name=profile)
    prefix = f"STUDIO_VAPI_{profile.upper()}_"
    if workspace is None:
        return Account(
            provider="vapi",
            name=profile,
            key=os.environ.get(prefix + "KEY", ""),
            org_id=os.environ.get(prefix + "ORG_ID", ""),
        )
    if profile in profile_names("STUDIO_VAPI_"):
        raise RuntimeError("This saved profile is overridden. Check your environment.")
    if not (workspace / ".agent-studio" / DATABASE).is_file():
        raise RuntimeError("Choose an existing Studio workspace.")
    with storage(workspace) as (db, _):
        row = db.execute("SELECT body FROM accounts WHERE label=?", (ref.label,)).fetchone()
        if row:
            account = Account.model_validate_json(row[0])
            if account.label == ref.label and account.key.get_secret_value():
                return account
    raise RuntimeError("Choose a saved Vapi profile.")


def verify(actual, expected, path):
    # Vapi adds defaults and version metadata on readback.
    if isinstance(expected, dict) and isinstance(actual, dict):
        for field, value in expected.items():
            verify(actual.get(field), value, f"{path}.{field}")
        return
    if isinstance(expected, list) and isinstance(actual, list) and len(actual) == len(expected):
        for i, value in enumerate(expected):
            verify(actual[i], value, f"{path}[{i}]")
        return
    if actual != expected or isinstance(actual, bool) != isinstance(expected, bool):
        raise RuntimeError(f"Unexpected {path}. Inspect the demo in Vapi before retrying.")


def verify_integrations(saved, name):
    # Reject optional integrations that could change routing, cost or where call data goes.
    def reject(source, *fields):
        if any(source.get(field) for field in fields):
            raise RuntimeError(f"Unexpected overrides or integrations on {name}.")

    reject(
        saved,
        "server",
        "hooks",
        "credentials",
        "credentialIds",
        "observabilityPlan",
        "transportConfigurations",
        "membersOverrides",
    )
    reject(saved.get("monitorPlan") or {}, "monitorIds")
    reject(saved.get("voice") or {}, "fallbackPlan")
    transcriber = saved.get("transcriber") or {}
    reject(transcriber, "realtimeUrl")
    # Vapi can return a fallback plan without any configured transcribers.
    reject(transcriber.get("fallbackPlan") or {}, "transcribers")
    reject(
        saved.get("artifactPlan") or {},
        "structuredOutputIds",
        "structuredOutputs",
        "scorecardIds",
        "scorecards",
    )
    analysis = saved.get("analysisPlan") or {}
    reject(analysis, "structuredDataMultiPlan", "outcomeIds")
    reject(analysis.get("structuredDataPlan") or {}, "enabled")
    model = saved.get("model") or {}
    reject(model, "toolIds", "toolRefs", "skillIds", "skillRefs", "knowledgeBase")
    for tool in model.get("tools", []):
        reject(tool, "async", "server", "credentialId", "environmentVariables")
        for destination in tool.get("destinations", []):
            reject(destination, "assistantId", "assistantOverrides")
            if destination.get("assistant") is not None:
                raise RuntimeError(f"Unexpected assistant overrides on {name}.")
    for member in saved.get("members", []):
        reject(member, "assistantOverrides", "assistantDestinations", "assistantVersion")
        if member.get("assistant") is not None:
            raise RuntimeError(f"Unexpected assistant overrides on {name}.")


async def deploy(account):
    account, catalog = await account.discover()
    org = account.org_id
    if org and not catalog:
        raise RuntimeError("Cannot verify the pinned organization from an empty catalog.")
    plans = assistants()
    existing = {}
    for kind, name in [("assistant", a["name"]) for a in plans] + [("squad", SQUAD)]:
        ids = [item.id for item in catalog if item.kind == kind and item.name == name]
        if len(ids) > 1:
            raise RuntimeError(f"Multiple matches for {name}. Resolve the name conflict in Vapi.")
        if ids:
            existing[name] = ids[0]
    if SQUAD in existing and len(existing) != len(plans) + 1:
        raise RuntimeError("Squad name already in use with missing demo assistants.")

    async with httpx.AsyncClient(
        base_url="https://api.vapi.ai",
        headers={"Authorization": f"Bearer {account.key.get_secret_value()}"},
        trust_env=False,
        timeout=30,
    ) as client:

        async def ensure(kind, body):
            nonlocal org
            name = body["name"]
            identifier = existing.get(name)
            if not identifier:
                created = await _catalog_json(client, "POST", f"/{kind}", json=body)
                identifier = created["id"]
                org = org or created["orgId"]
                if not re.fullmatch(HOSTED_ID, identifier) or not re.fullmatch(HOSTED_ID, org):
                    raise RuntimeError("Invalid Vapi identifier.")
                verify(created, {"orgId": org}, name)
            saved = await _catalog_json(client, "GET", f"/{kind}/{identifier}")
            verify(saved, {"id": identifier, "orgId": org, **body}, name)
            verify_integrations(saved, name)
            if account.key.get_secret_value() in identifier:
                raise RuntimeError("Unexpected Vapi identifier.")
            print(f"Verified {name} ({identifier})")
            return identifier

        # Inspect conflicts before creating anything. Test code-tool support first on a fresh install.
        ids = {}
        for plan in sorted(plans, key=lambda a: (a["name"] not in existing, a["name"] != CHECKOUT)):
            ids[plan["name"]] = await ensure("assistant", plan)
        members = [{"assistantId": ids[a["name"]]} for a in plans]
        return await ensure("squad", {"name": SQUAD, "members": members})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", help="Named Studio Vapi account")
    parser.add_argument(
        "--workspace", type=Path, help="Stopped Studio workspace instead of environment"
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--verify-call", metavar="ID", help="Recheck prices on a finished demo call"
    )
    action.add_argument(
        "--apply", action="store_true", help="Create missing demo resources in Vapi"
    )
    args = parser.parse_args()
    if not args.apply and args.verify_call is None:
        print(
            json.dumps(
                {"name": SQUAD, "members": [{"assistant": a} for a in assistants()]}, indent=2
            )
        )
        return
    if not args.profile:
        parser.error("Choose a Vapi account with --profile")
    try:
        account = configured(args.profile, args.workspace)
        if args.apply:
            asyncio.run(deploy(account))
        else:
            print(json.dumps(asyncio.run(verify_call(account, args.verify_call)), indent=2))
    except RecursionError:
        parser.error("Unexpectedly nested provider data.")
    except RuntimeError as error:
        parser.error(str(error))
    except httpx.HTTPStatusError as error:
        parser.error(
            f"Vapi returned HTTP {error.response.status_code}. Check Vapi before retrying."
        )
    except subprocess.SubprocessError:
        parser.error("Could not replay this cart with Node.js. Check the tool arguments.")
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        httpx.HTTPError,
        sqlcipher3.Error,
    ):
        parser.error("Check the workspace lock, profile, key, Vapi access and call evidence.")


if __name__ == "__main__":
    main()
