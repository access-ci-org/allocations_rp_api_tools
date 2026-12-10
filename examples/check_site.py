"""Show the site's identity and every queue that has work. Writes nothing.

Reads RP_API_URL, RP_API_SITE and RP_API_KEY.
"""

from allocations_rp_api_sdk import Client
from allocations_rp_client import site_status

with Client() as rp:
    print(site_status(rp).summary())
