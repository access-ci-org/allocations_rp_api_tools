"""Send your whole list of user states for one resource: python sync_resource_user_states.py RESOURCE_ID STATES.json [--apply]

STATES.json is a list like [{"person_id": 7, "resource_user_state": "allowed"}].
It runs as a dry run first and shows the counts. It applies only with --apply.
"""

import json
import sys

from allocations_rp_api_sdk import Client, new_idempotency_key

resource_id = int(sys.argv[1])
with open(sys.argv[2]) as handle:
    items = json.load(handle)

with Client() as rp:
    plan = rp.resource_user_states.sync(items=items, resource_id=resource_id, dry_run=True)
    print("dry run:", plan.counts)
    if "--apply" in sys.argv and not plan.counts.errors:
        done = rp.resource_user_states.sync(items=items, resource_id=resource_id, idempotency_key=new_idempotency_key())
        print("applied:", done.counts)
