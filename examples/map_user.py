"""Record your own ID for a person: python map_user.py PERSON_ID RP_PERSON_ID"""

import sys

from allocations_rp_api_sdk import Client, new_idempotency_key

person_id, rp_person_id = int(sys.argv[1]), sys.argv[2]

with Client() as rp:
    mapping = rp.users.maps.create(person_id, rp_person_id=rp_person_id, idempotency_key=new_idempotency_key())
    print(f"person {mapping.person_id} is mapped to {mapping.rp_person_id} (map {mapping.people_map_id})")
