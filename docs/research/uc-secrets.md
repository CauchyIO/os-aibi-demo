# Unity Catalog secrets for the Graph client secret and the model key

Research note, 2026-10-19. Read-only: no workspace was touched, no profile was used. Sources are
the Databricks docs as published on 2026-10-19 (AWS and Azure variants), the REST and SDK
references, the installed Databricks CLI (v1.20.0) help text, the Python SDK source on `main`
(0.154.0, released 2026-10-19), the Node SDK tarball (`@databricks/sdk-experimental` 0.18.0) and
the Databricks skills bundled in the `databricks` plugin 0.2.20.

## Summary

1. Unity Catalog secrets are GA since 2026-08-03 (release note quoted below); external secrets
   backed by Azure Key Vault are a separate feature, still **Beta**.
2. A secret is `catalog.schema.secret`; the API is `/api/2.1/unity-catalog/secrets`, the Python
   SDK service is `w.secrets_uc` (create, get with `include_value`, list, update with
   `update_mask`, delete), the CLI is `databricks secrets-uc`.
3. Privileges: `CREATE SECRET` (catalog or schema), `READ SECRET`, `WRITE SECRET`,
   `REFERENCE SECRET` (secret, schema or catalog, inherited), plus `MANAGE` and ownership on the
   secret itself. SQL `GRANT READ SECRET ON SECRET c.s.k` is now documented, which the
   course-assistant probe of 2026-09-29 found refused: re-test before relying on it.
4. Databricks Apps have **no** Unity Catalog secret resource type: the `secret` app resource is
   still a workspace secret scope plus key, and `uc_securable` lists only volume, table, function,
   connection and model service. A Node app therefore reads a UC secret itself, as its service
   principal, with `GET /api/2.1/unity-catalog/secrets/{full_name}?include_value=true` and the
   `effective_value` field.
5. The API reference puts a stricter gate on that GET than the how-to page: "metastore admin,
   the owner of the secret, or MANAGE" to read the object at all, then `READ_SECRET` for the
   value. This matches course-assistant's observation that the SDK read "needs MANAGE". The open
   design point is whether the app's service principal gets `MANAGE` or ownership, or whether a
   secret scope stays the app's path.
6. The Node SDK has no `secretsUc` client (0.18.0 checked); the call goes through
   `WorkspaceClient.apiClient.request(...)` or `fetch` with the SDK's OAuth headers.
7. In a serverless job the documented read is `dbutils.secrets.get(catalog=, schema=, key=)`,
   environment version 4 or above; environment 6 ships `databricks-sdk` 0.122.0, which predates
   `include_value` (added in 0.126.0 on 2026-08-11), so an SDK read there needs a newer pin.
8. Model provider services (Unity Gateway) can reference a UC secret by name
   (`secret_reference.name = "secrets/{catalog}.{schema}.{secret}"`), and connections carry a
   `secrets` map of option name to UC secret full name; bundles have a `secret` (Unity Catalog)
   resource, but jobs and apps cannot bind a UC secret by name in YAML.
9. Audit: `system.access.audit`, `service_name = 'unityCatalog'`, `action_name LIKE '%Secret%'`;
   the audit-log reference page does not yet list the UC secret event names.
10. Locally: AppKit's dev server authenticates through the CLI profile
    (`DATABRICKS_CONFIG_PROFILE=<PROFILE> npm run dev`), so the same REST read works against the
    same secret with the developer's OAuth token; no secret value needs to be in `.env`.

## The course-assistant pattern

What `/Users/victorkuznetsov/Repos/course-assistant` does, and where:

| Step | File and line | What it does |
|---|---|---|
| Schema of their own | `docs/TECHNICAL-DESIGN.md` row "Secrets in their own schema" (line 458) | Every UC secret of the course lives in `course_ops.secrets`, a schema holding no table, each secret owned by the admins group. The monitoring principal gets `USE SCHEMA` on the schema and `READ SECRET` on each secret it reads. The probe of 2026-10-13 found `READ SECRET` "not applicable" to a schema on that metastore (privilege model 1.0), so the grant stays per secret |
| Written once by a setup script | `scripts/setup_cohort.py` `ensure_uc_secret` (lines 1498-1535) | `w.secrets_uc.get_secret(full_name=...)` for metadata only; when `NotFound`, `catalog.Secret(name, catalog_name, schema_name, value, comment)` and `w.secrets_uc.create_secret(secret=...)` from an environment variable; the value is never printed or asked back |
| Grant | `scripts/setup_cohort.py` `grant_read_secret` (lines 1580-1607) and `SecretPrivilege` (lines 311-318) | `w.grants.update(securable_type="secret", full_name=..., changes=[PermissionsChange(principal=<application id>, add=[SecretPrivilege.READ_SECRET])])`. A local enum is needed because `databricks.sdk.service.catalog.Privilege` lacks `READ_SECRET` (still true on `main` at 0.154.0, checked today). `grants.get(securable_type="secret", ...)` lists the principal but drops the privilege the SDK cannot name |
| Ownership | `scripts/setup_cohort.py` `ensure_secret_owner` (lines 1610-1637) and `secret_owner` (1565-1578) | `w.secrets_uc.update_secret(full_name, secret=Secret(owner=<group>, value=None), update_mask=FieldMask(["owner"]))`; the owner is read back from `list_secrets`, since `get_secret` returns `effective_owner` "unknown" |
| Read in the job | `src/course_assistant/adapters/github.py` `private_key_from_secrets` (lines 183-208) | `dbutils.secrets.get(catalog=location.catalog, schema=location.schema, key=location.key)`, `dbutils` imported by the caller from `databricks.sdk.runtime`; a failed read raises an error naming the secret and the exception type only, never a value |
| Why only dbutils | `docs/TECHNICAL-DESIGN.md` row "One read of the GitHub App key" (line 453) | "the SDK read fails on environment 6 and needs `MANAGE`"; the secret-scope read is the named fallback and was never needed |
| SQL GRANT | `docs/TECHNICAL-DESIGN.md` row "GitHub App credentials" (line 451) | "`READ_SECRET` is granted with `w.grants.update`, since SQL `GRANT ... ON SECRET` is refused on this workspace"; "the SDK read is not a fallback on environment 6, whose `databricks-sdk 0.122.0` lacks `include_value`" |

The repo pins `databricks-sdk==0.146.0` (`pyproject.toml` line 15).

## What the docs say now

### 1. API surface, privileges, SQL GRANT

**GA.** Platform release notes, August 2026
(https://docs.databricks.com/aws/en/release-notes/product/2026/august), entry dated August 3,
2026: "Secrets in Unity Catalog is now generally available."

**REST endpoints.** API reference, "Secret" group under Unity Catalog
(https://docs.databricks.com/api/workspace/secretsuc):
`POST /api/2.1/unity-catalog/secrets` (create), `GET /api/2.1/unity-catalog/secrets` (list),
`GET /api/2.1/unity-catalog/secrets/{full_name}` (get), `PATCH /api/2.1/unity-catalog/secrets/{full_name}`
(update, `update_mask` required), `DELETE /api/2.1/unity-catalog/secrets/{full_name}`.

Get (https://docs.databricks.com/api/workspace/secretsuc/getsecret): "Gets a secret by its
three-level (fully qualified) name." `include_value`: "Whether to include the secret value in the
response. Defaults to false. Requires the READ_SECRET privilege." The response carries
`effective_value`, "Only populated in responses when you have the READ_SECRET privilege and
include_value is set to true in the request"; `value` is input-only. Gate on the call itself:
"You must be a metastore admin, the owner of the secret, or have the MANAGE privilege on the
secret." The same three sentences appear in `databricks secrets-uc get-secret --help` (CLI
v1.20.0) and in the SDK docstring.

**Python SDK.** `databricks.sdk.service.catalog.SecretsUcAPI`, exposed as `w.secrets_uc`
(https://databricks-sdk-py.readthedocs.io/en/latest/workspace/catalog/secrets_uc.html):
`create_secret(secret: Secret) -> Secret`;
`get_secret(full_name: str, include_value: Optional[bool] = None) -> Secret`;
`list_secrets(catalog_name=, schema_name=, page_size=, page_token=) -> Iterator[Secret]`;
`update_secret(full_name: str, secret: Secret, update_mask: FieldMask) -> Secret` ("Updatable
fields are value, comment, owner, and expire_time. To rename a secret, delete it and create a new
one."); `delete_secret(full_name: str)`. `Secret` fields: `name`, `catalog_name`, `schema_name`,
`value`, `comment`, `create_time`, `created_by`, `effective_owner`, `effective_value`,
`expire_time`, `full_name`, `metastore_id`, `owner`, `update_time`, `updated_by`. Changelog
(https://raw.githubusercontent.com/databricks/databricks-sdk-py/main/CHANGELOG.md): v0.105.0
(2026-04-23) "Add w.secrets_uc workspace-level service"; v0.126.0 (2026-08-11) "Add include_value
field for databricks.sdk.service.catalog.GetSecretRequest". Current release: 0.154.0, 2026-10-19
(https://pypi.org/project/databricks-sdk/). On `main` today `Privilege` has no `*_SECRET` member
and `SecurableType` has no `SECRET`; `grants.update(securable_type: str, full_name: str, ...)`
takes a plain string, so `"secret"` works and the privilege still needs the string shim.

**Privileges.** Secrets in Unity Catalog, Azure
(https://learn.microsoft.com/en-us/azure/databricks/security/secrets/unity-catalog-secrets,
ms.date 2026-10-06): "`CREATE SECRET` Allows a user to create a secret in a schema. Granted at the
catalog or schema level." "`READ SECRET` Allows a user to retrieve a secret value." "`WRITE SECRET`
Allows a user to update a secret value." "`REFERENCE SECRET` Allows a user to reference a secret
without access to the value." "To create a secret in a schema, a user must have `USE CATALOG`
permission and either own the schema or have `CREATE SECRET` and `USE SCHEMA` on the schema."
"Grant `READ SECRET`, `WRITE SECRET`, or `REFERENCE SECRET` at the catalog, schema, or individual
secret level to control access. Privilege inheritance applies."

Privilege types reference
(https://docs.databricks.com/aws/en/data-governance/unity-catalog/manage-privileges/privileges,
last updated Oct 12, 2026): the Secret row lists "`ALL PRIVILEGES`, `APPLY TAG`, `MANAGE`,
`READ METADATA`, `READ SECRET`, `REFERENCE SECRET`, `WRITE SECRET`"; "`READ SECRET`: Allows a user
to retrieve a secret value from a notebook or job, using `dbutils` or the Unity Catalog REST API";
"`REFERENCE SECRET`: Allows a Unity Catalog object to reference a secret by name"; "referencing a
secret requires either `REFERENCE SECRET` or `READ SECRET`"; "creating or updating a connection
that references a secret requires `READ SECRET`"; "`BROWSE` does not apply to secrets."

Note the tension: the how-to page says "To read a secret value, you must have `READ SECRET` on the
secret or on a parent catalog or schema", while the API reference gates the GET on admin, owner
or `MANAGE` before `READ_SECRET` applies. course-assistant's design audit recorded the stricter
behaviour in practice ("the SDK read ... needs `MANAGE`"). `dbutils` is not subject to that gate
in their experience (the monitoring principal held `READ SECRET` only and the job read succeeded
on 2026-09-30).

**SQL GRANT.** The Azure how-to page documents it:
```sql
GRANT READ SECRET ON SECRET main.default.example_secret TO `user@example.com`;
GRANT CREATE SECRET, USE SCHEMA ON SCHEMA main.default TO `user@example.com`;
```
and the REST form: `PATCH /api/2.1/unity-catalog/permissions/secret/{catalog.schema.secret}` with
`{"changes":[{"principal":"...","add":["READ_SECRET","REFERENCE_SECRET","WRITE_SECRET"]}]}`.
The GRANT language reference (https://docs.databricks.com/aws/en/sql/language-manual/security-grant,
Sep 11, 2026) does not list `SECRET` among securable objects, and course-assistant's probe of
2026-09-29 had SQL GRANT refused. Treat SQL GRANT as "documented, unverified on our workspace";
the grants API is the proven path.

**Limitations worth knowing** (Azure how-to page): "You cannot retrieve Unity Catalog secrets
directly from SQL warehouses." "`dbutils` retrieval is supported on Databricks Runtime-backed
notebooks and jobs. Non-Databricks Runtime contexts, such as remote development or compiled JAR
run modes, are not supported." "The Unity Catalog secrets API is accessible only with the
`unity-catalog` OAuth API scope. Use the `secrets` API scope only for workspace-level Azure
Databricks secrets." "Up to 100 secrets per schema and 1,000 per metastore." "Information schema
tables for secrets are not yet available."

### 2. Reading from a Databricks App (Node)

**No UC secret resource type.** Apps resources page
(https://docs.databricks.com/aws/en/dev-tools/databricks-apps/resources, Oct 2, 2026) lists the
resource types; `Secret` (key `secret`, "Can read, Can write, Can manage") is described as "Secure
storage for sensitive values like API keys and tokens" with no three-level name anywhere. Apps API
(https://docs.databricks.com/api/workspace/apps/create): the `secret` resource has `scope`
("Scope of the secret to grant permission on"), `key` ("Key of the secret to grant permission
on") and `permission` (`READ`, `WRITE`, `MANAGE`); `uc_securable.securable_type` allows only
`VOLUME`, `TABLE`, `FUNCTION`, `CONNECTION`, `MODEL_SERVICE`. Environment variables page
(https://docs.databricks.com/aws/en/dev-tools/databricks-apps/environment-variables, Oct 9, 2026):
for `Secret`, `valueFrom` resolves to the "Decrypted secret value", and "secrets are retrieved
from Databricks at runtime". So the legacy scope-backed resource is still the only resource-bound
option, and it is the only way to land a secret in an app environment variable.

**The app's own credentials.** Apps auth page
(https://docs.databricks.com/aws/en/dev-tools/databricks-apps/auth, Oct 9, 2026): "Databricks
sets the environment variables automatically in the app runtime"; `DATABRICKS_CLIENT_SECRET` is
the "Service principal OAuth client secret"; the SDKs "automatically detect credentials in the
environment". The user-authorization scope list on that page has no `unity-catalog` scope
(`catalog.*` scopes cover catalogs, connections, schemas and tables only), so the read must run
as the service principal, not on behalf of the user.

**Exact REST call from Node.** `@databricks/sdk-experimental` 0.18.0 (latest on npm; 0.17.0 is
installed here) has no `secretsUc` service (checked the tarball: no `unity-catalog/secrets` path),
so the call is a raw request through the SDK's authenticated client:

```ts
import { WorkspaceClient } from "@databricks/sdk-experimental";

// In the app: DATABRICKS_HOST, DATABRICKS_CLIENT_ID and DATABRICKS_CLIENT_SECRET are injected,
// auth type resolves to oauth-m2m. Locally: DATABRICKS_CONFIG_PROFILE selects the CLI profile.
const w = new WorkspaceClient({});

export async function readUcSecret(fullName: string): Promise<string> {
  const response = (await w.apiClient.request({
    path: `/api/2.1/unity-catalog/secrets/${encodeURIComponent(fullName)}`,
    method: "GET",
    query: { include_value: "true" },
    headers: new Headers(),
    raw: false,
  })) as { effective_value?: string };
  if (!response.effective_value) {
    throw new Error(`Unity Catalog secret ${fullName} returned no value`);
  }
  return response.effective_value;
}
```

(`ApiClient.request(options: { path; method; query?; headers; responseHeaders?; raw; payload? })`
is the signature in `dist/api-client.d.ts`.) On the wire that is:

```
GET {DATABRICKS_HOST}/api/2.1/unity-catalog/secrets/{catalog}.{schema}.{name}?include_value=true
Authorization: Bearer <OAuth access token of the app service principal>
```

Privileges the app service principal needs, per the API reference: `USE CATALOG`, `USE SCHEMA`,
`READ SECRET` on the secret, and, as documented, one of owner, metastore admin or `MANAGE` on the
secret. Whether `READ SECRET` alone suffices is the first probe to run (see Open questions).
The value is not redacted on this path: "Secret values retrieved with the Unity Catalog REST API
are not subject to secret redaction, though access is still recorded in audit logs."

### 3. Reading from a serverless job

Azure how-to page: "Azure Databricks recommends `dbutils` to read secrets, because it applies
secret redaction. This option requires Databricks Runtime 17.3 LTS or above, or serverless
environment version 4 or above."

```python
my_secret = dbutils.secrets.get(catalog="main", schema="default", key="example_secret")
all_secrets = dbutils.secrets.list(catalog="main", schema="default")
```

(The generic dbutils reference page,
https://docs.databricks.com/aws/en/dev-tools/databricks-utils, Oct 8, 2026, still shows only
`get(scope, key)`; the UC form is documented on the secrets page.)

Serverless environment versions
(https://docs.databricks.com/aws/en/release-notes/serverless/environment-version/, Oct 12, 2026):
6 (Sept 3, 2026), 5 (Feb 25, 2026), 4 (Aug 13, 2025), 3, 2, 1, all in support. Environment 6
(https://docs.databricks.com/aws/en/release-notes/serverless/environment-version/six) ships
`databricks-sdk` 0.122.0 and "The Py4J gateway is turned off in environment version 6."
`include_value` arrived in 0.126.0, so an SDK read on environment 6 works only with
`databricks-sdk>=0.126.0` pinned in the job environment, and it is still subject to the
owner/MANAGE gate of the GET. The documented, redacted read is `dbutils`; that is what
course-assistant kept.

### 4. Referencing a UC secret by name

- **Model provider services (Unity Gateway).**
  https://docs.databricks.com/aws/en/ai-gateway/model-provider-services (Oct 8, 2026): "Databricks
  does not return credentials on read"; for a provider key "you can back it with a customer-owned
  Unity Catalog secret". SDK `main`, `ModelProviderServiceConfigProviderSecret.secret_reference`:
  "Reference to a customer-owned UC Secret that carries this secret value. The value is read at
  invoke time under the model provider service owner's access and is never copied onto the model
  provider service, so rotating the UC Secret takes effect with no change to the model provider
  service. On Create, supply `secret_reference.name` as `secrets/{catalog}.{schema}.{secret}`."
  Anthropic is a listed provider ("such as OpenAI, Anthropic, or Amazon Bedrock"). The external
  models page (https://docs.databricks.com/aws/en/generative-ai/external-models/, Sep 23, 2026)
  still shows only `{{secrets/scope/key}}` for the legacy endpoint path.
- **Connections (Lakeflow Connect, federation).** SDK `main`, `ConnectionInfo.secrets`: "A map of
  option names to UC Secret references. Keys are connection option names (same as in
  OptionsKVPairs) and values are UC Secret fully qualified names." Privileges page: "creating or
  updating a connection that references a secret requires `READ SECRET`." The CREATE CONNECTION
  SQL page (Oct 9, 2026) still says to "provide the value using the secret function" (scope-based)
  and that Lakeflow Connect connections are created "using the Connections REST API".
- **Model serving environment variables.**
  https://docs.databricks.com/aws/en/machine-learning/model-serving/store-env-variable-model-serving
  (Sep 11, 2026): "The secrets based environment variable must be provided using the following
  syntax: `{{secrets/scope/key}}`." No UC form.
- **Bundle YAML.** https://docs.databricks.com/aws/en/dev-tools/bundles/resources (Oct 10, 2026)
  has a `secret` (Unity Catalog) resource ("requires the direct deployment engine") with
  `catalog_name`, `schema_name`, `name`, `value` ("must be between 1 and 61440 characters"),
  `comment`, `expire_time`, `grants`, `owner`; the example passes the value as
  `${var.my_secret_value}` at deploy time. A bundle `app.resources.secret` is scope-based, and no
  job task field references a UC secret by name. Putting the value through a bundle variable is
  possible but makes the deployer the writer; the course-assistant choice (setup script, SDK) keeps
  the write out of the deploy.

### 5. Azure Key Vault

**UC secrets backed by Key Vault.** External secrets
(https://learn.microsoft.com/en-us/azure/databricks/security/secrets/external-secrets, ms.date
2026-09-11) and configure
(https://learn.microsoft.com/en-us/azure/databricks/security/secrets/configure-external-secrets,
ms.date 2026-10-06), both: "This feature is in Beta." "You configure the secret backend per
schema." "A schema cannot mix both." "Azure Databricks does not store the secret value in Unity
Catalog. Each retrieval reads the current value directly from the external secret manager."
"Because external secrets are read-only, Unity Catalog rejects `CREATE SECRET`, `WRITE SECRET`,
and delete operations." Setup: a service credential (managed identity or service principal) with
"the Key Vault Secrets User role, or an equivalent access policy with get and list", a connection
of type `AZURE_KEY_VAULT` (`options.vault_name`, `options.credential`), then the schema's "external
secrets manager setting" is enabled in Catalog Explorer. "The external secrets Beta must be
enabled for your workspace."

**Key Vault-backed secret scopes** (https://learn.microsoft.com/en-us/azure/databricks/security/secrets/,
ms.date 2026-09-11): "Azure Key Vault-backed secret scope is a read-only interface to the Key
Vault." "Azure Key Vault-backed secret scopes only support the Vault access policy permission
model. Azure role-based access control (RBAC) is not supported." "Secret ACLs are at the scope
level. If you use Azure Key Vault-backed scopes, users that are granted access to the scope have
access to all secrets in the Azure Key Vault." Comparison: the UC path works with RBAC on the
vault, authenticates through a UC service credential rather than the AzureDatabricks first-party
app, grants per secret, and audits in `system.access.audit`; it is Beta and per schema, where the
scope is GA and per workspace. Neither lets the app bind the value as an environment variable
except the scope.

### 6. Rotation and audit

Rotation: "To rotate a secret, periodically update its value in the UI or with the Unity Catalog
REST API" (`PATCH .../secrets/{full_name}?update_mask=value`, needs `WRITE SECRET`); `expire_time`
is "Informational only and does not trigger any automatic actions" (bundle reference); Catalog
Explorer "shows a warning" on an expired secret. A model provider service referencing the secret
picks the new value up at invoke time (SDK docstring above); an app that reads at start-up must
re-read or restart.

Audit, Azure how-to page: "The `system.access.audit` system table records events related to Unity
Catalog secrets", with the documented query
`service_name = "unityCatalog" AND action_name LIKE "%Secret%"`. The audit log reference
(https://docs.databricks.com/aws/en/admin/account-settings/audit-logs, Oct 13, 2026) lists only
the scope events under service `secrets` (`getSecret`, `putSecret`, `deleteSecret`,
`listSecrets`) and no secret events under `unityCatalog` yet. For Key Vault-backed secrets "cloud
side audit logs attribute access to that identity [the service credential], while Unity Catalog
audit logs still record the Azure Databricks user."

### 7. Local development parity

AppKit configuration doc (`npx @databricks/appkit docs ./docs/configuration.md`, "Local
development authentication"): "Option 1: Databricks CLI authentication (recommended)":
`databricks auth login --host [host] --profile [profile-name]`, then
`DATABRICKS_CONFIG_PROFILE=my-profile npm run dev`; Option 3 is "`.env` file (auto-loaded by
AppKit)" with `DATABRICKS_HOST` and `DATABRICKS_TOKEN`, "add to `.gitignore`!". The Node SDK's
`Config` reads `DATABRICKS_CONFIG_PROFILE` and has a `databricks-cli` auth type, so the same
`readUcSecret` call runs locally with the developer's OAuth token and no value on disk; the
developer needs the same grants as the app (or ownership). `databricks apps run-local` exists in
CLI v1.20.0 and takes `--profile` and `--env`, for the deployed-shape run. The UC limitation
"Non-Databricks Runtime contexts, such as remote development ... are not supported" applies to
`dbutils`, not to the REST read, so the job's Python read has no local twin other than the SDK
read or an environment variable.

## Recommended design for this repo

**Secrets.** Two, both Databricks-managed UC secrets (no Key Vault while that path is Beta):

| Secret | Holds | Written by | Read by |
|---|---|---|---|
| `<catalog>.secrets.graph_client_secret` | The Entra app's client secret for Microsoft Graph `sendMail` | Victor, once, with the SDK from an environment variable in a setup script (the course-assistant `ensure_uc_secret` shape), never through a bundle variable | The app service principal (REST, at request time) and, if the job sends mail, the job's run-as principal (`dbutils`) |
| `<catalog>.secrets.anthropic_api_key` | The Anthropic key for dev-like runs | Same | Preferably nobody directly: a model provider service references it by `secrets/<catalog>.secrets.anthropic_api_key` and the app gets `EXECUTE` on the service; the app reads it directly only if the provider-service route is not available on the workspace |

**Schema.** `<catalog>.secrets`, a schema with no table, created by the setup script, owned by
the admins group; grant `USE SCHEMA` to each reader and nothing broader. Grant per secret, not on
the schema (course-assistant's probe found `READ SECRET` not applicable to a schema under
privilege model 1.0 on their metastore; re-test on ours, since the docs say schema-level grants
are allowed).

**Writer.** A Python setup script with `databricks-sdk>=0.154.0`: `w.secrets_uc.create_secret`,
`w.grants.update(securable_type="secret", ..., add=["READ_SECRET"])` (string shim until
`Privilege` gains the member), `w.secrets_uc.update_secret(..., update_mask=FieldMask(["owner"]))`.
Rotation is `update_secret` with `update_mask=FieldMask(["value"])`.

**Reader, app (Node).** The `readUcSecret` function above, called lazily and cached in memory for
the process lifetime, with the full name in an `app.yaml` `env` `value` (names are not secret),
not the value. Grants to the app service principal: `USE CATALOG`, `USE SCHEMA`, `READ SECRET` on
`graph_client_secret`, plus `MANAGE` on that one secret if the probe shows the GET is gated as the
API reference says. Fallback, if the gate cannot be satisfied acceptably: a scope-backed `secret`
app resource for this one value, read from the environment variable `valueFrom` fills.

**Reader, job (serverless, environment 4 or above).**
`dbutils.secrets.get(catalog="<catalog>", schema="secrets", key="graph_client_secret")`, the
course-assistant function shape (error names the secret and the exception type only). No SDK read
in the job.

**Local.** `DATABRICKS_CONFIG_PROFILE=<PROFILE> npm run dev`; the same REST read with Victor's
OAuth token; `.env` holds no secret value (the pre-commit baseline forbids it anyway). The current
`ANTHROPIC_API_KEY` in `.env` (ACTIVE-CONTEXT) goes away once the key sits behind a model provider
service or a UC secret.

## Open questions for Victor

1. **Does `READ SECRET` alone let the app's service principal call the GET?** The how-to page says
   yes, the API reference says owner, admin or `MANAGE` first. One probe with a throwaway secret
   and a test service principal settles it and decides whether the app principal gets `MANAGE` on
   the secret, becomes its owner, or falls back to a scope-backed app resource.

    Open action: OA-031 (UC secret read probe).

2. **Model provider service for the Anthropic key?** Unity Gateway model provider services take
   the key by UC secret reference and never hand it to the app; that removes the app's need to read
   the key at all. Is the Unity AI Gateway preview enabled on the target workspace, and does the
   demo want the model call governed there rather than from the app's own Anthropic client?

    Victor, 2026-10-19: no; the app reads the key from the Unity Catalog secret `book_desk_<bank>.secrets.anthropic_api_key` and calls the Anthropic API; the AI Gateway is a later switch.

3. **Who sends mail: the app or a job?** If only the app calls Graph, the job never needs
   `graph_client_secret` and the serverless-read question is moot for this repo.

    Open action: OA-032 (who sends the mail).

4. **SQL GRANT on a secret.** Documented now; refused on course-assistant's workspace on
   2026-09-29. Worth one `GRANT READ SECRET ON SECRET ...` on ours, if only to know whether the
   setup script can drop the grants-API shim.

    Open action: OA-031 (UC secret read probe).

5. **Schema-level `READ SECRET`.** The docs allow it; course-assistant's metastore refused it.
   Per-secret grants are the safe default; a schema grant would simplify adding a third secret.

    Open action: OA-031 (UC secret read probe).

6. **OAuth scope of the app's M2M token.** The UC secrets API needs the `unity-catalog` scope; the
   apps auth page does not say what scopes the injected service-principal token carries. The probe
   in question 1 answers this too.

    Open action: OA-031 (UC secret read probe).

7. **Key Vault.** The client-side story ("the client's admin creates the secret, optionally backed
   by Key Vault") now has a UC path, but it is Beta, per schema, read-only and needs a service
   credential with Key Vault Secrets User. Keep Databricks-managed for the demo?

    Victor, 2026-10-19: Databricks-managed; the key is the Unity Catalog secret `book_desk_<bank>.secrets.anthropic_api_key` in each catalog's own `secrets` schema, no Key Vault.

## Sources

- https://docs.databricks.com/aws/en/release-notes/product/2026/august (GA entry, August 3, 2026)
- https://learn.microsoft.com/en-us/azure/databricks/security/secrets/unity-catalog-secrets (ms.date 2026-10-06)
- https://docs.databricks.com/aws/en/security/secrets/unity-catalog-secrets
- https://docs.databricks.com/aws/en/data-governance/unity-catalog/manage-privileges/privileges (Oct 12, 2026)
- https://docs.databricks.com/aws/en/sql/language-manual/security-grant (Sep 11, 2026)
- https://docs.databricks.com/api/workspace/secretsuc and https://docs.databricks.com/api/workspace/secretsuc/getsecret
- https://databricks-sdk-py.readthedocs.io/en/latest/workspace/catalog/secrets_uc.html
- https://raw.githubusercontent.com/databricks/databricks-sdk-py/main/CHANGELOG.md (0.105.0, 0.126.0, 0.154.0)
- https://raw.githubusercontent.com/databricks/databricks-sdk-py/main/databricks/sdk/service/catalog.py (Privilege, SecurableType, SecretsUcAPI, ModelProviderServiceConfigProviderSecret, ConnectionInfo.secrets)
- https://pypi.org/project/databricks-sdk/ (0.154.0, 2026-10-19)
- https://docs.databricks.com/aws/en/dev-tools/databricks-apps/resources (Oct 2, 2026)
- https://docs.databricks.com/aws/en/dev-tools/databricks-apps/environment-variables (Oct 9, 2026)
- https://docs.databricks.com/aws/en/dev-tools/databricks-apps/auth (Oct 9, 2026)
- https://docs.databricks.com/api/workspace/apps/create (resources: secret, uc_securable)
- https://registry.npmjs.org/@databricks/sdk-experimental/-/sdk-experimental-0.18.0.tgz (no secretsUc service; ApiClient.request signature)
- https://docs.databricks.com/aws/en/release-notes/serverless/environment-version/ and .../environment-version/six (Oct 12 and Sep 15, 2026)
- https://docs.databricks.com/aws/en/dev-tools/databricks-utils (Oct 8, 2026)
- https://docs.databricks.com/aws/en/ai-gateway/model-provider-services (Oct 8, 2026)
- https://docs.databricks.com/aws/en/generative-ai/external-models/ (Sep 23, 2026)
- https://docs.databricks.com/aws/en/machine-learning/model-serving/store-env-variable-model-serving (Sep 11, 2026)
- https://docs.databricks.com/aws/en/sql/language-manual/sql-ref-syntax-ddl-create-connection (Oct 9, 2026)
- https://docs.databricks.com/aws/en/dev-tools/bundles/resources (Oct 10, 2026)
- https://learn.microsoft.com/en-us/azure/databricks/security/secrets/external-secrets (ms.date 2026-09-11)
- https://learn.microsoft.com/en-us/azure/databricks/security/secrets/configure-external-secrets (ms.date 2026-10-06)
- https://learn.microsoft.com/en-us/azure/databricks/security/secrets/ (ms.date 2026-09-11)
- https://docs.databricks.com/aws/en/admin/account-settings/audit-logs (Oct 13, 2026)
- `npx @databricks/appkit docs ./docs/configuration.md` and `./docs/development/local-development.md`
- `databricks secrets-uc get-secret --help`, `databricks apps run-local --help` (CLI v1.20.0, local help only)
- Databricks plugin 0.2.20 skills: `databricks-apps/references/platform-guide.md` (secret scope resource, SP auth), `databricks-python-sdk/SKILL.md` (scope-based dbutils only); none of the skills mentions Unity Catalog secrets
- /Users/victorkuznetsov/Repos/course-assistant: `src/course_assistant/adapters/github.py`, `scripts/setup_cohort.py`, `docs/TECHNICAL-DESIGN.md`
