# sf_test.py — Salesforce SOQL Test Harness

CLI for testing SOQL queries against the **syssfdev** sandbox before
wiring them into the OpEx Calculator's `sf_opex_client.py`.

## One-time setup

```bash
# 1. Install deps
pip install -r requirements-sf-test.txt

# 2. Create your .env (gitignored)
cp .env.example .env
# Edit .env in your editor — fill in SF_USERNAME, SF_PASSWORD, SF_SECURITY_TOKEN

# 3. If you don't have a security token yet, get one from the sandbox:
#    https://sysmexprod--syssfdev.sandbox.my.salesforce.com
#      -> gear icon -> Settings
#      -> My Personal Information -> Reset My Security Token
#    The token will arrive by email within a minute.
```

## First session — verify everything works

```bash
# Confirm auth works and you're hitting the right org/sandbox
python sf_test.py whoami

# Find a Proposal to test against (visit the Proposals tab in the sandbox
# and copy any Id from there, OR list them programmatically)
python sf_test.py list-proposals --limit 10

# Find the ProductConfiguration(s) attached to that Proposal.
# (One Proposal can have multiple configs — usually you want the most recent.)
python sf_test.py list-configs --proposal-id <ProposalId>

# THE FIRST QUERY: run the same lookup the LaunchPrototype API will run
python sf_test.py config <ConfigId> --lines
```

## What "the first query" means

The `LaunchPrototype` Visualforce page passes three things to the API:

| Field        | Source in the page          | Salesforce meaning                                    |
|--------------|-----------------------------|-------------------------------------------------------|
| `parentId`   | `{!$CurrentPage.parameters.id}` | `Apttus_Config2__ProductConfiguration__c.Id`     |
| `sessionId`  | `{!GETSESSIONID()}`         | Auth token for the calling user                       |
| `instanceUrl`| `window.location.hostname`  | SF instance, e.g. `sysmexprod--syssfdev.sandbox...`   |

So the API receives a `configId` and must, as **step 1**, validate that the
configuration exists and pull its top-level metadata. That's what the
`config <id>` subcommand does:

```sql
SELECT
    Id,
    Name,
    Apttus_Config2__BusinessObjectId__c,        -- the Proposal this config belongs to
    Apttus_Config2__BusinessObjectRefId__c,
    Apttus_Config2__Status__c,                   -- "Saved" / "Finalized"
    Apttus_Config2__EffectiveDate__c,
    Apttus_Config2__VersionNumber__c,
    CreatedDate,  LastModifiedDate,
    CreatedBy.Name,  LastModifiedBy.Name
FROM Apttus_Config2__ProductConfiguration__c
WHERE Id = :configId
```

This is the bare minimum a server-side handler needs to:

- Confirm the configId is valid and the calling user has read access.
- Recover the parent Proposal Id (`BusinessObjectId__c`) — useful for
  audit logging and for the response message.
- Confirm the config is in a status that makes OpEx meaningful (you don't
  want to recalculate against a Voided or in-progress config).

With `--lines`, the tool also runs the next-step query that any real
implementation will need: pulling all `Apttus_Config2__LineItem__c` rows
where `Apttus_Config2__ConfigurationId__c = :configId`.

## Subcommands

```
whoami             Verify auth, show user/org info
list-proposals     List recent Apttus_Proposal__Proposal__c records
list-configs       List ProductConfigurations (optionally for one Proposal)
config <id>        Fetch one ProductConfiguration by Id  [the first query]
                     --lines    Also fetch Line Items
describe <object>  Show all fields on an object  [find PAV field names]
                     --filter S  Only show fields containing S in name/label
soql "<query>"     Run an arbitrary SOQL query
```

## How to find the real PAV field names

The TODO-marked field names in `app/api/sf_mapping.py` are educated
guesses. Use `describe` to confirm them against the real schema:

```bash
# All fields on the PAV object
python sf_test.py describe Apttus_Config2__ProductAttributeValue__c

# Just the workload-related ones
python sf_test.py describe Apttus_Config2__ProductAttributeValue__c --filter workload
python sf_test.py describe Apttus_Config2__ProductAttributeValue__c --filter daily
python sf_test.py describe Apttus_Config2__ProductAttributeValue__c --filter repeat
```

Each match shows API name + type + label. Copy the API names into the
`PAV_XN` and `PAV_COAG` dicts in `app/api/sf_mapping.py`.

## Troubleshooting

**`SalesforceAuthenticationFailed: invalid_grant: authentication failure`**

Most common causes:
1. Username missing the sandbox suffix (`...@sysmex.com.syssfdev`)
2. Stale security token — reset and use the new one from the email
3. Profile lacks "API Enabled"
4. Login IP Ranges on the profile are blocking your current IP — either
   relax them on a dev profile, or use the security token (which lets
   you bypass IP ranges)

**`INVALID_FIELD: No such column 'X' on entity 'Y'`**

The Apttus namespace differs between orgs. Use `describe` to find the
right field name and update the query.

**`MALFORMED_QUERY` near a relationship traversal**

Custom-object relationship names use `__r` (not `__c`). E.g.
`Apttus_Config2__ProductId__r.ProductCode`, not
`Apttus_Config2__ProductId__c.ProductCode`.

## Security

- `.env` is gitignored — verify with `git status` before every commit
- The security token bypasses IP restrictions but is account-specific
- Rotate the token any time you suspect it's been exposed
- Use a dev / read-only profile for this tool when possible
