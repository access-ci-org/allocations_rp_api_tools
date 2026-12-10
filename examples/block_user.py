"""Block or unblock a person across your whole site: python block_user.py PERSON_ID normal|blocked [REASON]"""

import sys

from allocations_rp_api_sdk import NOT_GIVEN, Client, new_idempotency_key

person_id, state = int(sys.argv[1]), sys.argv[2]
reason = sys.argv[3] if len(sys.argv) > 3 else NOT_GIVEN

with Client() as rp:
    user = rp.users.get(person_id)
    saved = rp.users.update(
        person_id, rp_state=state, reason=reason, expected_revision=user, idempotency_key=new_idempotency_key()
    )
    print(f"person {saved.person_id} is now {saved.rp_state}")
