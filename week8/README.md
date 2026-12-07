# Week 8 Assignment — YANG and Intent Validation

## 1. Overview

This assignment extends the Week 7 synchronisation script by using YANG to validate the network configuration before making any API requests.

My assigned IPv4 address block is 10.62.0.0/16.

## 2. Main Files

| File | Purpose |
|---|---|
| intent.yaml | Desired VLAN and ACL configuration |
| wic2005-intent.yang | Final YANG model |
| old/wic2005-intent.yang | Original YANG model before revision |
| validate.py | Converts YAML to JSON and validates using yanglint |
| sync.py | Validates, plans, applies and verifies network changes |
| labapi.py | Lab API from Week 7 |
| run_tests.sh | Test runner |
| tests/ | Valid and invalid intent files |
| evidence/ | Results of the experiments |

## 3. Validation Rules

The following rules are defined in my YANG model:

- Student ID last four digits must be 4962.
- VLAN IDs must be unique and between 2 and 4094.
- At least six VLANs are required.
- VLAN names must contain 1 to 32 characters.
- VLAN names can only contain letters, numbers, underscores and hyphens.
- At least four ACL entries are required.
- Each ACL entry must have a unique, non-empty description.
- Source and destination addresses must be IPv4 prefixes within 10.62.0.0/16.
- ACL actions must be permit or deny.
- Protocols must be tcp, udp, icmp or any.
- The default protocol is any.
- Port numbers must be between 1 and 65535.
- Ports are only allowed for TCP or UDP.
- At least one permit entry, one deny entry and one entry with a port are required.

## 4. How to Run

Run the following commands inside the yanglab container.

Install the required Python packages:

    python3 -m pip install pyyaml requests

Set the YANG module search path:

    export M=/usr/local/share/yang/modules

Check the YANG model:

    pyang --strict -p "$M/ietf" wic2005-intent.yang

Display the YANG tree:

    pyang -p "$M/ietf" -f tree wic2005-intent.yang

Validate the intent:

    python3 validate.py intent.yaml

Convert the intent to JSON and validate it:

    python3 validate.py intent.yaml --emit-json intent.json

Run the validation tests:

    sh run_tests.sh

Check revision compatibility:

    pyang -p "$M/ietf" -P "$M/ietf" --check-update-from old/wic2005-intent.yang wic2005-intent.yang

With the lab API running and the credentials set as environment variables, run the dry-run:

    python3 sync.py intent.yaml --dry-run

To apply the configuration:

    python3 sync.py intent.yaml

## 5. Validation Gate

In validate.py, I completed the to_json() function to convert the YAML structure into the JSON structure required by the YANG model.

Invalid values and duplicate entries are not removed or corrected during the conversion. They are passed to yanglint for validation.

In sync.py, I replaced the previous Python validation checks with validate.validate(). The intent is now validated before creating the API client, logging in or generating a change plan.

I tested an invalid VLAN ID of 4095 with and without API credentials. Both returned a validation error with exit code 1. The API audit also showed zero writes.

For the valid intent, the dry-run passed validation and showed nine planned changes without making any writes.

## 6. Test Results

I created 20 test files, including one valid intent and 19 invalid intents.

All tests behaved as expected. I also ran the tests again after updating the YANG model to make sure the previous validation rules still worked.

| Test | Result |
|---|---|
| Valid intent | Accepted |
| 19 invalid intents | Rejected |
| Invalid intent without credentials | Rejected before login |
| Compatible revision | Exit code 0 |
| Breaking revision | Exit code 1 |
| Final schema check | Passed |
| Final dry-run | 9 planned changes |

The actual test results are saved in:

- evidence/tests.txt
- evidence/gate.txt
- evidence/update.txt
- evidence/host-bits.txt

## 7. Model Revision

I kept the original YANG model in old/wic2005-intent.yang.

For the second revision, I added an optional boolean leaf called log to the ACL list, with a default value of false.

The compatibility check passed with exit code 0.

To test a breaking change, I created a temporary revision and changed the VLAN ID range from 2..4094 to 2..100. Pyang reported that the range had been illegally restricted and returned exit code 1.

I kept the compatible revision as my final model. The log leaf is only added to the model. Actual ACL logging is not implemented in the current lab API.

## 8. G5 — Discussion Questions

### Q1. Which rules could you not express in YANG, or only awkwardly? Where should they live instead, and why there?

One rule that is difficult to express in my YANG model is checking whether the host bits of an IPv4 prefix are zero.

I tested 10.62.40.5/24 using my YANG model and the lab API. The YANG model accepted it, but the API rejected it with HTTP 422. The API audit showed zero writes.

This is because my YANG model checks the IPv4 prefix format and whether the address is within my assigned block. However, it does not check whether it is the correct network address. In this case, the correct network address should be 10.62.40.0/24.

I think this rule should be checked on the server side because Python's ipaddress library can handle this more easily and accurately using strict=True. Checking this in YANG would require more complicated rules for different prefix lengths.

### Q2. How would one model, shared by the whole class, express "addresses from the owner's block"?

Currently, my model only accepts addresses within 10.62.0.0/16 because I hardcoded my own address block in the pattern.

Instead of hardcoding the address block, we can define an owner and an assigned address block for each student. We can use leafref to refer to the owner and must to check whether the source and destination addresses match the owner's assigned network number and have a prefix length of at least 16.

For more complicated subnet calculations, the checking can be done on the server side. The server also needs to check whether the authenticated user is allowed to use that address block.

In this way, everyone can use the same YANG model even though they have different assigned address blocks.

### Q3. In Week 7's lab API, which data would be config false if it had a YANG model? Name three things.

Three examples are:

- Device model (model)
- Device operating system version (os_version)
- Number of writes recorded in the API audit (writes)

These values are provided by the system rather than configured directly by the user. We can read these values, but we cannot directly change them as part of the desired network configuration.

Therefore, they would be marked as config false in YANG.

### Q4. Week 7's API answered a bad VLAN with a 422. If the API validated against your model, what would that answer tell the client that it can't now?

In Week 7, when I submitted an invalid VLAN ID, the API returned HTTP 422 with an error message.

In Week 8, when I tested VLAN ID 4095, YANG validation showed that the value was outside the allowed range. It also showed the exact path of the invalid data:

    /wic2005-intent:intent/vlan/id

If the API uses YANG validation and returns structured error information, such as an error-path and error-tag, the client can identify which field caused the error and understand why the value was rejected.

This makes it easier for the client to identify and correct the problem instead of only receiving a status code and a text error message.

### Q5. Which change in G4 would break your sync.py, or someone else's client, and why didn't yours?

The breaking change I tested was changing the VLAN ID range from 2..4094 to 2..100.

For example, if another client uses VLAN ID 200, it would be valid in the original model but invalid in the new model. The sync.py would stop during YANG validation before making any API requests.

My current intent only uses VLAN IDs from 10 to 60, so this particular change would not affect my current intent.

For my final revision, I only added an optional boolean leaf called log with a default value of false. Since it is optional, the existing intent does not need to be changed.

I tested the original intent and all 20 test files again after adding the new leaf. All tests behaved as expected, and the dry-run also worked.

### Q6. Your network later gains a measured value for each entry, such as the round-trip time to a server. Is it configuration or state? How is that marked in YANG, and which NMDA datastore would you read it from?

A measured round-trip time is operational state because it is measured from the actual network, not a value configured by the user.

The value may change depending on the network conditions.

In YANG, it can be defined as:

    leaf round-trip-time {
      config false;
      type uint32;
      units "milliseconds";
    }

Since it is marked as config false, the client can read the value but cannot directly configure it.

Under NMDA, this value should be read from the operational datastore (<operational>) because it represents the actual state of the network.

## 9. AI Usage Declaration

AI usage level: Level 3 — Open.

I used ChatGPT to help me understand YANG, design the model, complete validate.py, modify sync.py, prepare test cases, troubleshoot errors and write the README.

I ran the commands in my own Docker environment and checked the results of the validation tests, compatibility checks, API responses and audit logs.

The evidence files contain the actual results from my lab environment.
