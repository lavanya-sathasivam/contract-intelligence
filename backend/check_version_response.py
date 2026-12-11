import urllib.request
import json

# First create a contract
data = {
    "title": "Test Contract",
    "status": "Draft"
}
# This would need a file upload, let's check the version response format instead
# by looking at existing contracts

url = 'http://127.0.0.1:8000/api/contracts'
r = urllib.request.urlopen(url)
contracts = json.loads(r.read().decode())
print("Contracts:", json.dumps(contracts, indent=2))

if contracts:
    contract_id = contracts[0]['id']
    url = f'http://127.0.0.1:8000/api/contracts/{contract_id}/versions'
    r = urllib.request.urlopen(url)
    versions = json.loads(r.read().decode())
    print("Versions:", json.dumps(versions, indent=2))