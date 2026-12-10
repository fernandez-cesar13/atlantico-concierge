"""Check the environment of the agent and, optionally, make minimal calls to Bedrock or xAI.

Usage (reads the process environment; load your .env with uv):

    uv run --env-file .env python scripts/check_env.py
    uv run --env-file .env python scripts/check_env.py --check-bedrock
    uv run --env-file .env python scripts/check_env.py --check-xai

Exit codes: 0 everything is fine, 1 a variable is missing or invalid, 2 the provider call failed.
``--check-bedrock`` sends a few tokens to the configured model (cost below 0.0001 USD).
``--check-xai`` lists the embedding models of the account (GET /v1/embedding-models, free),
sends a few tokens to XAI_MODEL and, when XAI_EMBEDDING_MODEL is set, embeds one word with
EMBEDDING_DIMENSION (cost below 0.001 USD).
"""

import argparse
import io
import os
import sys
from collections.abc import Callable, Mapping
from typing import Any

import boto3
import openai
from botocore.config import Config
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    EndpointConnectionError,
    NoCredentialsError,
    NoRegionError,
    ProfileNotFound,
    SSOTokenLoadError,
    TokenRetrievalError,
    UnauthorizedSSOTokenError,
)

from agent.providers.base import LLMError, LLMMessage, LLMRequest, TextBlock
from agent.providers.bedrock import BedrockProvider
from agent.providers.embeddings import EmbeddingError, XAIEmbeddingProvider
from agent.providers.xai import XAI_BASE_URL, XAIProvider
from agent.settings import DEFAULT_XAI_MODEL

LLM_PROVIDERS = ("bedrock", "openai", "azure_openai", "xai", "fake")
EMBEDDING_PROVIDERS = ("bedrock", "openai", "xai", "local", "fake")
EU_PROFILE_PREFIX = "eu."
CHECK_PROMPT = "Reply with the single word: ok"

ClientFactory = Callable[[str, str | None], Any]

_HINT_LOGIN = (
    "Log in with `aws sso login --profile <profile>` (SSO) or check the access keys of the "
    "profile with `aws configure --profile <profile>`, then set AWS_PROFILE to that profile."
)
_HINT_IAM = (
    "Attach the minimal IAM policy of docs/runbook.md: bedrock:InvokeModel on the inference "
    "profile and on the foundation model in every EU region of the profile, plus "
    "aws-marketplace:Subscribe, Unsubscribe and ViewSubscriptions for the first call "
    "(docs/open_questions.md Q-010). The account also needs a valid payment method."
)
_HINT_MODEL = (
    "Check BEDROCK_MODEL_ID: it must be the EU inference profile "
    "(eu.anthropic.claude-haiku-5-5, docs/decisions.md D-011), never the bare model id, and "
    "AWS_REGION must be an EU region (eu-west-1)."
)
_HINT_REGION = (
    "The model or profile was not found in AWS_REGION. Use AWS_REGION=eu-west-1 with "
    "BEDROCK_MODEL_ID=eu.anthropic.claude-haiku-5-5."
)
_CLIENT_ERROR_HINTS = {
    "AccessDeniedException": _HINT_IAM,
    "UnrecognizedClientException": "The AWS credentials are not valid. " + _HINT_LOGIN,
    "ExpiredTokenException": "The AWS session has expired. " + _HINT_LOGIN,
    "ValidationException": _HINT_MODEL,
    "ResourceNotFoundException": _HINT_REGION,
    "ThrottlingException": "Bedrock is throttling the account: wait a minute and retry.",
}


def required_variables(
    env: Mapping[str, str], check_bedrock: bool, check_xai: bool = False
) -> list[str]:
    """Variables that must be set, given the selected providers."""
    names = ["LLM_PROVIDER", "EMBEDDING_PROVIDER"]
    llm = env.get("LLM_PROVIDER", "")
    embedding = env.get("EMBEDDING_PROVIDER", "")
    if llm == "bedrock" or check_bedrock:
        names += ["AWS_REGION", "BEDROCK_MODEL_ID"]
    if embedding == "bedrock":
        names += ["AWS_REGION", "BEDROCK_EMBEDDING_MODEL_ID"]
    if llm == "openai":
        names += ["OPENAI_API_KEY", "OPENAI_MODEL"]
    if llm == "xai" or check_xai:
        names += ["XAI_API_KEY"]
    if embedding == "openai":
        names += ["OPENAI_API_KEY"]
    if embedding == "xai":
        names += ["XAI_API_KEY", "XAI_EMBEDDING_MODEL"]
    if llm == "azure_openai":
        names += [
            "AZURE_OPENAI_ENDPOINT",
            "AZURE_OPENAI_API_KEY",
            "AZURE_OPENAI_DEPLOYMENT",
            "AZURE_OPENAI_API_VERSION",
        ]
    return list(dict.fromkeys(names))


def check_variables(
    env: Mapping[str, str], check_bedrock: bool = False, check_xai: bool = False
) -> list[str]:
    """Return one human-readable problem per missing or invalid variable."""
    problems = [
        f"{name} is not set"
        for name in required_variables(env, check_bedrock, check_xai)
        if not env.get(name, "").strip()
    ]
    llm = env.get("LLM_PROVIDER", "")
    if llm and llm not in LLM_PROVIDERS:
        problems.append(f"LLM_PROVIDER must be one of {'|'.join(LLM_PROVIDERS)}, not {llm!r}")
    embedding = env.get("EMBEDDING_PROVIDER", "")
    if embedding and embedding not in EMBEDDING_PROVIDERS:
        problems.append(
            f"EMBEDDING_PROVIDER must be one of {'|'.join(EMBEDDING_PROVIDERS)}, not {embedding!r}"
        )
    model_id = env.get("BEDROCK_MODEL_ID", "")
    if model_id and not model_id.startswith(EU_PROFILE_PREFIX):
        problems.append(
            f"BEDROCK_MODEL_ID must be an EU inference profile starting with "
            f"{EU_PROFILE_PREFIX!r}, not {model_id!r} (docs/open_questions.md Q-010)"
        )
    return problems


def default_client_factory(region: str, profile: str | None) -> Any:
    session = boto3.Session(profile_name=profile, region_name=region)
    # One attempt only: this is a diagnostic, a retry would hide the real error.
    return session.client("bedrock-runtime", config=Config(retries={"total_max_attempts": 1}))


def check_bedrock(env: Mapping[str, str], client_factory: ClientFactory) -> str:
    """Make one short Converse call through BedrockProvider and return a report.

    Raises LLMError (wrapping the AWS error) or BotoCoreError on failure.
    """
    region = env["AWS_REGION"]
    model_id = env["BEDROCK_MODEL_ID"]
    profile = env.get("AWS_PROFILE") or None
    provider = BedrockProvider(
        model_id,
        region,
        effort="low",
        client=client_factory(region, profile),
        max_attempts=1,  # a diagnostic: a retry would hide the real error
    )
    # Thinking disabled and no temperature (Q-012): BedrockProvider takes care of both.
    response = provider.generate(
        LLMRequest(
            system="",
            messages=[LLMMessage(role="user", content=[TextBlock(text=CHECK_PROMPT)])],
            max_tokens=20,
        )
    )
    return "\n".join(
        [
            f"model: {model_id}",
            f"region: {region}",
            f"credentials: profile {profile}" if profile else "credentials: default chain",
            f"reply: {response.text.strip()}",
            f"stop_reason: {response.stop_reason}",
            f"tokens: in {response.usage.input_tokens}, out {response.usage.output_tokens}",
            f"latency_ms: {response.latency_ms}",
        ]
    )


def default_xai_client(env: Mapping[str, str]) -> openai.OpenAI:
    # No retries: this is a diagnostic, a retry would hide the real error.
    return openai.OpenAI(api_key=env.get("XAI_API_KEY"), base_url=XAI_BASE_URL, max_retries=0)


def check_xai(env: Mapping[str, str], client: openai.OpenAI) -> str:
    """List the embedding models, make one short chat call and one embedding; return a report.

    Raises openai.APIError, LLMError or EmbeddingError on failure.
    """
    listing = client.get("/embedding-models", cast_to=object)
    entries: list[Any] = []
    if isinstance(listing, dict):
        entries = listing.get("models") or listing.get("data") or []
    lines = ["embedding models of the account (GET /v1/embedding-models):"]
    lines += [f"  - {entry}" for entry in entries] or ["  (none)"]

    model_id = env.get("XAI_MODEL") or DEFAULT_XAI_MODEL
    response = XAIProvider(model_id, client=client).generate(
        LLMRequest(
            system="",
            messages=[LLMMessage(role="user", content=[TextBlock(text=CHECK_PROMPT)])],
            max_tokens=20,
        )
    )
    lines += [
        f"model: {model_id}",
        f"reply: {response.text.strip()}",
        f"stop_reason: {response.stop_reason}",
        f"tokens: in {response.usage.input_tokens}, out {response.usage.output_tokens}",
        f"latency_ms: {response.latency_ms}",
    ]
    embedding_model = env.get("XAI_EMBEDDING_MODEL")
    if embedding_model:
        dimension = int(env.get("EMBEDDING_DIMENSION") or 1024)
        embedder = XAIEmbeddingProvider(embedding_model, dimension, client=client)
        vector = embedder.embed(["hotel"], "query")[0]
        lines += [f"embedding model: {embedding_model}", f"embedding dimension: {len(vector)}"]
    return "\n".join(lines)


def explain_error(error: BaseException) -> str:
    """Turn an AWS error into a message that says what to do next."""
    if isinstance(error, LLMError) and error.__cause__ is not None:
        return explain_error(error.__cause__)
    if isinstance(error, ProfileNotFound):
        return f"{error}. Set AWS_PROFILE to a profile listed by `aws configure list-profiles`."
    if isinstance(error, NoCredentialsError):
        return f"no AWS credentials found. {_HINT_LOGIN}"
    if isinstance(error, SSOTokenLoadError | UnauthorizedSSOTokenError | TokenRetrievalError):
        return f"the SSO session is missing or expired. {_HINT_LOGIN}"
    if isinstance(error, NoRegionError):
        return "no region configured. Set AWS_REGION=eu-west-1."
    if isinstance(error, EndpointConnectionError):
        return f"cannot reach Bedrock ({error}). Check the network and AWS_REGION."
    if isinstance(error, ClientError):
        detail = error.response.get("Error", {})
        code = detail.get("Code", "unknown")
        hint = _CLIENT_ERROR_HINTS.get(code, "See the AWS message above.")
        return f"{code}: {detail.get('Message', '')}. {hint}"
    return f"{type(error).__name__}: {error}"


def main(
    argv: list[str] | None = None,
    env: Mapping[str, str] | None = None,
    client_factory: ClientFactory = default_client_factory,
    xai_client: openai.OpenAI | None = None,
) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    parser = argparse.ArgumentParser(description="Check the agent environment variables.")
    parser.add_argument(
        "--check-bedrock",
        action="store_true",
        help="also make one minimal call to the Bedrock model (a few tokens)",
    )
    parser.add_argument(
        "--check-xai",
        action="store_true",
        help="list the xAI embedding models and make two minimal xAI calls (chat, embedding)",
    )
    args = parser.parse_args(argv)
    environment = os.environ if env is None else env

    problems = check_variables(environment, args.check_bedrock, args.check_xai)
    if problems:
        print("Environment check failed:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        print("Copy .env.example to .env, fill it in and load it.", file=sys.stderr)
        return 1
    print("Environment variables: ok")
    print(f"  LLM_PROVIDER={environment['LLM_PROVIDER']}")
    print(f"  EMBEDDING_PROVIDER={environment['EMBEDDING_PROVIDER']}")
    if environment.get("BEDROCK_MODEL_ID"):
        print(f"  BEDROCK_MODEL_ID={environment['BEDROCK_MODEL_ID']}")

    if args.check_xai:
        try:
            report = check_xai(environment, xai_client or default_xai_client(environment))
        except (openai.APIError, LLMError, EmbeddingError) as error:
            print(
                f"xAI check failed: {error}. Check XAI_API_KEY, XAI_MODEL and "
                "XAI_EMBEDDING_MODEL (docs/runbook.md, section Sin AWS).",
                file=sys.stderr,
            )
            return 2
        print("xAI check: ok")
        print(report)
    if not args.check_bedrock:
        return 0
    try:
        report = check_bedrock(environment, client_factory)
    except (BotoCoreError, ClientError, LLMError) as error:
        print(f"Bedrock check failed: {explain_error(error)}", file=sys.stderr)
        return 2
    print("Bedrock check: ok")
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
