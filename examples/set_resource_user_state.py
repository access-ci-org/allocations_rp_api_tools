"""Set one person's state on a resource: python set_resource_user_state.py PERSON_ID RESOURCE_ID STATE [COMMENT]

STATE is a resource user state such as enabled. An existing state is replaced.
"""

import sys

from allocations_rp_api_sdk import NOT_GIVEN, Client, new_idempotency_key

person_id, resource_id, state = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
comment = sys.argv[4] if len(sys.argv) > 4 else NOT_GIVEN

with Client() as rp:
    existing = next(rp.resource_user_states.iter(person_id=person_id, resource_id=resource_id), None)
    saved = rp.resource_user_states.set(
        person_id=person_id,
        resource_id=resource_id,
        resource_user_state=state,
        comment=comment,
        expected_revision=None if existing is None else rp.resource_user_states.get(existing.resource_user_state_id),
        idempotency_key=new_idempotency_key(),
    )
    print(f"person {person_id} is {saved.resource_user_state} on resource {resource_id}")
