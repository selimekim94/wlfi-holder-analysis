import csv
import requests
from web3 import Web3
import time
from eth_abi import abi, encode  # For decoding, assuming it's available or use web3.codec

# Configuration
RPC_URLS = [
    "https://eth.drpc.org",
    "https://rpc.mevblocker.io",
    "https://ethereum-rpc.publicnode.com",
    "https://eth-pokt.nodies.app"
]
CONTRACT_ADDRESS = "0xdA5e1988097297dCdc1f90D4dFE7909e847CBeF6"
INPUT_CSV = "holders.csv"
OUTPUT_CSV = "allowlisted_holders.csv"
MAX_RETRIES = 5  # Maximum number of retries for failed requests
RETRY_DELAY = 3  # Initial delay between retries in seconds
BATCH_SIZE = 20  # Batch size for RPC calls
BATCH_DELAY = 3  # Delay between batches in seconds
GAS = "0x186a0"  # Example gas limit, adjust if needed

# Function selector for getAllowListStatus(address)
FUNC_SELECTOR = Web3.keccak(text='getAllowListStatus(address)')[:4].hex()

# Current RPC URL
current_rpc_url = None


# Function to connect or reconnect to an RPC endpoint
def connect_to_rpc(rpc_urls=None):
    global current_rpc_url

    if rpc_urls is None:
        rpc_urls = RPC_URLS

    # Keep track of which RPC URLs we've already tried
    if not hasattr(connect_to_rpc, 'tried_urls'):
        connect_to_rpc.tried_urls = set()

    # Filter out RPC URLs we've already tried
    available_urls = [url for url in rpc_urls if url not in connect_to_rpc.tried_urls]

    # If we've tried all URLs, reset and try again
    if not available_urls:
        connect_to_rpc.tried_urls = set()
        available_urls = rpc_urls
        print("All RPC URLs have been tried. Resetting and trying again...")

    for rpc_url in available_urls:
        try:
            print(f"Trying to connect to Ethereum node at {rpc_url}...")
            # Test connection with a simple request
            response = requests.post(rpc_url, json={"jsonrpc": "2.0", "id": 1, "method": "eth_chainId"}, timeout=30)
            if response.status_code == 200 and 'result' in response.json():
                print(f"Successfully connected to Ethereum node at {rpc_url}")
                current_rpc_url = rpc_url
                return True
            else:
                print(f"Failed to connect to {rpc_url}")
                connect_to_rpc.tried_urls.add(rpc_url)
        except Exception as e:
            print(f"Error connecting to {rpc_url}: {str(e)}")
            connect_to_rpc.tried_urls.add(rpc_url)

    return False


# Function to reconnect to a different RPC endpoint
def reconnect_to_rpc():
    print("Attempting to reconnect to a different RPC endpoint...")
    return connect_to_rpc()


# Initialize connection
connect_to_rpc.tried_urls = set()
if not connect_to_rpc():
    print("Failed to connect to any Ethereum node")
    print("Please check your internet connection and the RPC URLs")
    exit(1)


def encode_function_signature(signature):
    """Equivalent to web3.js encodeFunctionSignature"""
    return Web3.to_hex(Web3.keccak(text=signature))[0:10]


# Function to encode call data for an address
def encode_call_data(address):
    address = Web3.to_checksum_address(address)
    contract_func_data = encode_function_signature(
        "getAllowListStatus(address)")
    encoded_params = encode(
        ['address'],
        [address]
    )
    data = contract_func_data + encoded_params.hex()
    return data


# Function to send batch RPC request
def send_batch_request(payloads):
    global current_rpc_url
    retry_count = 0
    backoff_time = RETRY_DELAY

    while retry_count <= MAX_RETRIES:
        try:
            headers = {
                'Content-Type': 'application/json',
                'User-Agent': 'Mozilla/5.0'
            }
            response = requests.post(current_rpc_url, json=payloads, headers=headers, timeout=60)
            if response.status_code == 429:
                if retry_count < MAX_RETRIES:
                    print(f"Rate limit hit (429), retrying in {backoff_time} seconds...")
                    time.sleep(backoff_time)
                    backoff_time *= 2
                    retry_count += 1
                    continue
                else:
                    print("Max retries reached after rate limit")
                    return None
            elif response.status_code != 200:
                error_str = response.text
                print(f"HTTP error {response.status_code}: {error_str}")
                is_internal_error = False
                try:
                    json_error = response.json()
                    if 'error' in json_error and 'message' in json_error['error']:
                        if "internal error" in json_error['error']['message'].lower():
                            is_internal_error = True
                except:
                    pass
                if is_internal_error:
                    if retry_count < MAX_RETRIES:
                        print("Internal error, trying to reconnect...")
                        reconnect_to_rpc()
                        if current_rpc_url:
                            time.sleep(backoff_time)
                            backoff_time *= 2
                            retry_count += 1
                            continue
                if retry_count < MAX_RETRIES:
                    print(f"Retrying in {backoff_time} seconds...")
                    time.sleep(backoff_time)
                    backoff_time *= 2
                    retry_count += 1
                    continue
                else:
                    print("Max retries reached")
                    return None
            else:
                json_response = response.json()
                if isinstance(json_response, list):
                    return json_response
                else:
                    print("Unexpected response format")
                    if retry_count < MAX_RETRIES:
                        print(f"Retrying in {backoff_time} seconds...")
                        time.sleep(backoff_time)
                        backoff_time *= 2
                        retry_count += 1
                        continue
                    else:
                        print("Max retries reached")
                        return None
        except Exception as e:
            error_str = str(e)
            print(f"Error in batch request: {error_str}")
            if retry_count < MAX_RETRIES:
                print(f"Retrying in {backoff_time} seconds...")
                time.sleep(backoff_time)
                backoff_time *= 2
                retry_count += 1
                continue
            else:
                print("Max retries reached")
                return None


# Function to check allowlist status for a batch of addresses
def check_batch_status(addresses):
    payloads = []
    for i, address in enumerate(addresses):
        data = encode_call_data(address)
        payload = {
            "jsonrpc": "2.0",
            "id": i + 1,  # Unique ID for each call
            "method": "eth_call",
            "params": [
                {
                    "to": CONTRACT_ADDRESS,
                    "gas": GAS,
                    "data": data
                },
                "latest"
            ]
        }
        payloads.append(payload)

    responses = send_batch_request(payloads)
    if not responses:
        return [(addr, False) for addr in addresses]

    results = []
    for resp in responses:
        if 'result' in resp:
            result = resp['result']
            try:
                # Decode the result: bool is 32 bytes, last byte 01 for True, 00 for False
                decoded = abi.decode(['bool'], bytes.fromhex(result[2:]))[0]
                results.append(decoded)
            except Exception as e:
                print(f"Error decoding result: {str(e)}")
                results.append(False)
        else:
            results.append(False)

    return list(zip(addresses, results))


# Read addresses from CSV
def read_addresses_from_csv(csv_file):
    addresses_with_balances = []
    try:
        with open(csv_file, 'r', newline='', encoding='utf-8') as file:
            reader = csv.DictReader(file)
            for row in reader:
                address = row['HolderAddress'].strip('"')
                balance = row['Balance'].strip('"')
                addresses_with_balances.append((address, balance))
        return addresses_with_balances
    except Exception as e:
        print(f"Error reading CSV: {str(e)}")
        return []


# Main function
def main():
    print(f"Reading addresses from {INPUT_CSV}...")
    addresses_with_balances = read_addresses_from_csv(INPUT_CSV)
    total_addresses = len(addresses_with_balances)
    print(f"Found {total_addresses} addresses")

    # Extract just the addresses for checking status
    addresses = [addr for addr, _ in addresses_with_balances]

    # Create a dictionary to store balances
    balance_dict = {addr: balance for addr, balance in addresses_with_balances}

    # Process in batches
    print("Checking allowlist status for addresses in batches...")
    true_count = 0
    allowlisted_addresses = []

    address_batches = [addresses[i:i + BATCH_SIZE] for i in range(0, len(addresses), BATCH_SIZE)]
    total_batches = len(address_batches)
    processed_addresses = 0

    for batch_idx, batch in enumerate(address_batches):
        progress_percent = (batch_idx / total_batches) * 100
        print(f"Processing batch {batch_idx + 1}/{total_batches} ({progress_percent:.1f}% complete)...")

        batch_results = check_batch_status(batch)
        for address, status in batch_results:
            if status:
                true_count += 1
                allowlisted_addresses.append((address, balance_dict[address]))

        processed_addresses += len(batch)
        print(f"Progress: {processed_addresses}/{len(addresses)} addresses checked, {true_count} allowlisted so far")

        # Delay between batches
        if batch_idx < total_batches - 1:
            print(f"Waiting {BATCH_DELAY} seconds before next batch...")
            time.sleep(BATCH_DELAY)

    # Write allowlisted addresses to CSV
    with open(OUTPUT_CSV, 'w', newline='', encoding='utf-8') as file:
        writer = csv.writer(file)
        writer.writerow(["HolderAddress", "Balance"])
        for address, balance in allowlisted_addresses:
            writer.writerow([address, balance])

    print(f"Total addresses checked: {len(addresses)}")
    print(f"Addresses with allowlist status True: {true_count}")
    print(f"Results saved to {OUTPUT_CSV}")


if __name__ == "__main__":
    main()
