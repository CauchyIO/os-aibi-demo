# /// script
# requires-python = ">=3.11"
# dependencies = ["databricks-sdk==0.154.0", "httpx==0.28.1", "rdflib==7.6.0"]
# ///
"""Import the Cauchy fraud-ring ontology into a new OntoBricks domain (CAU-2334).

Run as ``uv run src/demos/ontobricks-fraud/import_ontology.py --profile <PROFILE> [--app
ontobricks-playground] [--domain NNFraudRing] [--update-description] [--apply]``. A dry run (the
default) checks the app and the registry and writes nothing; ``--apply`` writes.

- Without ``--update-description``: creates the domain, sets its description, imports
  ``fraud-ring.ttl`` into it and saves it to the registry. It refuses a domain that exists.
- With ``--update-description``: opens the existing domain, sets its description and saves it
  again. Close the domain in the browser first: OntoBricks lets one session edit a draft.

The description is the ontology's ``rdfs:comment`` in the Turtle file, since OntoBricks' own
import does not copy it into Domain > General. The script calls the same internal endpoints the
OntoBricks UI calls, as the person signed in to the Databricks CLI profile. It never starts,
stops or redeploys the app: a stopped app is reported and the script exits.
"""

from __future__ import annotations

import argparse
import secrets
import sys
from pathlib import Path
from typing import Any

import httpx
from databricks.sdk import WorkspaceClient
from rdflib import OWL, RDF, RDFS, Graph

TTL_PATH = Path(__file__).with_name("fraud-ring.ttl")
EXPECTED_CLASSES = 10
CSRF_COOKIE = "csrf_token"
EDITABLE_LOCK_MODES = {"edit", "none"}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Read the command line.

    Args:
        argv: The arguments, or None for ``sys.argv``.

    Returns:
        The parsed arguments.
    """
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--profile", required=True, help="Databricks CLI profile of the workspace")
    ap.add_argument("--app", default="ontobricks-playground", help="the OntoBricks app's name")
    ap.add_argument("--domain", default="NNFraudRing", help="the domain's name (CamelCase)")
    ap.add_argument(
        "--update-description",
        action="store_true",
        help="set the description of the existing domain instead of creating it",
    )
    ap.add_argument("--apply", action="store_true", help="write; without it, a dry run")
    return ap.parse_args(argv)


def registry_folder(domain: str) -> str:
    """Return the registry folder OntoBricks stores a domain under.

    Mirrors ``sanitize_domain_folder`` in OntoBricks' ``DomainSession``.

    Args:
        domain: The domain's name.

    Returns:
        The lowercase folder name.
    """
    name = domain.strip().lower().replace(" ", "_").replace("-", "_")
    return "".join(ch for ch in name if ch.isalnum() or ch == "_") or "untitled_domain"


def ontology_description(ttl: str) -> str:
    """Read the ontology's ``rdfs:comment`` from the Turtle file.

    Args:
        ttl: The Turtle text.

    Returns:
        The comment of the ``owl:Ontology`` resource.

    Raises:
        SystemExit: The file declares no ontology comment.
    """
    graph = Graph().parse(data=ttl, format="turtle")
    for ontology in graph.subjects(RDF.type, OWL.Ontology):
        for comment in graph.objects(ontology, RDFS.comment):
            return str(comment)
    sys.exit(f"{TTL_PATH.name} has no rdfs:comment on its owl:Ontology")


def app_client(w: WorkspaceClient, app_name: str) -> httpx.Client:
    """Open an HTTP client on a running app, signed in as the profile's user.

    The CSRF guard is a double-submit cookie: any token works when the cookie and the
    ``X-CSRF-Token`` header carry the same value.

    Args:
        w: The workspace client of the profile.
        app_name: The app's name.

    Returns:
        A client whose base URL is the app's URL.

    Raises:
        SystemExit: The app has no URL or is not running.
    """
    app = w.apps.get(app_name)
    compute = app.compute_status.state.value if app.compute_status and app.compute_status.state else "UNKNOWN"
    if not app.url or compute != "ACTIVE":
        sys.exit(f"{app_name} is not running (compute {compute}); start it first, then run this again.")
    token = secrets.token_urlsafe(32)
    headers = {**w.config.authenticate(), "X-CSRF-Token": token, "Accept": "application/json"}
    return httpx.Client(base_url=app.url, headers=headers, cookies={CSRF_COOKIE: token}, timeout=120)


def call(client: httpx.Client, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    """Call one endpoint and return its JSON body.

    Args:
        client: The app client.
        method: ``GET`` or ``POST``.
        path: The endpoint's path.
        body: The JSON body of a POST.

    Returns:
        The response's JSON object.

    Raises:
        SystemExit: The call failed or did not return a JSON object.
    """
    response = client.request(method, path, json=body)
    if response.status_code >= 400 or "json" not in response.headers.get("content-type", ""):
        sys.exit(f"{method} {path} failed: HTTP {response.status_code}: {response.text[:500]}")
    payload = response.json()
    if not isinstance(payload, dict):
        sys.exit(f"{method} {path} returned {type(payload).__name__}, not a JSON object")
    return payload


def existing_folders(client: httpx.Client) -> list[str]:
    """List the domain folders in the app's registry.

    Args:
        client: The app client.

    Returns:
        The folder names.
    """
    domains = call(client, "GET", "/domain/list-projects").get("domains", [])
    return [d["name"] if isinstance(d, dict) else str(d) for d in domains]


def open_for_edit(client: httpx.Client, folder: str) -> None:
    """Load a domain's latest version into the session and hold its edit lock.

    Args:
        client: The app client.
        folder: The domain's registry folder.

    Raises:
        SystemExit: Someone else holds the edit lock.
    """
    lock = call(client, "POST", "/domain/load-from-uc", {"domain": folder}).get("lock") or {}
    if lock.get("mode", "none") not in EDITABLE_LOCK_MODES:
        call(client, "POST", "/domain/close")
        sys.exit(f"{folder!r} is open for editing by {lock.get('holder_email', 'someone else')}; close it first")


def stored_description(client: httpx.Client, folder: str) -> str:
    """Read a domain's description as saved in the registry, then close it.

    Args:
        client: The app client.
        folder: The domain's registry folder.

    Returns:
        The saved description.
    """
    call(client, "POST", "/domain/load-from-uc", {"domain": folder})
    info = call(client, "GET", "/domain/info")
    call(client, "POST", "/domain/close")
    payload = info.get("info", info)
    return str(payload.get("description", "")) if isinstance(payload, dict) else ""


def create_domain(client: httpx.Client, domain: str, description: str, ttl: str) -> None:
    """Create the domain, import the ontology into it and save it to the registry.

    Args:
        client: The app client.
        domain: The new domain's name.
        description: The domain's description.
        ttl: The Turtle text.

    Raises:
        SystemExit: The import did not produce the expected classes.
    """
    call(client, "POST", "/domain/reset")
    call(client, "POST", "/domain/info", {"name": domain, "description": description})
    stats = call(client, "POST", "/ontology/import-owl", {"content": ttl}).get("stats", {})
    print(f"imported: {stats}")
    if stats.get("classes") != EXPECTED_CLASSES:
        sys.exit(f"expected {EXPECTED_CLASSES} classes, got {stats.get('classes')}; not saved")
    saved = call(client, "POST", "/domain/save-to-uc")
    print(f"saved to the registry: {saved.get('message', saved)}")
    call(client, "POST", "/domain/close")


def update_description(client: httpx.Client, folder: str, description: str) -> None:
    """Set the existing domain's description and save it to the registry.

    Args:
        client: The app client.
        folder: The domain's registry folder.
        description: The new description.
    """
    open_for_edit(client, folder)
    call(client, "POST", "/domain/info", {"description": description})
    saved = call(client, "POST", "/domain/save-to-uc")
    print(f"saved to the registry: {saved.get('message', saved)}")
    call(client, "POST", "/domain/close")


def main(argv: list[str] | None = None) -> int:
    """Check, and with ``--apply`` write, the domain.

    Args:
        argv: The arguments, or None for ``sys.argv``.

    Returns:
        The exit code.
    """
    args = parse_args(argv)
    folder = registry_folder(args.domain)
    ttl = TTL_PATH.read_text(encoding="utf-8")
    description = ontology_description(ttl)
    w = WorkspaceClient(profile=args.profile)

    with app_client(w, args.app) as client:
        folders = existing_folders(client)
        exists = folder in folders
        print(f"{args.app}: running; registry holds {len(folders)} domain(s)")
        if args.update_description and not exists:
            sys.exit(f"domain folder {folder!r} does not exist; run without --update-description to create it")
        if not args.update_description and exists:
            sys.exit(f"domain folder {folder!r} already exists; nothing written")
        action = "set the description of" if args.update_description else "create"
        if not args.apply:
            print(f"dry run: would {action} domain {args.domain!r} ({folder}); description: {description!r}")
            return 0

        if args.update_description:
            update_description(client, folder, description)
        else:
            create_domain(client, args.domain, description, ttl)

    with app_client(w, args.app) as client:
        if folder not in existing_folders(client):
            sys.exit(f"domain folder {folder!r} is not in the registry after the save")
        saved_description = stored_description(client, folder)
    if saved_description != description:
        sys.exit(f"the registry holds description {saved_description!r}, not the file's")
    print(f"checked: {folder!r} is in the registry with the file's description")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
